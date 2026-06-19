"""Placer: PlacementMatrix -> OpenTofu configuration.

Two emit modes, both grounded in docs/literature-review.md §6.2:

  * ``provider_foreach`` (default, OpenTofu >= 1.9): a single config that uses
    provider-level ``for_each`` to mint one ``aws`` provider per region, then
    fans resources over the cell map. This is the one feature that makes
    data-driven multi-region fan-out possible WITHOUT code generation — and it
    does not exist in stock Terraform. The region set is plan-time-known
    (it comes from the matrix), which is exactly the constraint the feature
    requires.

  * ``codegen`` (stock-Terraform-compatible fallback): emit one static, aliased
    provider block + resources per region. Verbose, but works on Terraform < 1.9
    and is the escape hatch for the genuinely dynamic / many-account case.

Both modes place instances by **physical ``az_id``** (via an ``aws_subnet`` with
``availability_zone_id``), never by AZ name — so the generated config is
portable across accounts. The AZ name is carried only as a comment/tag. Both
also realize the placement-group dimension: ``cluster``/``spread``/``partition``
cells get an ``aws_placement_group`` and ``dedicated`` cells get
``tenancy = "dedicated"`` (the same-host co-residency lever from §3).

Generation touches nothing in the cloud and requires no authorization. Applying
the output does — but CloudFall does NOT wrap apply; you run ``tofu apply``
directly (which is where billing and own-account responsibility kick in).
"""

from __future__ import annotations

import re
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from ..model import Cloud, PlacementMatrix

_TEMPLATES = Path(__file__).parent / "templates"

# Placement strategies that map to an aws_placement_group (vs "dedicated" tenancy / "none").
_PG_STRATEGIES = ("cluster", "spread", "partition")
_DEFAULT_PARTITIONS = 2


def _sanitize(s: str) -> str:
    """HCL-safe identifier. NOTE: not injective (collapses every non-alnum char
    to '_'), so callers must guard for collisions on the sanitized result."""
    out = re.sub(r"[^a-zA-Z0-9]", "_", s)
    return out if out[:1].isalpha() or out[:1] == "_" else f"c_{out}"


def _env() -> Environment:
    return Environment(
        loader=FileSystemLoader(str(_TEMPLATES)),
        undefined=StrictUndefined,
        keep_trailing_newline=True,
        trim_blocks=False,
        lstrip_blocks=False,
    )


