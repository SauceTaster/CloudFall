"""CloudFall core data contract.

Everything in CloudFall is glued together by two artifacts:

  * ``PlacementMatrix`` — the enumerator's output and the placer's input. It is
    the full cross-cloud cartesian space of places you *could* put a resource:
    ``cloud x region x AZ-ID x resource-type x placement-group``.
  * ``CoResidencyResult`` — the verifier's output. For a pair of deployed
    resources, which *granularity* of co-residency was actually achieved, and
    therefore which attack class it unlocks.

The single most important correctness rule, straight out of the literature
(Xu et al. 2015; Varadarajan et al. 2015): **the canonical zone identity is the
physical AZ-ID (`use1-az1`), never the per-account AZ name (`us-east-1a`).**
AWS shuffles name->physical mapping per account, so a matrix keyed on names is
silently wrong across accounts. ``PlacementCell.key`` keys on ``az_id``.

See docs/literature-review.md for the grounding of every modelling choice here.
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Iterable, Optional

SCHEMA_VERSION = "0.1.0"


class Cloud(str, Enum):
    AWS = "aws"
    AZURE = "azure"
    GCP = "gcp"


class ZoneType(str, Enum):
    AVAILABILITY_ZONE = "availability-zone"
    LOCAL_ZONE = "local-zone"
    WAVELENGTH_ZONE = "wavelength-zone"
    EDGE = "edge"
    UNKNOWN = "unknown"


class PlacementStrategy(str, Enum):
    """Provider-side placement hints. ``cluster`` packs onto shared hardware
    (helps an attacker shrink the search space); ``spread``/Dedicated is the
    *inverse* — single-tenant, the defensive setting."""

    NONE = "none"
    CLUSTER = "cluster"
    SPREAD = "spread"
    PARTITION = "partition"
    DEDICATED = "dedicated"


class Tier(str, Enum):
    """Co-residency granularity tiers, loosest -> tightest. Each unlocks a
    different attack class (see ``ATTACKS_BY_TIER``)."""

    SAME_AZ = "same_az"
    SAME_HOST = "same_host"
    SAME_SOCKET_LLC = "same_socket_llc"
    SAME_CORE = "same_core"
    SAME_SMT_SIBLING = "same_smt_sibling"


# Tier -> the attack/leakage class it enables, with the canonical reference.
ATTACKS_BY_TIER: dict[Tier, list[str]] = {
    Tier.SAME_AZ: [
        "one-hop network adjacency: IPv6 ND/RA & link-local reachability "
        "(e.g. CVE-2007-1365, CVE-2021-24086, Ripple20, AMNESIA:33)",
    ],
    Tier.SAME_HOST: [
        "memory-bus / DRAM-lock covert channel (Wu et al. 2012)",
        "DRAM row-buffer side channel (DRAMA, Pessl et al. 2016)",
        "cross-VM Rowhammer integrity attack (Xiao et al. 2016)",
    ],
    Tier.SAME_SOCKET_LLC: [
        "LLC Prime+Probe (Liu et al. 2015)",
        "bulk RSA/ECDSA key recovery (Inci et al. CHES 2016; Zhao et al. ASPLOS 2024)",
    ],
    Tier.SAME_CORE: [
        "L1 cross-VM side channel (Zhang et al. 2012)",
        "Foreshadow / L1TF (Van Bulck et al. 2018)",
    ],
    Tier.SAME_SMT_SIBLING: [
        "MDS in-flight buffer sampling: ZombieLoad (Schwarz 2019), RIDL (van Schaik 2019)",
    ],
}


@dataclass(frozen=True)
class PlacementGroup:
    strategy: PlacementStrategy = PlacementStrategy.NONE
    partition_count: Optional[int] = None  # only meaningful for PARTITION


@dataclass
class CapacitySignal:
    """What we could learn about whether a cell can actually be launched into.

    Capacity is a black box on every cloud. The richest programmatic probe is
    AWS Spot Placement Score (1-10); otherwise capacity is only revealed
    reactively via ``InsufficientInstanceCapacity`` at launch time.
    """

    kind: str = "unknown"  # "spot_placement_score" | "reactive" | "unknown"
    score: Optional[int] = None  # 1..10 for spot_placement_score
    note: str = ""


@dataclass
class PlacementCell:
    """One addressable place to put one resource."""

    cloud: Cloud
    region: str
    resource_type: str  # "ec2:t3.micro" | "vm:Standard_B1s" | "gce:e2-micro"
    az_id: Optional[str] = None  # CANONICAL physical zone id, e.g. "use1-az1"
    az_name: Optional[str] = None  # per-account display name, e.g. "us-east-1a"
    zone_type: ZoneType = ZoneType.AVAILABILITY_ZONE
    opt_in_required: bool = False
    network_border_group: Optional[str] = None
    placement_group: PlacementGroup = field(default_factory=PlacementGroup)
    capacity: CapacitySignal = field(default_factory=CapacitySignal)
    raw: dict[str, Any] = field(default_factory=dict)  # provider-specific extras

    @property
    def key(self) -> str:
        """Stable identity. Keys on AZ-ID, never AZ name (see module docstring)."""
        zone = self.az_id or self.az_name or "no-zone"
        pg = self.placement_group.strategy.value
        return f"{self.cloud.value}/{self.region}/{zone}/{self.resource_type}/{pg}"

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["cloud"] = self.cloud.value
        d["zone_type"] = self.zone_type.value
        d["placement_group"]["strategy"] = self.placement_group.strategy.value
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "PlacementCell":
        pg = d.get("placement_group") or {}
        cap = d.get("capacity") or {}
        return cls(
            cloud=Cloud(d["cloud"]),
            region=d["region"],
            resource_type=d["resource_type"],
            az_id=d.get("az_id"),
            az_name=d.get("az_name"),
            zone_type=ZoneType(d.get("zone_type", ZoneType.AVAILABILITY_ZONE.value)),
            opt_in_required=bool(d.get("opt_in_required", False)),
            network_border_group=d.get("network_border_group"),
            placement_group=PlacementGroup(
                strategy=PlacementStrategy(pg.get("strategy", "none")),
                partition_count=pg.get("partition_count"),
            ),
            capacity=CapacitySignal(
                kind=cap.get("kind", "unknown"),
                score=cap.get("score"),
                note=cap.get("note", ""),
            ),
            raw=d.get("raw", {}),
        )


@dataclass
class PlacementMatrix:
    cells: list[PlacementCell] = field(default_factory=list)
    clouds: list[Cloud] = field(default_factory=list)
    schema_version: str = SCHEMA_VERSION
    generated_at: float = field(default_factory=time.time)
    # A salted hash of the account/subscription/project id, NOT the raw id.
    # We never persist real account identifiers in a matrix destined for git.
    account_fingerprint: Optional[str] = None
    notes: str = ""

    def add(self, cell: PlacementCell) -> None:
        self.cells.append(cell)
        if cell.cloud not in self.clouds:
            self.clouds.append(cell.cloud)

    def filter(
        self,
        *,
        cloud: Optional[Cloud] = None,
        regions: Optional[Iterable[str]] = None,
        zone_types: Optional[Iterable[ZoneType]] = None,
        exclude_opt_in: bool = False,
    ) -> "PlacementMatrix":
        regions = set(regions) if regions else None
        zone_types = set(zone_types) if zone_types else None
        out = PlacementMatrix(account_fingerprint=self.account_fingerprint, notes=self.notes)
        for c in self.cells:
            if cloud and c.cloud != cloud:
                continue
            if regions and c.region not in regions:
                continue
            if zone_types and c.zone_type not in zone_types:
                continue
            if exclude_opt_in and c.opt_in_required:
                continue
            out.add(c)
        return out

    def regions_for(self, cloud: Cloud) -> list[str]:
        seen: list[str] = []
        for c in self.cells:
            if c.cloud == cloud and c.region not in seen:
                seen.append(c.region)
        return seen

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "generated_at": self.generated_at,
            "account_fingerprint": self.account_fingerprint,
            "clouds": [c.value for c in self.clouds],
            "notes": self.notes,
            "cells": [c.to_dict() for c in self.cells],
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "PlacementMatrix":
        m = cls(
            schema_version=d.get("schema_version", SCHEMA_VERSION),
            generated_at=d.get("generated_at", time.time()),
            account_fingerprint=d.get("account_fingerprint"),
            notes=d.get("notes", ""),
        )
        for cell_d in d.get("cells", []):
            m.add(PlacementCell.from_dict(cell_d))
        return m

    def save(self, path: str) -> None:
        with open(path, "w") as f:
            json.dump(self.to_dict(), f, indent=2, sort_keys=False)
            f.write("\n")

    @classmethod
    def load(cls, path: str) -> "PlacementMatrix":
        with open(path) as f:
            return cls.from_dict(json.load(f))


@dataclass
class TierVerdict:
    tier: Tier
    decided: Optional[bool]  # True = co-resident at this tier; None = not tested / inconclusive
    confidence: float = 0.0  # 0..1
    method: str = ""  # e.g. "memory-bus-lock", "tcp-rtt"
    evidence: dict[str, Any] = field(default_factory=dict)  # raw stats

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["tier"] = self.tier.value
        return d


@dataclass
class CoResidencyResult:
    """Verifier output for one ordered pair of deployed resources."""

    endpoint_a: str  # opaque id/label of resource A (own-account)
    endpoint_b: str
    verdicts: dict[Tier, TierVerdict] = field(default_factory=dict)
    measured_at: float = field(default_factory=time.time)
    notes: str = ""

    def record(self, verdict: TierVerdict) -> None:
        self.verdicts[verdict.tier] = verdict

    def tightest(self) -> Optional[Tier]:
        """Tightest tier confirmed True (drives the attack-class report)."""
        order = list(Tier)  # already loosest->tightest
        best: Optional[Tier] = None
        for t in order:
            v = self.verdicts.get(t)
            if v and v.decided:
                best = t
        return best

    def attacks_enabled(self) -> list[str]:
        """Every attack class unlocked by the confirmed tiers (cumulative:
        a tighter tier implies the looser ones share the resource too)."""
        out: list[str] = []
        order = list(Tier)
        tightest = self.tightest()
        if tightest is None:
            return out
        cutoff = order.index(tightest)
        for t in order[: cutoff + 1]:
            out.extend(ATTACKS_BY_TIER.get(t, []))
        return out

    def to_dict(self) -> dict[str, Any]:
        return {
            "endpoint_a": self.endpoint_a,
            "endpoint_b": self.endpoint_b,
            "measured_at": self.measured_at,
            "notes": self.notes,
            "tightest_tier": self.tightest().value if self.tightest() else None,
            "attacks_enabled": self.attacks_enabled(),
            "verdicts": {t.value: v.to_dict() for t, v in self.verdicts.items()},
        }
