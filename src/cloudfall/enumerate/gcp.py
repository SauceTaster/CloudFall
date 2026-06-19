"""GCP enumerator — STUB.

GCP is the easy case for zone identity: zone names (``us-central1-a``) are NOT
shuffled per project, so ``az_id == az_name`` is fine. The interesting wrinkles
are elsewhere: live-migration is on by default (complicates co-residency, and
is itself a moving-target defense), and the placement levers are sole-tenant
nodes and compute placement policies (compact/spread) rather than an AZ flag.

Contribution welcome — implement against ``google-cloud-compute`` (extra:
cloudfall[gcp]): ``RegionsClient.list`` + ``ZonesClient.list`` +
``MachineTypesClient.list`` per zone.
"""

from __future__ import annotations

from ..model import Cloud, PlacementCell
from .base import CloudEnumerator


class GcpEnumerator(CloudEnumerator):
    cloud = Cloud.GCP

    def list_regions(self) -> list[str]:
        raise NotImplementedError(
            "GCP enumerator is a stub. Implement via google-cloud-compute "
            "RegionsClient.list(project=...). See module docstring."
        )

    def enumerate_cells(
        self,
        regions: list[str] | None = None,
        resource_types: list[str] | None = None,
    ) -> list[PlacementCell]:
        raise NotImplementedError(
            "GCP enumerator is a stub. az_id == az_name is acceptable here; "
            "model sole-tenant nodes / placement policies as placement_group."
        )
