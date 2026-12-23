"""Public exception types raised by the entity type toolkit."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Final, Self, cast

__all__ = [
    "SisoRef010Error",
    "SisoRef010IndexError",
    "SisoRef010TypeError",
    "SisoRef010ValueError",
]


class SisoRef010Error(Exception):
    """Base class for toolkit errors with a stable code and read-only diagnostic context."""

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        context: Mapping[str, object] | None = None,
    ) -> None:
        """Initialize an error with structured diagnostic information.

        Args:
            message: Human-readable explanation of the failure.
            code: Machine-readable identifier. Defaults to the exception class name.
            context: Diagnostic values exposed through a read-only shallow copy.
        """
        super().__init__(message)
        self.code: Final[str] = code if code is not None else type(self).__name__
        self.context: Final[Mapping[str, object]] = MappingProxyType(dict(context or {}))

    def __reduce__(self) -> tuple[type[Self], tuple[object, ...], dict[str, object]]:
        """Serialize the read-only view as ordinary exception state."""
        return type(self), self.args, {**vars(self), "context": dict(self.context)}

    def __setstate__(self, state: dict[str, object] | None) -> None:
        """Restore the context view while retaining extra attributes and notes."""
        if state and "context" in state:
            context = cast(dict[str, object], state["context"])
            state = {**state, "context": MappingProxyType(context)}
        super().__setstate__(state)


class SisoRef010ValueError(SisoRef010Error, ValueError):
    """Invalid value with a machine-readable code and contextual values."""


class SisoRef010TypeError(SisoRef010Error, TypeError):
    """Unsupported Python value type with machine-readable context."""


class SisoRef010IndexError(SisoRef010Error, IndexError):
    """Unavailable result index with machine-readable context."""
