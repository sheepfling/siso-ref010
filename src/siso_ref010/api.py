"""Public application API used by both Python consumers and the command line.

This module provides discoverable operations and immutable typed results with
JSON-safe views. Use `ReferenceCatalog` and `EntityTypeXmlParser` for lower-level access.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Mapping
from datetime import date as Date
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, ClassVar, Final, NamedTuple, Self, cast

from pydantic import BaseModel, ConfigDict, Field, computed_field

from . import comparison
from ._catalog import ReferenceCatalog
from ._version import __version__
from .comparison import ComparisonScope, EditionDiff, ValueHistory
from .errors import SisoRef010TypeError, SisoRef010ValueError
from .inspection import (
    EditionInspector,
    EditionValue,
    EntityExplanation,
    EntityResolution,
    EnumerationTableInfo,
    EnumerationValueResolution,
    EnumerationValueStatus,
)
from .models.codes import EntityFieldCode, EntityKey
from .models.entity import EntityType, EntityTypePrefix
from .parsing import PathInput
from .query_backend import (
    EntityQueryBackend,
    EntityQueryPage,
    EntityQueryRequest,
    MappingEntityQueryBackend,
)
from .snapshots import available_snapshot_editions
from .sources import BUNDLED_STANDARD_SOURCE, BundledStandardSource, StandardSource

__all__ = [
    "BundledEdition",
    "BundledStandards",
    "CatalogCounts",
    "CatalogInfo",
    "Choice",
    "Choices",
    "Collection",
    "EditionAPI",
    "EntityDescription",
    "EntityEncoding",
    "EntityExplanation",
    "EntityQueryBackend",
    "EntityQueryPage",
    "EntityQueryRequest",
    "EntityQueryResults",
    "EntityQueryWarmup",
    "EnumerationNameResolution",
    "EnumerationNameStatus",
    "MappingEntityQueryBackend",
    "SearchHit",
    "SearchResults",
    "SisoRef010API",
    "decode_key",
    "encode_entity",
]


class _ResultModel(BaseModel):
    """Immutable API result with Pydantic-backed JSON serialization."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid", validate_default=True)


class EntityEncoding(_ResultModel):
    """An entity's exact wire/key representation. JSON keys are decimal strings."""

    entity: Annotated[
        EntityType, Field(description="Complete entity code used to compute the wire representation.")
    ]

    @property
    def key(self) -> EntityKey:
        """Packed 64-bit key interpreted as a signed integer."""
        return self.entity.to_key()

    @property
    def unsigned_key(self) -> EntityKey:
        """Packed 64-bit key interpreted as an unsigned integer."""
        return self.entity.to_key(signed=False)

    @property
    def wire_bytes(self) -> bytes:
        """Eight bytes in DIS network byte order."""
        return self.entity.to_bytes()

    @computed_field(alias="key")
    @property
    def key_decimal(self) -> str:
        """Signed decimal text for JSON clients with limited integer precision."""
        return str(self.key)

    @computed_field(alias="unsigned_key")
    @property
    def unsigned_key_decimal(self) -> str:
        """Unsigned decimal text preserving all 64 bits in JSON."""
        return str(self.unsigned_key)

    @computed_field(alias="wire_hex")
    @property
    def wire_hex_value(self) -> str:
        """Lowercase hexadecimal wire bytes without a prefix."""
        return self.wire_bytes.hex()


def encode_entity(entity: EntityType | str) -> EntityEncoding:
    """Parse/validate an entity and expose its encoding without loading a catalog."""
    if isinstance(entity, str):
        return EntityEncoding(entity=EntityType.from_string(entity))
    if not isinstance(cast(object, entity), EntityType):
        raise SisoRef010TypeError(
            "entity must be a EntityType or a seven-field string",
            code="invalid_entity_type",
            context={"received_type": type(entity).__name__, "expected": "EntityType or str"},
        )
    return EntityEncoding(entity=entity)


