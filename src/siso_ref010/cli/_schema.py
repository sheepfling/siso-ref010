"""Version shared by CLI envelopes and JSON Lines records."""

from collections.abc import Mapping
from typing import Annotated, ClassVar, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..api import EntityDescription

JSON_SCHEMA_VERSION: Final[int] = 1


class _LineModel(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(
        extra="forbid", strict=True, frozen=True, validate_default=True
    )


class _DescriptionLine(_LineModel):
    schema_version: Literal[1] = JSON_SCHEMA_VERSION
    command: Literal["describe"] = "describe"
    index: Annotated[int, Field(ge=0, description="Zero-based position of the input line.")]

    @field_validator("schema_version", mode="before")
    @classmethod
    def _require_integer_version(cls, value: object) -> int:
        # Some Pydantic versions match True and 1.0 to Literal[1] even in strict mode.
        if type(value) is not int:
            raise ValueError("schema_version must be an integer")
        return value


class ErrorDetail(_LineModel):
    """Stable error data associated with one failed description."""

    type: str
    code: str
    message: str
    context: Mapping[str, object]


class DescribeSuccess(_DescriptionLine):
    """One successful lookup, retaining typed fields until serialization."""

    result: EntityDescription


class DescribeFailure(_DescriptionLine):
    """One failed input, preserving its original position in the stream."""

    error: ErrorDetail


def error_type(error: Exception) -> str:
    """Return a stable exception class name for the JSON error envelope."""
    if isinstance(error, TypeError):
        return "TypeError"
    if isinstance(error, ValueError):
        return "ValueError"
    if isinstance(error, IndexError):
        return "IndexError"
    return type(error).__name__
