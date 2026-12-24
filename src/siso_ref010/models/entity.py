"""DIS entity fields and their exact 64-bit key representation.

The Python model validates wire fields rather than silently coercing malformed input.
``create_key`` packs each field at its defined wire width.
"""

from __future__ import annotations

import struct
from collections.abc import Iterable, Mapping, Sequence
from enum import IntEnum
from types import MappingProxyType
from typing import Annotated, ClassVar, Final, NamedTuple, NoReturn, Self, TypeAlias, TypedDict, Unpack, cast

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from ..errors import SisoRef010TypeError, SisoRef010ValueError
from ._fields import LIMITS, NAMES, SHIFTS, decimal_fields
from .codes import (
    CategoryCode,
    CountryCode,
    DomainCode,
    EntityFieldCode,
    EntityKey,
    ExtraCode,
    KindCode,
    SpecificCode,
    SubcategoryCode,
)

__all__ = [
    "EntityDomain",
    "EntityFields",
    "EntityInput",
    "EntityKind",
    "EntityPrefixFields",
    "EntityPrefixValues",
    "EntityType",
    "EntityTypePrefix",
    "create_entity_domain_from_number",
    "create_entity_domain_from_string",
    "create_entity_kind_from_number",
    "create_entity_kind_from_string",
    "create_key",
    "get_entity_domain_description",
    "get_entity_kind_description",
]


class EntityKind(IntEnum):
    """Standard DIS entity kinds understood without loading a catalog."""

    OTHER = 0
    PLATFORM = 1
    MUNITION = 2
    LIFE_FORM = 3
    ENVIRONMENTAL = 4
    CULTURAL_FEATURE = 5
    SUPPLY = 6
    RADIO = 7
    EXPENDABLE = 8
    SENSOR_EMITTER = 9
    C2_LOGICAL_OBJECT = 10


class EntityDomain(IntEnum):
    """Platform domains. Munition and supply domains use different code sets."""

    OTHER = 0
    LAND = 1
    AIR = 2
    SURFACE = 3
    SUBSURFACE = 4
    SPACE = 5


_ENTITY_KIND_DESCRIPTIONS: Final[Mapping[EntityKind, str]] = MappingProxyType(
    dict(
        zip(
            EntityKind,
            (
                "Other",
                "Platform",
                "Munition",
                "Life form",
                "Environmental",
                "Cultural feature",
                "Supply",
                "Radio",
                "Expendable",
                "Sensor/Emitter",
                "Command and Control (C2) Logical Object",
            ),
            strict=True,
        )
    )
)
_ENTITY_DOMAIN_DESCRIPTIONS: Final[Mapping[EntityDomain, str]] = MappingProxyType(
    dict(zip(EntityDomain, ("Other", "Land", "Air", "Surface", "Subsurface", "Space"), strict=True))
)

_FIELD_LIMITS: Final[Mapping[str, int]] = MappingProxyType(dict(zip(NAMES, LIMITS, strict=True)))
_UINT64_MAX: Final[int] = (1 << 64) - 1


def create_entity_kind_from_number(value: int | float) -> EntityKind | None:
    """Match an integral kind code, returning None if unknown."""
    if isinstance(value, bool):
        return None
    if isinstance(value, float):
        if not value.is_integer():
            return None
        value = int(value)
    try:
        return EntityKind(value)
    except (ValueError, TypeError):
        return None


def create_entity_domain_from_number(value: int | float) -> EntityDomain | None:
    """Match an integral platform domain code, returning None if unknown."""
    if isinstance(value, bool):
        return None
    if isinstance(value, float):
        if not value.is_integer():
            return None
        value = int(value)
    try:
        return EntityDomain(value)
    except (ValueError, TypeError):
        return None


def create_entity_kind_from_string(name: str) -> EntityKind | None:
    """Match a kind label ignoring case, spaces and slashes, or return None."""
    normalized = name.lower().replace("/", "").replace(" ", "")
    return next(
        (
            kind
            for kind, text in _ENTITY_KIND_DESCRIPTIONS.items()
            if text.lower().replace("/", "").replace(" ", "") == normalized
        ),
        None,
    )


def create_entity_domain_from_string(name: str) -> EntityDomain | None:
    """Match a platform domain label ignoring case, returning None if unknown."""
    return next(
        (domain for domain, text in _ENTITY_DOMAIN_DESCRIPTIONS.items() if text.lower() == name.lower()), None
    )


