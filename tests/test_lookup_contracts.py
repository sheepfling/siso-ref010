"""Cross-check typed, textual, streaming and CLI entry points."""

from __future__ import annotations

import gc
import json
import sys
import weakref
from collections.abc import Iterator
from io import StringIO
from typing import Final, cast

import pytest
from pydantic import TypeAdapter, ValidationError

from siso_ref010 import (
    EntityInput,
    EntityLookupError,
    EntityType,
    EntityTypePrefix,
    ResolutionStatus,
    SisoRef010API,
    SisoRef010Error,
    SisoRef010TypeError,
    SisoRef010ValueError,
)
from siso_ref010.catalog import ReferenceCatalog
from siso_ref010.cli import main
from siso_ref010.cli._schema import DescribeFailure, DescribeSuccess
from siso_ref010.parsing import EntityTypeXmlParser

_EXACT: Final[tuple[int, ...]] = (1, 2, 225, 1, 3, 3, 4)
_TROMP: Final[tuple[int, ...]] = (1, 3, 153, 6, 4, 2, 0)
_UNKNOWN: Final[tuple[int, ...]] = (*_TROMP[:-1], 255)


@pytest.fixture(scope="module")
def api() -> SisoRef010API:
    return SisoRef010API.bundled(37)


@pytest.mark.parametrize(
    "fields,status,depth",
    [
        (_EXACT, ResolutionStatus.EXACT, 7),
        (_TROMP, ResolutionStatus.UNSPECIFIED, 6),
        (_UNKNOWN, ResolutionStatus.UNKNOWN, 6),
    ],
)
def test_description_contract(
    api: SisoRef010API, fields: tuple[int, ...], status: ResolutionStatus, depth: int
) -> None:
    entity = EntityType(*fields)
    resolution = api.resolve_entity(fields)
    assert resolution.entity == entity
    for item in (entity, fields, str(entity), EntityTypePrefix.from_values(fields)):
        details = api.describe(item)
        assert details.status == resolution.status == status
        assert details.matched_depth == resolution.matched_depth == depth
        assert details.unresolved_components == resolution.unresolved_components
        assert details.unspecified_components == resolution.unspecified_components
        assert details.is_exact == resolution.is_exact == (status is ResolutionStatus.EXACT)
        if details.is_exact:
            assert api.describe_exact(item) == details
        else:
            with pytest.raises(SisoRef010ValueError) as error:
                api.describe_exact(item)
            assert error.value.code == "entity_not_exact"
            assert error.value.context["status"] == status.value


@pytest.mark.parametrize("bad", [(256,), "256", (1, 2, 65536), "1.2.65536", (1,) * 8, "1.2.x"])
def test_invalid_input_fails_at_entry(api: SisoRef010API, bad: EntityInput) -> None:
    for lookup in (
        api.resolve_entity,
        api.inspector.resolve_entity,
        api.inspector.entity_path,
        api.explain_entity,
        api.describe,
    ):
        with pytest.raises(SisoRef010Error):
            lookup(bad)


def test_named_wire_and_enumeration_errors(api: SisoRef010API) -> None:
    with pytest.raises(SisoRef010ValueError, match="contiguous"):
        api.resolve_fields(kind=1, country=153)
    with pytest.raises(SisoRef010ValueError) as exc:
        api.resolve_fields(kind=256)
    assert exc.value.context["field"] == "kind"
    wire = EntityType(*_EXACT).to_bytes()
    for buffer in (wire, bytearray(wire), memoryview(wire).cast("H"), memoryview(wire * 2)[::2]):
        assert api.describe_bytes(buffer).entity.to_bytes() == bytes(buffer)
    with pytest.raises(SisoRef010TypeError):
        api.describe_bytes(cast(bytes, list(wire)))
    with pytest.raises(SisoRef010ValueError):
        api.resolve_enumeration(-1, 1)
    with pytest.raises(SisoRef010TypeError):
        api.resolve_enumeration(True, 1)
    table = api.find_enumeration_tables("DIS-PDU Type")[0]
    by_name = api.resolve_enumeration(table.name, 1)
    by_uid = api.resolve_enumeration(table.uid, 1)
    assert by_name.is_exact and by_uid.is_exact
    assert by_uid.match == by_name.match
    assert by_uid == api.resolve_enumeration(table, 1)
    assert api.resolve_enumeration(4, 100000).match is None


