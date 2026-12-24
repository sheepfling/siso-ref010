"""Backend contract and indexed in-memory execution for entity queries."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from fnmatch import fnmatchcase
from typing import Annotated, ClassVar, NamedTuple, Protocol, TypeAlias

from pydantic import BaseModel, ConfigDict, Field, field_serializer

from .inspection import (
    EditionInspector,
    EditionValue,
    _walk_entity_records,  # pyright: ignore[reportPrivateUsage]
)
from .models.standard import EntityTypeStandard, ReferenceEntry

__all__ = [
    "EntityCodeFilter",
    "EntityCodeSelection",
    "EntityFieldFilters",
    "EntityQueryBackend",
    "EntityQueryPage",
    "EntityQueryRequest",
    "EntityTextFilter",
    "MappingEntityQueryBackend",
]


class EntityCodeFilter(BaseModel):
    """A snapshot of the allowed and excluded codes for one hierarchy field.

    A missing inclusion leaves the field open, even on shorter rows. An empty
    inclusion matches nothing. Exclusions apply to the actual source codes.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid", validate_default=True)

    include: Annotated[
        frozenset[int] | None, Field(description="Alternative codes, or null for an open field.")
    ] = None
    exclude: Annotated[frozenset[int], Field(description="Source codes to remove from the selection.")] = (
        frozenset()
    )

    @field_serializer("include", "exclude", when_used="json")
    def _ordered(self, codes: frozenset[int] | None) -> list[int] | None:
        return sorted(codes) if codes is not None else None

    def matches(self, code: int, *, country: bool = False) -> bool:
        """Test an actual code, including generic country zero unless excluded."""
        return code not in self.exclude and (
            self.include is None or code in self.include or (country and code == 0 and bool(self.include))
        )

    def matches_range(self, minimum: int, maximum: int) -> bool:
        """Keep a source range once if any eligible code survives exclusions."""
        if self.include is None:
            return sum(minimum <= code <= maximum for code in self.exclude) < maximum - minimum + 1
        return any(minimum <= code <= maximum and code not in self.exclude for code in self.include)


EntityCodeSelection: TypeAlias = int | EntityCodeFilter | None