def decode_key(key: int | str) -> EntityEncoding:
    """Decode a signed/unsigned integer or decimal/0x string; never pass a float."""
    if isinstance(key, str):
        value = key.strip()
        base = 16 if value.lower().lstrip("-+").startswith("0x") else 10
        key = int(value, base)
    return EntityEncoding(entity=EntityType.from_key(key))


class EntityDescription(EntityEncoding):
    """Wire encoding and catalog labels for a complete entity."""

    description: Annotated[str, Field(description="Most specific available catalog label for this entity.")]
    qualified_description: Annotated[str, Field(description="Catalog labels joined in hierarchy order.")]
    country_name: Annotated[
        str, Field(description="Country label for the requested code, with a fallback for unknown codes.")
    ]
    kind_name: Annotated[str, Field(description="Entity kind label, with a fallback for unknown codes.")]
    domain_name: Annotated[str, Field(description="Domain label in the context of the selected kind.")]


class SearchHit(_ResultModel):
    """A matching entity with competing labels preserved for ambiguous keys."""

    entity: Annotated[EntityType, Field(description="Matching path padded to seven fields with zeros.")]
    description: Annotated[str | None, Field(description="Unique matching label, absent for ambiguous keys.")]
    candidate_descriptions: Annotated[
        tuple[str, ...], Field(description="All competing labels when a packed key identifies multiple rows.")
    ] = ()

    @computed_field
    @property
    def ambiguous(self) -> bool:
        """Whether more than one candidate label shares the packed key."""
        return len(self.candidate_descriptions) > 1


class SearchResults(_ResultModel):
    """Catalog matches and their total before limiting the result."""

    query: Annotated[str, Field(description="Search text used to select matching records.")]
    total: Annotated[int, Field(description="Number of matches before pagination or limiting.")]
    hits: Annotated[tuple[SearchHit, ...], Field(description="Matching records included in this response.")]
    limit: Annotated[
        int | None, Field(description="Maximum records requested, or null for an unbounded result.")
    ]

    @computed_field
    @property
    def returned(self) -> int:
        """Number of matching entities included in this response."""
        return len(self.hits)

    @computed_field
    @property
    def truncated(self) -> bool:
        """Whether more matching entities remain after this result."""
        return len(self.hits) < self.total


class EntityQueryResults(_ResultModel):
    """A page of source entity records matching structured field filters."""

    title: Annotated[str, Field(description="Edition title declared by the source.")]
    date: Annotated[str, Field(description="Publication date declared by the source.")]
    entity_kind: Annotated[
        int | None, Field(description="Entity kind selected by the query, or null for all kinds.")
    ]
    domain: Annotated[int | None, Field(description="Filter on the domain code, or null for any value.")]
    country: Annotated[int | None, Field(description="Filter on the country code, or null for any value.")]
    category: Annotated[int | None, Field(description="Filter on the category code, or null for any value.")]
    subcategory: Annotated[
        int | None, Field(description="Filter on the subcategory code, or null for any value.")
    ]
    specific: Annotated[int | None, Field(description="Filter on the specific code, or null for any value.")]
    extra: Annotated[int | None, Field(description="Filter on the extra code, or null for any value.")]
    text: Annotated[str | None, Field(description="Text filter applied alongside numeric entity fields.")]
    total: Annotated[int, Field(description="Number of matches before pagination or limiting.")]
    values: Annotated[
        tuple[EditionValue, ...], Field(description="Matching source records included in this response.")
    ]
    limit: Annotated[
        int | None, Field(description="Maximum records requested, or null for an unbounded result.")
    ]
    offset: Annotated[int, Field(description="Number of matching records skipped before this page.")]

    @computed_field
    @property
    def returned(self) -> int:
        """Number of matching entity records included in this response."""
        return len(self.values)

    @computed_field
    @property
    def truncated(self) -> bool:
        """Whether more matching entity records remain after this result."""
        return self.offset + len(self.values) < self.total