def get_entity_kind_description(kind: int) -> str | None:
    """Return the built-in kind label, or None for an unknown code."""
    value = create_entity_kind_from_number(kind)
    return _ENTITY_KIND_DESCRIPTIONS.get(value) if value is not None else None


def get_entity_domain_description(domain: int) -> str | None:
    """Return the built-in platform domain label, or None for an unknown code."""
    value = create_entity_domain_from_number(domain)
    return _ENTITY_DOMAIN_DESCRIPTIONS.get(value) if value is not None else None


def _is_integer(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def create_key(
    *,
    kind: KindCode,
    domain: DomainCode,
    country: CountryCode,
    category: CategoryCode,
    subcategory: SubcategoryCode,
    specific: SpecificCode,
    extra: ExtraCode,
    signed: bool = True,
) -> EntityKey:
    """Validate and pack named fields into the signed 64-bit key representation.

    Field-specific widths are enforced before packing. No floats, strings or
    booleans are implicitly coerced. Pass ``signed=False`` for an unsigned key.
    """
    return _pack_key(
        EntityFields(
            kind=kind,
            domain=domain,
            country=country,
            category=category,
            subcategory=subcategory,
            specific=specific,
            extra=extra,
        ),
        signed=signed,
    )


def _pack_key(values: Iterable[int], *, signed: bool = True) -> EntityKey:
    key = 0
    for name, value, shift, limit in zip(
        NAMES,
        values,
        SHIFTS,
        LIMITS,
        strict=True,
    ):
        if not _is_integer(value):
            raise SisoRef010TypeError(
                "Entity fields must be integers, not booleans",
                code="invalid_field_type",
                context={"field": name, "value": value, "expected": "integer"},
            )
        if not 0 <= value <= limit:
            raise SisoRef010ValueError(
                f"{name} must be in 0..{limit}, got {value}",
                code="field_out_of_range",
                context={"field": name, "value": value, "minimum": 0, "maximum": limit},
            )
        key |= value << shift
    return EntityKey(key - (1 << 64) if signed and key >= (1 << 63) else key)


class EntityFields(NamedTuple):
    """The seven codes of a complete entity, in DIS wire order."""

    kind: KindCode
    domain: DomainCode
    country: CountryCode
    category: CategoryCode
    subcategory: SubcategoryCode
    specific: SpecificCode
    extra: ExtraCode


class EntityPrefixValues(NamedTuple):
    """The seven DIS positions, retaining None for each omitted trailing field."""

    kind: KindCode | None
    domain: DomainCode | None
    country: CountryCode | None
    category: CategoryCode | None
    subcategory: SubcategoryCode | None
    specific: SpecificCode | None
    extra: ExtraCode | None


class EntityType(BaseModel):
    """Frozen Pydantic model for the seven bounded DIS Entity Type fields."""

    model_config: ClassVar[ConfigDict] = ConfigDict(
        frozen=True, extra="forbid", validate_default=True, strict=True
    )

    kind: Annotated[
        KindCode, Field(ge=0, le=LIMITS[0], description="Entity kind code at the root of the hierarchy.")
    ]
    domain: Annotated[
        DomainCode, Field(ge=0, le=LIMITS[1], description="Domain code within the selected kind.")
    ]
    country: Annotated[
        CountryCode, Field(ge=0, le=LIMITS[2], description="Country code for this entity branch.")
    ]
    category: Annotated[
        CategoryCode,
        Field(ge=0, le=LIMITS[3], description="Category code within the kind, domain and country."),
    ]
    subcategory: Annotated[
        SubcategoryCode,
        Field(ge=0, le=LIMITS[4], description="Subcategory code under the selected category."),
    ]
    specific: Annotated[
        SpecificCode,
        Field(ge=0, le=LIMITS[5], description="Specific variant within the selected subcategory."),
    ]
    extra: Annotated[
        ExtraCode,
        Field(ge=0, le=LIMITS[6], description="Final discriminator within the selected specific variant."),
    ]

    def __init__(
        self,
        kind: int,
        domain: int,
        country: int,
        category: int,
        subcategory: int,
        specific: int,
        extra: int,
    ) -> None:
        """Supply all seven fields in wire order, by name, or a combination of both.

        Raises:
            TypeError: Arguments are missing, duplicated, unexpected or nonintegral.
            SisoRef010ValueError: A code exceeds its unsigned wire range.
        """
        try:
            super().__init__(
                kind=kind,
                domain=domain,
                country=country,
                category=category,
                subcategory=subcategory,
                specific=specific,
                extra=extra,
            )
        except ValidationError as exc:
            _raise_entity_validation_error(exc)

    def as_tuple(self) -> EntityFields:
        """Return the seven numeric fields in DIS wire order."""
        return EntityFields(
            kind=self.kind,
            domain=self.domain,
            country=self.country,
            category=self.category,
            subcategory=self.subcategory,
            specific=self.specific,
            extra=self.extra,
        )

    def get_kind(self) -> EntityKind | None:
        """Return the built-in kind for this code, or None if unknown."""
        return create_entity_kind_from_number(self.kind)

    def get_domain(self) -> EntityDomain | None:
        """Return a platform-domain enum when defined; otherwise use catalog names."""
        return create_entity_domain_from_number(self.domain)

    def __str__(self) -> str:
        """Format all seven fields in dotted decimal notation."""
        return ".".join(str(value) for value in self.as_tuple())

    def to_string(self) -> str:
        """Format the complete code as seven dotted decimal fields."""
        return str(self)

    def to_key(self, *, signed: bool = True) -> EntityKey:
        """Pack all fields into a 64-bit key, signed by default."""
        return _pack_key(self.as_tuple(), signed=signed)

    def to_bytes(self) -> bytes:
        """Eight network-order DIS Entity Type bytes (not an entire PDU)."""
        return struct.pack(">BBHBBBB", *self.as_tuple())

    @classmethod
    def from_string(cls, enum_string: str, separator: str = ".") -> Self:
        """Parse seven decimal fields separated by the supplied delimiter."""
        return cls(*decimal_fields(enum_string, prefix=False, separator=separator))

    @classmethod
    def from_key(cls, key: int) -> Self:
        """Unpack a signed or unsigned 64-bit key, rejecting out-of-range values."""
        if not _is_integer(key):
            raise SisoRef010TypeError(
                "Key must be an integer, not a boolean",
                code="invalid_key_type",
                context={"value": key, "expected": "integer"},
            )
        if not -(1 << 63) <= key <= _UINT64_MAX:
            raise SisoRef010ValueError(
                "Key must fit a signed or unsigned 64-bit integer",
                code="key_out_of_range",
                context={"value": key, "minimum": -(1 << 63), "maximum": _UINT64_MAX},
            )
        return cls(*((key >> shift) & limit for shift, limit in zip(SHIFTS, LIMITS, strict=True)))

    @classmethod
    def from_bytes(cls, value: bytes | bytearray | memoryview) -> Self:
        """Decode exactly eight bytes in network byte order."""
        if not isinstance(cast(object, value), (bytes, bytearray, memoryview)):
            raise SisoRef010TypeError(
                "Use bytes, bytearray or memoryview for the eight wire bytes.",
                code="invalid_wire_type",
                context={"received_type": type(value).__name__},
            )
        length = value.nbytes if isinstance(value, memoryview) else len(value)
        if length != 8:
            raise SisoRef010ValueError(
                "Entity Type wire representation must contain exactly 8 bytes",
                code="invalid_wire_length",
                context={"length": length, "expected_length": 8},
            )
        # Python 3.15 requires a contiguous buffer for int.from_bytes().
        if isinstance(value, memoryview) and not value.c_contiguous:
            value = value.tobytes()
        return cls.from_key(int.from_bytes(value, "big"))


class EntityPrefixFields(TypedDict, total=False):
    """Keyword inputs for a contiguous prefix, preserving omitted keys and explicit nulls."""

    kind: int | None
    domain: int | None
    country: int | None
    category: int | None
    subcategory: int | None
    specific: int | None
    extra: int | None


class EntityTypePrefix(BaseModel):
    """A validated, contiguous prefix of the seven DIS entity fields."""

    model_config: ClassVar[ConfigDict] = ConfigDict(
        frozen=True, extra="forbid", validate_default=True, strict=True
    )

    kind: Annotated[
        KindCode | None,
        Field(ge=0, le=LIMITS[0], description="Entity kind code at the root of the hierarchy."),
    ] = None
    domain: Annotated[
        DomainCode | None, Field(ge=0, le=LIMITS[1], description="Domain code within the selected kind.")
    ] = None
    country: Annotated[
        CountryCode | None, Field(ge=0, le=LIMITS[2], description="Country code for this entity branch.")
    ] = None
    category: Annotated[
        CategoryCode | None,
        Field(ge=0, le=LIMITS[3], description="Category code within the kind, domain and country."),
    ] = None
    subcategory: Annotated[
        SubcategoryCode | None,
        Field(ge=0, le=LIMITS[4], description="Subcategory code under the selected category."),
    ] = None
    specific: Annotated[
        SpecificCode | None,
        Field(ge=0, le=LIMITS[5], description="Specific variant within the selected subcategory."),
    ] = None
    extra: Annotated[
        ExtraCode | None,
        Field(ge=0, le=LIMITS[6], description="Final discriminator within the selected specific variant."),
    ] = None

    def __init__(self, **data: Unpack[EntityPrefixFields]) -> None:
        """Supply consecutive fields by name, starting with kind."""
        try:
            super().__init__(**data)
        except ValidationError as exc:
            detail = exc.errors()[0]
            if detail["type"] in {"greater_than_equal", "less_than_equal"}:
                _raise_entity_validation_error(exc)
            name = str(detail["loc"][0]) if detail["loc"] else "prefix"
            raise SisoRef010ValueError(
                f"Invalid {name}: {detail['msg']}.",
                code="invalid_entity_field",
                context={"field": name, "value": detail["input"]},
            ) from exc

    @model_validator(mode="after")
    def validate_contiguous_fields(self) -> Self:
        """Reject supplied fields after the first omitted level."""
        gap = False
        for value in self.as_tuple():
            if value is None:
                gap = True
            elif gap:
                raise ValueError("Use contiguous fields starting with kind. For gaps use query_entities().")
        return self

    def as_tuple(self) -> EntityPrefixValues:
        """Return all seven positions with None for omitted fields."""
        return EntityPrefixValues(
            kind=self.kind,
            domain=self.domain,
            country=self.country,
            category=self.category,
            subcategory=self.subcategory,
            specific=self.specific,
            extra=self.extra,
        )

    @property
    def values(self) -> tuple[EntityFieldCode, ...]:
        """Supplied codes in hierarchy order, without trailing omissions."""
        return tuple(value for value in self.as_tuple() if value is not None)

    @property
    def depth(self) -> int:
        """Number of supplied fields, including explicit zeros."""
        return len(self.values)

    def to_entity(self) -> EntityType:
        """Complete the entity by filling omitted trailing fields with zeros."""
        values = self.values
        return EntityType(*values, *((0,) * (7 - len(values))))

    @classmethod
    def from_values(cls, values: Sequence[int]) -> Self:
        """Validate up to seven consecutive fields starting with the entity kind."""
        if len(values) > len(NAMES):
            raise SisoRef010ValueError(
                f"an entity prefix can contain at most {len(NAMES)} fields",
                code="invalid_prefix_length",
                context={"received": len(values), "maximum": len(NAMES)},
            )
        # Optional model fields represent omissions. A supplied sequence position cannot be omitted.
        if None in cast(Sequence[object], values):
            raise SisoRef010TypeError(
                "Omit trailing fields. Use query_entities() to skip earlier fields.",
                code="invalid_field_type",
                context={"index": values.index(None), "value": None},
            )
        return cls(**dict(zip(NAMES, values, strict=False)))


EntityInput: TypeAlias = EntityType | EntityTypePrefix | Sequence[int] | str


def _raise_entity_validation_error(error: ValidationError) -> NoReturn:
    """Keep the public TypeError/ValueError boundary while Pydantic checks fields."""
    detail = error.errors()[0]
    field = str(detail["loc"][0]) if detail["loc"] else "entity"
    value = detail.get("input")
    if detail["type"] == "int_type":
        raise SisoRef010TypeError(
            f"{field} must be an integer, not a boolean",
            code="invalid_field_type",
            context={"field": field, "value": value, "expected": "integer"},
        ) from error
    if detail["type"] in {"greater_than_equal", "less_than_equal"} and field in _FIELD_LIMITS:
        maximum = _FIELD_LIMITS[field]
        raise SisoRef010ValueError(
            f"{field} must be in 0..{maximum}, got {value}",
            code="field_out_of_range",
            context={"field": field, "value": value, "minimum": 0, "maximum": maximum},
        ) from error
    raise error