def _context(matrix: PlacementMatrix, cloud: Cloud):
    """Flatten the matrix into a render context with stable CIDRs and names.

    Returns (regions, region_cidrs, cells_ctx, regions_with_cells,
    placement_groups). Raises on duplicate keys, sanitized-name collisions, and
    the scaffold's documented size limits, rather than silently producing
    colliding/lossy HCL."""
    cells = [c for c in matrix.cells if c.cloud == cloud]
    if cloud != Cloud.AWS:
        raise NotImplementedError(
            f"codegen for {cloud.value} is not implemented yet — only the AWS "
            "placer is wired up. The pattern is identical (provider for_each over "
            "regions/subscriptions/projects); see CONTRIBUTING.md."
        )

    regions: list[str] = []
    for c in cells:
        if c.region not in regions:
            regions.append(c.region)
    if len(regions) > 256:
        raise ValueError("scaffold CIDR scheme supports <=256 regions; shard the matrix.")

    region_cidrs = {r: f"10.{i}.0.0/16" for i, r in enumerate(regions)}

    # Two uniqueness invariants both modes rely on:
    #  * raw cell.key unique — else provider_foreach silently collapses map entries.
    #  * _sanitize(cell.key) unique — else codegen emits duplicate HCL resource
    #    names (since _sanitize is not injective). A real matrix won't hit the
    #    sanitized case, but a hand-edited one can; fail loudly either way.
    seen_keys: set[str] = set()
    seen_names: set[str] = set()
    placement_groups: dict[str, dict] = {}

    per_region_idx: dict[str, int] = {}
    cells_ctx = []
    for c in cells:
        if c.key in seen_keys:
            raise ValueError(
                f"duplicate placement-cell key {c.key!r}; cells must be unique. "
                "Check that az_id is set and distinct (Local/Wavelength zones have "
                "their own zone IDs)."
            )
        seen_keys.add(c.key)
        name = _sanitize(c.key)
        if name in seen_names:
            raise ValueError(
                f"two cells map to the same HCL identifier {name!r} after sanitizing; "
                "their keys differ only by characters that collapse to '_'. Disambiguate "
                "the resource_type / placement so sanitized names stay unique."
            )
        seen_names.add(name)

        ri = regions.index(c.region)
        j = per_region_idx.get(c.region, 0)
        if j > 255:
            raise ValueError(
                f"scaffold CIDR scheme supports <=256 cells per region; region "
                f"{c.region} exceeded it. Shard the matrix or extend the scheme."
            )
        per_region_idx[c.region] = j + 1
        if ":" not in c.resource_type:
            raise ValueError(f"resource_type {c.resource_type!r} must be 'provider:type'")

        strategy = c.placement_group.strategy.value  # none|cluster|spread|partition|dedicated
        tenancy = "dedicated" if strategy == "dedicated" else "default"
        pg_key: str | None = None
        pg_name: str | None = None
        if strategy in _PG_STRATEGIES:
            pcount = c.placement_group.partition_count or (
                _DEFAULT_PARTITIONS if strategy == "partition" else None
            )
            pg_key = f"{c.region}/{strategy}" + (f"/{pcount}" if strategy == "partition" else "")
            pg_name = _sanitize(pg_key)
            placement_groups.setdefault(
                pg_key,
                {
                    "key": pg_key,
                    "name": pg_name,
                    "region": c.region,
                    "region_name": _sanitize(c.region),
                    "strategy": strategy,
                    "partition_count": pcount,
                },
            )

        cells_ctx.append(
            {
                "key": c.key,
                "name": name,
                "region": c.region,
                "region_name": _sanitize(c.region),
                "az_id": c.az_id,
                "az_name": c.az_name,
                "instance_type": c.resource_type.split(":", 1)[1],
                "subnet_cidr": f"10.{ri}.{j}.0/24",
                "strategy": strategy,
                "tenancy": tenancy,
                "pg_key": pg_key,
                "pg_name": pg_name,
            }
        )

    pg_list = list(placement_groups.values())
    regions_with_cells = [
        {
            "region": r,
            "region_name": _sanitize(r),
            "region_cidr": region_cidrs[r],
            "cells": [cc for cc in cells_ctx if cc["region"] == r],
            "placement_groups": [pg for pg in pg_list if pg["region"] == r],
        }
        for r in regions
    ]
    return regions, region_cidrs, cells_ctx, regions_with_cells, pg_list


def generate(
    matrix: PlacementMatrix,
    out_dir: str | Path,
    *,
    mode: str = "provider_foreach",
    cloud: Cloud = Cloud.AWS,
    run_id: str = "cloudfall",
) -> list[Path]:
    """Render OpenTofu config for ``matrix`` into ``out_dir``. Returns paths written."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    env = _env()
    regions, region_cidrs, cells_ctx, regions_with_cells, placement_groups = _context(matrix, cloud)
    written: list[Path] = []

    def _render(template: str, filename: str, **ctx) -> None:
        text = env.get_template(template).render(**ctx)
        path = out / filename
        path.write_text(text)
        written.append(path)

    common = dict(
        regions=regions,
        region_cidrs=region_cidrs,
        cells=cells_ctx,
        regions_with_cells=regions_with_cells,
        placement_groups=placement_groups,
        run_id=run_id,
        mode=mode,
        cell_count=len(cells_ctx),
    )

    if mode == "provider_foreach":
        _render("versions_foreach.tf.j2", "versions.tf", **common)
        _render("providers_foreach.tf.j2", "providers.tf", **common)
        _render("main_foreach.tf.j2", "main.tf", **common)
        _render("auto_tfvars.j2", "cloudfall.auto.tfvars", **common)
    elif mode == "codegen":
        _render("versions_static.tf.j2", "versions.tf", **common)
        for rwc in regions_with_cells:
            # rwc overrides common so the region template sees region-scoped
            # `cells` and `placement_groups`.
            _render("region_static.tf.j2", f"region_{rwc['region_name']}.tf", **{**common, **rwc})
    else:
        raise ValueError(f"unknown mode {mode!r}; expected 'provider_foreach' or 'codegen'")

    _render("README_GENERATED.md.j2", "README.md", **common)
    return written
