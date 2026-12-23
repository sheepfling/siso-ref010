"""Read-only lookup operations over a projected SISO-REF-010 catalog."""

from typing import Final

from ._catalog import QualifiedLabels, ReferenceCatalog, SearchPath
from .sources import BUNDLED_STANDARD_SOURCE

__all__ = [
    "BUNDLED_STANDARD_VERSION",
    "BUNDLED_STANDARD_VERSIONS",
    "QualifiedLabels",
    "ReferenceCatalog",
    "SearchPath",
]


BUNDLED_STANDARD_VERSIONS: Final[tuple[int, ...]] = BUNDLED_STANDARD_SOURCE.versions
BUNDLED_STANDARD_VERSION: Final[int] = max(BUNDLED_STANDARD_VERSIONS)
