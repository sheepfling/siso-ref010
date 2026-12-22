"""Public application API used by both Python consumers and the command line.

This module provides discoverable operations and immutable typed results with
JSON-safe views. Use `ReferenceCatalog` and `EntityTypeXmlParser` for lower-level access.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from datetime import date as Date
from enum import StrEnum
from types import MappingProxyType
from typing import Final, cast

from pydantic import BaseModel, ConfigDict, Field, computed_field

from ._entity_inputs import complete_entity, numeric_prefix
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
)
from .models.codes import EntityFieldCode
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


def encode_entity(entity: EntityType | tuple[int, ...] | str) -> EntityEncoding:
    """Parse/validate an entity and expose its encoding without loading a catalog."""
    return EntityEncoding(entity=complete_entity(entity))


def decode_key(key: int | str) -> EntityEncoding:
    """Decode a signed/unsigned integer or decimal/0x string; never pass a float."""
    if isinstance(key, str):
        value = key.strip()
        base = 16 if value.lower().lstrip("-+").startswith("0x") else 10
        key = int(value, base)
    return EntityEncoding(entity=EntityType.from_key(key))


class EntityDescription(EntityEncoding):
    description: str
    qualified_description: str
    country_name: str
    kind_name: str
    domain_name: str


class SearchHit(ResultModel):
    entity: EntityType
    description: str | None
    candidate_descriptions: tuple[str, ...] = ()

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
        return _PARENT_COUNTS[self]  # noqa


_PARENT_COUNTS: Final = MappingProxyType(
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


class Choice(ResultModel):
    value: EntityFieldCode
    description: str
    ambiguous: bool = False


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


def _validated_prefix(value: EntityTypePrefix | tuple[int, ...] | None) -> EntityTypePrefix | None:
    if value is None or isinstance(value, EntityTypePrefix):
        return value
    if isinstance(cast(object, value), tuple):
        return numeric_prefix(value)
    raise SisoRef010TypeError(
        "prefix must be an EntityTypePrefix, a field tuple, or None",
        code="invalid_entity_prefix_type",
        context={"received_type": type(value).__name__, "expected": "EntityTypePrefix, tuple or None"},
    )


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
        entity: EntityType | tuple[int, ...] | str,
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
        entity_prefix: tuple[int, ...] | None = None,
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

    def describe(self, entity: EntityType | tuple[int, ...] | str) -> EntityDescription:
        """Describe a complete entity supplied as a model, seven integers in a tuple, or dotted text."""
        item = complete_entity(entity)
        return EntityDescription(
            entity=item,
            description=self._catalog.get_description_of(item),
            qualified_description=self._catalog.get_description_of(item, True),
            country_name=self._catalog.get_country_name(item.country),
            kind_name=self._catalog.get_kind_name(item.kind),
            domain_name=self._catalog.get_domain_name(item),
        )

    def describe_key(self, key: int) -> EntityDescription:
        """Describe a signed or unsigned packed 64-bit Entity Type key."""
        return self.describe(EntityType.from_key(key))

    def describe_bytes(self, value: bytes) -> EntityDescription:
        """Describe the eight bytes of a DIS Entity Type field in network order."""
        return self.describe(EntityType.from_bytes(value))

    def explain_entity(
        self, entity: EntityType | EntityTypePrefix | tuple[int, ...] | str
    ) -> EntityExplanation:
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

    def resolve_entity(
        self, entity: EntityType | EntityTypePrefix | tuple[int, ...] | str
    ) -> EntityResolution:
        """Resolve a code or contiguous prefix with explicit match semantics.

        Tuples and dotted strings accept one through seven fields. Shorter
        inputs are prefixes. An explicit zero counts as a supplied field.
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
        elif isinstance(entity, tuple):
            fields = numeric_prefix(entity).values
        elif isinstance(cast(object, entity), EntityTypePrefix):
            fields = tuple(entity.values)
        else:
            raise SisoRef010TypeError(
                "entity must be an EntityType, EntityTypePrefix, field tuple, or dotted code/prefix string",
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
        filters = (entity_kind, domain, country, category, subcategory, specific, extra)
        maxima = (255, 255, 65535, 255, 255, 255, 255)
        names = ("entity_kind", "domain", "country", "category", "subcategory", "specific", "extra")
        for name, value, maximum in zip(names, filters, maxima, strict=True):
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

    def choices(
        self, collection: Collection | str, prefix: EntityTypePrefix | tuple[int, ...] | None = None
    ) -> Choices:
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
    "BundledStandards",
    "EntityExplanation",
]