def test_stream_is_lazy_and_independent(api: SisoRef010API) -> None:
    consumed: list[int] = []

    def feed() -> Iterator[EntityInput]:
        for i, value in enumerate((_EXACT, _UNKNOWN, (1, 1, 65536, 2, 3, 4, 5), _EXACT)):
            consumed.append(i)
            yield value
        raise RuntimeError("reader stopped")

    stream = api.iter_descriptions(feed(), errors="collect", exact=True)
    assert not consumed
    assert next(stream) == api.describe_exact(_EXACT)
    assert consumed == [0]
    mismatch = next(stream)
    assert isinstance(mismatch, EntityLookupError)
    assert mismatch.index == 1 and mismatch.context["unresolved_components"] == ("extra",)
    invalid = next(stream)
    assert isinstance(invalid, EntityLookupError)
    assert invalid.index == 2 and invalid.context["field"] == "country"
    assert next(stream) == api.describe(_EXACT)
    with pytest.raises(RuntimeError, match="reader stopped"):
        next(stream)
    with pytest.raises(SisoRef010ValueError) as error:
        api.describe_many([_EXACT, _TROMP], exact=True)
    assert error.value.context["index"] == 1
    first, second = api.describe_many([_EXACT, _EXACT])
    assert first.model_fields_set is not second.model_fields_set
    assert first.entity.model_fields_set is not second.entity.model_fields_set


def test_cached_description_preserves_each_callers_entity() -> None:
    class CustomEntity(EntityType):
        pass

    api = SisoRef010API(ReferenceCatalog())
    original = CustomEntity.from_string("1.2.225.1.3.3.4")
    reference = weakref.ref(original)
    first = api.describe(original)
    assert first.entity is original
    first.model_fields_set.clear()
    other = EntityType(*original.as_tuple())
    second = api.describe(other)
    assert second.entity is other
    assert "entity" in second.model_fields_set

    del first, original
    gc.collect()
    assert reference() is None


def test_walk_without_rebuilding_codes(api: SisoRef010API) -> None:
    kind = next(item for item in api.kinds().items if item.value == 1)
    domain = next(item for item in api.children(kind).items if item.value == 3)
    country = next(item for item in api.children(domain).items if item.value == 153)
    assert api.children(country) == api.categories(1, 3, 153)
    assert api.children(api.resolve_entity((1, 3, 153))) == api.children(country)
    hit = api.search("F803 Tromp").hits[0]
    row = api.query_entities(text="F803 Tromp").values[0]
    assert hit.source_depth == 6
    assert hit.source_entity == row.entity
    assert api.children(row) == api.children(hit) == api.extras(*_TROMP[:-1])
    with pytest.raises(SisoRef010ValueError, match="last entity field"):
        api.children(_EXACT)
    with pytest.raises(SisoRef010ValueError, match="categories"):
        api.children(api.countries().items[0])


def test_cache_invalidation_and_explicit_zero() -> None:
    parse = EntityTypeXmlParser.from_string
    xml = (
        '<ebv><cet><entity kind="1" domain="1" country="1">'
        '<category value="2" description="Parent"><subcategory value="0" description="Zero"/>'
        "</category></entity></cet></ebv>"
    )
    catalog = ReferenceCatalog(parse(xml))
    api = SisoRef010API(catalog)
    code = (1, 1, 1, 2, 0, 0, 0)
    assert api.describe(code).matched_depth == 5
    assert api.search("Parent").hits[0].source_depth == 5
    assert api.describe(code).description == "Zero"
    catalog.initialize(parse(xml.replace("Zero", "Replacement")))
    assert api.describe(code).description == "Replacement"
    assert SisoRef010API(ReferenceCatalog()).describe(code).status is ResolutionStatus.UNKNOWN


def test_cli_numeric_parity(capsys: pytest.CaptureFixture[str]) -> None:
    entity = EntityType(*_EXACT)
    for args in ([*map(str, _EXACT)], ["--key", str(entity.to_key())], ["--wire", entity.to_bytes().hex()]):
        assert main(["--standard-version", "37", "describe", *args, "--exact", "--json"]) == 0
        result = json.loads(capsys.readouterr().out)["result"]
        assert result["is_exact"] and result["matched_depth"] == 7
    assert main(["query", "--kind", "1", "--limit", "1", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["result"]["entity_kind"] == 1
    assert main(["describe", *map(str, _UNKNOWN)]) == 0
    assert "Unknown fields: extra" in capsys.readouterr().err


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["--wire", "zz"],
        ["1", "2"],
        ["--key", "bad"],
        ["--jsonl", "--qualified"],
        ["--key", "1", "1.2.3.4.5.6.7"],
        ["1.2.3"],
        ["--exact", *map(str, _TROMP)],
    ],
)
def test_cli_corrections_use_commands(args: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["describe", "--json", *args])
    assert exc.value.code == 2
    message = json.loads(capsys.readouterr().err)["error"]["message"]
    assert message and "resolve_entity()" not in message


