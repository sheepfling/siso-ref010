"""Validated Pydantic models for the structured SISO-REF-010 source."""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date as Date
from types import MappingProxyType
from typing import Annotated, ClassVar, Self, TypeAlias

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

__all__ = [
    "Attributes",
    "ChangeRequest",
    "EntityBranch",
    "EntityTypeStandard",
    "EnumerationTable",
    "EnumerationTableIndex",
    "Metadata",
    "ReferenceEntry",
    "SourceInfo",
    "TableAnnotation",
    "UnsignedByte",
    "UnsignedCountry",
    "UnsignedInteger",
]


def _unsigned_integer(value: object) -> int:
    if isinstance(value, bool):
        raise ValueError("boolean is not an unsigned decimal value")
    if isinstance(value, int):
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]+", value.strip()):
        return int(value.strip())
    raise ValueError(f"expected an unsigned decimal integer, got {value!r}")


UnsignedInteger: TypeAlias = Annotated[int, BeforeValidator(_unsigned_integer), Field(ge=0)]
UnsignedByte: TypeAlias = Annotated[UnsignedInteger, Field(le=255)]
UnsignedCountry: TypeAlias = Annotated[UnsignedInteger, Field(le=65535)]

Attributes: TypeAlias = tuple[tuple[str, str], ...]
Metadata: TypeAlias = tuple[tuple[str, str], ...]