class EntityQueryWarmup(_ResultModel):
    """Summary of a structured-query backend warmup for one edition."""

    title: Annotated[str, Field(description="Edition title declared by the source.")]
    date: Annotated[str, Field(description="Publication date declared by the source.")]
    backend: Annotated[str, Field(description="Implementation selected for structured entity queries.")]
    indexed_records: Annotated[
        int | None, Field(description="Number of records indexed, if reported by the backend.")
    ]


class EnumerationNameStatus(StrEnum):
    """Outcome when resolving an enumeration by its human-readable table name."""

    TABLE_NOT_FOUND = "table_not_found"
    AMBIGUOUS_TABLE = "ambiguous_table"
    EXACT = "exact"
    RANGE = "range"
    UNKNOWN = "unknown"
    AMBIGUOUS_VALUE = "ambiguous_value"


class EnumerationNameResolution(_ResultModel):
    """Range-aware value results grouped by UID for an exact table name."""

    name: Annotated[str, Field(description="Exact table name requested by the caller.")]
    value: Annotated[int, Field(description="Numeric value to resolve in tables with this name.")]
    status: Annotated[
        EnumerationNameStatus, Field(description="Outcome across all tables sharing the requested name.")
    ]
    matches: Annotated[
        tuple[EnumerationValueResolution, ...],
        Field(description="Resolution results grouped by matching table UID."),
    ]

    @property
    def match(self) -> EditionValue | None:
        """Return the one unambiguous exact/range row, or ``None`` otherwise."""
        if self.status not in (EnumerationNameStatus.EXACT, EnumerationNameStatus.RANGE):
            return None
        if len(self.matches) != 1 or len(self.matches[0].matches) != 1:
            return None
        return self.matches[0].matches[0]


class Collection(StrEnum):
    """Entity lookup collections exposed by the API and command line."""

    COUNTRIES = "countries"
    KINDS = "kinds"
    DOMAINS = "domains"
    CATEGORIES = "categories"
    SUBCATEGORIES = "subcategories"
    SPECIFICS = "specifics"
    EXTRAS = "extras"

    @property
    def parent_count(self) -> int:
        """Number of entity fields required to select this collection."""
        return _PARENT_COUNTS[self]


_PARENT_COUNTS: Final[Mapping[Collection, int]] = MappingProxyType(
    {
        Collection.COUNTRIES: 0,
        Collection.KINDS: 0,
        Collection.DOMAINS: 1,
        Collection.CATEGORIES: 3,
        Collection.SUBCATEGORIES: 4,
        Collection.SPECIFICS: 5,
        Collection.EXTRAS: 6,
    }
)


class Choice(_ResultModel):
    """One selectable code and label, including possible ambiguity."""

    value: Annotated[EntityFieldCode, Field(description="Code to supply when selecting this option.")]
    description: Annotated[str, Field(description="Source label shown for this option.")]
    ambiguous: Annotated[
        bool, Field(description="Whether this code has competing rows under the same parents.")
    ] = False


class CatalogCounts(_ResultModel):
    """Sizes of the code and hierarchy indexes for one catalog."""

    countries: Annotated[int, Field(description="Distinct country codes in the lookup index.")]
    kinds: Annotated[int, Field(description="Distinct entity kind codes in the lookup index.")]
    domains: Annotated[int, Field(description="Distinct kind and domain pairs in the lookup index.")]
    categories: Annotated[int, Field(description="Number of indexed category keys.")]
    subcategories: Annotated[int, Field(description="Number of indexed keys below the category level.")]


class Choices(_ResultModel):
    """Options at a hierarchy level for the supplied parent fields."""

    collection: Annotated[Collection, Field(description="Hierarchy level from which the choices were drawn.")]
    parents: Annotated[
        tuple[EntityFieldCode, ...],
        Field(description="Ordered entity fields that constrain the available choices."),
    ]
    items: Annotated[
        tuple[Choice, ...],
        Field(
            serialization_alias="choices",
            description="Selectable values and their labels under these parents.",
        ),
    ]


