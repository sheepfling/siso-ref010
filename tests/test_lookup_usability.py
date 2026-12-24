"""Exercise public workflows without formatting DIS fields as dotted strings."""

from collections.abc import Iterator
from typing import Final, Literal, cast

import pytest

from siso_ref010 import (
    EntityType,
    EntityTypePrefix,
    SisoRef010API,
    SisoRef010TypeError,
    SisoRef010ValueError,
    encode_entity,
)
from siso_ref010.api import EntityInput, EntityLookupError
from siso_ref010.catalog import ReferenceCatalog
from siso_ref010.parsing import EntityTypeXmlParser

_TROMP: Final[tuple[int, ...]] = (1, 3, 153, 6, 4, 2, 0)


@pytest.fixture(scope="module")
def api() -> SisoRef010API:
    return SisoRef010API.bundled(37)


def test_named_lookup_and_typed_results(api: SisoRef010API) -> None:
    details = api.describe_fields(
        kind=1, domain=3, country=153, category=6, subcategory=4, specific=2, extra=0
    )
    assert details == api.describe(_TROMP)
    assert details == api.describe(list(_TROMP))
    with pytest.raises(SisoRef010TypeError):
        api.describe(bytes(_TROMP))
    assert details.display_description.endswith("F803 Tromp / Unspecified extra")
    assert details.qualified_description.endswith("F803 Tromp / Unknown extra 0")
    resolution = api.resolve_entity(details.entity)
    assert resolution.entity == details.entity
    assert resolution.code == "1.3.153.6.4.2.0"
    assert "entity" not in resolution.model_dump()
    assert api.describe(resolution.entity) == details
    explanation = api.explain_entity(resolution.entity)
    assert explanation.entity == resolution.code
    assert explanation.typed_entity == details.entity
    assert api.describe(EntityTypePrefix.from_values(_TROMP)) == details
    assert api.inspector.entity_path(details.entity) == api.inspector.entity_path(_TROMP)
    assert api.inspector.resolve_entity(details.entity) == resolution
    unknown = api.resolve_entity((*_TROMP[:-1], 255))
    assert unknown.entity == EntityType(*_TROMP[:-1], 255)
    assert api.describe(unknown.entity).display_description.endswith("Unknown extra 255")


def test_prefix_stays_a_prefix(api: SisoRef010API) -> None:
    prefix = api.resolve_fields(kind=1, domain=3, country=153)
    assert prefix.entity == EntityTypePrefix.from_values((1, 3, 153))
    assert api.resolve_entity(prefix.entity) == prefix
    assert api.resolve_entity(list(_TROMP[:3])) == prefix
    assert api.choices("categories", prefix.entity) == api.choices("categories", "1.3.153")
    assert api.choices("categories", list(_TROMP[:3])) == api.children(prefix.entity)
    with pytest.raises(SisoRef010TypeError):
        api.choices("categories", bytes(_TROMP[:3]))
    with pytest.raises(SisoRef010ValueError, match="resolve_entity"):
        encode_entity(prefix.entity)
    with pytest.raises(ValueError, match="query_entities"):
        api.resolve_fields(kind=1, country=153)
    with pytest.raises(SisoRef010ValueError, match="kinds"):
        api.resolve_entity(EntityTypePrefix())
    with pytest.raises(SisoRef010ValueError, match="categories"):
        api.choices("bad")
    with pytest.raises(SisoRef010ValueError, match=r"categories\(\)"):
        api.choices("categories", (1,))


def test_navigation_is_equivalent_to_generic_choices(api: SisoRef010API) -> None:
    assert api.countries() == api.choices("countries")
    assert api.kinds() == api.choices("kinds")
    assert api.domains(kind=1) == api.choices("domains", (1,))
    assert api.categories(kind=1, domain=3, country=153) == api.choices("categories", _TROMP[:3])
    assert api.subcategories(1, 3, 153, 6) == api.choices("subcategories", _TROMP[:4])
    assert api.specifics(1, 3, 153, 6, 4) == api.choices("specifics", _TROMP[:5])
    assert api.extras(1, 3, 153, 6, 4, 2) == api.choices("extras", _TROMP[:6])


def test_discover_before_resolving(api: SisoRef010API) -> None:
    table = next(row for row in api.enumeration_tables("pdu type") if row.name == "DIS-PDU Type")
    assert table.uid == 4
    assert table in api.enumeration_tables()
    rows = api.enumeration_rows(table.uid, value=1)
    assert rows and rows == api.resolve_enumeration_value(table.uid, 1).matches
    assert rows[0].entity is None


def test_kind_alias_and_query_result_reuse(api: SisoRef010API) -> None:
    page = api.query_entities(kind=1, country=153, text="F803 Tromp")
    assert page == api.query_entities(entity_kind=1, country=153, text="F803 Tromp")
    assert page.kind == page.entity_kind == 1
    assert "kind" not in page.model_dump()
    path = page.values[0].entity
    assert isinstance(path, EntityTypePrefix)
    assert path.values == _TROMP[:-1]
    assert api.resolve_entity(path).not_supplied_components == ("extra",)
    with pytest.raises(SisoRef010ValueError, match="either kind"):
        api.query_entities(kind=1, entity_kind=1)
    with pytest.raises(SisoRef010ValueError, match="kind must"):
        api.query_entities(kind=False)


