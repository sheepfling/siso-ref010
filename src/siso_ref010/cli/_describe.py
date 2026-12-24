"""Single-code and line-oriented DIS descriptions."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Literal, cast

from ..api import Collection, SisoRef010API, decode_key
from ..errors import SisoRef010Error, SisoRef010ValueError
from ..models._inputs import complete_entity
from ..models.entity import EntityInput, EntityType
from ._arguments import entity_argument, list_example
from ._schema import DescribeFailure, DescribeSuccess, ErrorDetail, error_type


def cli_message(error: SisoRef010Error) -> str:
    """Give command-line callers command-line remedies, including in JSON errors."""
    if error.code in ("invalid_entity_string", "invalid_entity_length", "invalid_prefix_length"):
        value = error.context.get("value")
        if isinstance(value, str) and "*" in value:
            return 'For wildcard lookups use query "1.*.153" or query --kind 1 --country 153.'
        return "Use seven fields for a complete code. For a prefix try inspect entity 1 3 153."
    if error.code == "invalid_parent_count":
        collection = Collection(error.context["collection"])
        return (
            f"Wrong number of parent fields for {collection.value}. "
            f"Expected {collection.parent_count}, got {error.context['received']}. "
            f"Try {list_example(collection)}."
        )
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
    return entity_argument(fields)


def _parse_line(line: str) -> EntityType:
    try:
        row: object = json.loads(line)
    except (ValueError, RecursionError) as exc:
        raise SisoRef010ValueError(
            "Expected a JSON string or array of seven integers.", code="invalid_json_line"
        ) from exc
    if isinstance(row, str):
        return EntityType.from_string(row)
    if isinstance(row, list) and all(type(value) is int for value in cast(list[object], row)):
        return complete_entity(cast(list[int], row))
    raise SisoRef010ValueError(
        "Use a dotted JSON string or an array of seven integers.", code="invalid_json_entity"
    )


def process_lines(api: SisoRef010API, *, exact: bool) -> Literal[0, 2]:
    """Emit one compact envelope per line, including errors in their original positions."""
    describe = api.describe_exact if exact else api.describe
    failed = False
    for index, line in enumerate(sys.stdin):
        try:
            result = describe(_parse_line(line))
        except SisoRef010Error as exc:
            failed = True
            envelope = DescribeFailure(
                index=index,
                error=ErrorDetail(
                    type=error_type(exc), code=exc.code, message=cli_message(exc), context=exc.context
                ),
            )
        else:
            envelope = DescribeSuccess(index=index, result=result)
        payload = envelope.model_dump(mode="json", by_alias=True)
        print(json.dumps(payload, allow_nan=False), flush=True)
    return 2 if failed else 0
