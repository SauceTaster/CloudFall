"""AWS enumerator.

Reference implementation of the enumerator contract. Demonstrates the two rules
that matter most for correctness (both grounded in docs/literature-review.md §6):

  1. Resolve and key on the **physical AZ-ID** (``ZoneId``, e.g. ``use1-az1``),
     not the per-account ``ZoneName`` (``us-east-1a``). They are shuffled per
     account; only the ID is comparable across accounts.

  2. Enumerate instance-type offerings **by AZ-ID** via
     ``describe-instance-type-offerings --location-type availability-zone-id``,
     and treat capacity as a black box (best signal: Spot Placement Score).

If boto3 / credentials are unavailable this falls back to a bundled fixture so
the rest of the pipeline (plan, verify) stays exercisable offline. The fixture
path NEVER calls AWS and does not require authorization.
"""

from __future__ import annotations

import json
from importlib import resources

from ..model import (
    CapacitySignal,
    Cloud,
    PlacementCell,
    PlacementMatrix,
    ZoneType,
)
from .base import CloudEnumerator, fingerprint_account

_ZONE_TYPE_MAP = {
    "availability-zone": ZoneType.AVAILABILITY_ZONE,
    "local-zone": ZoneType.LOCAL_ZONE,
    "wavelength-zone": ZoneType.WAVELENGTH_ZONE,
}


class AwsEnumerator(CloudEnumerator):
    cloud = Cloud.AWS

    def __init__(self, session=None, default_resource_types: list[str] | None = None):
        self._session = session
        self._default_types = default_resource_types or ["t3.micro"]
        self._sts_account: str | None = None

    # -- boto3 plumbing -----------------------------------------------------

    def _client(self, service: str, region: str | None = None):
        sess = self._session
        if sess is None:
            # Only need boto3 to build a default session. An injected session
            # (the test seam) drives the full enumeration path without boto3.
            try:
                import boto3  # noqa: PLC0415
            except ImportError as e:  # pragma: no cover - exercised only without extra
                raise RuntimeError(
                    "boto3 not installed. Install with `pip install cloudfall[aws]`, "
                    "or use --fixtures for an offline run."
                ) from e
            sess = boto3.Session()
        return sess.client(service, region_name=region)

    def account_fingerprint(self) -> str | None:
        if self._sts_account:
            return fingerprint_account(self._sts_account)
        try:
            self._sts_account = self._client("sts").get_caller_identity()["Account"]
            return fingerprint_account(self._sts_account)
        except Exception:
            return None

    # -- enumeration --------------------------------------------------------

    def list_regions(self) -> list[str]:
        ec2 = self._client("ec2", region="us-east-1")
        resp = ec2.describe_regions(AllRegions=True)
        return sorted(r["RegionName"] for r in resp["Regions"])

    def _zones(self, region: str) -> list[dict]:
        ec2 = self._client("ec2", region=region)
        # AllAvailabilityZones=True surfaces opt-in (Local/Wavelength) zones too.
        resp = ec2.describe_availability_zones(AllAvailabilityZones=True)
        return resp["AvailabilityZones"]

    def _offered_types_by_az_id(self, region: str) -> dict[str, set[str]]:
        ec2 = self._client("ec2", region=region)
        out: dict[str, set[str]] = {}
        paginator = ec2.get_paginator("describe_instance_type_offerings")
        for page in paginator.paginate(LocationType="availability-zone-id"):
            for off in page["InstanceTypeOfferings"]:
                out.setdefault(off["Location"], set()).add(off["InstanceType"])
        return out

    def enumerate_cells(
        self,
        regions: list[str] | None = None,
        resource_types: list[str] | None = None,
    ) -> list[PlacementCell]:
        regions = regions or self.list_regions()
        want_types = set(resource_types or self._default_types)
        cells: list[PlacementCell] = []
        for region in regions:
            offerings = self._offered_types_by_az_id(region)
            for z in self._zones(region):
                # OptInStatus is one of: opt-in-not-required | opted-in | not-opted-in
                status = z.get("OptInStatus")
                not_opted_in = status == "not-opted-in"
                opt_in_required = status in ("opted-in", "not-opted-in")
                az_id = z["ZoneId"]
                offered = offerings.get(az_id, set())
                if not_opted_in:
                    # describe-instance-type-offerings returns nothing for zones
                    # the account hasn't opted into, so offerings are unknowable
                    # here. Surface the placement *reach* anyway (the whole point
                    # of the tool) for each requested type, with capacity unknown.
                    itypes = sorted(want_types)
                    capacity = CapacitySignal(
                        kind="unknown", note="zone not opted-in; offerings unconfirmed until opt-in"
                    )
                else:
                    itypes = sorted(want_types & offered)
                    capacity = CapacitySignal(kind="reactive")
                for itype in itypes:
                    cells.append(
                        PlacementCell(
                            cloud=Cloud.AWS,
                            region=region,
                            resource_type=f"ec2:{itype}",
                            az_id=az_id,
                            az_name=z["ZoneName"],
                            zone_type=_ZONE_TYPE_MAP.get(
                                z.get("ZoneType", "availability-zone"), ZoneType.UNKNOWN
                            ),
                            opt_in_required=opt_in_required,
                            network_border_group=z.get("NetworkBorderGroup"),
                            capacity=capacity,
                            raw={"group_name": z.get("GroupName")},
                        )
                    )
        return cells

    def attach_spot_placement_scores(
        self, matrix: PlacementMatrix, instance_types: list[str] | None = None
    ) -> None:
        """Best-effort capacity enrichment. Spot Placement Score needs >=3
        instance types (or attribute-based selection) per the API or the score
        is artificially low; we request per-AZ scores (SingleAvailabilityZone)."""
        if instance_types:
            types = sorted(set(instance_types))
        else:
            # Guard colon-less resource_types (possible via a hand-edited matrix).
            types = sorted(
                {
                    c.resource_type.split(":", 1)[1]
                    for c in matrix.cells
                    if c.cloud == Cloud.AWS and ":" in c.resource_type
                }
            )
        if len(types) < 3:
            return  # API would return a misleadingly low score; skip honestly.
        ec2 = self._client("ec2", region="us-east-1")
        try:
            resp = ec2.get_spot_placement_scores(
                InstanceTypes=types,
                TargetCapacity=1,
                SingleAvailabilityZone=True,
            )
        except Exception:
            return
        by_az = {s["AvailabilityZoneId"]: s["Score"] for s in resp.get("SpotPlacementScores", [])}
        for c in matrix.cells:
            if c.cloud == Cloud.AWS and c.az_id in by_az:
                c.capacity = CapacitySignal(
                    kind="spot_placement_score", score=by_az[c.az_id], note="single-AZ, target=1"
                )


# -- offline fixture --------------------------------------------------------


def load_fixture() -> PlacementMatrix:
    """Bundled sample matrix so the pipeline runs without AWS credentials."""
    data = json.loads(
        resources.files("cloudfall.enumerate.fixtures").joinpath("aws_sample.json").read_text()
    )
    return PlacementMatrix.from_dict(data)
