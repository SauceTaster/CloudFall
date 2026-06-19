"""CloudFall command-line interface.

  cloudfall enumerate  — build a PlacementMatrix from a cloud account (or fixtures)
  cloudfall plan       — generate OpenTofu from a matrix (touches nothing)
  cloudfall verify     — measure co-residency granularity between own resources
  cloudfall info       — print the tier -> attack-class mapping

Design rule: anything that calls a real cloud API or emits an active network
probe goes through ethics.require_authorization(). The fully offline path
(`enumerate --fixtures` | `plan` | `verify selftest`) needs no authorization.
"""

from __future__ import annotations

import argparse
import json
import sys

from . import __version__, ethics
from .model import ATTACKS_BY_TIER, Cloud, CoResidencyResult, PlacementMatrix, Tier


def _split(arg: str | None) -> list[str] | None:
    if not arg:
        return None
    return [x.strip() for x in arg.split(",") if x.strip()]


# -- enumerate --------------------------------------------------------------


def cmd_enumerate(args: argparse.Namespace) -> int:
    if args.fixtures:
        from .enumerate.aws import load_fixture

        if args.cloud != "aws":
            print("fixtures are only bundled for --cloud aws", file=sys.stderr)
            return 2
        matrix = load_fixture()
        print(f"loaded fixture matrix: {len(matrix.cells)} cells (offline, no API calls)")
    else:
        ethics.require_authorization(f"enumerate {args.cloud}", flag=args.i_am_authorized)
        if args.cloud == "aws":
            from .enumerate.aws import AwsEnumerator

            enum = AwsEnumerator(default_resource_types=_split(args.types) or ["t3.micro"])
            matrix = enum.build_matrix(regions=_split(args.regions), resource_types=_split(args.types))
            if args.spot_scores:
                enum.attach_spot_placement_scores(matrix)
        elif args.cloud == "azure":
            from .enumerate.azure import AzureEnumerator

            matrix = AzureEnumerator().build_matrix(regions=_split(args.regions))
        elif args.cloud == "gcp":
            from .enumerate.gcp import GcpEnumerator

            matrix = GcpEnumerator().build_matrix(regions=_split(args.regions))
        else:
            print(f"unknown cloud {args.cloud}", file=sys.stderr)
            return 2
        print(f"enumerated {len(matrix.cells)} cells across {len(matrix.clouds)} cloud(s)")

    matrix.save(args.out)
    print(f"wrote {args.out}")
    return 0


# -- plan -------------------------------------------------------------------


def cmd_plan(args: argparse.Namespace) -> int:
    from .place import codegen

    matrix = PlacementMatrix.load(args.matrix)
    cloud = Cloud(args.cloud)
    written = codegen.generate(
        matrix, args.out, mode=args.mode, cloud=cloud, run_id=args.run_id
    )
    n_cells = len([c for c in matrix.cells if c.cloud == cloud])
    print(f"generated {len(written)} files in {args.out} ({args.mode}, {n_cells} {cloud.value} cells)")
    for p in written:
        print(f"  {p}")
    print("\nThis generated nothing in the cloud. Review, then `tofu init && tofu apply` to deploy.")
    print("Applying creates real, billable resources — own-account only.")
    return 0


# -- verify -----------------------------------------------------------------


def _report(result: CoResidencyResult, as_json: bool) -> None:
    if as_json:
        print(json.dumps(result.to_dict(), indent=2))
        return
    print(f"\nco-residency: {result.endpoint_a}  vs  {result.endpoint_b}")
    for tier in Tier:
        v = result.verdicts.get(tier)
        if v is None:
            print(f"  {tier.value:18} —  (not tested)")
            continue
        mark = {True: "YES", False: "no", None: "inconclusive"}[v.decided]
        print(f"  {tier.value:18} {mark:12} conf={v.confidence:.2f}  [{v.method}]")
    tightest = result.tightest()
    print(f"\ntightest confirmed tier: {tightest.value if tightest else 'none'}")
    attacks = result.attacks_enabled()
    if attacks:
        print("attack classes unlocked:")
        for a in attacks:
            print(f"  - {a}")


