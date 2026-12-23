"""Read-only lookup operations over a projected SISO-REF-010 catalog."""

from ._catalog import QualifiedLabels, ReferenceCatalog, SearchPath
from .sources import BUNDLED_STANDARD_SOURCE

__all__ = [
    "BUNDLED_STANDARD_VERSION",
    "BUNDLED_STANDARD_VERSIONS",
    "QualifiedLabels",
    "ReferenceCatalog",
    "SearchPath",
]


BUNDLED_STANDARD_VERSIONS = BUNDLED_STANDARD_SOURCE.versions
BUNDLED_STANDARD_VERSION = max(BUNDLED_STANDARD_VERSIONS)