class CatalogInfo(_ResultModel):
    """Package and selected-edition details; source terms remain in the XML."""

    version: Annotated[str, Field(description="Installed toolkit version.")]
    data_source: Annotated[str, Field(description="Origin of the selected catalog.")]
    data_version: Annotated[str | None, Field(description="Title of the selected standard, when available.")]
    data_date: Annotated[
        str | None, Field(description="Publication date of the selected standard, when known.")
    ]
    counts: Annotated[CatalogCounts, Field(description="Sizes of the lookup indexes for this catalog.")]


class BundledStandards(_ResultModel):
    """Discoverable list of bundled standards and the default selection."""

    default_version: Annotated[int, Field(description="Edition selected when the caller omits the version.")]
    versions: Annotated[
        tuple[int, ...], Field(description="Edition numbers available from the bundled source.")
    ]


class BundledEdition(_ResultModel):
    """Lightweight source metadata for one indexed bundled edition."""

    version: Annotated[int, Field(description="Bundled edition number.")]
    title: Annotated[str, Field(description="Edition title declared by the source.")]
    date: Annotated[Date, Field(description="Publication date declared by the source.")]
    source_sha256: Annotated[
        str, Field(description="SHA-256 digest of the original XML bytes, when available.")
    ]
    source_byte_length: Annotated[int, Field(description="Length of the original XML in bytes.")]


def _validated_prefix(value: object) -> EntityTypePrefix | None:
    if value is None or isinstance(value, EntityTypePrefix):
        return value
    raise SisoRef010TypeError(
        "prefix must be an EntityTypePrefix or None",
        code="invalid_entity_prefix_type",
        context={"received_type": type(value).__name__, "expected": "EntityTypePrefix or None"},
    )


class EditionAPI(NamedTuple):
    """One requested edition and its loaded API, in iteration order."""

    version: int
    api: SisoRef010API


