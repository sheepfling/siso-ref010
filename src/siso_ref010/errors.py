"""Public exception types raised by the entity type toolkit."""

from __future__ import annotations

from collections.abc import Mapping


class SisoRef010Error(Exception):
    """Base class for package-defined errors; also catchable by built-in error type."""

    code: str
    context: dict[str, object]

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        context: Mapping[str, object] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code or type(self).__name__
        self.context = dict(context or {})


class SisoRef010ValueError(SisoRef010Error, ValueError):
    """Invalid value with a machine-readable code and contextual values."""


class SisoRef010TypeError(SisoRef010Error, TypeError):
    """Unsupported Python value type with machine-readable context."""


class SisoRef010IndexError(SisoRef010Error, IndexError):
    """Unavailable result index with machine-readable context."""


__all__ = [
    "SisoRef010Error",
    "SisoRef010IndexError",
    "SisoRef010TypeError",
    "SisoRef010ValueError",
]
