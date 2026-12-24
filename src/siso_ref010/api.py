"""Public application API used by both Python consumers and the command line.

This module provides discoverable operations and immutable typed results with
JSON-safe views. Use `ReferenceCatalog` and `EntityTypeXmlParser` for lower-level access.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Sequence
from datetime import date as Date
from enum import StrEnum
from functools import lru_cache
from itertools import islice, repeat
from pathlib import Path
from typing import Annotated, ClassVar, Final, Literal, NamedTuple, Self, TypeAlias, cast, overload

from pydantic import BaseModel, ConfigDict, Field, computed_field

from . import comparison
from ._catalog import ReferenceCatalog
from ._version import __version__
from .comparison import ComparisonScope, EditionDiff, ValueHistory
from .errors import SisoRef010Error, SisoRef010TypeError, SisoRef010ValueError
from .inspection import (
    EditionInspector,
    EditionValue,
    EntityExplanation,
    EntityResolution,
    EnumerationTableInfo,
    EnumerationValueResolution,
    EnumerationValueStatus,
    ResolutionStatus,
)
from .models._fields import LIMITS, NAMES
from .models._inputs import complete_entity, is_field_sequence, parse_entity_fields, typed_entity
from .models.codes import EntityFieldCode, EntityKey, KindCode
from .models.entity import EntityFields, EntityInput, EntityType, EntityTypePrefix
from .parsing import PathInput
from .query_backend import (
    EntityCodeFilter,
    EntityCodeSelection,
    EntityFieldFilters,
    EntityQueryBackend,
    EntityQueryPage,
    EntityQueryRequest,
    EntityTextFilter,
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
    "EntityCodeInput",
    "EntityDescription",
    "EntityEncoding",
    "EntityExplanation",
    "EntityInput",
    "EntityLookupError",
    "EntityQueryBackend",
    "EntityQueryPage",
    "EntityQueryRequest",
    "EntityQueryResults",
    "EntityQueryWarmup",
    "EntityResolution",
    "EnumerationNameResolution",
    "EnumerationNameStatus",
    "EnumerationTableInfo",
    "EnumerationValueResolution",
    "EnumerationValueStatus",
    "MappingEntityQueryBackend",
    "ResolutionStatus",
    "SearchHit",
    "SearchResults",
    "SisoRef010API",
    "decode_key",
    "encode_entity",
]


EntityCodeInput: TypeAlias = int | Iterable[int]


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


def encode_entity(entity: EntityInput) -> EntityEncoding:
    """Parse/validate an entity and expose its encoding without loading a catalog."""
    return EntityEncoding(entity=complete_entity(entity))


def decode_key(key: int | str) -> EntityEncoding:
    """Decode a signed/unsigned integer or decimal/0x string; never pass a float."""
    if isinstance(key, str):
        value = key.strip()
        base = 16 if value.lower().lstrip("-+").startswith("0x") else 10
        try:
            key = int(value, base)
        except ValueError as exc:
            raise SisoRef010ValueError(
                "Use a decimal or 0x-prefixed integer key.",
                code="invalid_key_string",
                context={"value": value},
            ) from exc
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
    display_description: Annotated[
        str, Field(description="Hierarchy label for display, retaining explicit zero selections.")
    ] = ""
    status: Annotated[
        ResolutionStatus, Field(description="Outcome of resolving the requested fields against this edition.")
    ] = ResolutionStatus.UNKNOWN
    matched_depth: Annotated[
        int, Field(description="Number of hierarchy levels matched in this edition.")
    ] = 0
    unspecified_components: Annotated[
        tuple[str, ...], Field(description="Supplied components treated as unspecified by the resolver.")
    ] = ()
    unresolved_components: Annotated[
        tuple[str, ...], Field(description="Supplied components the resolver could not match.")
    ] = ()

    @computed_field
    @property
    def is_exact(self) -> bool:
        """True only when every field resolved, including any explicit zero rows."""
        return self.status is ResolutionStatus.EXACT


class EntityLookupError(_ResultModel):
    """One failed lookup in an ordered batch. Indexes start at zero."""

    index: Annotated[int, Field(description="Zero-based position of the failing input in the batch.")]
    code: Annotated[str, Field(description="Machine-readable identifier for this diagnostic.")]
    message: Annotated[str, Field(description="Human-readable description of the lookup failure.")]
    context: Annotated[
        dict[str, object], Field(description="Additional diagnostic values supplied by the failed lookup.")
    ] = Field(default_factory=dict)


def _description_lookup(
    catalog: ReferenceCatalog, inspector: EditionInspector | None
) -> Callable[[EntityFields], EntityDescription]:
    """Bound the working set. Never retain caller models or share result bookkeeping."""

    @lru_cache(maxsize=512)
    def lookup(fields: EntityFields) -> EntityDescription:
        # Keep caller subclasses and their state out of the cache.
        item = EntityType(*fields)
        description = catalog.get_description_of(item)
        labels = catalog.qualified_labels(item)
        resolution = inspector.resolve_entity(item) if inspector is not None else None
        return EntityDescription(
            entity=item,
            description=description,
            qualified_description=labels.legacy,
            display_description=labels.display,
            country_name=catalog.get_country_name(item.country),
            kind_name=catalog.get_kind_name(item.kind),
            domain_name=catalog.get_domain_name(item),
            status=resolution.status if resolution else ResolutionStatus.UNKNOWN,
            matched_depth=resolution.matched_depth if resolution else 0,
            unspecified_components=resolution.unspecified_components if resolution else (),
            unresolved_components=resolution.unresolved_components if resolution else NAMES,
        )

    return lookup


class SearchHit(_ResultModel):
    """A matching entity with competing labels preserved for ambiguous keys."""

    entity: Annotated[EntityType, Field(description="Matching path padded to seven fields with zeros.")]
    description: Annotated[str | None, Field(description="Unique matching label, absent for ambiguous keys.")]
    candidate_descriptions: Annotated[
        tuple[str, ...], Field(description="All competing labels when a packed key identifies multiple rows.")
    ] = ()
    source_depth: Annotated[
        int, Field(description="Number of source fields before zero padding for the packed key.")
    ] = 7

    @property
    def source_entity(self) -> EntityType | EntityTypePrefix:
        """The effective source path before padding for the packed key."""
        return typed_entity(self.entity.as_tuple()[: self.source_depth])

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


def _pattern_field(name: str, part: str) -> int | None:
    token = part.strip()
    if token == "*":
        return None
    try:
        if not token.isascii() or not token.isdecimal():
            raise ValueError
        return int(token)
    except ValueError as exc:
        raise SisoRef010ValueError(
            f"Use an unsigned decimal number or * for {name} in a query pattern.",
            code="invalid_entity_pattern",
            context={"field": name, "value": part},
        ) from exc


def _query_pattern(pattern: EntityInput | Sequence[int | None]) -> Sequence[int | None]:
    """Normalize wildcard positions before applying the usual query field bounds."""
    if isinstance(pattern, (EntityType, EntityTypePrefix)):
        return pattern.as_tuple()
    if not isinstance(pattern, str) and not is_field_sequence(pattern):
        raise SisoRef010TypeError(
            "Use a dotted query pattern or a sequence of integers and None.",
            code="invalid_entity_pattern_type",
            context={"received_type": type(pattern).__name__},
        )

    length = pattern.count(".") + 1 if isinstance(pattern, str) else len(pattern)
    if not 1 <= length <= len(NAMES):
        raise SisoRef010ValueError(
            "A query pattern takes one to seven fields. Use * to match everything.",
            code="invalid_entity_pattern",
            context={"received": length, "maximum": len(NAMES)},
        )
    if isinstance(pattern, str):
        pattern = [_pattern_field(name, part) for name, part in zip(NAMES, pattern.split("."), strict=False)]
    return (*pattern, *repeat(None, len(NAMES) - length))


def _query_code(name: str, value: object, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= maximum:
        raise SisoRef010ValueError(
            f"{name} must be an integer from 0 through {maximum}",
            code="invalid_entity_query_field",
            context={"field": name, "value": value, "minimum": 0, "maximum": maximum},
        )
    return value


def _query_codes(name: str, values: EntityCodeInput, maximum: int) -> frozenset[int]:
    if isinstance(values, (str, bytes, bytearray, memoryview)) or not isinstance(values, Iterable):
        return frozenset({_query_code(name, values, maximum)})
    return frozenset(_query_code(name, code, maximum) for code in values)


def _query_field(
    name: str,
    include: EntityCodeInput | None,
    exclude: EntityCodeInput | None,
    pattern: Sequence[int | None] | None,
) -> EntityCodeSelection:
    index = NAMES.index("kind" if name == "entity_kind" else name)
    maximum = LIMITS[index]
    if pattern is not None:
        if include is not None:
            raise SisoRef010ValueError(
                "Use either a query pattern or named numeric filters.",
                code="conflicting_entity_filters",
            )
        include = pattern[index]
    rejected = (
        _query_codes(f"exclude_{NAMES[index]}", exclude, maximum) if exclude is not None else frozenset[int]()
    )
    if include is None:
        return EntityCodeFilter(exclude=rejected) if rejected else None
    if pattern is not None or isinstance(include, int):
        code = _query_code(name, include, maximum)
        return EntityCodeFilter(include=frozenset({code}), exclude=rejected) if rejected else code
    return EntityCodeFilter(include=_query_codes(name, include, maximum), exclude=rejected)


def _query_text(name: str, value: object) -> str | None:
    if value is not None and not isinstance(value, str):
        raise SisoRef010TypeError(
            f"{name} must be a string or None",
            code=f"invalid_entity_query_{name}",
            context={"received_type": type(value).__name__, "expected": "str or None"},
        )
    return value


class EntityQueryResults(_ResultModel):
    """A page of source entity records matching structured field filters."""

    title: Annotated[str, Field(description="Edition title declared by the source.")]
    date: Annotated[str, Field(description="Publication date declared by the source.")]
    entity_kind: Annotated[
        EntityCodeSelection, Field(description="Entity kind selected by the query, or null for all kinds.")
    ]
    domain: Annotated[
        EntityCodeSelection, Field(description="Filter on the domain code, or null for any value.")
    ]
    country: Annotated[
        EntityCodeSelection, Field(description="Filter on the country code, or null for any value.")
    ]
    category: Annotated[
        EntityCodeSelection, Field(description="Filter on the category code, or null for any value.")
    ]
    subcategory: Annotated[
        EntityCodeSelection, Field(description="Filter on the subcategory code, or null for any value.")
    ]
    specific: Annotated[
        EntityCodeSelection, Field(description="Filter on the specific code, or null for any value.")
    ]
    extra: Annotated[
        EntityCodeSelection, Field(description="Filter on the extra code, or null for any value.")
    ]
    text: Annotated[
        str | EntityTextFilter | None,
        Field(description="Text filter applied alongside numeric entity fields."),
    ]
    total: Annotated[int, Field(description="Number of matches before pagination or limiting.")]
    values: Annotated[
        tuple[EditionValue, ...], Field(description="Matching source records included in this response.")
    ]
    limit: Annotated[
        int | None, Field(description="Maximum records requested, or null for an unbounded result.")
    ]
    offset: Annotated[int, Field(description="Number of matching records skipped before this page.")]

    @property
    def kind(self) -> EntityCodeSelection:
        """The kind filter, also available under the original entity_kind name."""
        return self.entity_kind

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
    def is_exact(self) -> bool:
        """Whether the table name and value select a single exact row."""
        return self.status is EnumerationNameStatus.EXACT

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
        return 0 if self is Collection.COUNTRIES else _HIERARCHY.index(self)


_HIERARCHY: Final[tuple[Collection, ...]] = (
    Collection.KINDS,
    Collection.DOMAINS,
    Collection.COUNTRIES,
    Collection.CATEGORIES,
    Collection.SUBCATEGORIES,
    Collection.SPECIFICS,
    Collection.EXTRAS,
)


class Choice(_ResultModel):
    """One selectable code and label, including possible ambiguity."""

    value: Annotated[EntityFieldCode, Field(description="Code to supply when selecting this option.")]
    description: Annotated[str, Field(description="Source label shown for this option.")]
    ambiguous: Annotated[
        bool, Field(description="Whether this code has competing rows under the same parents.")
    ] = False
    path: Annotated[
        tuple[int, ...] | None,
        Field(description="Entity fields through this selection, absent for global choices."),
    ] = None

    @property
    def entity(self) -> EntityType | EntityTypePrefix | None:
        """A global country choice needs kind and domain before it forms a path."""
        return typed_entity(self.path) if self.path else None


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
        self._description_source = self._catalog.data
        self._lookup: Callable[[EntityFields], EntityDescription] | None = None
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
        entity: EntityInput,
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
        entity_prefix: EntityInput | None = None,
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

    def describe(self, entity: EntityInput) -> EntityDescription:
        """Describe a complete entity supplied as a model, a sequence of seven integers or dotted text."""
        item = complete_entity(entity)
        if self._lookup is None or self._description_source is not self._catalog.data:
            self._lookup = _description_lookup(
                self._catalog, self.inspector if self._catalog.standard else None
            )
            self._description_source = self._catalog.data
        # Each result owns its field tracking and keeps the caller's validated entity.
        return self._lookup(item.as_tuple()).model_copy(update={"entity": item})

    def describe_exact(self, entity: EntityInput) -> EntityDescription:
        """Require a complete resolution. Unknown and unspecified suffixes never fall back."""
        result = self.describe(entity)
        if not result.is_exact:
            raise SisoRef010ValueError(
                f"Expected an exact match, got {result.status.value} at depth {result.matched_depth}.",
                code="entity_not_exact",
                context={
                    "status": result.status.value,
                    "matched_depth": result.matched_depth,
                    "unresolved_components": result.unresolved_components,
                    "unspecified_components": result.unspecified_components,
                    "fields": result.entity.as_tuple(),
                },
            )
        return result

    def describe_fields(
        self,
        *,
        kind: int,
        domain: int,
        country: int,
        category: int,
        subcategory: int,
        specific: int,
        extra: int,
    ) -> EntityDescription:
        """Describe all seven named DIS fields. For a partial code use resolve_fields()."""
        return self.describe(EntityType(kind, domain, country, category, subcategory, specific, extra))

    def resolve_fields(
        self,
        *,
        kind: int,
        domain: int | None = None,
        country: int | None = None,
        category: int | None = None,
        subcategory: int | None = None,
        specific: int | None = None,
        extra: int | None = None,
    ) -> EntityResolution:
        """Resolve contiguous fields, leaving omitted trailing fields unspecified by the caller."""
        return self.resolve_entity(
            EntityTypePrefix(
                kind=kind,
                domain=domain,
                country=country,
                category=category,
                subcategory=subcategory,
                specific=specific,
                extra=extra,
            )
        )

    @overload
    def describe_many(
        self, entities: Iterable[EntityInput], *, exact: bool = False, errors: Literal["raise"] = "raise"
    ) -> tuple[EntityDescription, ...]: ...

    @overload
    def describe_many(
        self, entities: Iterable[EntityInput], *, exact: bool = False, errors: Literal["collect"]
    ) -> tuple[EntityDescription | EntityLookupError, ...]: ...

    def describe_many(
        self,
        entities: Iterable[EntityInput],
        *,
        exact: bool = False,
        errors: Literal["raise", "collect"] = "raise",
    ) -> tuple[EntityDescription | EntityLookupError, ...]:
        """Return ordered descriptions. Use iter_descriptions for a continuous feed."""
        return tuple(self.iter_descriptions(entities, exact=exact, errors=errors))

    @overload
    def iter_descriptions(
        self, entities: Iterable[EntityInput], *, exact: bool = False, errors: Literal["raise"] = "raise"
    ) -> Iterator[EntityDescription]: ...

    @overload
    def iter_descriptions(
        self, entities: Iterable[EntityInput], *, exact: bool = False, errors: Literal["collect"]
    ) -> Iterator[EntityDescription | EntityLookupError]: ...

    def iter_descriptions(
        self,
        entities: Iterable[EntityInput],
        *,
        exact: bool = False,
        errors: Literal["raise", "collect"] = "raise",
    ) -> Iterator[EntityDescription | EntityLookupError]:
        """Yield one result per input, raising or retaining indexed lookup errors."""
        describe = self.describe_exact if exact else self.describe
        if errors not in ("raise", "collect"):
            raise SisoRef010ValueError('errors must be "raise" or "collect"', code="invalid_batch_errors")
        if isinstance(entities, (str, bytes, bytearray, memoryview, EntityType, EntityTypePrefix)):
            raise SisoRef010TypeError(
                "Pass an iterable of entity codes, or use describe() for one entity.",
                code="invalid_batch_input",
            )
        for index, entity in enumerate(entities):
            try:
                result = describe(entity)
            except SisoRef010Error as exc:
                if errors == "raise":
                    raise type(exc)(str(exc), code=exc.code, context={**exc.context, "index": index}) from exc
                yield EntityLookupError(
                    index=index, code=exc.code, message=str(exc), context=dict(exc.context)
                )
            else:
                yield result

    def describe_key(self, key: int) -> EntityDescription:
        """Describe a signed or unsigned packed 64-bit Entity Type key."""
        return self.describe(EntityType.from_key(key))

    def describe_bytes(self, value: bytes | bytearray | memoryview) -> EntityDescription:
        """Describe the eight bytes of a DIS Entity Type field in network order."""
        return self.describe(EntityType.from_bytes(value))

    def explain_entity(self, entity: EntityInput) -> EntityExplanation:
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

    def resolve_entity(self, entity: EntityInput) -> EntityResolution:
        """Resolve a code or contiguous prefix with explicit match semantics.

        Integer sequences and dotted strings accept one through seven fields. Shorter
        inputs are prefixes. An explicit zero counts as a supplied field.
        """
        return self.inspector.resolve_entity(entity)

    def enumeration_tables(self, query: str | None = None) -> tuple[EnumerationTableInfo, ...]:
        """Browse table names and applicability by case-insensitive substring, or list all."""
        return self.inspector.enumeration_tables(query)

    def enumeration_rows(self, uid: int, *, value: int | None = None) -> tuple[EditionValue, ...]:
        """Browse source rows for a UID, including ranges and duplicate definitions."""
        return self.inspector.enumeration_rows(uid, value=value)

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

    @overload
    def resolve_enumeration(self, name: str, value: int) -> EnumerationNameResolution: ...

    @overload
    def resolve_enumeration(
        self, name: int | EnumerationTableInfo, value: int
    ) -> EnumerationValueResolution: ...

    def resolve_enumeration(
        self, name: str | int | EnumerationTableInfo, value: int
    ) -> EnumerationNameResolution | EnumerationValueResolution:
        """Resolve a value by exact table name, numeric UID or discovered table.

        Duplicate table names are preserved in ``matches`` and reported as
        ``ambiguous_table`` instead of selecting an arbitrary UID.
        """
        if isinstance(name, EnumerationTableInfo):
            name = name.uid
        if isinstance(name, int):
            return self.resolve_enumeration_value(name, value)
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
        matches = self._catalog.search_paths(query)
        selected = islice(matches.items(), min(limit, len(matches)) if limit is not None else None)
        hits = tuple(
            SearchHit(
                entity=EntityType.from_key(key),
                source_depth=match.depth,
                description=match.labels[0] if len(match.labels) == 1 else None,
                candidate_descriptions=match.labels if len(match.labels) > 1 else (),
            )
            for key, match in selected
        )
        return SearchResults(query=query, total=len(matches), hits=hits, limit=limit)

    def query_entities(
        self,
        pattern: EntityInput | Sequence[int | None] | None = None,
        *,
        kind: EntityCodeInput | None = None,
        entity_kind: EntityCodeInput | None = None,
        domain: EntityCodeInput | None = None,
        country: EntityCodeInput | None = None,
        category: EntityCodeInput | None = None,
        subcategory: EntityCodeInput | None = None,
        specific: EntityCodeInput | None = None,
        extra: EntityCodeInput | None = None,
        exclude_kind: EntityCodeInput | None = None,
        exclude_domain: EntityCodeInput | None = None,
        exclude_country: EntityCodeInput | None = None,
        exclude_category: EntityCodeInput | None = None,
        exclude_subcategory: EntityCodeInput | None = None,
        exclude_specific: EntityCodeInput | None = None,
        exclude_extra: EntityCodeInput | None = None,
        text: str | None = None,
        glob: str | None = None,
        limit: int | None = 100,
        offset: int = 0,
    ) -> EntityQueryResults:
        """Filter source entity records by any combination of code fields and text.

        Omit a field or pass None for a wildcard. For example, all three forms
        below select kind 1 and country 153 across every domain.

        ``query_entities(kind=1, country=153)``, ``query_entities((1, None, 153))``
        and ``query_entities("1.*.153")`` are equivalent. Choose either a pattern
        or named inclusions. Both accept exclusions, text, glob, limit and offset.

        Supply one code or an iterable of alternatives per named field, such as
        country={153, 225} or category=range(1, 10). Exclusions remove actual
        codes, so exclude_country=0 drops generic rows. Empty inclusions match
        nothing. A range row appears once if any selected code survives.

        Text is a literal substring of the description, hierarchy or codes.
        Glob matches the whole description using shell wildcards. Both are
        case-insensitive. When supplied together, both must match.

        A wildcard imposes no constraint, even on rows that end before that
        field. Zero is a supplied value. Nonzero country filters also match
        generic country-zero rows. Numeric filters match inclusive source ranges.
        """
        if kind is not None and entity_kind is not None:
            raise SisoRef010ValueError(
                "Use either kind or entity_kind, not both.", code="duplicate_kind_filter"
            )
        positions = _query_pattern(pattern) if pattern is not None else None
        fields = EntityFieldFilters(
            entity_kind=_query_field("kind", kind, exclude_kind, positions)
            if entity_kind is None
            else _query_field("entity_kind", entity_kind, exclude_kind, positions),
            domain=_query_field("domain", domain, exclude_domain, positions),
            country=_query_field("country", country, exclude_country, positions),
            category=_query_field("category", category, exclude_category, positions),
            subcategory=_query_field("subcategory", subcategory, exclude_subcategory, positions),
            specific=_query_field("specific", specific, exclude_specific, positions),
            extra=_query_field("extra", extra, exclude_extra, positions),
        )
        text = _query_text("text", text)
        glob = _query_text("glob", glob)
        search = EntityTextFilter(glob=glob, text=text) if glob is not None else text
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
        request = EntityQueryRequest(*fields, text=search, limit=limit, offset=offset)
        page = self._query_backend.query(inspector, request)
        return EntityQueryResults(
            title=standard.title,
            date=standard.date.isoformat() if standard.date is not None else "",
            entity_kind=fields.entity_kind,
            domain=fields.domain,
            country=fields.country,
            category=fields.category,
            subcategory=fields.subcategory,
            specific=fields.specific,
            extra=fields.extra,
            text=search,
            total=page.total,
            values=page.values,
            limit=limit,
            offset=offset,
        )

    def countries(self) -> Choices:
        """List country codes, retaining duplicate source rows."""
        return self.choices(Collection.COUNTRIES)

    def kinds(self) -> Choices:
        """List entity kinds."""
        return self.choices(Collection.KINDS)

    def domains(self, kind: int) -> Choices:
        """List domains for one kind."""
        return self.choices(Collection.DOMAINS, (kind,))

    def categories(self, kind: int, domain: int, country: int) -> Choices:
        """List categories for the selected kind, domain and country."""
        return self.choices(Collection.CATEGORIES, (kind, domain, country))

    def subcategories(self, kind: int, domain: int, country: int, category: int) -> Choices:
        """List children of a category."""
        return self.choices(Collection.SUBCATEGORIES, (kind, domain, country, category))

    def specifics(self, kind: int, domain: int, country: int, category: int, subcategory: int) -> Choices:
        """List children of a subcategory."""
        return self.choices(Collection.SPECIFICS, (kind, domain, country, category, subcategory))

    def extras(
        self, kind: int, domain: int, country: int, category: int, subcategory: int, specific: int
    ) -> Choices:
        """List children of a specific."""
        return self.choices(Collection.EXTRAS, (kind, domain, country, category, subcategory, specific))

    def children(self, parent: EntityInput | Choice | SearchHit | EditionValue | EntityResolution) -> Choices:
        """List the next field without inventing a value for a range or a missing parent."""
        if isinstance(parent, SearchHit):
            parent = parent.source_entity
        elif isinstance(parent, (Choice, EditionValue, EntityResolution)):
            path = parent.entity
            if path is None:
                raise SisoRef010ValueError(
                    "Choose a concrete entity prefix. For a country use categories(kind, domain, country).",
                    code="missing_entity_path",
                )
            parent = path
        fields = parse_entity_fields(parent)
        if len(fields) == len(NAMES):
            raise SisoRef010ValueError("Extra is the last entity field.", code="entity_leaf")
        return self._choices(_HIERARCHY[len(fields)], fields)

    def choices(self, collection: Collection | str, prefix: EntityInput | None = None) -> Choices:
        """List choices beneath a validated entity-field prefix."""
        try:
            kind = Collection(collection)
        except ValueError as exc:
            options = ", ".join(item.value for item in Collection)
            raise SisoRef010ValueError(
                f"Unknown collection {collection!r}. Choose from {options}.",
                code="invalid_collection",
            ) from exc
        if (
            prefix is not None
            and not isinstance(prefix, (str, EntityType, EntityTypePrefix))
            and not is_field_sequence(prefix)
        ):
            raise SisoRef010TypeError(
                "Use an EntityTypePrefix, field sequence or dotted prefix for hierarchy choices.",
                code="invalid_entity_prefix_type",
                context={"received_type": type(prefix).__name__},
            )
        fields = parse_entity_fields(prefix) if prefix is not None else ()
        if len(fields) != kind.parent_count:
            raise SisoRef010ValueError(
                f"{kind.value} requires {kind.parent_count} parent numbers. "
                f"See {kind.value}() for named fields.",
                code="invalid_parent_count",
                context={
                    "collection": kind.value,
                    "received": len(fields),
                    "expected": kind.parent_count,
                },
            )
        return self._choices(kind, fields)

    def _choices(self, kind: Collection, fields: tuple[int, ...]) -> Choices:
        parents = cast(tuple[EntityFieldCode, ...], fields)
        match kind:
            case Collection.COUNTRIES:
                rows = self._catalog.get_country_choices()
            case Collection.KINDS:
                rows = self._catalog.get_kind_choices()
            case Collection.DOMAINS:
                rows = self._catalog.get_domain_choices(KindCode(parents[0]))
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
                path=None if kind is Collection.COUNTRIES and not parents else (*parents, row.value),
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