def cmd_verify(args: argparse.Namespace) -> int:
    from .verify import harness

    if args.kind == "selftest":
        # Local, own-machine self-contention: validates the probe + stats
        # pipeline. No authorization needed (touches only this host).
        result = CoResidencyResult(
            endpoint_a="local", endpoint_b="local",
            notes="local self-test: sender+receiver on one host (trivially same-host)",
        )
        harness.verify_same_host_local(result, duration_ms=args.duration_ms, threshold=args.threshold)
        _report(result, args.json)
        return 0

    if args.kind == "network":
        ethics.require_authorization("verify network", flag=args.i_am_authorized)
        near_host, near_port = _hostport(args.near)
        far_host, far_port = _hostport(args.far)
        result = CoResidencyResult(
            endpoint_a=args.near, endpoint_b=args.far,
            notes="SAME_AZ proximity: is 'near' closer (lower RTT) than 'far' baseline?",
        )
        harness.verify_same_az(
            result, near_host, near_port, far_host, far_port,
            count=args.count, threshold=args.threshold,
        )
        _report(result, args.json)
        return 0

    print(f"unknown verify kind {args.kind}", file=sys.stderr)
    return 2


def _hostport(s: str) -> tuple[str, int]:
    # Bracketed IPv6 literal: [2001:db8::1]:443
    if s.startswith("["):
        host_part, sep, port_part = s.partition("]")
        if not sep or not port_part.startswith(":"):
            raise SystemExit(f"expected [IPv6]:PORT, got {s!r}")
        host, port = host_part[1:], port_part[1:]
    else:
        host, sep, port = s.rpartition(":")
        if not sep or not host:
            raise SystemExit(f"expected HOST:PORT, got {s!r}")
        if ":" in host:  # unbracketed IPv6 would silently misparse
            raise SystemExit(f"ambiguous IPv6 address; bracket it as [addr]:port: {s!r}")
    try:
        port_i = int(port)
    except ValueError:
        raise SystemExit(f"invalid port in {s!r}")
    if not 0 < port_i < 65536:
        raise SystemExit(f"port out of range in {s!r}")
    return host, port_i


# -- info -------------------------------------------------------------------


def cmd_info(args: argparse.Namespace) -> int:
    print("CloudFall co-residency tiers (loosest -> tightest):\n")
    for tier in Tier:
        print(f"  {tier.value}")
        for a in ATTACKS_BY_TIER[tier]:
            print(f"      - {a}")
    print("\nTighter tiers are harder to place into but unlock higher-value attacks.")
    print("See docs/literature-review.md for the full grounding.")
    return 0


# -- parser -----------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="cloudfall", description=__doc__)
    p.add_argument("--version", action="version", version=f"cloudfall {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    e = sub.add_parser("enumerate", help="build a placement matrix from a cloud account")
    e.add_argument("--cloud", choices=["aws", "azure", "gcp"], default="aws")
    e.add_argument("--fixtures", action="store_true", help="use bundled offline sample (no API)")
    e.add_argument("--regions", help="comma-separated region list (default: all)")
    e.add_argument("--types", help="comma-separated resource types (default: t3.micro)")
    e.add_argument("--spot-scores", action="store_true", help="enrich with AWS Spot Placement Score")
    e.add_argument("--out", default="matrix.json")
    e.add_argument("--i-am-authorized", action="store_true", help="acknowledge own-account-only use")
    e.set_defaults(func=cmd_enumerate)

    pl = sub.add_parser("plan", help="generate OpenTofu from a matrix (touches nothing)")
    pl.add_argument("--matrix", required=True)
    pl.add_argument("--cloud", choices=["aws", "azure", "gcp"], default="aws")
    pl.add_argument("--mode", choices=["provider_foreach", "codegen"], default="provider_foreach")
    pl.add_argument("--out", default="out/tofu")
    pl.add_argument("--run-id", default="cloudfall")
    pl.set_defaults(func=cmd_plan)

    v = sub.add_parser("verify", help="measure co-residency granularity (own resources only)")
    vsub = v.add_subparsers(dest="kind", required=True)

    vs = vsub.add_parser("selftest", help="local membus self-test (no cloud, no auth)")
    vs.add_argument("--duration-ms", type=int, default=2000)
    vs.add_argument("--threshold", type=float, default=2.0)
    vs.add_argument("--json", action="store_true")
    vs.set_defaults(func=cmd_verify)

    vn = vsub.add_parser("network", help="SAME_AZ RTT proximity between two endpoints")
    vn.add_argument("--near", required=True, help="HOST:PORT (candidate-close endpoint)")
    vn.add_argument("--far", required=True, help="HOST:PORT (known-far baseline endpoint)")
    vn.add_argument("--count", type=int, default=30)
    vn.add_argument("--threshold", type=float, default=1.5)
    vn.add_argument("--json", action="store_true")
    vn.add_argument("--i-am-authorized", action="store_true")
    vn.set_defaults(func=cmd_verify)

    i = sub.add_parser("info", help="print tier -> attack-class mapping")
    i.set_defaults(func=cmd_info)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except ethics.AuthorizationError as e:
        print(str(e), file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
