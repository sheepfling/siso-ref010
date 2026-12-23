"""Nominal integer types for DIS fields and packed entity keys.

The seven field codes distinguish hierarchy levels during type checking.
They retain ordinary integer values at runtime. Use EntityType to validate
the 16-bit country and six 8-bit fields before packing an EntityKey.
"""

from typing import NewType, TypeAlias

__all__ = [
    "CategoryCode",
    "CountryCode",
    "DomainCode",
    "EntityFieldCode",
    "EntityKey",
    "ExtraCode",
    "KindCode",
    "SpecificCode",
    "SubcategoryCode",
]


KindCode = NewType("KindCode", int)
DomainCode = NewType("DomainCode", int)
CountryCode = NewType("CountryCode", int)
CategoryCode = NewType("CategoryCode", int)
SubcategoryCode = NewType("SubcategoryCode", int)
SpecificCode = NewType("SpecificCode", int)
ExtraCode = NewType("ExtraCode", int)
EntityKey = NewType("EntityKey", int)

EntityFieldCode: TypeAlias = (
    KindCode | DomainCode | CountryCode | CategoryCode | SubcategoryCode | SpecificCode | ExtraCode
)
