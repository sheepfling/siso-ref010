"""Single-code and line-oriented DIS descriptions."""

from __future__ import annotations

import argparse
import json
import sys
from typing import cast

from ..api import EntityInput, SisoRef010API, decode_key
from ..errors import SisoRef010Error, SisoRef010ValueError
from ..models.entity import EntityType
from ._schema import JSON_SCHEMA_VERSION, error_type


def cli_message(error: SisoRef010Error) -> str:
    """Give command-line callers command-line remedies, including in JSON errors."""
    if error.code in ("invalid_entity_string", "invalid_entity_length", "invalid_prefix_length"):
        return "Try describe 1 3 153 6 4 2 0 or inspect entity 1.3.153 for a prefix."
    if error.code == "invalid_parent_count":
        return f"Expected {error.context['expected']} parents. Try list categories 1 3 153."
    if error.code == "ambiguous_entity_description":
        return "Multiple source descriptions match. Use inspect entity CODE to see candidates."
    return str(error)


def read_code(args: argparse.Namespace) -> EntityInput:
    fields = cast(list[str], args.entity)
    key = cast(str | None, args.key)
    wire = cast(str | None, args.wire)
    if sum((bool(fields), key is not None, wire is not None)) != 1:
        raise ValueError("Supply one dotted code, seven fields, --key, --wire or --jsonl.")
    if key is not None:
        return decode_key(key).entity
    if wire is not None:
        try:
            data = bytes.fromhex(wire)
        except ValueError as exc:
            raise ValueError("--wire expects eight hexadecimal bytes, e.g. 0103009906040200") from exc
        return EntityType.from_bytes(data)
    if len(fields) == 1:
        return fields[0]
    if len(fields) != 7 or not all(part.isascii() and part.isdecimal() for part in fields):
        raise ValueError("Use seven unsigned fields, e.g. describe 1 3 153 6 4 2 0.")
    return tuple(int(part) for part in fields)


def _parse_line(line: str) -> EntityInput:
    try:
        row: object = json.loads(line)
    except (ValueError, RecursionError) as exc:
        raise SisoRef010ValueError(
            "Expected a JSON string or array of seven integers.", code="invalid_json_line"
        ) from exc
    if isinstance(row, str):
        return row
    if isinstance(row, list) and all(type(value) is int for value in cast(list[object], row)):
        return tuple(cast(list[int], row))
    raise SisoRef010ValueError(
        "Use a dotted JSON string or an array of seven integers.", code="invalid_json_entity"
    )


def process_lines(api: SisoRef010API, *, exact: bool) -> int:
    """Emit one compact envelope per line, including errors in their original positions."""
    describe = api.describe_exact if exact else api.describe
    failed = False
    for index, line in enumerate(sys.stdin):
        envelope: dict[str, object] = {
            "schema_version": JSON_SCHEMA_VERSION,
            "command": "describe",
            "index": index,
        }
        try:
            result = describe(_parse_line(line))
        except SisoRef010Error as exc:
            failed = True
            envelope["error"] = {
                "type": error_type(exc),
                "code": exc.code,
                "message": cli_message(exc),
                "context": dict(exc.context),
            }
        else:
            envelope["result"] = result.model_dump(mode="json", by_alias=True)
        print(json.dumps(envelope, allow_nan=False), flush=True)
    return 2 if failed else 0
