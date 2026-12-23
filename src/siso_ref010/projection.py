"""Pure transformations from the parsed standard to lookup data."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import NamedTuple, TypeAlias

from ._references import referenced_tables
from .errors import SisoRef010ValueError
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
from .models.entity import create_key
from .models.standard import (
    EntityTypeStandard,
    EnumerationTableIndex,
    ReferenceEntry,
)

__all__ = [
    "CatalogChild",
    "CatalogData",
    "ChildrenByPrefix",
    "DomainRow",
    "build_catalog_data",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class _CatalogRow:
    """One expanded hierarchy entry and the entity fields that contain it."""

    parents: tuple[int, ...]
    value: int
    description: str


@dataclass(frozen=True, slots=True)
class CatalogChild:
    """A selectable child value and its source order beneath one entity prefix."""

    value: EntityFieldCode
    description: str
    source_order: int


class DomainRow(NamedTuple):
    """A domain choice and the entity kind to which it applies."""

    kind: KindCode
    choice: CatalogChild


ChildrenByPrefix: TypeAlias = Mapping[tuple[EntityFieldCode, ...], tuple[CatalogChild, ...]]


@dataclass(frozen=True, slots=True, weakref_slot=True)
class CatalogData:
    """Immutable lookup projection derived from one parsed SISO standard."""

    standard: EntityTypeStandard | None
    countries: Mapping[CountryCode, str]
    country_rows: tuple[CatalogChild, ...]
    domains: Mapping[tuple[KindCode, DomainCode], str]
    domain_rows: tuple[DomainRow, ...]
    kinds: Mapping[KindCode, str]
    kind_rows: tuple[CatalogChild, ...]
    categories: Mapping[EntityKey, str]
    subcategories: Mapping[EntityKey, str]
    ambiguous_categories: Mapping[EntityKey, tuple[str, ...]]
    ambiguous_subcategories: Mapping[EntityKey, tuple[str, ...]]
    children_by_prefix: ChildrenByPrefix


def _field_values(expression: str) -> list[KindCode]:
    values: list[KindCode] = []
    for part in expression.split(","):
        part = part.strip()
        if not part:
            continue
        bounds: list[int] = []
        for bound in part.split("-"):
            bound = bound.strip()
            if bound.upper() == "X":
                bounds.append(0)
            elif re.fullmatch(r"[0-9]+", bound):
                bounds.append(int(bound))
            else:
                raise SisoRef010ValueError(
                    f"Unsupported SISO applicability value: {bound!r}",
                    code="unsupported_applicability_value",
                    context={"value": bound},
                )
        if len(bounds) == 1:
            values.append(KindCode(bounds[0]))
            continue
        if len(bounds) != 2:
            raise SisoRef010ValueError(
                f"Invalid SISO applicability range: {part!r}",
                code="invalid_applicability_range",
                context={"range": part, "bounds": tuple(bounds)},
            )
        minimum, maximum = bounds
        if minimum > maximum:
            raise SisoRef010ValueError(
                f"Invalid SISO applicability range: {part!r}",
                code="invalid_applicability_range",
                context={"range": part, "minimum": minimum, "maximum": maximum},
            )
        values.extend(KindCode(value) for value in range(minimum, maximum + 1))
    return values


def _applicability_values(value: str | None, field_index: int) -> tuple[KindCode, ...]:
    if not value:
        return ()
    result: list[KindCode] = []
    for expression in value.split(";"):
        fields = expression.strip().split(".")
        if field_index >= len(fields):
            if field_index != 0 or len(fields) != 1:
                continue
            field = fields[0]
        else:
            field = fields[field_index]
        result.extend(_field_values(field))
    return tuple(dict.fromkeys(result))


def _entry_values(entry: ReferenceEntry) -> Iterable[int]:
    if entry.value is not None:
        return (entry.value,)
    if entry.value_min is not None and entry.value_max is not None:
        return range(entry.value_min, entry.value_max + 1)
    return ()


def _key_for_fields(fields: Sequence[int]) -> EntityKey:
    return create_key(
        kind=KindCode(fields[0]),
        domain=DomainCode(fields[1]),
        country=CountryCode(fields[2]),
        category=CategoryCode(fields[3]),
        subcategory=SubcategoryCode(fields[4]),
        specific=SpecificCode(fields[5]),
        extra=ExtraCode(fields[6]),
    )


def _prefix_codes(values: Iterable[int]) -> tuple[EntityFieldCode, ...]:
    constructors = (
        KindCode,
        DomainCode,
        CountryCode,
        CategoryCode,
        SubcategoryCode,
        SpecificCode,
        ExtraCode,
    )
    return tuple(constructors[index](value) for index, value in enumerate(values))


def _child_code(parent_count: int, value: int) -> EntityFieldCode:
    match parent_count:
        case 3:
            return CategoryCode(value)
        case 4:
            return SubcategoryCode(value)
        case 5:
            return SpecificCode(value)
        case 6:
            return ExtraCode(value)
        case _:
            raise ValueError(f"unsupported entity hierarchy depth: {parent_count}")


def _walk_entry(
    entry: ReferenceEntry,
    parents: Iterable[int],
    enumerations_by_uid: EnumerationTableIndex,
) -> Iterator[_CatalogRow]:
    # Each expanded row needs the same stable prefix, even for a one-shot input.
    parents = tuple(parents)
    if entry.tag == "subcategory_xref":
        tables = referenced_tables(entry.source.get("xref"), enumerations_by_uid)
        for table in tables:
            for row in table.entries:
                if row.description is None:
                    continue
                for value in _entry_values(row):
                    yield _CatalogRow(parents=parents, value=value, description=row.description)
                    next_parents = (*parents, value)
                    for child in entry.children:
                        yield from _walk_entry(child, next_parents, enumerations_by_uid)
        return

    if entry.description is None:
        return
    for value in _entry_values(entry):
        yield _CatalogRow(parents=parents, value=value, description=entry.description)
        next_parents = (*parents, value)
        for child in entry.children:
            yield from _walk_entry(child, next_parents, enumerations_by_uid)


@dataclass(slots=True, kw_only=True)
class _EnumerationIndexes:
    countries: dict[CountryCode, str] = field(default_factory=dict[CountryCode, str])
    country_rows: list[CatalogChild] = field(default_factory=list[CatalogChild])
    domains: dict[tuple[KindCode, DomainCode], str] = field(
        default_factory=dict[tuple[KindCode, DomainCode], str]
    )
    domain_rows: list[DomainRow] = field(default_factory=list[DomainRow])
    kinds: dict[KindCode, str] = field(default_factory=dict[KindCode, str])
    kind_rows: list[CatalogChild] = field(default_factory=list[CatalogChild])


def _build_enumeration_indexes(standard: EntityTypeStandard) -> _EnumerationIndexes:
    indexes = _EnumerationIndexes()
    for table in standard.enumerations:
        if table.name == "Entity Kind":
            for row in table.entries:
                if row.value is not None and row.description is not None:
                    indexes.kinds[KindCode(row.value)] = row.description
                    indexes.kind_rows.append(
                        CatalogChild(KindCode(row.value), row.description, len(indexes.kind_rows))
                    )
            continue
        if table.name == "Country":
            for row in table.entries:
                if row.value is not None and row.description is not None:
                    indexes.countries[CountryCode(row.value)] = row.description
                    indexes.country_rows.append(
                        CatalogChild(CountryCode(row.value), row.description, len(indexes.country_rows))
                    )
            continue
        if table.name.endswith("Domain"):
            parent_kinds = _applicability_values(table.applicability, 0)
            for row in table.entries:
                if row.value is None or row.description is None:
                    continue
                for kind in parent_kinds:
                    indexes.domains[(kind, DomainCode(row.value))] = row.description
                    indexes.domain_rows.append(
                        DomainRow(
                            kind=kind,
                            choice=CatalogChild(
                                DomainCode(row.value), row.description, len(indexes.domain_rows)
                            ),
                        )
                    )
            continue
    return indexes


@dataclass(slots=True, kw_only=True)
class _HierarchyIndexes:
    categories: dict[EntityKey, str] = field(default_factory=dict[EntityKey, str])
    subcategories: dict[EntityKey, str] = field(default_factory=dict[EntityKey, str])
    ambiguous_categories: dict[EntityKey, list[str]] = field(default_factory=dict[EntityKey, list[str]])
    ambiguous_subcategories: dict[EntityKey, list[str]] = field(default_factory=dict[EntityKey, list[str]])
    children_by_prefix: dict[tuple[EntityFieldCode, ...], list[CatalogChild]] = field(
        default_factory=dict[tuple[EntityFieldCode, ...], list[CatalogChild]]
    )


def _build_hierarchy_indexes(standard: EntityTypeStandard) -> _HierarchyIndexes:
    indexes = _HierarchyIndexes()
    enumerations_by_uid = standard.enumeration_uid_index
    rows = (
        row
        for branch in standard.entity_types
        for category in branch.categories
        for row in _walk_entry(category, (branch.kind, branch.domain, branch.country), enumerations_by_uid)
    )

    for ordinal, row in enumerate(rows):
        fields = (*row.parents, row.value)
        padded = (*fields, *((0,) * (7 - len(fields))))
        key = _key_for_fields(padded)
        target = indexes.categories if len(row.parents) == 3 else indexes.subcategories
        ambiguous_target = (
            indexes.ambiguous_categories if len(row.parents) == 3 else indexes.ambiguous_subcategories
        )
        if key in target:
            ambiguous_target.setdefault(key, [target[key]]).append(row.description)
        target[key] = row.description
        prefix = _prefix_codes(row.parents)
        code = _child_code(len(row.parents), row.value)
        indexes.children_by_prefix.setdefault(prefix, []).append(
            CatalogChild(
                value=code,
                description=row.description,
                source_order=ordinal,
            )
        )
    return indexes


def _freeze_children(
    children_by_prefix: Mapping[tuple[EntityFieldCode, ...], Iterable[CatalogChild]],
) -> ChildrenByPrefix:
    return MappingProxyType({parents: tuple(children) for parents, children in children_by_prefix.items()})


def _validated_standard(value: object) -> EntityTypeStandard | None:
    if value is None or isinstance(value, EntityTypeStandard):
        return value
    raise SisoRef010ValueError(
        "catalog data must be parsed from SISO-REF-010 XML",
        code="invalid_catalog_source",
        context={"received_type": type(value).__name__},
    )


def build_catalog_data(standard: EntityTypeStandard | None) -> CatalogData:
    """Project a parsed standard into immutable indexes without mutating the input."""
    standard = _validated_standard(standard)
    if standard is None:
        return CatalogData(
            standard=None,
            countries=MappingProxyType({}),
            country_rows=(),
            domains=MappingProxyType({}),
            domain_rows=(),
            kinds=MappingProxyType({}),
            kind_rows=(),
            categories=MappingProxyType({}),
            subcategories=MappingProxyType({}),
            ambiguous_categories=MappingProxyType({}),
            ambiguous_subcategories=MappingProxyType({}),
            children_by_prefix=MappingProxyType({}),
        )

    enumerations = _build_enumeration_indexes(standard)
    hierarchy = _build_hierarchy_indexes(standard)
    return CatalogData(
        standard=standard,
        countries=MappingProxyType(enumerations.countries),
        country_rows=tuple(enumerations.country_rows),
        domains=MappingProxyType(enumerations.domains),
        domain_rows=tuple(enumerations.domain_rows),
        kinds=MappingProxyType(enumerations.kinds),
        kind_rows=tuple(enumerations.kind_rows),
        categories=MappingProxyType(hierarchy.categories),
        subcategories=MappingProxyType(hierarchy.subcategories),
        ambiguous_categories=MappingProxyType(
            {key: tuple(labels) for key, labels in hierarchy.ambiguous_categories.items()}
        ),
        ambiguous_subcategories=MappingProxyType(
            {key: tuple(labels) for key, labels in hierarchy.ambiguous_subcategories.items()}
        ),
        children_by_prefix=_freeze_children(hierarchy.children_by_prefix),
    )