class SisoRef010API:
    """High-level typed API. Construct with no argument for the bundled snapshot.

    ``SisoRef010API(catalog)`` accepts an existing ReferenceCatalog instance. Its data
    provenance is reported as supplied, never assumed to be the bundled version.
    ``from_xml`` loads another SISO-REF-010 XML source once. Pass ``query_backend``
    to replace structured query execution. No method prints or exits.
    """

    def __init__(
        self,
        catalog: ReferenceCatalog | None = None,
        *,
        query_backend: EntityQueryBackend | None = None,
    ) -> None:
        """Select the source and execution backend for lookups.

        Args:
            catalog: Preloaded index. Defaults to the latest bundled edition.
            query_backend: Structured query implementation. Defaults to an in-memory index.
        """
        default_version = max(BUNDLED_STANDARD_SOURCE.versions) if catalog is None else None
        self._catalog = catalog if catalog is not None else ReferenceCatalog.bundled(default_version)
        self._source = "bundled" if catalog is None else "supplied"
        self._verified_standard = self._catalog.standard if catalog is None else None
        self._edition_number = default_version
        self._inspector: EditionInspector | None = None
        self._query_backend = query_backend if query_backend is not None else MappingEntityQueryBackend()

    @classmethod
    def bundled(
        cls,
        version: int | None = None,
        *,
        query_backend: EntityQueryBackend | None = None,
    ) -> Self:
        """Load one of the bundled SISO-REF-010 editions by its release number."""
        selected_version = max(BUNDLED_STANDARD_SOURCE.versions) if version is None else version
        result = cls(ReferenceCatalog.bundled(selected_version), query_backend=query_backend)
        result._source = "bundled"
        result._verified_standard = result._catalog.standard
        result._edition_number = selected_version
        return result

    @classmethod
    def bundled_versions(cls) -> BundledStandards:
        """Return the bundled editions and default release without loading XML."""
        versions = BUNDLED_STANDARD_SOURCE.versions
        if not versions:
            raise SisoRef010ValueError(
                "No bundled SISO-REF-010 editions are available",
                code="no_bundled_editions",
                context={},
            )
        return BundledStandards(
            default_version=max(versions),
            versions=versions,
        )

    @classmethod
    def bundled_editions(cls) -> tuple[BundledEdition, ...]:
        """Return edition dates, titles, hashes, and byte lengths from the index only."""
        return tuple(
            BundledEdition(
                version=edition.version,
                title=edition.title,
                date=edition.date,
                source_sha256=edition.sha256,
                source_byte_length=edition.size,
            )
            for edition in available_snapshot_editions()
        )

    @classmethod
    def from_xml(
        cls,
        path: PathInput,
        *,
        query_backend: EntityQueryBackend | None = None,
    ) -> Self:
        """Build a catalog from a local XML file and optionally supply a query backend."""
        source = Path(path)
        result = cls(ReferenceCatalog.from_xml(source), query_backend=query_backend)
        result._source = str(source)
        return result

    @classmethod
    def from_source(
        cls,
        source: StandardSource,
        version: int,
        *,
        query_backend: EntityQueryBackend | None = None,
    ) -> Self:
        """Retrieve one version from a pluggable standard source."""
        result = cls(ReferenceCatalog.from_source(source, version), query_backend=query_backend)
        is_bundled = type(source) is BundledStandardSource
        result._source = "bundled" if is_bundled else "supplied"
        result._verified_standard = result._catalog.standard if is_bundled else None
        result._edition_number = version if is_bundled else None
        return result

    @classmethod
    def iter_editions(
        cls,
        source: StandardSource | None = None,
        versions: Iterable[int] | None = None,
    ) -> Iterator[EditionAPI]:
        """Load each edition on demand, in the order supplied by the caller."""
        selected_source = source if source is not None else BUNDLED_STANDARD_SOURCE
        selected_versions = selected_source.versions if versions is None else versions
        for version in selected_versions:
            yield EditionAPI(version=version, api=cls.from_source(selected_source, version))

    @classmethod
    def entity_history(
        cls,
        entity: EntityType | str,
        *,
        source: StandardSource | None = None,
        versions: Iterable[int] | None = None,
    ) -> ValueHistory:
        """Inspect one entity code's effective description across editions."""
        selected_source = source if source is not None else BUNDLED_STANDARD_SOURCE
        return comparison.entity_history(entity, source=selected_source, versions=versions)

    @classmethod
    def enumeration_history(
        cls,
        uid: int,
        value: int | None = None,
        *,
        source: StandardSource | None = None,
        versions: Iterable[int] | None = None,
    ) -> ValueHistory:
        """Inspect one enumeration table or value across editions."""
        selected_source = source if source is not None else BUNDLED_STANDARD_SOURCE
        return comparison.enumeration_history(uid, value, source=selected_source, versions=versions)

    @classmethod
    def compare_editions(
        cls,
        from_version: int,
        to_version: int,
        *,
        source: StandardSource | None = None,
        scope: ComparisonScope = "all",
        entity_prefix: tuple[int, ...] | None = None,
        enumeration_uid: int | None = None,
        limit: int | None = 500,
    ) -> EditionDiff:
        """Return semantic changes between two editions with optional scope filters."""
        selected_source = source if source is not None else BUNDLED_STANDARD_SOURCE
        return comparison.compare_editions(
            from_version,
            to_version,
            source=selected_source,
            scope=scope,
            entity_prefix=entity_prefix,
            enumeration_uid=enumeration_uid,
            limit=limit,
        )

    @property
    def inspector(self) -> EditionInspector:
        """Return a read-only inspector for the exact parsed edition in this API."""
        standard = self._catalog.standard
        if standard is None:
            raise SisoRef010ValueError(
                "No parsed SISO-REF-010 source is available for inspection",
                code="missing_standard_source",
                context={"data_source": self._source},
            )
        if self._inspector is None or self._inspector.standard is not standard:
            self._inspector = EditionInspector(
                standard,
                provenance_status="bundled_checksum_verified"
                if standard is self._verified_standard
                else "unverified",
                edition_number=self._edition_number,
            )
        return self._inspector

    def describe(self, entity: EntityType | str) -> EntityDescription:
        """Look up the labels and encoding of a complete seven-field entity."""
        item = encode_entity(entity).entity
        return EntityDescription(
            entity=item,
            description=self._catalog.get_description_of(item),
            qualified_description=self._catalog.get_description_of(item, True),
            country_name=self._catalog.get_country_name(item.country),
            kind_name=self._catalog.get_kind_name(item.kind),
            domain_name=self._catalog.get_domain_name(item),
        )

    def explain_entity(self, entity: EntityType | EntityTypePrefix | str) -> EntityExplanation:
        """Explain a full code or prefix and explicitly report unresolved components."""
        resolution = self.resolve_entity(entity)
        labels = tuple(row.description for row in resolution.matched_path if row.description)
        description = labels[-1] if labels else ""
        return EntityExplanation(
            entity=resolution.code,
            description=description,
            qualified_description=" / ".join(labels),
            path=resolution.matched_path,
            resolution=resolution,
        )

    def resolve_entity(self, entity: EntityType | EntityTypePrefix | str) -> EntityResolution:
        """Resolve a code or contiguous prefix with explicit match semantics.

        Dotted strings may contain one through seven unsigned decimal fields.
        Strings with fewer than seven fields are interpreted as prefixes.
        """
        if isinstance(entity, str):
            parts = entity.split(".")
            if len(parts) < 7 and all(re.fullmatch(r"[0-9]+", part.strip()) for part in parts):
                fields = tuple(
                    EntityTypePrefix.from_values(tuple(int(part.strip()) for part in parts)).values
                )
            else:
                fields = EntityType.from_string(entity).as_tuple()
        elif isinstance(entity, EntityType):
            fields = entity.as_tuple()
        elif isinstance(cast(object, entity), EntityTypePrefix):
            fields = tuple(entity.values)
        else:
            raise SisoRef010TypeError(
                "entity must be an EntityType, EntityTypePrefix, or dotted code/prefix string",
                code="invalid_entity_resolution_input",
                context={"received_type": type(entity).__name__},
            )
        return self.inspector.resolve_entity(fields)

    def resolve_enumeration_value(self, uid: int, value: int) -> EnumerationValueResolution:
        """Resolve a table value to its exact source row or covering range."""
        return self.inspector.resolve_enumeration_value(uid, value)

    def find_enumeration_tables(self, name: str) -> tuple[EnumerationTableInfo, ...]:
        """Find tables by exact, case-insensitive human-readable name."""
        if not isinstance(cast(object, name), str):
            raise SisoRef010TypeError(
                "enumeration name must be a string",
                code="invalid_enumeration_name_type",
                context={"received_type": type(name).__name__},
            )
        normalized = name.strip().casefold()
        if not normalized:
            raise SisoRef010ValueError(
                "enumeration name must not be empty",
                code="empty_enumeration_name",
                context={"name": name},
            )
        return tuple(
            table
            for table in self.inspector.enumeration_tables()
            if table.name.strip().casefold() == normalized
        )

    def resolve_enumeration(self, name: str, value: int) -> EnumerationNameResolution:
        """Resolve a value by exact table name without requiring its UID first.

        Duplicate table names are preserved in ``matches`` and reported as
        ``ambiguous_table`` instead of selecting an arbitrary UID.
        """
        if type(value) is not int:
            raise SisoRef010TypeError(
                "enumeration value must be an integer, not a boolean",
                code="invalid_enumeration_value_type",
                context={"value": value, "expected": "integer"},
            )
        if value < 0:
            raise SisoRef010ValueError(
                "enumeration value must be nonnegative",
                code="negative_enumeration_value",
                context={"value": value, "minimum": 0},
            )
        tables = self.find_enumeration_tables(name)
        matching_uids = tuple(dict.fromkeys(table.uid for table in tables))
        matches = tuple(self.inspector.resolve_enumeration_value(uid, value) for uid in matching_uids)
        if not tables:
            status = EnumerationNameStatus.TABLE_NOT_FOUND
        elif len(tables) > 1 or any(
            match.status is EnumerationValueStatus.AMBIGUOUS_TABLE for match in matches
        ):
            status = EnumerationNameStatus.AMBIGUOUS_TABLE
        else:
            status = {
                EnumerationValueStatus.EXACT: EnumerationNameStatus.EXACT,
                EnumerationValueStatus.RANGE: EnumerationNameStatus.RANGE,
                EnumerationValueStatus.UNKNOWN: EnumerationNameStatus.UNKNOWN,
                EnumerationValueStatus.AMBIGUOUS_VALUE: EnumerationNameStatus.AMBIGUOUS_VALUE,
                EnumerationValueStatus.TABLE_NOT_FOUND: EnumerationNameStatus.TABLE_NOT_FOUND,
                EnumerationValueStatus.AMBIGUOUS_TABLE: EnumerationNameStatus.AMBIGUOUS_TABLE,
            }[matches[0].status]
        return EnumerationNameResolution(name=name, value=value, status=status, matches=matches)

    def warmup(self) -> EntityQueryWarmup:
        """Build the selected edition's structured-query indexes before a request."""
        inspector = self.inspector
        return EntityQueryWarmup(
            title=inspector.title,
            date=inspector.date,
            backend=type(self._query_backend).__name__,
            indexed_records=self._query_backend.warmup(inspector),
        )

    def search(self, query: str, *, limit: int | None = 100) -> SearchResults:
        """Search descriptions; defaults to 100 hits, while None returns all."""
        if limit is not None and (
            isinstance(limit, bool) or not isinstance(cast(object, limit), int) or limit < 0
        ):
            raise SisoRef010ValueError(
                "limit must be a nonnegative integer or None",
                code="invalid_search_limit",
                context={"value": limit, "minimum": 0},
            )
        if not isinstance(cast(object, query), str):
            raise SisoRef010TypeError(
                "query must be a string",
                code="invalid_query_type",
                context={"received_type": type(query).__name__, "expected": "str"},
            )
        matches = self._catalog.search_descriptions(query)
        selected = list(matches.items())[:limit] if limit is not None else list(matches.items())
        hits = tuple(
            SearchHit(
                entity=EntityType.from_string(entity),
                description=descriptions[0] if len(descriptions) == 1 else None,
                candidate_descriptions=descriptions if len(descriptions) > 1 else (),
            )
            for entity, descriptions in selected
        )
        return SearchResults(query=query, total=len(matches), hits=hits, limit=limit)

    def query_entities(
        self,
        *,
        entity_kind: int | None = None,
        domain: int | None = None,
        country: int | None = None,
        category: int | None = None,
        subcategory: int | None = None,
        specific: int | None = None,
        extra: int | None = None,
        text: str | None = None,
        limit: int | None = 100,
        offset: int = 0,
    ) -> EntityQueryResults:
        """Filter source entity records by any combination of code fields and text.

        Field filters are independent, so callers can filter on country without
        also specifying kind or domain. Numeric range rows match when the
        requested field value falls within the source range. Country-zero rows
        match a nonzero country filter because the standard uses them as generic
        country entries.
        """
        request = EntityQueryRequest(
            entity_kind=entity_kind,
            domain=domain,
            country=country,
            category=category,
            subcategory=subcategory,
            specific=specific,
            extra=extra,
            text=text,
            limit=limit,
            offset=offset,
        )
        maxima = (255, 255, 65535, 255, 255, 255, 255)
        names = ("entity_kind", "domain", "country", "category", "subcategory", "specific", "extra")
        for name, value, maximum in zip(names, request.fields, maxima, strict=True):
            if value is not None and (
                isinstance(value, bool)
                or not isinstance(cast(object, value), int)
                or not 0 <= value <= maximum
            ):
                raise SisoRef010ValueError(
                    f"{name} must be an integer from 0 through {maximum}",
                    code="invalid_entity_query_field",
                    context={"field": name, "value": value, "minimum": 0, "maximum": maximum},
                )
        if text is not None and not isinstance(cast(object, text), str):
            raise SisoRef010TypeError(
                "text must be a string or None",
                code="invalid_entity_query_text",
                context={"received_type": type(text).__name__, "expected": "str or None"},
            )
        invalid_limit = isinstance(limit, bool) or (
            limit is not None and (not isinstance(cast(object, limit), int) or limit < 0)
        )
        if invalid_limit:
            raise SisoRef010ValueError(
                "limit must be a nonnegative integer or None",
                code="invalid_entity_query_limit",
                context={"value": limit, "minimum": 0},
            )
        if isinstance(offset, bool) or not isinstance(cast(object, offset), int) or offset < 0:
            raise SisoRef010ValueError(
                "offset must be a nonnegative integer",
                code="invalid_entity_query_offset",
                context={"value": offset, "minimum": 0},
            )

        inspector = self.inspector
        standard = inspector.standard
        page = self._query_backend.query(inspector, request)
        return EntityQueryResults(
            title=standard.title,
            date=standard.date.isoformat() if standard.date is not None else "",
            entity_kind=entity_kind,
            domain=domain,
            country=country,
            category=category,
            subcategory=subcategory,
            specific=specific,
            extra=extra,
            text=text,
            total=page.total,
            values=page.values,
            limit=limit,
            offset=offset,
        )

    def choices(self, collection: Collection | str, prefix: EntityTypePrefix | None = None) -> Choices:
        """List choices beneath a validated entity-field prefix."""
        kind = Collection(collection)
        prefix = _validated_prefix(prefix)
        parents = prefix.values if prefix is not None else ()
        if len(parents) != kind.parent_count:
            raise SisoRef010ValueError(
                f"{kind.value} requires {kind.parent_count} parent numbers",
                code="invalid_parent_count",
                context={
                    "collection": kind.value,
                    "received": len(parents),
                    "expected": kind.parent_count,
                },
            )
        entity = prefix.to_entity() if prefix is not None else EntityType(0, 0, 0, 0, 0, 0, 0)
        match kind:
            case Collection.COUNTRIES:
                rows = self._catalog.get_country_choices()
            case Collection.KINDS:
                rows = self._catalog.get_kind_choices()
            case Collection.DOMAINS:
                rows = self._catalog.get_domain_choices(entity.kind)
            case Collection.CATEGORIES | Collection.SUBCATEGORIES | Collection.SPECIFICS | Collection.EXTRAS:
                rows = self._catalog.get_choice_rows(parents)
        counts: dict[EntityFieldCode, int] = {}
        for row in rows:
            counts[row.value] = counts.get(row.value, 0) + 1
        items = tuple(
            Choice(
                value=row.value,
                description=row.description,
                ambiguous=counts[row.value] > 1,
            )
            for row in rows
        )
        return Choices(
            collection=kind,
            parents=parents,
            items=items,
        )

    def info(self) -> CatalogInfo:
        """Report the toolkit version, selected source and lookup index sizes."""
        catalog = self._catalog
        standard = catalog.standard
        return CatalogInfo(
            version=__version__,
            data_source=self._source,
            data_version=(standard.title or None) if standard is not None else None,
            data_date=standard.date.isoformat() if standard is not None and standard.date else None,
            counts=CatalogCounts(
                countries=catalog.country_count,
                kinds=catalog.kind_count,
                domains=catalog.domain_count,
                categories=catalog.category_count,
                subcategories=catalog.subcategory_count,
            ),
        )
