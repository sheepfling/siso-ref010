"""Shared input rules for complete DIS entities and contiguous prefixes."""

from collections.abc import Sequence
from typing import TypeAlias

from ..errors import SisoRef010TypeError, SisoRef010ValueError
from ._fields import NAMES, decimal_fields
from .entity import EntityType, EntityTypePrefix

EntityInput: TypeAlias = EntityType | EntityTypePrefix | Sequence[int] | str


def is_field_sequence(value: object) -> bool:
    # Buffers carry packed bytes and must go through the wire decoder.
    return isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray, memoryview))


def complete_entity(entity: EntityInput) -> EntityType:
    if isinstance(entity, EntityType):
        return entity
    if isinstance(entity, str):
        return EntityType.from_string(entity)
    if isinstance(entity, EntityTypePrefix):
        entity = entity.values
    if is_field_sequence(entity):
        if len(entity) != len(NAMES):
            raise SisoRef010ValueError(
                "A complete entity requires seven fields. Use resolve_entity() for a prefix.",
                code="invalid_entity_length",
                context={"received": len(entity), "expected": 7},
            )
        return EntityType(*entity)
    raise SisoRef010TypeError(
        "entity must be a complete EntityType, prefix, field sequence or dotted code. "
        "Use EntityType.from_key() for an integer or EntityType.from_bytes() for wire data.",
        code="invalid_entity_type",
        context={"received_type": type(entity).__name__, "expected": "seven entity fields"},
    )


def parse_entity_fields(entity: EntityInput) -> tuple[int, ...]:
    """Validate a full code or prefix without padding missing fields."""
    if isinstance(entity, EntityType):
        return entity.as_tuple()
    if isinstance(entity, EntityTypePrefix):
        return entity.values
    if isinstance(entity, str):
        entity = decimal_fields(entity, prefix=True)
    if not is_field_sequence(entity):
        raise SisoRef010TypeError(
            "entity must be an EntityType, EntityTypePrefix, field sequence, or dotted code/prefix string",
            code="invalid_entity_resolution_input",
            context={"received_type": type(entity).__name__},
        )
    return EntityTypePrefix.from_values(entity).values


def typed_entity(fields: Sequence[int]) -> EntityType | EntityTypePrefix:
    """Retain the supplied depth even for unresolved and ambiguous codes."""
    if len(fields) == len(NAMES):
        return EntityType(*fields)
    return EntityTypePrefix.from_values(fields)
