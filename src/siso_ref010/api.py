"""Public application API used by both Python consumers and the command line.

This module provides discoverable operations and immutable typed results with
JSON-safe views. Use `ReferenceCatalog` and `EntityTypeXmlParser` for lower-level access.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from datetime import date as Date
from enum import StrEnum
from itertools import islice
from typing import Final, Literal, cast, overload

from pydantic import BaseModel, ConfigDict, Field, computed_field

from ._descriptions import DescriptionData, EntityLookupError, description_lookup, stream
from ._paths import PathInput, normalize_path
from ._version import __version__
from .catalog import ReferenceCatalog
from .comparison import (
    ComparisonScope,
    EditionDiff,
    ValueHistory,
)
from .comparison import (
    compare_editions as _compare_editions,
)
from .comparison import (
    entity_history as _entity_history,
)
from .comparison import (
    enumeration_history as _enumeration_history,
)
from .errors import SisoRef010TypeError, SisoRef010ValueError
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
from .models._inputs import EntityInput, complete_entity, entity_fields, typed_entity
from .models.codes import EntityFieldCode, KindCode
from .models.entity import EntityType, EntityTypePrefix
from .query_backend import (
    EntityQueryBackend,
    EntityQueryPage,
    EntityQueryRequest,
    MappingEntityQueryBackend,
)
from .snapshots import available_snapshot_editions
from .sources import BUNDLED_STANDARD_SOURCE, BundledStandardSource, StandardSource


class ResultModel(BaseModel):
    """Immutable API result with Pydantic-backed JSON serialization."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class EntityEncoding(ResultModel):
    """An entity's exact wire/key representation. JSON keys are decimal strings."""

    entity: EntityType

    @property
    def key(self) -> int:
        return self.entity.to_key()

    @property
    def unsigned_key(self) -> int:
        return self.entity.to_key(signed=False)

    @property
    def wire_bytes(self) -> bytes:
        return self.entity.to_bytes()

    @computed_field(alias="key")
    @property
    def key_decimal(self) -> str:
        return str(self.key)

    @computed_field(alias="unsigned_key")
    @property
    def unsigned_key_decimal(self) -> str:
        return str(self.unsigned_key)

    @computed_field(alias="wire_hex")
    @property
    def wire_hex_value(self) -> str:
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
    description: str
    qualified_description: str
    country_name: str
    kind_name: str
    domain_name: str
    display_description: str = ""
    status: ResolutionStatus = ResolutionStatus.UNKNOWN
    matched_depth: int = 0
    unspecified_components: tuple[str, ...] = ()
    unresolved_components: tuple[str, ...] = ()

    @computed_field
    @property
    def is_exact(self) -> bool:
        """True only when every field resolved, including any explicit zero rows."""
        return self.status is ResolutionStatus.EXACT


class SearchHit(ResultModel):
    entity: EntityType
    description: str | None
    candidate_descriptions: tuple[str, ...] = ()
    source_depth: int = 7

    @property
    def source_entity(self) -> EntityType | EntityTypePrefix:
        """The effective source path before padding for the packed key."""
        return typed_entity(self.entity.as_tuple()[: self.source_depth])

    @computed_field
    @property
    def ambiguous(self) -> bool:
        return len(self.candidate_descriptions) > 1


class SearchResults(ResultModel):
    query: str
    total: int
    hits: tuple[SearchHit, ...]
    limit: int | None

    @computed_field
    @property
    def returned(self) -> int:
        return len(self.hits)

    @computed_field
    @property
    def truncated(self) -> bool:
        return len(self.hits) < self.total


class EntityQueryResults(ResultModel):
    """A page of source entity records matching structured field filters."""

    title: str
    date: str
    entity_kind: int | None
    domain: int | None
    country: int | None
    category: int | None
    subcategory: int | None
    specific: int | None
    extra: int | None
    text: str | None
    total: int
    values: tuple[EditionValue, ...]
    limit: int | None
    offset: int

    @property
    def kind(self) -> int | None:
        """The kind filter, also available under the original entity_kind name."""
        return self.entity_kind

    @computed_field
    @property
    def returned(self) -> int:
        return len(self.values)

    @computed_field
    @property
    def truncated(self) -> bool:
        return self.offset + len(self.values) < self.total


class EntityQueryWarmup(ResultModel):
    """Summary of a structured-query backend warmup for one edition."""

    title: str
    date: str
    backend: str
    indexed_records: int | None


class EnumerationNameStatus(StrEnum):
    """Outcome when resolving an enumeration by its human-readable table name."""

    TABLE_NOT_FOUND = "table_not_found"
    AMBIGUOUS_TABLE = "ambiguous_table"
    EXACT = "exact"
    RANGE = "range"
    UNKNOWN = "unknown"
    AMBIGUOUS_VALUE = "ambiguous_value"


class EnumerationNameResolution(ResultModel):
    """Range-aware value results grouped by UID for an exact table name."""

    name: str
    value: int
    status: EnumerationNameStatus
    matches: tuple[EnumerationValueResolution, ...]

    @property
    def is_exact(self) -> bool:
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


_HIERARCHY: Final = (
    Collection.KINDS,
    Collection.DOMAINS,
    Collection.COUNTRIES,
    Collection.CATEGORIES,
    Collection.SUBCATEGORIES,
    Collection.SPECIFICS,
    Collection.EXTRAS,
)


