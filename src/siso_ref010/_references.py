"""Enumeration cross-reference resolution shared by inspection and projection."""

from .errors import SisoRef010ValueError
from .models.standard import EnumerationTable, EnumerationTableIndex


def referenced_tables(
    xref: str | None, enumerations_by_uid: EnumerationTableIndex
) -> tuple[EnumerationTable, ...]:
    try:
        uid = int(xref) if xref is not None else None
    except ValueError:
        uid = None
    tables = enumerations_by_uid.get(uid, ()) if uid is not None else ()
    if not tables:
        raise SisoRef010ValueError(
            f"Unresolved SISO enumeration cross-reference: {xref!r}",
            code="unresolved_enumeration_reference",
            context={"xref": xref},
        )
    return tables
