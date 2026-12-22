"""Shared input rules for complete DIS entities and contiguous prefixes."""

import re
from typing import TypeAlias, cast

from pydantic import ValidationError

from ..errors import SisoRef010TypeError, SisoRef010ValueError
from .entity import EntityType, EntityTypePrefix

EntityInput: TypeAlias = EntityType | EntityTypePrefix | tuple[int, ...] | str


def complete_entity(entity: EntityInput) -> EntityType:
    if isinstance(entity, EntityType):
        return entity
    if isinstance(entity, str):
        return EntityType.from_string(entity)
    if isinstance(entity, EntityTypePrefix):
        entity = entity.values
    if isinstance(cast(object, entity), tuple):
        if len(entity) != 7:
            raise SisoRef010ValueError(
                "A complete entity requires seven fields. Use resolve_entity() for a prefix.",
                code="invalid_entity_length",
                context={"received": len(entity), "expected": 7},
            )
        return EntityType(*entity)
    raise SisoRef010TypeError(
        "entity must be a complete EntityType, prefix, tuple or dotted code. "
        "Use EntityType.from_key() for an integer or EntityType.from_bytes() for wire data.",
        code="invalid_entity_type",
        context={"received_type": type(entity).__name__, "expected": "seven entity fields"},
    )


def entity_fields(entity: EntityInput) -> tuple[int, ...]:
    """Validate a full code or prefix without padding missing fields."""
    if isinstance(entity, EntityType):
        return entity.as_tuple()
    if isinstance(entity, EntityTypePrefix):
        return entity.values
    if isinstance(entity, str):
        parts = entity.split(".")
        if len(parts) >= 7 or not all(re.fullmatch(r"[0-9]+", part.strip()) for part in parts):
            return EntityType.from_string(entity).as_tuple()
        try:
            entity = tuple(int(part) for part in parts)
        except ValueError as exc:
            raise SisoRef010ValueError(
                "A prefix field exceeds the decimal conversion limit. Use bounded DIS fields.",
                code="invalid_entity_string",
            ) from exc
    if not isinstance(cast(object, entity), tuple):
        raise SisoRef010TypeError(
            "entity must be an EntityType, EntityTypePrefix, field tuple, or dotted code/prefix string",
            code="invalid_entity_resolution_input",
            context={"received_type": type(entity).__name__},
        )
    # Optional model fields represent omissions. A supplied tuple slot cannot be omitted.
    if None in cast(tuple[object, ...], entity):
        raise SisoRef010TypeError(
            "Omit trailing fields instead of supplying None. Use query_entities() to skip earlier fields.",
            code="invalid_field_type",
            context={"index": entity.index(None), "value": None},
        )
    try:
        return EntityTypePrefix.from_values(entity).values
    except ValidationError as exc:
        problem = exc.errors()[0]
        field = str(problem["loc"][0])
        raise SisoRef010ValueError(
            f"Invalid {field}: {problem['msg']}. Use a tuple of unsigned DIS integers.",
            code="invalid_entity_field",
            context={"field": field, "value": problem["input"]},
        ) from exc


def typed_entity(fields: tuple[int, ...]) -> EntityType | EntityTypePrefix:
    """Retain the supplied depth even for unresolved and ambiguous codes."""
    if len(fields) == 7:
        return EntityType(*fields)
    return EntityTypePrefix.from_values(fields)
