"""Read-only lookup operations over a projected SISO-REF-010 catalog."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from functools import cached_property
from threading import RLock
from typing import Generic, NamedTuple, Self, TypeVar, cast
from weakref import WeakValueDictionary

from ._paths import normalize_path
from .errors import SisoRef010ValueError
from .models._fields import NAMES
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
from .models.entity import EntityType, create_key
from .models.standard import EntityTypeStandard
from .parsing import EntityTypeXmlParser, PathInput
from .projection import CatalogChild, CatalogData, ChildrenByPrefix, build_catalog_data
from .sources import BUNDLED_STANDARD_SOURCE, BundledStandardSource, StandardSource

__all__ = [
    "BUNDLED_STANDARD_VERSION",
    "BUNDLED_STANDARD_VERSIONS",
    "QualifiedLabels",
    "ReferenceCatalog",
    "SearchPath",
]


BUNDLED_STANDARD_VERSIONS = BUNDLED_STANDARD_SOURCE.versions
BUNDLED_STANDARD_VERSION = max(BUNDLED_STANDARD_VERSIONS)


_BUNDLED_CATALOG_DATA_CACHE: WeakValueDictionary[int, CatalogData] = WeakValueDictionary()
_BUNDLED_CATALOG_DATA_CACHE_LOCK = RLock()


def _bundled_catalog_data(version: int) -> CatalogData:
    """Share projections while API instances reference them, without pinning old editions."""
    with _BUNDLED_CATALOG_DATA_CACHE_LOCK:
        cached = _BUNDLED_CATALOG_DATA_CACHE.get(version)
        if cached is not None:
            return cached
        standard = EntityTypeXmlParser.from_bytes(BUNDLED_STANDARD_SOURCE.read_xml(version))
        data = build_catalog_data(standard)
        _BUNDLED_CATALOG_DATA_CACHE[version] = data
        return data


def _children_for(
    children_by_prefix: ChildrenByPrefix,
    parents: tuple[EntityFieldCode, ...],
) -> dict[EntityFieldCode, str]:
    """Return unambiguous children after applying source-ordered country overlay."""
    rows = _choice_rows_for(children_by_prefix, parents)
    grouped: dict[EntityFieldCode, list[str]] = {}
    for row in rows:
        grouped.setdefault(row.value, []).append(row.description)
    for value, descriptions in grouped.items():
        if len(descriptions) > 1:
            raise _ambiguous_choice_error(parents, value, tuple(descriptions))
    return {value: descriptions[0] for value, descriptions in grouped.items()}


def _choice_rows_for(
    children_by_prefix: ChildrenByPrefix,
    parents: tuple[EntityFieldCode, ...],
) -> tuple[CatalogChild, ...]:
    """Overlay country scopes in source order, retaining winner-scope duplicates."""
    specific_rows = children_by_prefix.get(parents, ())
    if parents[2] == 0:
        return specific_rows

    generic = (*parents[:2], CountryCode(0), *parents[3:])
    generic_rows = children_by_prefix.get(generic, ())
    specific_by_value: dict[EntityFieldCode, list[CatalogChild]] = {}
    generic_by_value: dict[EntityFieldCode, list[CatalogChild]] = {}
    for row in specific_rows:
        specific_by_value.setdefault(row.value, []).append(row)
    for row in generic_rows:
        generic_by_value.setdefault(row.value, []).append(row)

    rows: list[CatalogChild] = []
    for value in specific_by_value.keys() | generic_by_value.keys():
        specific = specific_by_value.get(value, ())
        generic = generic_by_value.get(value, ())
        if specific and generic:
            rows.extend(specific if specific[-1].source_order > generic[-1].source_order else generic)
        else:
            rows.extend(specific or generic)
    rows.sort(key=lambda row: row.source_order)
    return tuple(rows)


def _ambiguous_choice_error(
    parents: Iterable[EntityFieldCode],
    value: EntityFieldCode,
    descriptions: tuple[str, ...],
) -> SisoRef010ValueError:
    return SisoRef010ValueError(
        f"Entity choice {value} has multiple source descriptions",
        code="ambiguous_entity_choice",
        context={
            "parents": tuple(int(parent) for parent in parents),
            "value": int(value),
            "candidate_descriptions": descriptions,
        },
    )


_Code = TypeVar("_Code")


@dataclass(frozen=True, slots=True, kw_only=True)
class _CodeLabel(Generic[_Code]):
    code: _Code
    description: str


def _duplicate_descriptions(rows: Iterable[_CodeLabel[_Code]]) -> dict[_Code, tuple[str, ...]]:
    grouped: dict[_Code, list[str]] = {}
    for row in rows:
        grouped.setdefault(row.code, []).append(row.description)
    return {code: tuple(labels) for code, labels in grouped.items() if len(labels) > 1}


def _raise_ambiguous_enumeration_name(label: str, key: object, descriptions: tuple[str, ...]) -> None:
    raise SisoRef010ValueError(
        f"{label} code {key} has multiple source descriptions",
        code="ambiguous_enumeration_name",
        context={"code": key, "candidate_descriptions": descriptions},
    )


def _child_description_for(
    children_by_prefix: ChildrenByPrefix,
    parents: tuple[EntityFieldCode, ...],
    value: EntityFieldCode,
) -> str | None:
    """Look up one child without failing on ambiguity in a different code."""
    # Compare the last source positions only for this code, just as the full
    # choices overlay does. A duplicate in a different code has no bearing here.
    selected = [row for row in children_by_prefix.get(parents, ()) if row.value == value]
    if parents[2]:
        generic = (*parents[:2], CountryCode(0), *parents[3:])
        fallback = [row for row in children_by_prefix.get(generic, ()) if row.value == value]
        if fallback and (not selected or fallback[-1].source_order > selected[-1].source_order):
            selected = fallback
    if len(selected) > 1:
        raise _ambiguous_choice_error(parents, value, tuple(row.description for row in selected))
    return selected[0].description if selected else None


def _description_for(data: CatalogData, entity: EntityType) -> str:
    fields = entity.as_tuple()
    for depth in range(len(fields), 3, -1):
        parents = fields[: depth - 1]
        value = fields[depth - 1]
        try:
            description = _child_description_for(data.children_by_prefix, parents, value)
        except SisoRef010ValueError as error:
            if error.code != "ambiguous_entity_choice":
                raise
            raise SisoRef010ValueError(
                "Entity code matches multiple source descriptions. Inspect with resolve_entity().",
                code="ambiguous_entity_description",
                context={
                    "entity_key": int(entity.to_key(signed=False)),
                    **(error.context or {}),
                },
            ) from error
        if description is not None:
            return description
    return "-"


class QualifiedLabels(NamedTuple):
    """Historical qualified text and the display text that distinguishes unspecified zeros."""

    legacy: str
    display: str


class SearchPath(NamedTuple):
    """Deepest source depth and all labels at that depth for one packed key."""

    depth: int
    labels: tuple[str, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class _SourceLabel:
    depth: int
    description: str


def _search_descriptions(
    data: CatalogData,
    query: str,
) -> dict[EntityKey, SearchPath]:
    normalized = query.casefold()
    source_rows_by_key: dict[EntityKey, list[_SourceLabel]] = {}
    for parents, rows in data.children_by_prefix.items():
        for row in rows:
            fields = (*parents, row.value)
            padded = (*fields, *((0,) * (7 - len(fields))))
            key = create_key(
                kind=KindCode(padded[0]),
                domain=DomainCode(padded[1]),
                country=CountryCode(padded[2]),
                category=CategoryCode(padded[3]),
                subcategory=SubcategoryCode(padded[4]),
                specific=SpecificCode(padded[5]),
                extra=ExtraCode(padded[6]),
                signed=False,
            )
            source_rows_by_key.setdefault(key, []).append(
                _SourceLabel(depth=len(fields), description=row.description)
            )

    results: dict[EntityKey, SearchPath] = {}
    for key, source_rows in source_rows_by_key.items():
        if any(normalized in row.description.casefold() for row in source_rows):
            deepest = max(row.depth for row in source_rows)
            labels = tuple(row.description for row in source_rows if row.depth == deepest)
            results[key] = SearchPath(depth=deepest, labels=labels)
    return results


class ReferenceCatalog:
    """Look up labels and choices in an indexed edition.

    A name lookup can raise SisoRef010ValueError when a code has multiple
    source labels. Use the choice rows to inspect all candidates.
    """

    def __init__(self, standard: EntityTypeStandard | None = None) -> None:
        """Index a parsed standard or start with an empty catalog."""
        self._data = build_catalog_data(standard)
        self._children_cache: dict[tuple[EntityFieldCode, ...], dict[EntityFieldCode, str]] = {}

    @classmethod
    def bundled(cls, version: int | None = None) -> Self:
        """Load the selected bundled edition, defaulting to the latest available."""
        if version is None:
            versions = BUNDLED_STANDARD_SOURCE.versions
            if not versions:
                raise SisoRef010ValueError(
                    "No bundled SISO-REF-010 editions are available",
                    code="no_bundled_editions",
                    context={},
                )
            version = max(versions)
        return cls.from_source(BUNDLED_STANDARD_SOURCE, version)

    @classmethod
    def from_source(cls, source: StandardSource, version: int) -> Self:
        """Retrieve and parse one edition from a versioned standard source."""
        available = source.versions
        if type(version) is not int or version not in available:
            bundled = isinstance(source, BundledStandardSource)
            raise SisoRef010ValueError(
                f"SISO-REF-010 version {version!r} is unavailable from this source",
                code="unavailable_bundled_version" if bundled else "unavailable_source_version",
                context={"version": version, "available": available},
            )
        # Only the base catalog can safely skip __init__ when reusing a projection.
        if cls is ReferenceCatalog and type(source) is BundledStandardSource:
            return cls._from_data(_bundled_catalog_data(version))
        xml = source.read_xml(version)
        standard = EntityTypeXmlParser.from_bytes(xml)
        return cls(standard)

    @classmethod
    def _from_data(cls, data: CatalogData) -> Self:
        """Create a catalog with shared immutable data and per-instance caches."""
        catalog = cls.__new__(cls)
        catalog._data = data
        catalog._children_cache = {}
        return catalog

    @classmethod
    def from_xml(cls, path: PathInput) -> Self:
        """Read a local XML file and index its entity and enumeration records."""
        source = normalize_path(path)
        return cls(EntityTypeXmlParser.from_file(source))

    @property
    def data(self) -> CatalogData:
        """Return the immutable source and index projection used by this catalog."""
        return self._data

    @property
    def standard(self) -> EntityTypeStandard | None:
        """Parsed standard retained as the source for the lookup projection."""
        return self._data.standard

    def initialize(self, standard: EntityTypeStandard) -> None:
        """Replace the projection atomically after successfully building new data."""
        updated = build_catalog_data(standard)
        self._data = updated
        self._children_cache.clear()
        for name in ("_ambiguous_country_names", "_ambiguous_kind_names", "_ambiguous_domain_names"):
            self.__dict__.pop(name, None)

    @property
    def country_count(self) -> int:
        """Number of distinct country codes."""
        return len(self._data.countries)

    @property
    def kind_count(self) -> int:
        """Number of distinct entity kinds."""
        return len(self._data.kinds)

    @property
    def domain_count(self) -> int:
        """Number of distinct kind and domain pairs."""
        return len(self._data.domains)

    @property
    def category_count(self) -> int:
        """Number of distinct category keys."""
        return len(self._data.categories)

    @property
    def subcategory_count(self) -> int:
        """Number of distinct indexed keys below the category level."""
        return len(self._data.subcategories)

    def get_all_countries(self) -> dict[CountryCode, str]:
        """Return country names when every numeric code has one source description."""
        duplicates = self._ambiguous_country_names
        if duplicates:
            code, descriptions = next(iter(duplicates.items()))
            raise SisoRef010ValueError(
                f"Country code {code} has multiple source descriptions",
                code="ambiguous_country_name",
                context={"country": int(code), "candidate_descriptions": descriptions},
            )
        return dict(self._data.countries)

    def get_country_choices(self) -> tuple[CatalogChild, ...]:
        """Return all country source rows, including duplicate-code candidates."""
        return self._data.country_rows

    def get_kind_choices(self) -> tuple[CatalogChild, ...]:
        """Return entity-kind source rows, preserving duplicate codes."""
        return self._data.kind_rows

    def get_domain_choices(self, kind: KindCode) -> tuple[CatalogChild, ...]:
        """Return domain source rows applicable to one kind, preserving duplicates."""
        return tuple(row.choice for row in self._data.domain_rows if row.kind == kind)

    @cached_property
    def _ambiguous_country_names(self) -> dict[CountryCode, tuple[str, ...]]:
        return _duplicate_descriptions(
            _CodeLabel(code=cast(CountryCode, row.value), description=row.description)
            for row in self._data.country_rows
        )

    @cached_property
    def _ambiguous_kind_names(self) -> dict[KindCode, tuple[str, ...]]:
        return _duplicate_descriptions(
            _CodeLabel(code=cast(KindCode, row.value), description=row.description)
            for row in self._data.kind_rows
        )

    @cached_property
    def _ambiguous_domain_names(self) -> dict[tuple[KindCode, DomainCode], tuple[str, ...]]:
        return _duplicate_descriptions(
            _CodeLabel(
                code=(row.kind, cast(DomainCode, row.choice.value)), description=row.choice.description
            )
            for row in self._data.domain_rows
        )

    def get_all_domains(self) -> dict[tuple[KindCode, DomainCode], str]:
        """Return each domain with its kind, preserving kind-specific code spaces."""
        if self._ambiguous_domain_names:
            _raise_ambiguous_enumeration_name("Domain", *next(iter(self._ambiguous_domain_names.items())))
        return dict(self._data.domains)

    def get_all_kinds(self) -> dict[KindCode, str]:
        """Return a copy of the catalog's kind-to-label mapping."""
        if self._ambiguous_kind_names:
            _raise_ambiguous_enumeration_name("Entity kind", *next(iter(self._ambiguous_kind_names.items())))
        return dict(self._data.kinds)

    def _check_domains(self, kind: KindCode) -> None:
        for (parent, domain), labels in self._ambiguous_domain_names.items():
            if parent == kind:
                _raise_ambiguous_enumeration_name("Domain", domain, labels)

    def get_all_domains_of(self, kind: KindCode) -> dict[DomainCode, str]:
        """List domain labels applicable to this kind."""
        self._check_domains(kind)
        return {
            domain: text for (parent_kind, domain), text in self._data.domains.items() if parent_kind == kind
        }

    def _children(self, parents: tuple[EntityFieldCode, ...]) -> dict[EntityFieldCode, str]:
        if parents not in self._children_cache:
            children = _children_for(self._data.children_by_prefix, parents)
            if parents not in self._data.children_by_prefix:
                return children
            self._children_cache[parents] = children
        return dict(self._children_cache[parents])

    def get_choice_rows(self, parents: Iterable[EntityFieldCode]) -> tuple[CatalogChild, ...]:
        """List children of a kind, domain and country, retaining duplicate codes.

        Include further parent fields in hierarchy order to browse deeper levels.
        """
        return _choice_rows_for(self._data.children_by_prefix, tuple(parents))

    def get_all_categories_of(self, entity: EntityType) -> dict[CategoryCode, str]:
        """List categories for the entity's kind, domain and country."""
        return cast(dict[CategoryCode, str], self._children(entity.as_tuple()[:3]))

    def get_all_subcategories_of(self, entity: EntityType) -> dict[SubcategoryCode, str]:
        """List subcategories under this entity's category."""
        return cast(dict[SubcategoryCode, str], self._children(entity.as_tuple()[:4]))

    def get_all_specifics_of(self, entity: EntityType) -> dict[SpecificCode, str]:
        """List specific variants under this subcategory."""
        return cast(dict[SpecificCode, str], self._children(entity.as_tuple()[:5]))

    def get_all_extras_of(self, entity: EntityType) -> dict[ExtraCode, str]:
        """List extra codes under this specific variant."""
        return cast(dict[ExtraCode, str], self._children(entity.as_tuple()[:6]))

    def get_country_name(self, country: CountryCode) -> str:
        """Return the country label or an unknown label including the requested code."""
        ambiguous = self._ambiguous_country_names.get(country)
        if ambiguous is not None:
            raise SisoRef010ValueError(
                f"Country code {country} has multiple source descriptions",
                code="ambiguous_country_name",
                context={"country": int(country), "candidate_descriptions": ambiguous},
            )
        return self._data.countries.get(country) or f"Unknown country {country}"

    def get_kind_name(self, kind: KindCode) -> str:
        """Return the kind label or an unknown label including the requested code."""
        labels = self._ambiguous_kind_names.get(kind)
        if labels is not None:
            _raise_ambiguous_enumeration_name("Entity kind", kind, labels)
        return self._data.kinds.get(kind) or f"Unknown kind {kind}"

    def get_domain_name(self, entity: EntityType) -> str:
        """Look up the domain for this kind or return an unknown label."""
        self._check_domains(entity.kind)
        return self._data.domains.get((entity.kind, entity.domain)) or f"Unknown domain {entity.domain}"

    def get_category_name(self, entity: EntityType) -> str:
        """Look up the category under the entity's country or return an unknown label."""
        return (
            _child_description_for(self._data.children_by_prefix, entity.as_tuple()[:3], entity.category)
            or f"Unknown category {entity.category}"
        )

    def get_subcategory_name(self, entity: EntityType) -> str:
        """Look up the subcategory within its category or return an unknown label."""
        return (
            _child_description_for(self._data.children_by_prefix, entity.as_tuple()[:4], entity.subcategory)
            or f"Unknown subcategory {entity.subcategory}"
        )

    def get_specific_name(self, entity: EntityType) -> str:
        """Look up the specific variant or return an unknown label."""
        return (
            _child_description_for(self._data.children_by_prefix, entity.as_tuple()[:5], entity.specific)
            or f"Unknown specific {entity.specific}"
        )

    def get_extra_name(self, entity: EntityType) -> str:
        """Look up the final discriminator or return an unknown label."""
        return (
            _child_description_for(self._data.children_by_prefix, entity.as_tuple()[:6], entity.extra)
            or f"Unknown extra {entity.extra}"
        )

    def qualified_labels(self, entity: EntityType) -> QualifiedLabels:
        """Return the historical qualified label and a zero-aware display label."""
        fields = entity.as_tuple()
        legacy: list[str] = []
        display: list[str] = []
        for index, name in enumerate(NAMES[3:], start=3):
            value = fields[index]
            label = _child_description_for(self._data.children_by_prefix, fields[:index], value)
            original = label or f"Unknown {name} {value}"
            # Explicit source labels win, including rows whose code is zero.
            shown = f"Unspecified {name}" if label is None and value == 0 else original
            if not legacy or original != legacy[-1]:
                legacy.append(original)
            if not display or shown != display[-1]:
                display.append(shown)
        return QualifiedLabels(legacy=" / ".join(legacy), display=" / ".join(display))

    def get_description_of(self, entity: EntityType, fully_qualified: bool = False) -> str:
        """Return the most specific label or the qualified hierarchy when requested."""
        if not fully_qualified:
            return _description_for(self._data, entity)
        return self.qualified_labels(entity).legacy

    def search_paths(self, query: str) -> dict[EntityKey, SearchPath]:
        """Return the source depth and labels for each effective search result."""
        return _search_descriptions(self._data, query)

    def search_keys(self, query: str) -> dict[EntityKey, tuple[str, ...]]:
        """Return effective labels by unsigned packed key, preserving source order and duplicates."""
        return {key: match.labels for key, match in self.search_paths(query).items()}

    def search_descriptions(self, query: str) -> dict[str, tuple[str, ...]]:
        """Search all hierarchy levels, returning deepest labels and their duplicate candidates."""
        return {str(EntityType.from_key(key)): labels for key, labels in self.search_keys(query).items()}

    def search_description(self, query: str) -> dict[str, str]:
        """Search descriptions, raising rather than selecting an ambiguous label."""
        matches = self.search_descriptions(query)
        for entity, labels in matches.items():
            if len(labels) > 1:
                raise SisoRef010ValueError(
                    f"Entity code {entity} matches multiple source descriptions",
                    code="ambiguous_entity_description",
                    context={"entity": entity, "candidate_descriptions": labels},
                )
        return {entity: labels[0] for entity, labels in matches.items()}
