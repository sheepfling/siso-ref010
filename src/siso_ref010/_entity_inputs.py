"""Shared validation for complete entity codes and numeric hierarchy prefixes."""

from typing import cast

from .errors import SisoRef010TypeError, SisoRef010ValueError
from .models.entity import EntityType, EntityTypePrefix


def complete_entity(entity: EntityType | tuple[int, ...] | str) -> EntityType:
    if isinstance(entity, EntityType):
        return entity
    if isinstance(entity, str):
        return EntityType.from_string(entity)
    if isinstance(cast(object, entity), tuple):
        if len(entity) != 7:
            raise SisoRef010ValueError(
                "A complete entity requires seven fields. Use resolve_entity() for a prefix.",
                code="invalid_entity_length",
                context={"received": len(entity), "expected": 7},
            )
        return EntityType(*entity)
    raise SisoRef010TypeError(
        "entity must be an EntityType, a seven-field tuple, or a dotted code string",
        code="invalid_entity_type",
        context={"received_type": type(entity).__name__, "expected": "EntityType, tuple or str"},
    )


def numeric_prefix(fields: tuple[int, ...]) -> EntityTypePrefix:
    # Optional model fields represent omissions. A supplied tuple slot cannot be omitted.
    if None in cast(tuple[object, ...], fields):
        raise SisoRef010TypeError(
            "Omit trailing fields instead of supplying None",
            code="invalid_field_type",
            context={"index": fields.index(None), "value": None},
        )
    return EntityTypePrefix.from_values(fields)
