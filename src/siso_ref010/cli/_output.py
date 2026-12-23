"""Serialization and structured error output for the command line."""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping
from typing import Final, TypedDict

from pydantic import BaseModel

from ..errors import SisoRef010Error
from ..reporting import render_json_envelope

_JSON_SCHEMA_VERSION: Final[int] = 1


class _Message(TypedDict):
    type: str
    message: str


class _Diagnostic(_Message):
    code: str
    context: Mapping[str, object]


class _ErrorEnvelope(TypedDict):
    schema_version: int
    command: str | None
    error: _Message | _Diagnostic


def write_json_result(command: str, result: BaseModel) -> None:
    """Write a result model using the versioned machine-readable envelope."""
    print(render_json_envelope(result, command=command, schema_version=_JSON_SCHEMA_VERSION))


def write_json_error(
    message: str,
    error_type: str,
    command: str | None,
    package_error: SisoRef010Error | None = None,
) -> None:
    """Write errors to stderr without contaminating a JSON result on stdout."""
    error: _Message | _Diagnostic
    if package_error is None:
        error = _Message(type=error_type, message=message)
    else:
        error = _Diagnostic(
            type=error_type, message=message, code=package_error.code, context=dict(package_error.context)
        )
    envelope = _ErrorEnvelope(schema_version=_JSON_SCHEMA_VERSION, command=command, error=error)
    print(json.dumps(envelope, ensure_ascii=False), file=sys.stderr)


def error_type(error: Exception) -> str:
    """Return a stable exception class name for the JSON error envelope."""
    if isinstance(error, TypeError):
        return "TypeError"
    if isinstance(error, ValueError):
        return "ValueError"
    if isinstance(error, IndexError):
        return "IndexError"
    return type(error).__name__