class _ReferenceModel(BaseModel):
    """Common immutable configuration for source and API result models."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid", validate_default=True)


class ChangeRequest(_ReferenceModel):
    """Inclusive interval of change request numbers attached to a source element."""

    minimum: Annotated[
        UnsignedInteger, Field(description="First change request number in the inclusive interval.")
    ]
    maximum: Annotated[
        UnsignedInteger, Field(description="Last change request number in the inclusive interval.")
    ]

    @model_validator(mode="after")
    def validate_range(self) -> Self:
        """Reject intervals whose upper endpoint precedes the lower one."""
        if self.minimum > self.maximum:
            raise ValueError("change-request range minimum exceeds maximum")
        return self


class SourceInfo(_ReferenceModel):
    """Attributes and annotations retained from one source XML element."""

    attributes: Annotated[
        Attributes, Field(description="Name and value pairs preserved from the XML attributes.")
    ]
    metadata: Annotated[
        Metadata, Field(description="Supplementary metadata pairs retained from the source.")
    ] = ()
    change_requests: Annotated[
        tuple[ChangeRequest, ...], Field(description="Change request intervals recorded for this element.")
    ] = ()

    def get(self, name: str) -> str | None:
        """Return the first attribute with this name, or None if absent."""
        return next((value for key, value in self.attributes if key == name), None)


class ReferenceEntry(_ReferenceModel):
    """An enum row, range, or hierarchical entity entry as written in the XML."""

    tag: Annotated[str, Field(description="Local XML name of the source element.")]
    value: Annotated[
        UnsignedInteger | None,
        Field(description="Scalar code, absent for ranges and records without a single code."),
    ]
    value_min: Annotated[
        UnsignedInteger | None, Field(description="Inclusive lower bound of a source range.")
    ]
    value_max: Annotated[
        UnsignedInteger | None, Field(description="Inclusive upper bound of a source range.")
    ]
    description: Annotated[
        str | None, Field(description="Label supplied by the source record, when available.")
    ]
    source: Annotated[
        SourceInfo, Field(description="Attributes and annotations preserved from the source element.")
    ]
    children: Annotated[tuple[ReferenceEntry, ...], Field(description="Nested entries in source order.")] = ()

    @model_validator(mode="after")
    def validate_value_shape(self) -> Self:
        """Reject incomplete, reversed or mixed ranges and missing enumeration values."""
        has_minimum = self.value_min is not None
        has_maximum = self.value_max is not None
        if has_minimum != has_maximum:
            raise ValueError("value range must supply both endpoints")
        if self.value is not None and has_minimum:
            raise ValueError("entry cannot have both a scalar value and a range")
        if self.value_min is not None and self.value_max is not None:
            if self.value_min > self.value_max:
                raise ValueError("value range minimum exceeds maximum")
        if self.tag in {"enumrow", "enumrow_range"} and self.value is None and not has_minimum:
            raise ValueError(f"<{self.tag}> requires a value or value range")
        return self


class TableAnnotation(_ReferenceModel):
    """Textual description or header attached to an enumeration table."""

    tag: Annotated[str, Field(description="Local XML name of the source element.")]
    text: Annotated[str, Field(description="Header or descriptive text supplied by the table.")]
    source: Annotated[
        SourceInfo, Field(description="Attributes and annotations preserved from the source element.")
    ]


class EnumerationTable(_ReferenceModel):
    """Source definition of an enumeration, including its rows and annotations."""

    uid: Annotated[
        UnsignedInteger, Field(description="Numeric identifier declared by the enumeration table.")
    ]
    name: Annotated[str, Field(description="Enumeration table name as declared in the source.")]
    applicability: Annotated[
        str | None, Field(description="Source expression restricting where the table applies.")
    ]
    size: Annotated[UnsignedInteger | None, Field(description="Declared table width in bits.")]
    source: Annotated[
        SourceInfo, Field(description="Attributes and annotations preserved from the source element.")
    ]
    entries: Annotated[
        tuple[ReferenceEntry, ...], Field(description="Value and range definitions in source order.")
    ]
    annotations: Annotated[
        tuple[TableAnnotation, ...], Field(description="Descriptions and headers attached to the table.")
    ] = ()


EnumerationTableIndex: TypeAlias = Mapping[int, tuple[EnumerationTable, ...]]


class EntityBranch(_ReferenceModel):
    """Top-level entity categories for a kind, domain and country."""

    kind: Annotated[UnsignedByte, Field(description="Entity kind code at the root of the hierarchy.")]
    domain: Annotated[UnsignedByte, Field(description="Domain code within the selected kind.")]
    country: Annotated[UnsignedCountry, Field(description="Country code for this entity branch.")]
    source: Annotated[
        SourceInfo, Field(description="Attributes and annotations preserved from the source element.")
    ]
    categories: Annotated[
        tuple[ReferenceEntry, ...],
        Field(description="Top-level categories defined for this kind, domain and country."),
    ]


class EntityTypeStandard(_ReferenceModel):
    """Parsed SISO data, retaining source attributes and a typed edition date."""

    source: Annotated[
        SourceInfo, Field(description="Attributes and annotations preserved from the source element.")
    ]
    namespace: Annotated[
        str | None, Field(description="XML namespace of the source document, when declared.")
    ]
    revisions: Annotated[
        tuple[SourceInfo, ...], Field(description="Source metadata describing the revision history.")
    ]
    copyright_text: Annotated[str, Field(description="Copyright notice preserved from the standard.")]
    enumerations: Annotated[
        tuple[EnumerationTable, ...], Field(description="Enumeration table definitions in document order.")
    ]
    entity_table: Annotated[
        SourceInfo | None, Field(description="Source metadata for the entity type table, if present.")
    ]
    entity_types: Annotated[
        tuple[EntityBranch, ...], Field(description="Entity hierarchy roots in document order.")
    ]
    date: Annotated[
        Date | None,
        Field(
            exclude=True,
            description="Source-declared calendar date, parsed by Pydantic from the XML date attribute.",
        ),
    ] = None
    source_sha256: Annotated[
        str | None, Field(description="SHA-256 digest of the original XML bytes, when available.")
    ] = None
    xml_parse_succeeded: Annotated[
        bool | None,
        Field(exclude=True, description="Whether the source XML was successfully parsed, if known."),
    ] = None

    @property
    def title(self) -> str:
        """Edition title or an empty string when the source omits it."""
        return self.source.get("title") or ""

    def enumeration(self, name: str) -> EnumerationTable | None:
        """Return the unique name match, or ``None`` if missing or ambiguous."""
        matches = self.enumerations_named(name)
        return matches[0] if len(matches) == 1 else None

    def enumerations_named(self, name: str) -> tuple[EnumerationTable, ...]:
        """Return all exact-name matches in source order; count distinguishes outcomes."""
        return tuple(table for table in self.enumerations if table.name == name)

    @property
    def enumeration_uid_index(self) -> EnumerationTableIndex:
        """Read-only lookup retaining every table sharing a UID in source order."""
        tables_by_uid: dict[int, list[EnumerationTable]] = {}
        for table in self.enumerations:
            tables_by_uid.setdefault(table.uid, []).append(table)
        return MappingProxyType({uid: tuple(tables) for uid, tables in tables_by_uid.items()})

    def enumeration_tables_by_uid(self, uid: int) -> tuple[EnumerationTable, ...]:
        """Return every table definition carrying a UID, in source order."""
        return self.enumeration_uid_index.get(uid, ())

    def enumeration_by_uid(self, uid: int) -> EnumerationTable | None:
        """Return the unique UID match, or ``None`` if missing or ambiguous."""
        matches = self.enumeration_tables_by_uid(uid)
        return matches[0] if len(matches) == 1 else None
