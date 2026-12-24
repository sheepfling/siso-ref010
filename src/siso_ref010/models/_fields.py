"""Wire order, unsigned widths and decimal syntax shared by DIS entry points."""

from __future__ import annotations

import re
from typing import Final, cast

from ..errors import SisoRef010TypeError, SisoRef010ValueError

NAMES: Final[tuple[str, ...]] = ("kind", "domain", "country", "category", "subcategory", "specific", "extra")
LIMITS: Final[tuple[int, ...]] = (255, 255, 65535, 255, 255, 255, 255)
SHIFTS: Final[tuple[int, ...]] = (56, 48, 32, 24, 16, 8, 0)


def decimal_fields(text: str, *, prefix: bool, separator: str = ".") -> tuple[int, ...]:
    if not isinstance(cast(object, text), str) or not isinstance(cast(object, separator), str):
        raise SisoRef010TypeError("Expected a string code and separator.", code="invalid_entity_text_type")
    if not separator:
        raise SisoRef010ValueError(
            "Separator must not be empty", code="empty_separator", context={"separator": separator}
        )
    parts = text.split(separator)
    if not (1 if prefix else len(NAMES)) <= len(parts) <= len(NAMES) or any(
        re.fullmatch(r"[0-9]+", part.strip()) is None for part in parts
    ):
        count = "one through seven" if prefix else "seven"
        hint = "Example: 1.3.153" if prefix else "For a shorter prefix use resolve_entity()."
        if "*" in text:
            hint = (
                'For wildcard lookups use query_entities("1.*.153") or query_entities(kind=1, country=153).'
            )
        raise SisoRef010ValueError(
            f"Expected {count} unsigned decimal fields: {text!r}. {hint}",
            code="invalid_entity_string",
            context={"value": text, "separator": separator, "expected_fields": len(NAMES)},
        )
    try:
        return tuple(int(part) for part in parts)
    except ValueError as exc:
        raise SisoRef010ValueError(
            "An entity field exceeds the decimal conversion limit. Use bounded DIS fields.",
            code="invalid_entity_string",
        ) from exc
