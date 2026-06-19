"""Azure enumerator — STUB.

The contract is identical to AWS; only the recovery of the canonical physical
zone differs. Azure exposes *logical* zones ("1","2","3") that are mapped to
**physical zones per subscription** — the analogue of AWS's per-account AZ-name
shuffle. Recover the logical->physical mapping from the ARM
``locations/{location}`` "availabilityZoneMappings" (the ``physicalZone`` field,
e.g. ``eastus-az1``) and use THAT as ``az_id``.

Contribution welcome — see CONTRIBUTING.md. Implement against
``azure-mgmt-compute`` / ``azure-mgmt-subscription`` (extra: cloudfall[azure]).
"""

from __future__ import annotations

from ..model import Cloud, PlacementCell
from .base import CloudEnumerator


class AzureEnumerator(CloudEnumerator):
    cloud = Cloud.AZURE

    def list_regions(self) -> list[str]:
        raise NotImplementedError(
            "Azure enumerator is a stub. Implement via azure-mgmt-subscription "
            "Subscriptions.list_locations(). See module docstring."
        )

    def enumerate_cells(
        self,
        regions: list[str] | None = None,
        resource_types: list[str] | None = None,
    ) -> list[PlacementCell]:
        raise NotImplementedError(
            "Azure enumerator is a stub. Key az_id on the per-subscription "
            "physicalZone mapping, NOT the logical zone number."
        )