def test_json_lines_continue_after_errors(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    lines = ['"1.2.225.1.3.3.4"', "bad", "[true]", json.dumps(_UNKNOWN), json.dumps(_EXACT)]
    monkeypatch.setattr("sys.stdin", StringIO("\n".join(lines)))
    assert main(["--standard-version", "37", "describe", "--exact", "--jsonl"]) == 2
    captured = capsys.readouterr()
    assert not captured.err
    records = [json.loads(line) for line in captured.out.splitlines()]
    assert [item["index"] for item in records] == list(range(5))
    assert all(item["schema_version"] == 1 and item["command"] == "describe" for item in records)
    assert set(records[0]) == {"schema_version", "command", "index", "result"}
    assert set(records[1]) == {"schema_version", "command", "index", "error"}
    assert set(records[1]["error"]) == {"type", "code", "message", "context"}
    assert records[0]["result"] == SisoRef010API.bundled(37).describe(_EXACT).model_dump(
        mode="json", by_alias=True
    )
    assert records[0]["result"] == records[-1]["result"]
    assert [item["error"]["code"] for item in records[1:4]] == [
        "invalid_json_line",
        "invalid_json_entity",
        "entity_not_exact",
    ]
    monkeypatch.setattr("sys.stdin", StringIO(json.dumps(_TROMP)))
    assert main(["describe", "--jsonl"]) == 0
    assert json.loads(capsys.readouterr().out)["result"]["status"] == "unspecified"


def test_json_line_variants_exclude_contradictory_states(api: SisoRef010API) -> None:
    response = TypeAdapter(DescribeSuccess | DescribeFailure)
    header = {"index": 0, "command": "describe", "schema_version": 1}
    error = {"code": "bad_code", "type": "ValueError", "message": "Invalid code", "context": {}}
    result = api.describe(_EXACT)
    assert isinstance(response.validate_python({**header, "result": result}), DescribeSuccess)
    assert isinstance(response.validate_python({**header, "error": error}), DescribeFailure)
    for invalid in (
        header,
        {**header, "result": result, "error": error},
        {**header, "result": result, "index": -1},
        {**header, "result": result, "index": "0"},
        {**header, "result": result, "command": "query"},
        {**header, "result": result, "unexpected_field": True},
        {**header, "error": error, "schema_verison": None},
        {**header, "error": error, "schema_version": 2},
        {**header, "error": {"message": "missing details"}},
    ):
        with pytest.raises(ValidationError):
            response.validate_python(invalid)


@pytest.mark.parametrize("version", [True, 1.0])
def test_json_line_schema_version_requires_an_integer(version: bool | float) -> None:
    record = {
        "schema_version": version,
        "command": "describe",
        "index": 0,
        "error": {"code": "bad_code", "type": "ValueError", "message": "Invalid code", "context": {}},
    }
    with pytest.raises(ValidationError, match="schema_version"):
        DescribeFailure.model_validate(record)
    with pytest.raises(ValidationError, match="schema_version"):
        DescribeFailure.model_validate_json(json.dumps(record))


def test_validation_helpers(api: SisoRef010API) -> None:
    with pytest.raises(SisoRef010TypeError):
        EntityType.from_string(cast(str, None))
    with pytest.raises(SisoRef010TypeError):
        EntityTypePrefix.from_values(cast(tuple[int, ...], (1, None)))
    with pytest.raises(SisoRef010TypeError):
        api.enumeration_tables(cast(str, 7))
    for lookup in (api.resolve_entity, api.describe):
        with pytest.raises(SisoRef010ValueError) as exc:
            lookup((1, 3, 65536, 6, 4, 2, 0))
        assert exc.value.code == "field_out_of_range"
        assert exc.value.context["maximum"] == 65535
    if 0 < sys.get_int_max_str_digits() < 5000:
        with pytest.raises(SisoRef010ValueError) as exc:
            api.resolve_entity("1." + "9" * 5000)
        assert exc.value.code == "invalid_entity_string"


def test_cli_conflicting_formats(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["describe", "--jsonl", "--text"])
    assert exc.value.code == 2
    assert "reads stdin" in capsys.readouterr().err