def test_wildcards_leave_gaps_without_padding_source_rows(api: SisoRef010API) -> None:
    named = api.query_entities(kind=1, country=153, text="Tromp")
    assert [row.description for row in named.values] == ["Tromp Class", "F803 Tromp"]
    assert named == api.query_entities((1, None, 153), text="Tromp")
    assert named == api.query_entities("1.*.153", text="Tromp")
    assert named == api.query_entities(pattern="1.*.153.*.*.*.*", text="Tromp")
    assert named.domain is None and named.extra is None
    assert api.query_entities("1.*.153.*.*.*.0", text="Tromp").total == 0
    assert api.query_entities("*", limit=2) == api.query_entities(limit=2)
    assert api.query_entities("*.2.*.*.*.*.4", text="F-16C Block").values[0].entity == EntityType(
        1, 2, 225, 1, 3, 3, 4
    )


def test_wildcard_prefix_includes_the_parent_and_explicit_zero_is_distinct(api: SisoRef010API) -> None:
    parent = EntityTypePrefix.from_values((1, 2, 225, 1, 3, 3))
    page = api.query_entities("1.2.225.1.3.3.*")
    assert page == api.query_entities(parent) == api.query_entities(parent.values)
    assert page.total == 5 and page.values[0].entity == parent
    assert len(api.children(parent).items) == 4
    assert api.query_entities(parent.to_entity()).total == 0
    assert api.query_entities("1.2.225.1.3.3.0") == api.query_entities(parent.to_entity())


@pytest.mark.parametrize("pattern", ["", "1..153", "1.2*", "*.-1", "1.+2", "1.２", "1.2.3.4.5.6.7.*", ()])
def test_bad_patterns_do_not_turn_into_broader_queries(
    api: SisoRef010API, pattern: str | tuple[int, ...]
) -> None:
    with pytest.raises(SisoRef010ValueError) as exc:
        api.query_entities(pattern)
    assert exc.value.code == "invalid_entity_pattern"


def test_pattern_boundaries(api: SisoRef010API) -> None:
    with pytest.raises(SisoRef010ValueError) as exc:
        api.query_entities("1.*.65536")
    assert exc.value.code == "invalid_entity_query_field"
    assert exc.value.context["field"] == "country"
    with pytest.raises(SisoRef010ValueError, match="domain"):
        api.query_entities([None, True])
    with pytest.raises(SisoRef010TypeError):
        api.query_entities(b"123")
    with pytest.raises(SisoRef010ValueError, match="pattern"):
        api.query_entities("1.*", country=0)
    with pytest.raises(SisoRef010ValueError, match="query_entities"):
        api.describe("1.*.153")


def test_batch_order_errors_and_duplicates(api: SisoRef010API) -> None:
    details = api.describe(_TROMP)
    assert api.describe_many([]) == ()
    assert api.describe_many(iter([_TROMP, _TROMP])) == (details, details)
    inputs: list[EntityInput] = [_TROMP, "bad", (1, 2), details.entity, (1, 3, 65536, 0, 0, 0, 0)]
    with pytest.raises(SisoRef010ValueError) as error:
        api.describe_many(inputs)
    assert error.value.code == "invalid_entity_string"
    assert error.value.context["index"] == 1
    original = error.value.__cause__
    assert isinstance(original, SisoRef010ValueError)
    assert "index" not in original.context
    assert error.value.code == original.code
    results = api.describe_many(iter(inputs), errors="collect")
    assert results[0] == results[3] == details
    assert [(item.index, item.code) for item in results if isinstance(item, EntityLookupError)] == [
        (1, "invalid_entity_string"),
        (2, "invalid_entity_length"),
        (4, "field_out_of_range"),
    ]
    with pytest.raises(SisoRef010TypeError, match="iterable"):
        api.describe_many("1.3.153.6.4.2.0")
    with pytest.raises(SisoRef010ValueError, match="collect"):
        api.describe_many([], errors=cast(Literal["raise"], "ignore"))

    def broken_source() -> Iterator[EntityInput]:
        yield _TROMP
        raise RuntimeError("source failed")

    with pytest.raises(RuntimeError, match="source failed"):
        api.describe_many(broken_source(), errors="collect")


def test_concrete_zero_and_ambiguous_batch_item() -> None:
    data = EntityTypeXmlParser.from_string(
        '<ebv><cet><entity kind="1" domain="1" country="1">'
        '<category value="0" description="Explicit zero"/>'
        '<category value="2" description="A"/><category value="2" description="B"/>'
        "</entity></cet></ebv>"
    )
    api = SisoRef010API(ReferenceCatalog(data))
    zero = (1, 1, 1, 0, 0, 0, 0)
    assert api.describe(zero).display_description == (
        "Explicit zero / Unspecified subcategory / Unspecified specific / Unspecified extra"
    )
    results = api.describe_many([(1, 1, 1, 2, 0, 0, 0), zero], errors="collect")
    assert isinstance(results[0], EntityLookupError)
    assert results[0].code == "ambiguous_entity_description"
    assert "resolve_entity" in results[0].message
    assert results[1] == api.describe(zero)


def test_search_does_not_format_or_parse_codes(api: SisoRef010API, monkeypatch: pytest.MonkeyPatch) -> None:
    def unexpected(*args: object) -> None:
        pytest.fail("search must preserve packed keys until creating the selected typed results")

    monkeypatch.setattr(EntityType, "from_string", unexpected)
    monkeypatch.setattr(EntityType, "__str__", unexpected)
    result = api.search("F803 Tromp")
    assert result.total == 1
    assert result.hits[0].entity == EntityType(*_TROMP)
