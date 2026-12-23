"""Interfaces for retrieving versioned SISO-REF-010 XML bytes."""

from __future__ import annotations

from typing import Final, Protocol

from .snapshots import available_snapshot_versions, read_snapshot_bytes

__all__ = [
    "BUNDLED_STANDARD_SOURCE",
    "BundledStandardSource",
    "StandardSource",
]


class StandardSource(Protocol):
    """A versioned source that retrieves verified standard XML bytes."""

    @property
    def versions(self) -> tuple[int, ...]:
        """Return versions that this source can provide."""
        ...

    def read_xml(self, version: int) -> bytes:
        """Retrieve one version as its original XML bytes."""
        ...


class BundledStandardSource:
    """Read editions from the package's indexed compressed XZ snapshot."""

    @property
    def versions(self) -> tuple[int, ...]:
        """Edition numbers present in the bundled snapshot index."""
        return available_snapshot_versions()

    def read_xml(self, version: int) -> bytes:
        """Read and verify the original XML bytes for a bundled edition."""
        return read_snapshot_bytes(version)


# The shared default is stateless. Index and payload caching belong to snapshots.
BUNDLED_STANDARD_SOURCE: Final[BundledStandardSource] = BundledStandardSource()
