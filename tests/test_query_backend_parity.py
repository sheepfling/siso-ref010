from collections.abc import Callable, Mapping
from typing import cast

import pytest

from siso_ref010 import SisoRef010API, SisoRef010TypeError, SisoRef010ValueError
from siso_ref010.api import EntityCodeInput
from siso_ref010.catalog import ReferenceCatalog
from siso_ref010.parsing import EntityTypeXmlParser
from siso_ref010.query_backend import (
    EntityCodeFilter,
    EntityFieldFilters,
    EntityQueryRequest,
    EntityTextFilter,
)


def _dynamic_query(api: SisoRef010API, filters: Mapping[str, int | str]) -> object:
    query = cast(Callable[..., object], api.query_entities)
    return query(**filters)


@pytest.mark.parametrize(
    "values",
    [
        (1, 2, 225, 4, 5, 6, 7),
        (None, 0, None, 0, None, 0, None),
        (None, None, None, None, None, None, None),
    ],
)
def test_query_fields_are_named_and_keep_tuple_behavior(values: tuple[int | None, ...]) -> None:
    request = EntityQueryRequest(*values, text="demo", limit=3, offset=2)
    fields = request.fields

    assert isinstance(fields, EntityFieldFilters)
    assert fields == values
    assert tuple(fields) == values
    assert hash(fields) == hash(values)
    assert (
        fields.entity_kind,
        fields.domain,
        fields.country,
        fields.category,
        fields.subcategory,
        fields.specific,
        fields.extra,
    ) == values
    with pytest.raises(AttributeError):
        attribute = "country"
        setattr(fields, attribute, 153)


def test_cold_and_warmed_queries_match_for_source_records() -> None:
    cold = SisoRef010API.bundled()
    warm = SisoRef010API.bundled()
    warm.warmup()
    cases = [
        {},
        {"country": 153, "text": "Tromp"},
        {"entity_kind": 1, "domain": 1, "country": 153, "category": 6},
        {"subcategory": 1, "offset": 3, "limit": 7},
        {"country": 0, "limit": 0},
        {"text": "KIND 1", "limit": 3},
    ]
    for case in cases:
        assert _dynamic_query(cold, case) == _dynamic_query(warm, case)
        assert _dynamic_query(cold, case) == _dynamic_query(warm, case)


def test_ranges_and_cross_references_match() -> None:
    xml = (
        '<ebv title="fixture" date="2026-01-01">'
        '<enum uid="7" name="table"><enumrow value="8" description="xref"/></enum>'
        '<cet name="Entity Types"><entity kind="1" domain="1" country="0">'
        '<category value="2"><subcategory_range value_min="4" value_max="6" description="range">'
        '<specific value="5" description="child"/></subcategory_range>'
        '<subcategory_xref xref="7"/></category></entity></cet></ebv>'
    )
    standard = EntityTypeXmlParser.from_string(xml)
    cold = SisoRef010API(ReferenceCatalog(standard))
    warm = SisoRef010API(ReferenceCatalog(standard))
    warm.warmup()
    for api in (cold, warm):
        by_country = api.query_entities("1.*.153.*.5")
        assert by_country == api.query_entities(kind=1, country=153, subcategory=5)
        assert [row.description for row in by_country.values] == ["range", "child"]
        assert all(row.hierarchy_codes[2] == 0 for row in by_country.values)
        assert api.query_entities("*.1.*.*.8").values[0].description == "xref"
        assert api.query_entities("*.*.*.*.0").total == 0
        overlap = api.query_entities(country={153, 225}, subcategory=[4, 5, 5, 6, 8], exclude_subcategory=5)
        assert [row.description for row in overlap.values] == ["range", "child", "child", "xref"]
        assert api.query_entities(subcategory=range(4, 7), exclude_subcategory=[4, 5, 6]).total == 0
        assert api.query_entities(exclude_subcategory=range(4, 7)).total == 2
        assert api.query_entities(country=225, exclude_country=0).total == 0
        assert api.query_entities(country=225, exclude_country=153).total == 6
        assert api.query_entities(exclude_subcategory={4, 5}, glob="RANG?").total == 1
        assert api.query_entities(subcategory=4, exclude_subcategory=4, glob="range").total == 0
        assert api.query_entities(country=[], exclude_country=0).total == 0
    for case in (
        {},
        {"country": 153, "subcategory": 5},
        {"subcategory": 8},
        {"text": "xref"},
        {"specific": 5},
    ):
        assert _dynamic_query(cold, case) == _dynamic_query(warm, case)


@pytest.mark.parametrize("warm", [False, True])
def test_filter_combinations_paginate_in_source_order(warm: bool) -> None:
    api = SisoRef010API.bundled(37)
    if warm:
        api.warmup()

    alternatives = [225, 153, 153]
    page = api.query_entities(
        country=iter(alternatives), category=range(1, 10), exclude_country={225}, glob="f-16*"
    )
    alternatives.clear()
    assert page.total == 1
    assert page.values[0].description == "F-16A MLU"
    assert page.country == EntityCodeFilter(include=frozenset({153, 225}), exclude=frozenset({225}))
    assert page.text == EntityTextFilter(glob="f-16*")
    assert page == api.query_entities(
        country={153, 225}, category=range(1, 10), exclude_country=225, glob="f-16*"
    )

    blocks = api.query_entities(
        "1.2.225.1.3.3.*",
        exclude_extra=[1, 3],
        glob="F-16? Block [35]*",
        text="country 225",
        offset=1,
        limit=1,
    )
    assert blocks.total == 2 and blocks.returned == 1 and not blocks.truncated
    assert blocks.values[0].description == "F-16C Block 50/52"
    assert api.query_entities("1.2.225.1.3.3", exclude_extra=range(1, 5)).total == 1
    assert api.query_entities("1.2.225.1.3.3", exclude_specific=3).total == 0
    assert api.query_entities(country={153, 225}, glob="F-16*", limit=0).total == 25
    assert api.query_entities(country={153, 225}, glob="F-16*", text="Tromp").total == 0
    assert api.query_entities(country=[], glob="*").total == 0
    assert api.query_entities(text="F-16*").total == 0
    assert api.query_entities(country=153, exclude_country=[], text="Tromp").country == 153


def test_query_filter_errors_preserve_field_and_value() -> None:
    api = SisoRef010API.bundled(37)
    for value in ([-1, 1], range(254, 257), [0, True], b"12", "1,2", [1, None]):
        with pytest.raises(SisoRef010ValueError) as error:
            api.query_entities(category=cast(EntityCodeInput, value))
        assert error.value.code == "invalid_entity_query_field"
        assert error.value.context["field"] == "category"
        assert error.value.context["maximum"] == 255
    with pytest.raises(SisoRef010ValueError) as error:
        api.query_entities(country=153, exclude_country=[0, 65536])
    assert error.value.context["field"] == "exclude_country"
    assert error.value.context["value"] == 65536
    with pytest.raises(SisoRef010TypeError, match="glob"):
        api.query_entities(glob=cast(str, 5))
    with pytest.raises(SisoRef010ValueError, match="kind"):
        api.query_entities(kind={1}, entity_kind=1)
    with pytest.raises(SisoRef010ValueError, match="pattern"):
        api.query_entities("*.*.225", country=[153, 225])
    with pytest.raises(SisoRef010ValueError, match="domain"):
        api.query_entities(cast(list[int], [1, [2, 3]]))