class Choice(ResultModel):
    value: EntityFieldCode
    description: str
    ambiguous: bool = False
    path: tuple[int, ...] | None = None

    @property
    def entity(self) -> EntityType | EntityTypePrefix | None:
        """A global country choice needs kind and domain before it forms a path."""
        return typed_entity(self.path) if self.path else None


class CatalogCounts(ResultModel):
    countries: int
    kinds: int
    domains: int
    categories: int
    subcategories: int


class Choices(ResultModel):
    collection: Collection
    parents: tuple[EntityFieldCode, ...]
    items: tuple[Choice, ...] = Field(serialization_alias="choices")


class CatalogInfo(ResultModel):
    """Package and selected-edition details; source terms remain in the XML."""

    version: str
    data_source: str
    data_version: str | None
    data_date: str | None
    counts: CatalogCounts


class BundledStandards(ResultModel):
    """Discoverable list of bundled standards and the default selection."""

    default_version: int
    versions: tuple[int, ...]


class BundledEdition(ResultModel):
    """Lightweight source metadata for one indexed bundled edition."""

    version: int
    title: str
    date: Date
    source_sha256: str
    source_byte_length: int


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
        default_version = max(BUNDLED_STANDARD_SOURCE.versions) if catalog is None else None
        self._catalog = catalog if catalog is not None else ReferenceCatalog.bundled(default_version)
        self._source = "bundled" if catalog is None else "supplied"
        self._verified_standard = self._catalog.standard if catalog is None else None
        self._edition_number = default_version
        self._inspector: EditionInspector | None = None
        self._description_source = self._catalog.data
        self._lookup: Callable[[tuple[int, ...]], DescriptionData] | None = None
        self._query_backend = query_backend if query_backend is not None else MappingEntityQueryBackend()

    @classmethod
    def bundled(
        cls,
        version: int | None = None,
        *,
        query_backend: EntityQueryBackend | None = None,
    ) -> SisoRef010API:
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
    ) -> SisoRef010API:
        source = normalize_path(path)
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
    ) -> SisoRef010API:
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
    ) -> Iterator[tuple[int, SisoRef010API]]:
        """Yield APIs by version for the same query across multiple editions."""
        selected_source = source if source is not None else BUNDLED_STANDARD_SOURCE
        selected_versions = selected_source.versions if versions is None else tuple(versions)
        for version in selected_versions:
            yield version, cls.from_source(selected_source, version)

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
        return _entity_history(entity, source=selected_source, versions=versions)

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
        return _enumeration_history(uid, value, source=selected_source, versions=versions)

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
        return _compare_editions(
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
        """Describe a complete entity supplied as a model, seven integers in a tuple, or dotted text."""
        item = complete_entity(entity)
        if self._lookup is None or self._description_source is not self._catalog.data:
            self._lookup = description_lookup(
                self._catalog, self.inspector if self._catalog.standard else None
            )
            self._description_source = self._catalog.data
        return EntityDescription(entity=item, **self._lookup(item.as_tuple()))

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
        return self.describe((kind, domain, country, category, subcategory, specific, extra))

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
        return stream(self.describe_exact if exact else self.describe, entities, errors)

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

        Tuples and dotted strings accept one through seven fields. Shorter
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
                source_depth=depth,
                description=descriptions[0] if len(descriptions) == 1 else None,
                candidate_descriptions=descriptions if len(descriptions) > 1 else (),
            )
            for key, (depth, descriptions) in selected
        )
        return SearchResults(query=query, total=len(matches), hits=hits, limit=limit)

    def query_entities(
        self,
        *,
        kind: int | None = None,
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
        if kind is not None:
            if entity_kind is not None:
                raise SisoRef010ValueError(
                    "Use either kind or entity_kind, not both.", code="duplicate_kind_filter"
                )
            entity_kind = kind
        filters = (entity_kind, domain, country, category, subcategory, specific, extra)
        names = NAMES if kind is not None else ("entity_kind", *NAMES[1:])
        for name, value, maximum in zip(names, filters, LIMITS, strict=True):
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
        page = self._query_backend.query(
            inspector,
            EntityQueryRequest(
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
            ),
        )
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
        fields = entity_fields(parent)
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
        if prefix is not None and not isinstance(
            cast(object, prefix), (str, tuple, EntityType, EntityTypePrefix)
        ):
            raise SisoRef010TypeError(
                "Use an EntityTypePrefix, tuple or dotted prefix for hierarchy choices.",
                code="invalid_entity_prefix_type",
                context={"received_type": type(prefix).__name__},
            )
        fields = entity_fields(prefix) if prefix is not None else ()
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


__all__ = [
    "SisoRef010API",
    "EntityEncoding",
    "EntityDescription",
    "EntityInput",
    "EntityLookupError",
    "ResolutionStatus",
    "EntityResolution",
    "EnumerationTableInfo",
    "EnumerationValueResolution",
    "EnumerationValueStatus",
    "SearchHit",
    "SearchResults",
    "EntityQueryResults",
    "EntityQueryWarmup",
    "EntityQueryBackend",
    "EntityQueryPage",
    "EntityQueryRequest",
    "MappingEntityQueryBackend",
    "Collection",
    "Choice",
    "Choices",
    "encode_entity",
    "decode_key",
    "CatalogInfo",
    "CatalogCounts",
    "BundledEdition",
    "BundledStandards",
    "EnumerationNameResolution",
    "EnumerationNameStatus",
    "EntityExplanation",
]
