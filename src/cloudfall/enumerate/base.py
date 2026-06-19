"""Enumerator interface.

An enumerator turns one cloud account into a slice of the PlacementMatrix:
every region x AZ-ID x resource-type (x placement option) you could deploy into.

Implementations should:
  * key zones on the physical AZ-ID, carrying the per-account name alongside;
  * attach whatever capacity signal the cloud will give (often nothing);
  * never put the raw account id in the matrix — only a salted fingerprint.
"""

from __future__ import annotations

import abc
import hashlib

from ..model import Cloud, PlacementCell, PlacementMatrix


class CloudEnumerator(abc.ABC):
    cloud: Cloud

    @abc.abstractmethod
    def list_regions(self) -> list[str]:
        ...

    @abc.abstractmethod
    def enumerate_cells(
        self,
        regions: list[str] | None = None,
        resource_types: list[str] | None = None,
    ) -> list[PlacementCell]:
        ...

    def account_fingerprint(self) -> str | None:
        """Return a salted hash of the account id, or None. Override per cloud."""
        return None

    def build_matrix(
        self,
        regions: list[str] | None = None,
        resource_types: list[str] | None = None,
    ) -> PlacementMatrix:
        matrix = PlacementMatrix(account_fingerprint=self.account_fingerprint())
        for cell in self.enumerate_cells(regions, resource_types):
            matrix.add(cell)
        return matrix


def fingerprint_account(account_id: str, salt: str = "cloudfall") -> str:
    """Salted, truncated hash so a published matrix can be de-duplicated/grouped
    without printing the raw account id.

    This is OBFUSCATION, not strong anonymization: the default salt is public and
    cloud account-id spaces are small (a 12-digit AWS account id is ~10^12), so a
    known-salt hash is confirmable by brute force against a guessed id. If the
    account id must stay secret in a published matrix, pass your own private
    ``salt`` or set ``account_fingerprint=None`` and omit it entirely.
    """
    h = hashlib.sha256(f"{salt}:{account_id}".encode()).hexdigest()
    return f"acct_{h[:16]}"
