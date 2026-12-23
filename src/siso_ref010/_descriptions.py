"""Per-edition description data and streaming lookup error handling."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from functools import lru_cache
from typing import Annotated, ClassVar, Literal, TypedDict, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from .catalog import ReferenceCatalog
from .errors import SisoRef010Error, SisoRef010TypeError, SisoRef010ValueError
from .inspection import EditionInspector, ResolutionStatus
from .models._fields import NAMES
from .models._inputs import EntityInput
from .models.entity import EntityFields, EntityType, EntityTypePrefix


class DescriptionData(TypedDict):
    description: str
    qualified_description: str
    display_description: str
    country_name: str
    kind_name: str
    domain_name: str
    status: ResolutionStatus
    matched_depth: int
    unspecified_components: tuple[str, ...]
    unresolved_components: tuple[str, ...]


def description_lookup(
    catalog: ReferenceCatalog, inspector: EditionInspector | None
) -> Callable[[EntityFields], DescriptionData]:
    """Bound the working set. Never retain caller models or share result bookkeeping."""

    @lru_cache(maxsize=512)
    def lookup(fields: EntityFields) -> DescriptionData:
        # Only field values belong in the LRU. A caller's subclass can carry unrelated state.
        item = EntityType(*fields)
        description = catalog.get_description_of(item)
        labels = catalog.qualified_labels(item)
        resolution = inspector.resolve_entity(item) if inspector is not None else None
        return DescriptionData(
            description=description,
            qualified_description=labels.legacy,
            display_description=labels.display,
            country_name=catalog.get_country_name(item.country),
            kind_name=catalog.get_kind_name(item.kind),
            domain_name=catalog.get_domain_name(item),
            status=resolution.status if resolution else ResolutionStatus.UNKNOWN,
            matched_depth=resolution.matched_depth if resolution else 0,
            unspecified_components=resolution.unspecified_components if resolution else (),
            unresolved_components=resolution.unresolved_components if resolution else NAMES,
        )

    return lookup


class EntityLookupError(BaseModel):
    """One failed lookup in an ordered batch. Indexes start at zero."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid", validate_default=True)

    index: Annotated[int, Field(description="Zero-based position of the failing input in the batch.")]
    code: Annotated[str, Field(description="Machine-readable identifier for this diagnostic.")]
    message: Annotated[str, Field(description="Human-readable description of the lookup failure.")]
    context: Annotated[
        dict[str, object], Field(description="Additional diagnostic values supplied by the failed lookup.")
    ] = Field(default_factory=dict)


_T = TypeVar("_T")


def stream(
    describe: Callable[[EntityInput], _T],
    entities: Iterable[EntityInput],
    errors: Literal["raise", "collect"],
) -> Iterator[_T | EntityLookupError]:
    """Catch only lookup errors. A producer failure is never a failed row."""
    if errors not in ("raise", "collect"):
        raise SisoRef010ValueError('errors must be "raise" or "collect"', code="invalid_batch_errors")
    if isinstance(entities, (str, bytes, bytearray, memoryview, EntityType, EntityTypePrefix)):
        raise SisoRef010TypeError(
            "Pass an iterable of entity codes, or use describe() for one entity.",
            code="invalid_batch_input",
        )
    for index, entity in enumerate(entities):
        try:
            result = describe(entity)
        except SisoRef010Error as exc:
            if errors == "raise":
                raise type(exc)(str(exc), code=exc.code, context={**exc.context, "index": index}) from exc
            yield EntityLookupError(index=index, code=exc.code, message=str(exc), context=dict(exc.context))
        else:
            yield result
