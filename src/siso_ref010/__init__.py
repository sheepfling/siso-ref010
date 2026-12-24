"""Stable top-level API for SISO-REF-010 and DIS Entity Type lookups."""

from ._version import __version__
from .api import (
    BundledEdition,
    BundledStandards,
    Collection,
    EntityDescription,
    EntityLookupError,
    SearchHit,
    SisoRef010API,
    decode_key,
    encode_entity,
)
from .errors import SisoRef010Error, SisoRef010IndexError, SisoRef010TypeError, SisoRef010ValueError
from .inspection import EntityResolution, ResolutionStatus
from .models.codes import (
    CategoryCode,
    CountryCode,
    DomainCode,
    EntityFieldCode,
    EntityKey,
    ExtraCode,
    KindCode,
    SpecificCode,
    SubcategoryCode,
)
from .models.entity import EntityInput, EntityType, EntityTypePrefix

__all__ = [
    "BundledEdition",
    "BundledStandards",
    "CategoryCode",
    "Collection",
    "CountryCode",
    "DomainCode",
    "EntityDescription",
    "EntityFieldCode",
    "EntityInput",
    "EntityKey",
    "EntityLookupError",
    "EntityResolution",
    "EntityType",
    "EntityTypePrefix",
    "ExtraCode",
    "KindCode",
    "ResolutionStatus",
    "SearchHit",
    "SisoRef010API",
    "SisoRef010Error",
    "SisoRef010IndexError",
    "SisoRef010TypeError",
    "SisoRef010ValueError",
    "SpecificCode",
    "SubcategoryCode",
    "__version__",
    "decode_key",
    "encode_entity",
]