class EntityTextFilter(BaseModel):
    """A whole-description glob, optionally combined with a literal substring search."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid", validate_default=True)

    glob: Annotated[str, Field(description="Shell pattern matched against the entire source description.")]
    text: Annotated[str | None, Field(description="Required substring of the searchable source row.")] = None


class EntityFieldFilters(NamedTuple):
    """Optional entity-code filters in DIS hierarchy order."""

    entity_kind: EntityCodeSelection
    domain: EntityCodeSelection
    country: EntityCodeSelection
    category: EntityCodeSelection
    subcategory: EntityCodeSelection
    specific: EntityCodeSelection
    extra: EntityCodeSelection


class EntityQueryRequest(NamedTuple):
    """Backend-neutral entity query fields and page selection."""

    entity_kind: EntityCodeSelection
    domain: EntityCodeSelection
    country: EntityCodeSelection
    category: EntityCodeSelection
    subcategory: EntityCodeSelection
    specific: EntityCodeSelection
    extra: EntityCodeSelection
    text: str | EntityTextFilter | None
    limit: int | None
    offset: int

    @property
    def substring(self) -> str | None:
        """Case-folded substring required in the description, path or codes."""
        text = self.text.text if isinstance(self.text, EntityTextFilter) else self.text
        return text.casefold() if text else None

    @property
    def description_glob(self) -> str | None:
        """Case-folded pattern required on the source description alone."""
        return self.text.glob.casefold() if isinstance(self.text, EntityTextFilter) else None

    @property
    def fields(self) -> EntityFieldFilters:
        """Numeric filters in hierarchy order, independent of text and pagination."""
        return EntityFieldFilters(
            entity_kind=self.entity_kind,
            domain=self.domain,
            country=self.country,
            category=self.category,
            subcategory=self.subcategory,
            specific=self.specific,
            extra=self.extra,
        )


@dataclass(frozen=True, slots=True)
class EntityQueryPage:
    """Total match count and the requested page of source entity records."""

    total: int
    values: tuple[EditionValue, ...]


class EntityQueryBackend(Protocol):
    """Execution boundary for filtering source entity records in one edition."""

    def warmup(self, inspector: EditionInspector) -> int | None:
        """Prepare query indexes and optionally report indexed source-row count."""
        ...

    def query(self, inspector: EditionInspector, request: EntityQueryRequest) -> EntityQueryPage:
        """Return matching source rows in stable source order for the selected edition."""
        ...


@dataclass(frozen=True, slots=True, kw_only=True)
class _RangePosting:
    minimum: int
    maximum: int
    record_id: int


@dataclass(frozen=True, slots=True, kw_only=True)
class _CachedQuery:
    standard: EntityTypeStandard
    request: EntityQueryRequest
    page: EntityQueryPage


def _code_filters(fields: EntityFieldFilters) -> dict[int, EntityCodeFilter]:
    """Normalize the scalar shorthand once per query, outside the row loop."""
    return {
        index: EntityCodeFilter(include=frozenset({field})) if isinstance(field, int) else field
        for index, field in enumerate(fields)
        if field is not None
    }


def _searchable(row: EditionValue | ReferenceEntry, path: tuple[str, ...], codes: tuple[int, ...]) -> str:
    return " ".join(
        (
            row.description or "",
            *path,
            *(str(code) for code in codes),
            *(str(code) for code in (row.value, row.value_min, row.value_max) if code is not None),
        )
    ).casefold()


class MappingEntityQueryBackend:
    """In-memory backend using inverted code-field indexes and source-order IDs."""

    def __init__(self) -> None:
        """Start with an empty index that can be warmed before the first query."""
        self._standard: EntityTypeStandard | None = None
        self._values: tuple[EditionValue, ...] = ()
        self._field_postings: tuple[Mapping[int, frozenset[int]], ...] = ()
        self._ranges_by_depth: tuple[tuple[_RangePosting, ...], ...] = ()
        self._searchable: tuple[str, ...] = ()
        self._last_query: _CachedQuery | None = None

    def _index(self, inspector: EditionInspector) -> int:
        standard = inspector.standard
        if self._standard is standard:
            return len(self._values)

        values = inspector.entity_values()
        postings: list[dict[int, set[int]]] = [{} for _ in range(7)]
        ranges: list[list[_RangePosting]] = [[] for _ in range(7)]
        searchable: list[str] = []
        for record_id, value in enumerate(values):
            codes = value.hierarchy_codes
            for field_index, code in enumerate(codes):
                postings[field_index].setdefault(code, set()).add(record_id)
            if value.value_min is not None and value.value_max is not None:
                range_depth = len(codes)
                if range_depth < len(ranges):
                    ranges[range_depth].append(
                        _RangePosting(minimum=value.value_min, maximum=value.value_max, record_id=record_id)
                    )
            searchable.append(_searchable(value, value.path, codes))

        self._last_query = None
        self._standard = standard
        self._values = values
        self._field_postings = tuple(
            {value: frozenset(ids) for value, ids in field.items()} for field in postings
        )
        self._ranges_by_depth = tuple(tuple(field_ranges) for field_ranges in ranges)
        self._searchable = tuple(searchable)
        return len(values)

    def warmup(self, inspector: EditionInspector) -> int:
        """Build the selected edition's entity rows and field indexes now."""
        return self._index(inspector)

    @staticmethod
    def _scan(inspector: EditionInspector, request: EntityQueryRequest) -> EntityQueryPage:
        """Run a one-off query without paying to build reusable indexes."""
        total = 0
        page_values: list[EditionValue] = []
        fields = _code_filters(request.fields)
        text = request.substring
        glob = request.description_glob
        tables = inspector.standard.enumeration_uid_index
        for branch in inspector.standard.entity_types:
            prefix = (branch.kind, branch.domain, branch.country)
            path = (f"kind {branch.kind}", f"domain {branch.domain}", f"country {branch.country}")
            for entry in branch.categories:
                for record in _walk_entity_records(tables, entry, prefix, path):
                    row = record.entry
                    codes = record.codes
                    for index, selection in fields.items():
                        if index < len(codes):
                            if not selection.matches(codes[index], country=index == 2):
                                break
                        elif index == len(codes) and row.value_min is not None and row.value_max is not None:
                            if not selection.matches_range(row.value_min, row.value_max):
                                break
                        elif selection.include is not None:
                            break
                    else:
                        if glob is not None and not fnmatchcase((row.description or "").casefold(), glob):
                            continue
                        if text is not None and text not in _searchable(row, record.path, codes):
                            continue
                        if total >= request.offset and (
                            request.limit is None or len(page_values) < request.limit
                        ):
                            page_values.append(record.to_value())
                        total += 1
        return EntityQueryPage(total=total, values=tuple(page_values))

    def query(self, inspector: EditionInspector, request: EntityQueryRequest) -> EntityQueryPage:
        """Filter one edition and return a page in source order with its full match count."""
        if self._standard is not inspector.standard:
            cached = self._last_query
            if cached is not None and cached.standard is inspector.standard and cached.request == request:
                return cached.page
            page = self._scan(inspector, request)
            # A bulk export can span the entire edition. Release it with the caller.
            self._last_query = (
                _CachedQuery(standard=inspector.standard, request=request, page=page)
                if request.limit is not None
                else None
            )
            return page
        candidate_ids: set[int] | None = None
        excluded_ids: set[int] = set()
        for index, selection in _code_filters(request.fields).items():
            postings = self._field_postings[index]
            ranges = self._ranges_by_depth[index]
            if selection.include is None:
                # Subtract hits so that shorter rows without this field survive.
                for code in selection.exclude:
                    excluded_ids.update(postings.get(code, ()))
                excluded_ids.update(
                    item.record_id
                    for item in ranges
                    if not selection.matches_range(item.minimum, item.maximum)
                )
                continue
            matches: set[int] = set()
            for code in selection.include:
                if code not in selection.exclude:
                    matches.update(postings.get(code, ()))
            if index == 2 and selection.matches(0, country=True):
                matches.update(postings.get(0, ()))
            matches.update(
                item.record_id for item in ranges if selection.matches_range(item.minimum, item.maximum)
            )
            if candidate_ids is None:
                candidate_ids = matches
            else:
                candidate_ids.intersection_update(matches)
            if not candidate_ids:
                break

        selected_ids = range(len(self._values)) if candidate_ids is None else sorted(candidate_ids)
        text = request.substring
        glob = request.description_glob
        total = 0
        page_values: list[EditionValue] = []
        for record_id in selected_ids:
            if record_id in excluded_ids:
                continue
            if glob is not None and not fnmatchcase(
                (self._values[record_id].description or "").casefold(), glob
            ):
                continue
            if text is not None and text not in self._searchable[record_id]:
                continue
            if total >= request.offset and (request.limit is None or len(page_values) < request.limit):
                page_values.append(self._values[record_id])
            total += 1
        return EntityQueryPage(total=total, values=tuple(page_values))
