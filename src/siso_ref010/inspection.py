"""Metadata-aware inspection of values in one parsed SISO-REF-010 edition."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, MutableMapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from functools import cached_property
from typing import Annotated, ClassVar, Literal, TypeAlias, cast

from pydantic import BaseModel, ConfigDict, Field, computed_field

from ._references import referenced_tables
from ._version import __version__
from .errors import SisoRef010TypeError, SisoRef010ValueError
from .models import _inputs
from .models._fields import NAMES
from .models._inputs import EntityInput, typed_entity
from .models.entity import EntityType, EntityTypePrefix
from .models.standard import (
    EntityBranch,
    EntityTypeStandard,
    EnumerationTable,
    EnumerationTableIndex,
    ReferenceEntry,
    SourceInfo,
    TableAnnotation,
)

__all__ = [
    "DiagnosticSeverity",
    "EditionAudit",
    "EditionDiagnostic",
    "EditionDiagnosticGroup",
    "EditionDiagnostics",
    "EditionExampleKind",
    "EditionIdentity",
    "EditionIdentityDiagnostics",
    "EditionIdentityGroup",
    "EditionInspectionExample",
    "EditionInspector",
    "EditionReport",
    "EditionSearchHit",
    "EditionSearchResults",
    "EditionSemanticCheck",
    "EditionSummary",
    "EditionTableResults",
    "EditionUUIDResults",
    "EditionValidation",
    "EditionValue",
    "EditionValueKind",
    "EditionValueResults",
    "EntityExplanation",
    "EntityResolution",
    "EnumerationTableInfo",
    "EnumerationValueResolution",
    "EnumerationValueStatus",
    "IdentityClassification",
    "ProvenanceStatus",
    "ResolutionMatchMode",
    "ResolutionStatus",
    "SemanticCheckStatus",
    "ValidationStatus",
]


_SourceOccurrence: TypeAlias = tuple[str, int | None, str | None]


class EditionValueKind(StrEnum):
    """Source collection to which an inspectable value belongs."""

    ENUMERATION = "enumeration"
    ENTITY_TYPE = "entity_type"


class ResolutionStatus(StrEnum):
    """Degree to which an entity code or prefix resolved in the edition."""

    EXACT = "exact"
    UNSPECIFIED = "unspecified"
    PARTIAL = "partial"
    UNKNOWN = "unknown"
    AMBIGUOUS = "ambiguous"


class ResolutionMatchMode(StrEnum):
    """How a hierarchy row satisfied a requested entity field."""

    DIRECT = "direct"
    GENERIC_COUNTRY = "generic_country"
    RANGE = "range"
    XREF = "xref"


class EnumerationValueStatus(StrEnum):
    """Outcome of selecting a table by UID and matching a code within it."""

    TABLE_NOT_FOUND = "table_not_found"
    AMBIGUOUS_TABLE = "ambiguous_table"
    EXACT = "exact"
    RANGE = "range"
    AMBIGUOUS_VALUE = "ambiguous_value"
    UNKNOWN = "unknown"


class DiagnosticSeverity(StrEnum):
    """Importance of an observation about a source edition."""

    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


class ProvenanceStatus(StrEnum):
    """Evidence available for the integrity of a selected edition."""

    BUNDLED_CHECKSUM_VERIFIED = "bundled_checksum_verified"
    UNVERIFIED = "unverified"


class ValidationStatus(StrEnum):
    """Outcome or availability of a source validation step."""

    PASSED = "passed"
    NOT_RUN = "not_run"
    UNVERIFIED = "unverified"


class SemanticCheckStatus(StrEnum):
    """Whether a semantic check ran, independent of its finding count."""

    CHECKED = "checked"
    NOT_RUN = "not_run"


class IdentityClassification(StrEnum):
    """Distinguish reuse of a source row from duplicate or conflicting identities."""

    SOURCE_RECORD_REUSE = "source_record_reuse"
    DUPLICATE_SOURCE_IDENTIFIER = "duplicate_source_identifier"
    CONFLICTING_SOURCE_RECORDS = "conflicting_source_records"
    LIBRARY_IDENTITY_COLLISION = "library_identity_collision"


class _InspectionModel(BaseModel):
    """Freeze inspection results and validate defaults across report sections."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid", validate_default=True)


class EditionIdentityGroup(_InspectionModel):
    """Repeated value identity with source-row and hierarchy-context evidence."""

    key: Annotated[str, Field(description="Grouping key for this repeated identity.")]
    uuid: Annotated[str | None, Field(description="Source UUID associated with this record, when present.")]
    identity_keys: Annotated[
        tuple[str, ...], Field(description="Library identities represented in this group.")
    ]
    classification: Annotated[
        IdentityClassification, Field(description="Explanation for the repeated or conflicting identity.")
    ]
    occurrences: Annotated[int, Field(description="Number of value paths represented by this group.")]
    repeated_uuid_occurrences: Annotated[
        int, Field(description="UUID occurrences beyond the first for each distinct UUID.")
    ]
    repeated_identity_key_occurrences: Annotated[
        int, Field(description="Library identity occurrences beyond the first for each key.")
    ]
    source_record_count: Annotated[
        int, Field(description="Distinct underlying source records represented in the group.")
    ]
    reference_context_occurrences: Annotated[
        int, Field(description="Occurrences reached through a reference to another table.")
    ]
    conflict_fields: Annotated[
        tuple[str, ...], Field(description="Source fields that disagree across these records.")
    ]
    sample_contexts: Annotated[
        tuple[str, ...], Field(description="Example paths illustrating where this identity occurs.")
    ]
    message: Annotated[str, Field(description="Human-readable explanation of the finding.")]


class EditionIdentityDiagnostics(_InspectionModel):
    """Counts and grouped evidence for repeated UUID and library identities."""

    checked: Annotated[bool, Field(description="Whether the identity analysis completed.")]
    error: Annotated[str | None, Field(description="Reason identity analysis could not complete, if any.")]
    inspected_records: Annotated[
        int | None, Field(description="Number of value paths examined for identity conflicts.")
    ]
    records_with_uuid: Annotated[int | None, Field(description="Value paths carrying a source UUID.")]
    distinct_uuid_values: Annotated[
        int | None, Field(description="Number of unique source UUIDs among the value paths.")
    ]
    repeated_uuid_occurrences: Annotated[
        int | None, Field(description="UUID occurrences beyond the first for each distinct UUID.")
    ]
    repeated_uuid_groups: Annotated[
        int | None, Field(description="Number of UUIDs shared by multiple occurrences.")
    ]
    distinct_value_identity_keys: Annotated[
        int | None, Field(description="Number of unique library identities across value paths.")
    ]
    repeated_identity_key_occurrences: Annotated[
        int | None, Field(description="Library identity occurrences beyond the first for each key.")
    ]
    source_record_reuse_groups: Annotated[
        int | None, Field(description="Groups explained by reuse of a single source record.")
    ]
    duplicate_source_identifier_groups: Annotated[
        int | None, Field(description="Groups sharing an identifier across duplicate records.")
    ]
    conflicting_source_record_groups: Annotated[
        int | None, Field(description="Groups with conflicting definitions in the source.")
    ]
    groups: Annotated[
        tuple[EditionIdentityGroup, ...],
        Field(description="Grouped evidence for repeated source or library identities."),
    ]


class EditionSemanticCheck(_InspectionModel):
    """Whether a named semantic integrity check ran and how many findings it had."""

    code: Annotated[str, Field(description="Stable identifier of the semantic check.")]
    status: Annotated[SemanticCheckStatus, Field(description="Whether the check ran against this edition.")]
    finding_count: Annotated[
        int | None, Field(description="Findings produced by the check, absent if it did not run.")
    ]
    description: Annotated[str, Field(description="Integrity condition examined by this check.")]


class EnumerationTableInfo(_InspectionModel):
    """Summary for one source enumeration table."""

    uid: Annotated[int, Field(description="Numeric identifier declared by the enumeration table.")]
    name: Annotated[str, Field(description="Enumeration table name as declared in the source.")]
    applicability: Annotated[
        str | None, Field(description="Source expression restricting where the table applies.")
    ]
    declared_size_bits: Annotated[
        int | None, Field(description="Width of a value in bits, if specified by the table.")
    ]
    entry_count: Annotated[int, Field(description="Number of entries represented in the table.")]
    range_count: Annotated[int, Field(description="Number of entries that declare an interval of codes.")]
    source: Annotated[
        SourceInfo, Field(description="Attributes and annotations preserved from the source element.")
    ]
    annotations: Annotated[
        tuple[TableAnnotation, ...], Field(description="Descriptions and headers attached to the table.")
    ]

    @property
    def declared_size(self) -> int | None:
        """Deprecated alias for the source-declared width in bits."""
        return self.declared_size_bits


class EditionValue(_InspectionModel):
    """One source value with its edition, table, hierarchy, and XML metadata."""

    kind: Annotated[
        EditionValueKind, Field(description="Whether this row describes an entity or an enumeration.")
    ]
    tag: Annotated[str, Field(description="Local XML name of the source element.")]
    value: Annotated[
        int | None, Field(description="Scalar code, absent for ranges and records without a single code.")
    ]
    value_min: Annotated[int | None, Field(description="Inclusive lower bound of a source range.")]
    value_max: Annotated[int | None, Field(description="Inclusive upper bound of a source range.")]
    description: Annotated[
        str | None, Field(description="Label supplied by the source record, when available.")
    ]
    table_uid: Annotated[int | None, Field(description="UID of the source enumeration table.")]
    table_name: Annotated[
        str | None, Field(description="Name of the associated source table, when available.")
    ]
    applicability: Annotated[
        str | None, Field(description="Source expression restricting where the table applies.")
    ]
    hierarchy_codes: Annotated[
        tuple[int, ...], Field(description="Numeric path to this entity, empty for enumeration values.")
    ]
    path: Annotated[
        tuple[str, ...], Field(description="Labels tracing this value through its source hierarchy.")
    ]
    uuid: Annotated[str | None, Field(description="Source UUID associated with this record, when present.")]
    status: Annotated[str | None, Field(description="Lifecycle status reported in the source, when present.")]
    deprecated: Annotated[bool, Field(description="Whether the source marks this value deprecated.")]
    footnote: Annotated[str | None, Field(description="Note attached to this source record.")]
    source: Annotated[
        SourceInfo, Field(description="Attributes and annotations preserved from the source element.")
    ]
    table_source: Annotated[
        SourceInfo | None, Field(description="Source metadata of the enclosing enumeration table.")
    ] = None
    table_annotations: Annotated[
        tuple[TableAnnotation, ...],
        Field(description="Descriptions and headers from the enclosing enumeration table."),
    ] = ()
    reference_source: Annotated[
        SourceInfo | None, Field(description="Source metadata of the cross-reference used to reach this row.")
    ] = None

    @property
    def entity(self) -> EntityType | EntityTypePrefix | None:
        """Return a scalar entity path. Ranges and enumeration rows have no single entity."""
        if self.kind != EditionValueKind.ENTITY_TYPE or self.value is None or not self.hierarchy_codes:
            return None
        return typed_entity(self.hierarchy_codes)

    @property
    def identity(self) -> str:
        """Return a stable best-effort key for comparing values across editions."""
        if self.uuid:
            return f"{self.kind.value}:uuid:{self.uuid.casefold()}"
        if self.hierarchy_codes:
            codes = ".".join(str(code) for code in self.hierarchy_codes)
            value = _value_key(self.value, self.value_min, self.value_max)
            return f"{self.kind.value}:path:{codes}:{value}"
        value = _value_key(self.value, self.value_min, self.value_max)
        return f"{self.kind.value}:table:{self.table_uid}:{value}"


class EditionSearchHit(EditionValue):
    """A matched value with the fields that caused it to match."""

    matched_fields: Annotated[
        tuple[str, ...], Field(description="Record fields that matched the search text.")
    ]


class EntityResolution(_InspectionModel):
    """Resolution outcome for a full entity code or contiguous field prefix."""

    code: Annotated[str, Field(description="Requested entity fields formatted as a dotted code.")]
    requested_fields: Annotated[
        tuple[int, ...],
        Field(
            exclude=True,
            repr=False,
            description="Original numeric fields retained without padding missing levels.",
        ),
    ] = ()
    status: Annotated[ResolutionStatus, Field(description="How completely the requested path resolved.")]
    requested_depth: Annotated[int, Field(description="Number of entity fields supplied by the caller.")]
    matched_depth: Annotated[int, Field(description="Number of hierarchy levels matched in this edition.")]
    is_prefix: Annotated[bool, Field(description="Whether a shorter request matched every supplied field.")]
    resolution_description: Annotated[
        str, Field(description="Explanation of the outcome and any unmatched fields.")
    ]
    matched_path: Annotated[
        tuple[EditionValue, ...],
        Field(description="Source rows along the resolved part of the entity hierarchy."),
    ]
    match_modes: Annotated[
        tuple[ResolutionMatchMode, ...], Field(description="How each matching row was selected.")
    ]
    unspecified_components: Annotated[
        tuple[str, ...], Field(description="Supplied components treated as unspecified by the resolver.")
    ]
    unresolved_components: Annotated[
        tuple[str, ...], Field(description="Supplied components the resolver could not match.")
    ]
    ambiguous_candidates: Annotated[
        tuple[EditionValue, ...],
        Field(description="Competing source rows where a unique path could not be selected."),
    ] = ()

    @property
    def entity(self) -> EntityType | EntityTypePrefix:
        """The requested code, retaining unknown fields and the original prefix depth."""
        return typed_entity(self.requested_fields or _inputs.entity_fields(self.code))

    @property
    def is_exact(self) -> bool:
        """Whether the supplied entity fields resolved exactly."""
        return self.status is ResolutionStatus.EXACT

    @computed_field
    @property
    def human_outcome(self) -> str:
        """Human-facing result label while preserving the stable status enum."""
        if self.is_prefix:
            return "Resolved prefix"
        return {
            ResolutionStatus.EXACT: "Exact match",
            ResolutionStatus.UNSPECIFIED: "Explicitly unspecified component",
            ResolutionStatus.UNKNOWN: "Unknown supplied component",
            ResolutionStatus.AMBIGUOUS: "Ambiguous match",
            ResolutionStatus.PARTIAL: "Partial resolution",
        }[self.status]

    @computed_field
    @property
    def not_supplied_components(self) -> tuple[str, ...]:
        """Trailing DIS fields omitted by the caller, regardless of match outcome."""
        return NAMES[self.requested_depth :]


class EnumerationValueResolution(_InspectionModel):
    """Resolve a value while keeping table identity and value ambiguity separate."""

    table_uid: Annotated[int, Field(description="UID of the source enumeration table.")]
    value: Annotated[int, Field(description="Numeric code looked up in the requested table.")]
    status: Annotated[
        EnumerationValueStatus, Field(description="Outcome of table selection and scalar or range matching.")
    ]
    table: Annotated[
        EnumerationTableInfo | None,
        Field(description="Unique matching table, absent if the UID is missing or ambiguous."),
    ]
    tables: Annotated[
        tuple[EnumerationTableInfo, ...], Field(description="Matching table definitions in source order.")
    ]
    matches: Annotated[
        tuple[EditionValue, ...],
        Field(description="Source rows whose scalar value or interval includes the requested code."),
    ]

    @property
    def is_exact(self) -> bool:
        """Whether a single scalar row matched the requested code exactly."""
        return self.status is EnumerationValueStatus.EXACT

    @property
    def match(self) -> EditionValue | None:
        """Return the unique scalar or range match, or None for other outcomes."""
        if (
            self.status in (EnumerationValueStatus.EXACT, EnumerationValueStatus.RANGE)
            and len(self.matches) == 1
        ):
            return self.matches[0]
        return None


class EditionExampleKind(StrEnum):
    """Lookup operation illustrated by an inspection example."""

    ENUMERATION_TABLE = "enumeration_table"
    ENUMERATION_VALUE = "enumeration_value"
    ENTITY_RESOLUTION = "entity_resolution"


class EditionInspectionExample(_InspectionModel):
    """A reproducible query and its typed result for one edition report."""

    kind: Annotated[EditionExampleKind, Field(description="Operation demonstrated by this example.")]
    query: Annotated[str, Field(description="Lookup input that reproduces this example.")]
    label: Annotated[str, Field(description="Purpose of the example in the edition report.")]
    status: Annotated[str | None, Field(description="Lookup outcome for examples that resolve a value.")]
    result: Annotated[
        EnumerationTableInfo | EnumerationValueResolution | EntityResolution,
        Field(description="Typed output obtained by running the example query."),
    ]


class EditionSummary(_InspectionModel):
    """Counts and identity for the parsed standard and its inspectable values."""

    title: Annotated[str, Field(description="Edition title declared by the source.")]
    date: Annotated[str, Field(description="Publication date declared by the source.")]
    namespace: Annotated[
        str | None, Field(description="XML namespace of the source document, when declared.")
    ]
    enumeration_tables: Annotated[
        int, Field(description="Number of enumeration table definitions in the edition.")
    ]
    enumeration_values: Annotated[int, Field(description="Number of inspectable enumeration value records.")]
    enumeration_ranges: Annotated[
        int, Field(description="Number of enumeration records representing code intervals.")
    ]
    entity_values: Annotated[int, Field(description="Number of inspectable entity value paths.")]
    entity_levels: Annotated[
        dict[str, int], Field(description="Entity value counts grouped by hierarchy level.")
    ]
    unclassified_entity_rows: Annotated[
        int, Field(description="Entity rows that could not be attributed to a hierarchy level.")
    ]
    deprecated_values: Annotated[int, Field(description="Value paths marked deprecated by the source.")]
    records_with_uuid: Annotated[int, Field(description="Value paths carrying a source UUID.")]
    distinct_uuid_values: Annotated[
        int, Field(description="Number of unique source UUIDs among the value paths.")
    ]
    distinct_value_identities: Annotated[
        int, Field(description="Number of unique library identities across value paths.")
    ]
    attached_reference_records: Annotated[
        int, Field(description="Records carrying metadata from a cross-reference.")
    ]
    change_request_entries: Annotated[int, Field(description="Number of recorded change request intervals.")]

    @computed_field
    @property
    def value_path_records(self) -> int:
        """Enumeration and entity inspection records, including expanded paths."""
        return self.enumeration_values + self.entity_values

    @computed_field
    @property
    def repeated_uuid_occurrences(self) -> int:
        """Excess UUID-bearing value/path occurrences beyond distinct UUIDs."""
        return max(self.records_with_uuid - self.distinct_uuid_values, 0)

    @computed_field
    @property
    def repeated_identity_key_occurrences(self) -> int:
        """Excess inspected records beyond distinct library identity keys."""
        return max(self.value_path_records - self.distinct_value_identities, 0)

    @property
    def values_with_uuid(self) -> int:
        """Deprecated alias for records_with_uuid."""
        return self.records_with_uuid

    @property
    def change_request_ranges(self) -> int:
        """Deprecated alias; counts source change-request entries, not only ranges."""
        return self.change_request_entries

    @property
    def unresolved_entity_values(self) -> int:
        """Deprecated alias; this is a source-row count, not lookup failures."""
        return self.unclassified_entity_rows


class EditionSearchResults(_InspectionModel):
    """Edition-scoped value search with total and bounded hits."""

    title: Annotated[str, Field(description="Edition title declared by the source.")]
    date: Annotated[str, Field(description="Publication date declared by the source.")]
    query: Annotated[str, Field(description="Search text used to select matching records.")]
    total: Annotated[int, Field(description="Number of matches before pagination or limiting.")]
    hits: Annotated[
        tuple[EditionSearchHit, ...], Field(description="Matching records included in this response.")
    ]
    limit: Annotated[
        int | None, Field(description="Maximum records requested, or null for an unbounded result.")
    ]
    offset: Annotated[int, Field(description="Number of matching records skipped before this page.")]

    @computed_field
    @property
    def returned(self) -> int:
        """Number of search hits included in this response."""
        return len(self.hits)

    @computed_field
    @property
    def truncated(self) -> bool:
        """Whether more search hits remain after this result."""
        return self.offset + len(self.hits) < self.total


class EditionTableResults(_InspectionModel):
    """Edition-scoped enumeration table listing."""

    title: Annotated[str, Field(description="Edition title declared by the source.")]
    date: Annotated[str, Field(description="Publication date declared by the source.")]
    query: Annotated[str | None, Field(description="Search text used to select matching records.")]
    total: Annotated[int, Field(description="Number of matches before pagination or limiting.")]
    tables: Annotated[
        tuple[EnumerationTableInfo, ...], Field(description="Matching table definitions in source order.")
    ]
    limit: Annotated[
        int | None, Field(description="Maximum records requested, or null for an unbounded result.")
    ]

    @computed_field
    @property
    def returned(self) -> int:
        """Number of matching tables included in this response."""
        return len(self.tables)

    @computed_field
    @property
    def truncated(self) -> bool:
        """Whether more matching tables remain after this result."""
        return self.returned < self.total


class EditionValueResults(_InspectionModel):
    """Edition-scoped value listing with explicit filters and limit."""

    title: Annotated[str, Field(description="Edition title declared by the source.")]
    date: Annotated[str, Field(description="Publication date declared by the source.")]
    kind: Annotated[
        EditionValueKind | None, Field(description="Filter restricting the result to one source record kind.")
    ]
    table_uid: Annotated[
        int | None, Field(description="Filter restricting the result to one enumeration table UID.")
    ]
    status: Annotated[str | None, Field(description="Source lifecycle status used to filter the results.")]
    deprecated: Annotated[
        bool | None, Field(description="Deprecation filter, absent when both states are included.")
    ]
    total: Annotated[int, Field(description="Number of matches before pagination or limiting.")]
    values: Annotated[
        tuple[EditionValue, ...], Field(description="Matching source records included in this response.")
    ]
    limit: Annotated[
        int | None, Field(description="Maximum records requested, or null for an unbounded result.")
    ]

    @computed_field
    @property
    def returned(self) -> int:
        """Number of matching values included in this response."""
        return len(self.values)

    @computed_field
    @property
    def truncated(self) -> bool:
        """Whether more matching values remain after this result."""
        return len(self.values) < self.total


class EditionUUIDResults(_InspectionModel):
    """Edition-scoped matches for one source UUID."""

    title: Annotated[str, Field(description="Edition title declared by the source.")]
    date: Annotated[str, Field(description="Publication date declared by the source.")]
    uuid: Annotated[str, Field(description="Source UUID requested by the caller.")]
    total: Annotated[int, Field(description="Number of matches before pagination or limiting.")]
    values: Annotated[
        tuple[EditionValue, ...], Field(description="Matching source records included in this response.")
    ]
    limit: Annotated[
        int | None, Field(description="Maximum records requested, or null for an unbounded result.")
    ]

    @computed_field
    @property
    def returned(self) -> int:
        """Number of matching UUID records included in this response."""
        return len(self.values)

    @computed_field
    @property
    def truncated(self) -> bool:
        """Whether more matching UUID records remain after this result."""
        return self.returned < self.total


class EntityExplanation(_InspectionModel):
    """Source rows that define the hierarchy path for one entity code."""

    entity: Annotated[str, Field(description="Dotted entity code or prefix being explained.")]
    description: Annotated[str, Field(description="Catalog label selected for the requested path.")]
    qualified_description: Annotated[str, Field(description="Catalog labels joined in hierarchy order.")]
    path: Annotated[tuple[EditionValue, ...], Field(description="Source rows supporting the explanation.")]
    resolution: Annotated[
        EntityResolution, Field(description="Detailed outcome including any unresolved fields.")
    ]

    @property
    def typed_entity(self) -> EntityType | EntityTypePrefix:
        """The typed counterpart to the dotted entity string."""
        return self.resolution.entity


class EditionDiagnostic(_InspectionModel):
    """One source-integrity or metadata observation."""

    code: Annotated[str, Field(description="Machine-readable identifier for this diagnostic.")]
    severity: Annotated[
        DiagnosticSeverity, Field(description="Importance assigned to this integrity finding.")
    ]
    message: Annotated[str, Field(description="Human-readable explanation of the finding.")]
    location: Annotated[str, Field(description="Source path identifying the affected element.")]
    table_uid: Annotated[int | None, Field(description="UID of the source enumeration table.")] = None
    table_name: Annotated[
        str | None, Field(description="Name of the associated source table, when available.")
    ] = None


class EditionDiagnosticGroup(_InspectionModel):
    """Compact aggregate for one severity, diagnostic code, and source table."""

    code: Annotated[str, Field(description="Machine-readable identifier for this diagnostic.")]
    severity: Annotated[
        DiagnosticSeverity, Field(description="Importance assigned to this integrity finding.")
    ]
    table_uid: Annotated[int | None, Field(description="UID of the source enumeration table.")]
    table_name: Annotated[
        str | None, Field(description="Name of the associated source table, when available.")
    ]
    count: Annotated[int, Field(description="Number of findings represented by this group.")]
    message: Annotated[str, Field(description="Human-readable explanation of the finding.")]
    sample_locations: Annotated[tuple[str, ...], Field(description="Example source paths with this finding.")]


class EditionDiagnostics(_InspectionModel):
    """Edition diagnostics with aggregate counts and a bounded finding page."""

    title: Annotated[str, Field(description="Edition title declared by the source.")]
    date: Annotated[str, Field(description="Publication date declared by the source.")]
    total: Annotated[int, Field(description="Number of matches before pagination or limiting.")]
    counts: Annotated[
        dict[str, int], Field(description="Total findings grouped by diagnostic code across all pages.")
    ]
    severity_counts: Annotated[
        dict[str, int], Field(description="Total findings grouped by severity across all pages.")
    ]
    groups: Annotated[
        tuple[EditionDiagnosticGroup, ...], Field(description="Findings grouped by code, severity and table.")
    ]
    findings: Annotated[
        tuple[EditionDiagnostic, ...], Field(description="Individual findings included in this page.")
    ]
    limit: Annotated[
        int | None, Field(description="Maximum records requested, or null for an unbounded result.")
    ]
    offset: Annotated[int, Field(description="Number of matching records skipped before this page.")]

    @computed_field
    @property
    def returned(self) -> int:
        """Number of findings included in this response."""
        return len(self.findings)

    @computed_field
    @property
    def truncated(self) -> bool:
        """Whether more findings remain after this result."""
        return self.offset + self.returned < self.total


class EditionIdentity(_InspectionModel):
    """Source identity and integrity metadata for one parsed edition."""

    title: Annotated[str, Field(description="Edition title declared by the source.")]
    date: Annotated[str, Field(description="Publication date declared by the source.")]
    namespace: Annotated[
        str | None, Field(description="XML namespace of the source document, when declared.")
    ]
    source_sha256: Annotated[
        str | None, Field(description="SHA-256 digest of the original XML bytes, when available.")
    ]
    source_evidence_registry: Annotated[
        str | None, Field(description="Location of the source evidence record, when available.")
    ] = None
    provenance_status: Annotated[
        ProvenanceStatus, Field(description="Level of verification established for the source.")
    ]
    edition_number: Annotated[int | None, Field(description="Bundled edition identifier, if known.")] = None
    package_version: Annotated[str, Field(description="Toolkit version that inspected this edition.")]


class EditionValidation(_InspectionModel):
    """Scope-labeled validation and provenance results for one parsed source."""

    xml_well_formedness: Annotated[ValidationStatus, Field(description="Outcome of parsing the source XML.")]
    typed_model_validation: Annotated[
        ValidationStatus, Field(description="Outcome of validation against the toolkit data model.")
    ]
    xsd_validation: Annotated[
        ValidationStatus, Field(description="Whether the source was validated against the XML schema.")
    ]
    bundled_integrity: Annotated[
        ProvenanceStatus, Field(description="Verification status of the bundled snapshot digest.")
    ]
    publisher_provenance: Annotated[
        ValidationStatus, Field(description="Whether the source was verified against publisher evidence.")
    ]
    typed_model_scope: Annotated[str, Field(description="Portion of the source covered by typed validation.")]
    semantic_checks: Annotated[
        tuple[EditionSemanticCheck, ...],
        Field(description="Integrity checks and finding counts for this edition."),
    ]


class EditionAudit(_InspectionModel):
    """Optional full table inventory and individual diagnostic findings."""

    enumeration_tables: Annotated[
        tuple[EnumerationTableInfo, ...],
        Field(description="Full inventory of enumeration table definitions."),
    ]
    diagnostics: Annotated[
        EditionDiagnostics, Field(description="Source integrity findings and aggregate counts.")
    ]


class EditionReport(_InspectionModel):
    """Concise, typed overview of one edition and its diagnostics."""

    identity: Annotated[EditionIdentity, Field(description="Edition and source provenance details.")]
    validation: Annotated[
        EditionValidation, Field(description="Outcomes and scope of checks applied to this source.")
    ]
    summary: Annotated[
        EditionSummary | None, Field(description="Edition statistics, absent if collection failed.")
    ]
    summary_error: Annotated[
        str | None, Field(description="Reason the edition statistics could not be computed, if any.")
    ]
    diagnostics: Annotated[
        EditionDiagnostics, Field(description="Source integrity findings and aggregate counts.")
    ]
    identity_diagnostics: Annotated[
        EditionIdentityDiagnostics, Field(description="Evidence for repeated UUIDs and value identities.")
    ]
    examples: Annotated[
        tuple[EditionInspectionExample, ...],
        Field(description="Reproducible lookups illustrating this edition."),
    ]
    audit: Annotated[
        EditionAudit | None, Field(description="Full table and finding details, when requested.")
    ] = None
    report_schema_version: Annotated[
        Literal[1], Field(description="Version of the edition inspection report schema.")
    ]


def _value_key(value: int | None, minimum: int | None, maximum: int | None) -> str:
    if value is not None:
        return str(value)
    if minimum is not None and maximum is not None:
        return f"{minimum}-{maximum}"
    return "none"


def _is_deprecated(source: SourceInfo) -> bool:
    return (source.get("deprecated") or "").casefold() in {"true", "1", "yes"}


def _edition_value(
    *,
    kind: EditionValueKind,
    entry: ReferenceEntry,
    path: tuple[str, ...],
    hierarchy_codes: tuple[int, ...] = (),
    table: EnumerationTable | None = None,
    applicability: str | None = None,
    reference_source: SourceInfo | None = None,
) -> EditionValue:
    source = entry.source
    return EditionValue(
        kind=kind,
        tag=entry.tag,
        value=entry.value,
        value_min=entry.value_min,
        value_max=entry.value_max,
        description=entry.description,
        table_uid=table.uid if table is not None else None,
        table_name=table.name if table is not None else None,
        applicability=applicability if applicability is not None else table.applicability if table else None,
        hierarchy_codes=hierarchy_codes,
        path=path,
        uuid=source.get("uuid"),
        status=source.get("status"),
        deprecated=_is_deprecated(source),
        footnote=source.get("footnote"),
        source=source,
        table_source=table.source if table is not None else None,
        table_annotations=table.annotations if table is not None else (),
        reference_source=reference_source,
    )


def _entry_has_value(entry: ReferenceEntry) -> bool:
    return entry.value is not None or (entry.value_min is not None and entry.value_max is not None)


def _walk_reference_entries(entries: Iterable[ReferenceEntry]) -> Iterator[ReferenceEntry]:
    for entry in entries:
        yield entry
        yield from _walk_reference_entries(entry.children)


def _walk_entries_with_location(
    entries: Iterable[ReferenceEntry], parent: str
) -> Iterator[tuple[ReferenceEntry, str]]:
    for index, entry in enumerate(entries):
        identity = (
            f"{entry.tag}[value={entry.value}]"
            if entry.value is not None
            else f"{entry.tag}[range={entry.value_min}..{entry.value_max}]"
            if entry.value_min is not None
            else f"{entry.tag}[index={index}]"
        )
        location = f"{parent}/{identity}"
        yield entry, location
        yield from _walk_entries_with_location(entry.children, location)


def _entry_numeric_values(entry: ReferenceEntry) -> Iterable[int]:
    if entry.value is not None:
        return (entry.value,)
    if entry.value_min is not None and entry.value_max is not None:
        return range(entry.value_min, entry.value_max + 1)
    return ()


def _walk_table_entries(
    table: EnumerationTable,
    entry: ReferenceEntry,
    parents: Iterable[str] = (),
) -> Iterator[EditionValue]:
    label = entry.description or f"<{entry.tag}>"
    path = (*parents, label)
    if _entry_has_value(entry):
        yield _edition_value(
            kind=EditionValueKind.ENUMERATION,
            entry=entry,
            path=(table.name, *path),
            table=table,
        )
    for child in entry.children:
        yield from _walk_table_entries(table, child, path)


def _walk_entity_records(
    enumerations_by_uid: EnumerationTableIndex,
    entry: ReferenceEntry,
    parents: Sequence[int],
    parent_path: Sequence[str],
    target: Sequence[int] | None = None,
) -> Iterator[
    tuple[ReferenceEntry, tuple[int, ...], tuple[str, ...], EnumerationTable | None, SourceInfo | None]
]:
    """Traverse source rows without constructing result models."""
    if target is not None and len(parents) >= len(target):
        return
    selected = target[len(parents)] if target is not None else None
    if entry.tag == "subcategory_xref":
        raw_uid = entry.source.get("xref")
        tables = referenced_tables(raw_uid, enumerations_by_uid)
        for table in tables:
            for row in table.entries:
                if selected is not None and selected not in _entry_numeric_values(row):
                    continue
                label = row.description or f"<{row.tag}>"
                if _entry_has_value(row):
                    codes = (*parents, row.value) if row.value is not None else tuple(parents)
                    yield row, codes, (*parent_path, label), table, entry.source
                for value in (selected,) if selected is not None else _entry_numeric_values(row):
                    for child in entry.children:
                        yield from _walk_entity_records(
                            enumerations_by_uid, child, (*parents, value), (*parent_path, label), target
                        )
        return
    if selected is not None and selected not in _entry_numeric_values(entry):
        return
    label = entry.description or f"<{entry.tag}>"
    path = (*parent_path, label)
    if _entry_has_value(entry):
        codes = (*parents, entry.value) if entry.value is not None else tuple(parents)
        yield entry, codes, path, None, None
    for value in (selected,) if selected is not None else _entry_numeric_values(entry):
        for child in entry.children:
            yield from _walk_entity_records(enumerations_by_uid, child, (*parents, value), path, target)


def _walk_entity_entries(
    enumerations_by_uid: EnumerationTableIndex,
    entry: ReferenceEntry,
    parents: Sequence[int],
    parent_path: Sequence[str],
    target: Sequence[int] | None = None,
) -> Iterator[EditionValue]:
    for row, codes, path, table, reference_source in _walk_entity_records(
        enumerations_by_uid, entry, parents, parent_path, target
    ):
        yield _edition_value(
            kind=EditionValueKind.ENTITY_TYPE,
            entry=row,
            path=path,
            hierarchy_codes=codes,
            table=table,
            applicability=table.applicability if table is not None else None,
            reference_source=reference_source,
        )


class EditionInspector:
    """Read-only queries over all enumeration and entity values in one edition."""

    standard: EntityTypeStandard
    provenance_status: ProvenanceStatus
    edition_number: int | None

    def __init__(
        self,
        standard: EntityTypeStandard,
        *,
        provenance_status: ProvenanceStatus | str = ProvenanceStatus.UNVERIFIED,
        edition_number: int | None = None,
    ) -> None:
        """Inspect a parsed standard with its known provenance and optional edition number."""
        self.standard = standard
        self.provenance_status = ProvenanceStatus(provenance_status)
        self.edition_number = edition_number

    @property
    def title(self) -> str:
        """Source title, empty when the source omits it."""
        return self.standard.title

    @property
    def date(self) -> str:
        """Publication date as text, empty when the source omits it."""
        return self.standard.date.isoformat() if self.standard.date is not None else ""

    def enumeration_tables(self, query: str | None = None) -> tuple[EnumerationTableInfo, ...]:
        """List tables, optionally matching their names or applicability text."""
        if query is not None and not isinstance(cast(object, query), str):
            raise SisoRef010TypeError("query must be a string or None", code="invalid_enumeration_query")
        normalized = query.casefold() if query is not None else None
        tables: list[EnumerationTableInfo] = []
        for table in self.standard.enumerations:
            if (
                normalized is not None
                and normalized not in " ".join((table.name, table.applicability or "")).casefold()
            ):
                continue
            tables.append(self._table_info(table))
        return tuple(tables)

    def enumeration_table_results(
        self, query: str | None = None, *, limit: int | None = None
    ) -> EditionTableResults:
        """List enumeration tables with total and bounded-result metadata."""
        _validate_limit(limit)
        tables = self.enumeration_tables(query)
        selected = tables if limit is None else tables[:limit]
        return EditionTableResults(
            title=self.title,
            date=self.date,
            query=query,
            total=len(tables),
            tables=selected,
            limit=limit,
        )

    def enumeration_table(self, uid: int) -> EnumerationTableInfo | None:
        """Return a table only when its UID uniquely identifies one source table."""
        _validate_nonnegative_integer(uid, "table UID")
        tables = self.enumeration_tables_by_uid(uid)
        return tables[0] if len(tables) == 1 else None

    def enumeration_tables_by_uid(self, uid: int) -> tuple[EnumerationTableInfo, ...]:
        """Return all definitions for a UID so duplicate identities stay visible."""
        _validate_nonnegative_integer(uid, "table UID")
        return tuple(self._table_info(row) for row in self.standard.enumerations if row.uid == uid)

    def _table_info(self, table: EnumerationTable) -> EnumerationTableInfo:
        rows = tuple(_walk_reference_entries(table.entries))
        return EnumerationTableInfo(
            uid=table.uid,
            name=table.name,
            applicability=table.applicability,
            declared_size_bits=table.size,
            entry_count=sum(_entry_has_value(entry) for entry in rows),
            range_count=sum(entry.value_min is not None for entry in rows),
            source=table.source,
            annotations=table.annotations,
        )

    @cached_property
    def _enumeration_values(self) -> tuple[EditionValue, ...]:
        values: list[EditionValue] = []
        for table in self.standard.enumerations:
            for entry in table.entries:
                values.extend(_walk_table_entries(table, entry))
        return tuple(values)

    @cached_property
    def _entity_values(self) -> tuple[EditionValue, ...]:
        values: list[EditionValue] = []
        enumerations_by_uid = self.standard.enumeration_uid_index
        for branch in self.standard.entity_types:
            prefix = (branch.kind, branch.domain, branch.country)
            path = (f"kind {branch.kind}", f"domain {branch.domain}", f"country {branch.country}")
            for entry in branch.categories:
                values.extend(_walk_entity_entries(enumerations_by_uid, entry, prefix, path))
        return tuple(values)

    @cached_property
    def _values(self) -> tuple[EditionValue, ...]:
        return (*self._enumeration_values, *self._entity_values)

    def entity_values(self) -> tuple[EditionValue, ...]:
        """Return source entity hierarchy rows without materializing enumeration rows."""
        return self._entity_values

    def values(
        self,
        *,
        kind: EditionValueKind | str | None = None,
        table_uid: int | None = None,
        status: str | None = None,
        deprecated: bool | None = None,
    ) -> tuple[EditionValue, ...]:
        """Return inspectable values, optionally filtered by kind and row metadata."""
        if table_uid is not None:
            _validate_nonnegative_integer(table_uid, "table UID")
        if status is not None and not isinstance(cast(object, status), str):
            raise TypeError("status must be a string or None")
        if deprecated is not None and not isinstance(cast(object, deprecated), bool):
            raise TypeError("deprecated must be a boolean or None")
        selected_kind = EditionValueKind(kind) if kind is not None else None
        source_values = (
            self._entity_values
            if selected_kind is EditionValueKind.ENTITY_TYPE
            else self._enumeration_values
            if selected_kind is EditionValueKind.ENUMERATION
            else self._values
        )
        return tuple(
            value
            for value in source_values
            if (selected_kind is None or value.kind is selected_kind)
            and (table_uid is None or value.table_uid == table_uid)
            and (status is None or value.status == status)
            and (deprecated is None or value.deprecated is deprecated)
        )

    def value_results(
        self,
        *,
        kind: EditionValueKind | str | None = None,
        table_uid: int | None = None,
        status: str | None = None,
        deprecated: bool | None = None,
        limit: int | None = 100,
    ) -> EditionValueResults:
        """Return filtered values with total, limit, and truncation information."""
        _validate_limit(limit)
        selected_kind = EditionValueKind(kind) if kind is not None else None
        values = self.values(
            kind=selected_kind,
            table_uid=table_uid,
            status=status,
            deprecated=deprecated,
        )
        selected = values if limit is None else values[:limit]
        return EditionValueResults(
            title=self.title,
            date=self.date,
            kind=selected_kind,
            table_uid=table_uid,
            status=status,
            deprecated=deprecated,
            total=len(values),
            values=selected,
            limit=limit,
        )

    def enumeration_rows(self, table_uid: int, *, value: int | None = None) -> tuple[EditionValue, ...]:
        """Return rows from one table, optionally matching a scalar or range value."""
        _validate_nonnegative_integer(table_uid, "table UID")
        if value is not None:
            _validate_nonnegative_integer(value, "enumeration value")
        rows = tuple(
            row
            for table in self.standard.enumerations
            if table.uid == table_uid
            for entry in table.entries
            for row in _walk_table_entries(table, entry)
        )
        if value is None:
            return rows
        return tuple(row for row in rows if _contains(row, value))

    def resolve_enumeration_value(self, table_uid: int, value: int) -> EnumerationValueResolution:
        """Resolve a value by UID, preserving missing and duplicate table definitions."""
        _validate_nonnegative_integer(table_uid, "table UID")
        _validate_nonnegative_integer(value, "enumeration value")
        tables = tuple(table for table in self.standard.enumerations if table.uid == table_uid)
        table_infos = tuple(self._table_info(table) for table in tables)
        matches = self.enumeration_rows(table_uid, value=value) if tables else ()
        if not tables:
            status = EnumerationValueStatus.TABLE_NOT_FOUND
        elif len(tables) > 1:
            status = EnumerationValueStatus.AMBIGUOUS_TABLE
        elif len(matches) > 1:
            status = EnumerationValueStatus.AMBIGUOUS_VALUE
        elif not matches:
            status = EnumerationValueStatus.UNKNOWN
        elif matches[0].value is not None:
            status = EnumerationValueStatus.EXACT
        else:
            status = EnumerationValueStatus.RANGE
        return EnumerationValueResolution(
            table_uid=table_uid,
            value=value,
            status=status,
            table=table_infos[0] if len(table_infos) == 1 else None,
            tables=table_infos,
            matches=matches,
        )

    def lookup_uuid(self, uuid: str) -> tuple[EditionValue, ...]:
        """Find every source value carrying a UUID, case-insensitively."""
        if not isinstance(cast(object, uuid), str):
            raise TypeError("uuid must be a string")
        normalized = uuid.casefold()
        return tuple(
            sorted(
                (value for value in self._values if value.uuid and value.uuid.casefold() == normalized),
                key=_stable_value_key,
            )
        )

    def uuid_results(self, uuid: str, *, limit: int | None = None) -> EditionUUIDResults:
        """Find UUID matches with an explicit result count and optional limit."""
        _validate_limit(limit)
        values = self.lookup_uuid(uuid)
        selected = values if limit is None else values[:limit]
        return EditionUUIDResults(
            title=self.title,
            date=self.date,
            uuid=uuid,
            total=len(values),
            values=selected,
            limit=limit,
        )

    @cached_property
    def _branches(self) -> dict[tuple[int, int], list[EntityBranch]]:
        """Keep source order across generic and country-specific branches."""
        groups: dict[tuple[int, int], list[EntityBranch]] = {}
        for branch in self.standard.entity_types:
            groups.setdefault((branch.kind, branch.domain), []).append(branch)
        return groups

    @cached_property
    def _tables(self) -> EnumerationTableIndex:
        return self.standard.enumeration_uid_index

    def entity_path(self, entity_fields: EntityInput) -> tuple[EditionValue, ...]:
        """Return matching source rows for four to seven ordered entity fields."""
        if isinstance(entity_fields, Sequence) and any(isinstance(value, bool) for value in entity_fields):
            raise SisoRef010TypeError(
                "entity_fields must contain integers, not booleans", code="invalid_field_type"
            )
        fields = _inputs.entity_fields(entity_fields)
        if len(fields) < 4:
            raise SisoRef010ValueError(
                "entity_fields must contain four through seven hierarchy values", code="invalid_path_length"
            )
        return self._matching_path(fields)

    def _matching_path(self, fields: tuple[int, ...]) -> tuple[EditionValue, ...]:
        matches: list[EditionValue] = []
        for branch in self._branches.get((fields[0], fields[1]), ()):
            if branch.country not in (0, fields[2]):
                continue
            prefix = (branch.kind, branch.domain, branch.country)
            path = (f"kind {branch.kind}", f"domain {branch.domain}", f"country {branch.country}")
            for entry in branch.categories:
                # Skip unrelated scalar categories before creating their traversal iterators.
                if entry.value is not None and entry.value != fields[3]:
                    continue
                matches.extend(_walk_entity_entries(self._tables, entry, prefix, path, fields))
        return tuple(sorted(matches, key=_entity_depth))

    def resolve_entity(self, entity_fields: EntityInput) -> EntityResolution:
        """Resolve a full entity code or prefix without hiding unknown components."""
        entity_fields = _inputs.entity_fields(entity_fields)
        if not entity_fields:
            raise SisoRef010ValueError(
                "Supply at least kind to resolve a prefix. Use kinds() to browse available codes.",
                code="empty_entity_prefix",
            )
        field_names = NAMES
        requested_code = ".".join(map(str, entity_fields))
        matched_path: list[EditionValue] = []
        ambiguous_candidates: tuple[EditionValue, ...] = ()
        unspecified_components: list[str] = []
        unresolved_components: list[str] = []
        match_modes: list[ResolutionMatchMode] = []
        matched_depth = 0
        stop_resolution = False

        for field_index in range(min(len(entity_fields), 3)):
            selected_value = entity_fields[field_index]
            component = field_names[field_index]
            if field_index == 0:
                known = self._has_enumeration_value("Entity Kind", selected_value) or any(
                    kind == selected_value for kind, _ in self._branches
                )
            elif field_index == 1:
                known = (entity_fields[0], selected_value) in self._branches
            else:
                known = self._has_enumeration_value("Country", selected_value) or any(
                    branch.country == selected_value
                    for branch in self._branches.get((entity_fields[0], entity_fields[1]), ())
                )
            if selected_value == 0 and not known:
                unspecified_components.extend(
                    field_names[index]
                    for index in range(field_index, len(entity_fields))
                    if entity_fields[index] == 0
                )
                unresolved_components.extend(
                    field_names[index]
                    for index in range(field_index + 1, len(entity_fields))
                    if entity_fields[index] != 0
                )
                stop_resolution = True
                break
            if not known:
                unresolved_components.append(component)
                unresolved_components.extend(
                    field_names[index]
                    for index in range(field_index + 1, len(entity_fields))
                    if entity_fields[index] != 0
                )
                break
            matched_depth = field_index + 1

        records: tuple[EditionValue, ...] = (
            self._matching_path(entity_fields)
            if len(entity_fields) >= 4 and not unresolved_components and not stop_resolution
            else ()
        )
        country_value = entity_fields[2] if len(entity_fields) > 2 else None

        for depth in range(4, len(entity_fields) + 1) if not stop_resolution else ():
            if unresolved_components:
                break
            field_index = depth - 1
            selected_value = entity_fields[field_index]
            candidates: tuple[EditionValue, ...] = tuple(
                row for row in records if _entity_depth(row) == depth
            )
            if not candidates:
                if selected_value == 0:
                    unspecified_components.extend(
                        field_names[index]
                        for index in range(field_index, len(entity_fields))
                        if entity_fields[index] == 0
                    )
                    unresolved_components.extend(
                        field_names[index]
                        for index in range(field_index + 1, len(entity_fields))
                        if entity_fields[index] != 0
                    )
                    break
                unresolved_components.extend(
                    field_names[index]
                    for index in range(field_index, len(entity_fields))
                    if entity_fields[index] != 0
                )
                break

            exact_country: tuple[EditionValue, ...] = tuple(
                row
                for row in candidates
                if country_value is not None
                and len(row.hierarchy_codes) > 2
                and row.hierarchy_codes[2] == country_value
            )
            generic_country: tuple[EditionValue, ...] = tuple(
                row for row in candidates if len(row.hierarchy_codes) > 2 and row.hierarchy_codes[2] == 0
            )
            if country_value not in (None, 0) and exact_country and generic_country:
                # entity_path preserves source order among rows at this depth.
                # Match catalog choices: the later country scope wins for this code.
                exact_order = max(index for index, row in enumerate(candidates) if row in exact_country)
                generic_order = max(index for index, row in enumerate(candidates) if row in generic_country)
                preferred = exact_country if exact_order > generic_order else generic_country
            else:
                preferred = exact_country or generic_country or candidates
            if not preferred:
                break
            if len(preferred) > 1:
                ambiguous_candidates = preferred
                unresolved_components.extend(
                    field_names[index]
                    for index in range(field_index, len(entity_fields))
                    if entity_fields[index] != 0
                )
                break

            matched = next(iter(preferred), None)
            if matched is None:
                break
            matched_path.append(matched)
            matched_depth = depth
            special_mode = False
            if (
                len(matched.hierarchy_codes) > 2
                and matched.hierarchy_codes[2] == 0
                and country_value is not None
                and country_value != 0
            ):
                match_modes.append(ResolutionMatchMode.GENERIC_COUNTRY)
                special_mode = True
            if matched.value_min is not None:
                match_modes.append(ResolutionMatchMode.RANGE)
                special_mode = True
            if matched.reference_source is not None:
                match_modes.append(ResolutionMatchMode.XREF)
                special_mode = True
            if not special_mode:
                match_modes.append(ResolutionMatchMode.DIRECT)

        if ambiguous_candidates:
            status = ResolutionStatus.AMBIGUOUS
        elif unresolved_components:
            status = ResolutionStatus.UNKNOWN
        elif unspecified_components:
            status = ResolutionStatus.UNSPECIFIED
        elif len(entity_fields) < 7:
            status = ResolutionStatus.PARTIAL
        else:
            status = ResolutionStatus.EXACT if len(entity_fields) == 7 else ResolutionStatus.PARTIAL

        return EntityResolution(
            code=requested_code,
            requested_fields=entity_fields,
            status=status,
            requested_depth=len(entity_fields),
            matched_depth=matched_depth,
            is_prefix=(
                len(entity_fields) < 7
                and status is ResolutionStatus.PARTIAL
                and matched_depth == len(entity_fields)
            ),
            resolution_description=_resolution_description(
                status,
                requested_depth=len(entity_fields),
                matched_depth=matched_depth,
                unspecified=tuple(dict.fromkeys(unspecified_components)),
                unresolved=tuple(dict.fromkeys(unresolved_components)),
                ambiguous_count=len(ambiguous_candidates),
            ),
            matched_path=tuple(matched_path),
            match_modes=tuple(dict.fromkeys(match_modes)),
            unspecified_components=tuple(unspecified_components),
            unresolved_components=tuple(unresolved_components),
            ambiguous_candidates=ambiguous_candidates,
        )

    @cached_property
    def _root_codes(self) -> dict[str, tuple[set[int], list[range]]]:
        """Index only the two root enumerations. Never expand a source range."""
        codes: dict[str, tuple[set[int], list[range]]] = {}
        for table in self.standard.enumerations:
            if table.name not in ("Country", "Entity Kind"):
                continue
            scalars, ranges = codes.setdefault(table.name, (set(), []))
            for entry in _walk_reference_entries(table.entries):
                if entry.value is not None:
                    scalars.add(entry.value)
                elif entry.value_min is not None and entry.value_max is not None:
                    ranges.append(range(entry.value_min, entry.value_max + 1))
        return codes

    def _has_enumeration_value(self, name: str, value: int) -> bool:
        codes = self._root_codes.get(name)
        return codes is not None and (value in codes[0] or any(value in span for span in codes[1]))

    def search(self, query: str, *, limit: int | None = 100, offset: int = 0) -> EditionSearchResults:
        """Search in stable order; see ``matched_fields`` on each result."""
        return self.search_page(query, limit=limit, offset=offset)

    def search_page(self, query: str, *, limit: int | None = 100, offset: int = 0) -> EditionSearchResults:
        """Search descriptions, identifiers, and metadata with pagination."""
        if not isinstance(cast(object, query), str):
            raise TypeError("query must be a string")
        _validate_limit(limit)
        _validate_nonnegative_integer(offset, "offset")
        normalized = query.casefold()
        matching_rows: list[tuple[EditionValue, tuple[str, ...]]] = []
        for value in self._values:
            fields = _search_fields(value, normalized)
            if fields:
                matching_rows.append((value, fields))
        matches = tuple(
            sorted(
                matching_rows,
                key=lambda item: _stable_value_key(item[0]),
            )
        )
        selected = matches[offset:] if limit is None else matches[offset : offset + limit]
        return EditionSearchResults(
            title=self.title,
            date=self.date,
            query=query,
            total=len(matches),
            hits=tuple(
                EditionSearchHit(**value.model_dump(), matched_fields=fields) for value, fields in selected
            ),
            limit=limit,
            offset=offset,
        )

    def diagnostics(
        self,
        *,
        limit: int | None = 100,
        offset: int = 0,
        code: str | None = None,
        table_uid: int | None = None,
        severity: DiagnosticSeverity | str | None = None,
    ) -> EditionDiagnostics:
        """Report and group source observations, with optional individual findings."""
        _validate_limit(limit)
        _validate_nonnegative_integer(offset, "offset")
        if code is not None and not isinstance(cast(object, code), str):
            raise TypeError("code must be a string or None")
        if table_uid is not None:
            _validate_nonnegative_integer(table_uid, "table UID")
        selected_severity = DiagnosticSeverity(severity) if severity is not None else None
        findings: list[EditionDiagnostic] = []

        def add(
            code_value: str,
            severity_value: DiagnosticSeverity,
            message: str,
            location: str,
            *,
            source_table_uid: int | None = None,
            source_table_name: str | None = None,
        ) -> None:
            findings.append(
                EditionDiagnostic(
                    code=code_value,
                    severity=severity_value,
                    message=message,
                    location=location,
                    table_uid=source_table_uid,
                    table_name=source_table_name,
                )
            )

        tables_by_uid: dict[int, list[EnumerationTable]] = {}
        for table in self.standard.enumerations:
            tables_by_uid.setdefault(table.uid, []).append(table)
        for uid, tables in sorted(tables_by_uid.items()):
            if len(tables) > 1:
                names = tuple(dict.fromkeys(table.name for table in tables))
                add(
                    "duplicate_table_uid",
                    DiagnosticSeverity.ERROR,
                    f"Enumeration UID {uid} is defined {len(tables)} times.",
                    f"enumeration[uid={uid}]",
                    source_table_uid=uid,
                    source_table_name=" / ".join(names),
                )

        source_locations: dict[str, list[_SourceOccurrence]] = {}
        source_uid_locations: dict[str, list[_SourceOccurrence]] = {}
        row_records: list[tuple[ReferenceEntry, str, int | None, str | None]] = []
        enum_uids = set(tables_by_uid)
        for table in self.standard.enumerations:
            table_location = f"enumeration[uid={table.uid}] {table.name!r}"
            context = (table.uid, table.name)
            _collect_source_uuid(source_locations, table.source, table_location, *context)
            _collect_source_uid(source_uid_locations, table.source, table_location, *context)
            for index, annotation in enumerate(table.annotations):
                annotation_location = f"{table_location}/annotation[{index}]"
                _collect_source_uuid(source_locations, annotation.source, annotation_location, *context)
                _collect_source_uid(source_uid_locations, annotation.source, annotation_location, *context)
            for entry, location in _walk_entries_with_location(table.entries, table_location):
                row_records.append((entry, location, *context))
                _collect_source_uuid(source_locations, entry.source, location, *context)
                _collect_source_uid(source_uid_locations, entry.source, location, *context)
                if entry.tag == "subcategory_xref":
                    raw_uid = entry.source.get("xref")
                    try:
                        resolved_uid = int(raw_uid) if raw_uid is not None else None
                    except ValueError:
                        resolved_uid = None
                    if resolved_uid not in enum_uids:
                        add(
                            "unresolved_enumeration_reference",
                            DiagnosticSeverity.ERROR,
                            f"Entity subcategory references missing enumeration UID {raw_uid!r}.",
                            location,
                            source_table_uid=table.uid,
                            source_table_name=table.name,
                        )
            _check_overlaps(table.entries, table_location, add, table_uid=table.uid, table_name=table.name)

        if self.standard.entity_table is not None:
            _collect_source_uuid(source_locations, self.standard.entity_table, "entity_table")
            _collect_source_uid(source_uid_locations, self.standard.entity_table, "entity_table")
        for branch in self.standard.entity_types:
            branch_location = f"entity[kind={branch.kind},domain={branch.domain},country={branch.country}]"
            _collect_source_uuid(source_locations, branch.source, branch_location)
            _collect_source_uid(source_uid_locations, branch.source, branch_location)
            for entry, location in _walk_entries_with_location(branch.categories, branch_location):
                row_records.append((entry, location, None, None))
                _collect_source_uuid(source_locations, entry.source, location)
                _collect_source_uid(source_uid_locations, entry.source, location)
                if entry.tag == "subcategory_xref":
                    raw_uid = entry.source.get("xref")
                    try:
                        resolved_uid = int(raw_uid) if raw_uid is not None else None
                    except ValueError:
                        resolved_uid = None
                    if resolved_uid not in enum_uids:
                        add(
                            "unresolved_enumeration_reference",
                            DiagnosticSeverity.ERROR,
                            f"Entity subcategory references missing enumeration UID {raw_uid!r}.",
                            location,
                        )
            _check_overlaps(branch.categories, branch_location, add)

        def common_table_context(
            occurrences: Iterable[_SourceOccurrence],
        ) -> tuple[int | None, str | None]:
            contexts = {(uid, name) for _, uid, name in occurrences}
            table_uids = {uid for uid, _ in contexts}
            if len(table_uids) == 1 and None not in table_uids:
                uid = next(iter(table_uids))
                names = sorted({name for _, name in contexts if name is not None})
                return uid, " / ".join(names) if names else None
            return next(iter(contexts)) if len(contexts) == 1 else (None, None)

        for uuid, occurrences in sorted(source_locations.items()):
            if len(occurrences) > 1:
                table_context = common_table_context(occurrences)
                add(
                    "duplicate_uuid",
                    DiagnosticSeverity.WARNING,
                    f"UUID {uuid!r} appears on {len(occurrences)} source records.",
                    "; ".join(location for location, _, _ in occurrences),
                    source_table_uid=table_context[0],
                    source_table_name=table_context[1],
                )
        for uid, occurrences in sorted(source_uid_locations.items()):
            if len(occurrences) > 1:
                table_context = common_table_context(occurrences)
                add(
                    "duplicate_source_uid",
                    DiagnosticSeverity.WARNING,
                    f"Source UID {uid!r} appears on {len(occurrences)} records.",
                    "; ".join(location for location, _, _ in occurrences),
                    source_table_uid=table_context[0],
                    source_table_name=table_context[1],
                )

        for entry, location, source_table_uid, source_table_name in row_records:
            if not _entry_has_value(entry):
                continue
            if not entry.description:
                add(
                    "missing_description",
                    DiagnosticSeverity.INFO,
                    "Value row has no description attribute; this may be intentionally unspecified.",
                    location,
                    source_table_uid=source_table_uid,
                    source_table_name=source_table_name,
                )
            if not entry.source.get("uuid"):
                add(
                    "missing_uuid",
                    DiagnosticSeverity.INFO,
                    "Value row has no UUID attribute.",
                    location,
                    source_table_uid=source_table_uid,
                    source_table_name=source_table_name,
                )

        if code is not None:
            findings = [finding for finding in findings if finding.code == code]
        if table_uid is not None:
            findings = [finding for finding in findings if finding.table_uid == table_uid]
        if selected_severity is not None:
            findings = [finding for finding in findings if finding.severity is selected_severity]

        severity_order = {
            DiagnosticSeverity.ERROR: 0,
            DiagnosticSeverity.WARNING: 1,
            DiagnosticSeverity.INFO: 2,
        }
        findings.sort(
            key=lambda item: (
                severity_order[item.severity],
                item.code,
                item.table_uid if item.table_uid is not None else -1,
                item.table_name or "",
                item.location,
                item.message,
            )
        )
        counts = dict(sorted(Counter(finding.code for finding in findings).items()))
        severity_counts = dict(sorted(Counter(finding.severity.value for finding in findings).items()))
        grouped: dict[tuple[DiagnosticSeverity, str, int | None, str | None], list[EditionDiagnostic]] = {}
        for finding in findings:
            key = (finding.severity, finding.code, finding.table_uid, finding.table_name)
            grouped.setdefault(key, []).append(finding)
        groups = tuple(
            EditionDiagnosticGroup(
                code=group_code,
                severity=group_severity,
                table_uid=group_table_uid,
                table_name=group_table_name,
                count=len(group_findings),
                message=group_findings[0].message,
                sample_locations=tuple(finding.location for finding in group_findings[:3]),
            )
            for (group_severity, group_code, group_table_uid, group_table_name), group_findings in sorted(
                grouped.items(),
                key=lambda item: (
                    severity_order[item[0][0]],
                    item[0][1],
                    item[0][2] if item[0][2] is not None else -1,
                    item[0][3] or "",
                ),
            )
        )
        page = findings[offset:] if limit is None else findings[offset : offset + limit]
        return EditionDiagnostics(
            title=self.title,
            date=self.date,
            total=len(findings),
            counts=counts,
            severity_counts=severity_counts,
            groups=groups,
            findings=tuple(page),
            limit=limit,
            offset=offset,
        )

    def identity_diagnostics(self) -> EditionIdentityDiagnostics:
        """Classify repeated UUIDs and value identities by their source evidence."""
        try:
            values = self._values
        except SisoRef010ValueError as error:
            return EditionIdentityDiagnostics(
                checked=False,
                error=str(error),
                inspected_records=None,
                records_with_uuid=None,
                distinct_uuid_values=None,
                repeated_uuid_occurrences=None,
                repeated_uuid_groups=None,
                distinct_value_identity_keys=None,
                repeated_identity_key_occurrences=None,
                source_record_reuse_groups=None,
                duplicate_source_identifier_groups=None,
                conflicting_source_record_groups=None,
                groups=(),
            )

        uuid_groups: dict[str, list[EditionValue]] = {}
        identity_groups: dict[str, list[EditionValue]] = {}
        for value in values:
            identity_groups.setdefault(value.identity, []).append(value)
            if value.uuid:
                uuid_groups.setdefault(value.uuid.casefold(), []).append(value)

        groups: list[EditionIdentityGroup] = []
        for uuid, rows in sorted(uuid_groups.items()):
            if len(rows) < 2:
                continue
            groups.append(_identity_group(f"uuid:{uuid}", rows, uuid=uuid))

        # UUID identities are already covered above. This second pass catches
        # collisions in the library's path/value fallback key for UUID-less rows.
        for identity, rows in sorted(identity_groups.items()):
            if len(rows) < 2 or any(row.uuid for row in rows):
                continue
            groups.append(_identity_group(f"identity:{identity}", rows, uuid=None))

        groups.sort(key=lambda group: group.key)
        records_with_uuid = sum(bool(value.uuid) for value in values)
        distinct_uuids = len(uuid_groups)
        repeated_uuid_occurrences = max(records_with_uuid - distinct_uuids, 0)
        repeated_identity_occurrences = sum(max(len(rows) - 1, 0) for rows in identity_groups.values())
        return EditionIdentityDiagnostics(
            checked=True,
            error=None,
            inspected_records=len(values),
            records_with_uuid=records_with_uuid,
            distinct_uuid_values=distinct_uuids,
            repeated_uuid_occurrences=repeated_uuid_occurrences,
            repeated_uuid_groups=sum(len(rows) > 1 for rows in uuid_groups.values()),
            distinct_value_identity_keys=len(identity_groups),
            repeated_identity_key_occurrences=repeated_identity_occurrences,
            source_record_reuse_groups=sum(
                group.classification is IdentityClassification.SOURCE_RECORD_REUSE for group in groups
            ),
            duplicate_source_identifier_groups=sum(
                group.uuid is not None
                and group.classification
                in {
                    IdentityClassification.DUPLICATE_SOURCE_IDENTIFIER,
                    IdentityClassification.CONFLICTING_SOURCE_RECORDS,
                }
                for group in groups
            ),
            conflicting_source_record_groups=sum(
                group.classification is IdentityClassification.CONFLICTING_SOURCE_RECORDS for group in groups
            ),
            groups=tuple(groups),
        )

    def report(self, *, audit: bool = False) -> EditionReport:
        """Build a presentation-independent report, optionally including full audit rows."""
        try:
            summary = self.summary()
            summary_error = None
        except SisoRef010ValueError as error:
            summary = None
            summary_error = str(error)
        diagnostics = self.diagnostics(limit=0)
        identity_diagnostics = self.identity_diagnostics()
        semantic_checks = _semantic_checks(diagnostics, identity_diagnostics)
        audit_data = (
            EditionAudit(
                enumeration_tables=self.enumeration_tables(),
                diagnostics=self.diagnostics(limit=None),
            )
            if audit
            else None
        )
        return EditionReport(
            identity=EditionIdentity(
                title=self.title,
                date=self.date,
                namespace=self.standard.namespace,
                source_sha256=self.standard.source_sha256,
                source_evidence_registry=(
                    "data/standards/PROVENANCE.json"
                    if self.provenance_status is ProvenanceStatus.BUNDLED_CHECKSUM_VERIFIED
                    else None
                ),
                provenance_status=self.provenance_status,
                edition_number=self.edition_number,
                package_version=__version__,
            ),
            validation=EditionValidation(
                xml_well_formedness=(
                    ValidationStatus.PASSED
                    if self.standard.xml_parse_succeeded is True
                    else ValidationStatus.NOT_RUN
                ),
                typed_model_validation=ValidationStatus.PASSED,
                xsd_validation=ValidationStatus.NOT_RUN,
                bundled_integrity=ProvenanceStatus(self.provenance_status),
                publisher_provenance=ValidationStatus.UNVERIFIED,
                typed_model_scope=(
                    "Pydantic field parsing and declared bounds; valid scalar/range shape; "
                    "ordered change-request ranges. Source-reference, identifier, and overlap "
                    "checks are reported separately as semantic checks."
                ),
                semantic_checks=semantic_checks,
            ),
            summary=summary,
            summary_error=summary_error,
            diagnostics=diagnostics,
            identity_diagnostics=identity_diagnostics,
            examples=self.inspection_examples(),
            audit=audit_data,
            report_schema_version=1,
        )

    def inspection_examples(self) -> tuple[EditionInspectionExample, ...]:
        """Select deterministic, edition-backed inspection examples."""
        examples: list[EditionInspectionExample] = []
        tables = self.enumeration_tables()
        unique_tables = tuple(
            table for table in tables if len(self.enumeration_tables_by_uid(table.uid)) == 1
        )
        annotated = next((table for table in unique_tables if table.annotations), None)
        selected_table = annotated or (unique_tables[0] if unique_tables else None)
        if selected_table is not None:
            examples.append(
                EditionInspectionExample(
                    kind=EditionExampleKind.ENUMERATION_TABLE,
                    query=str(selected_table.uid),
                    label=selected_table.name,
                    status=None,
                    result=selected_table,
                )
            )

        range_example: tuple[int, int] | None = None
        for candidate_table in sorted(self.standard.enumerations, key=lambda item: (item.uid, item.name)):
            if len(self.enumeration_tables_by_uid(candidate_table.uid)) != 1:
                continue
            candidate_rows = sorted(
                (
                    row
                    for entry in candidate_table.entries
                    for row in _walk_table_entries(candidate_table, entry)
                    if row.value_min is not None and row.value_max is not None
                ),
                key=_stable_value_key,
            )
            if candidate_rows:
                row = candidate_rows[0]
                if row.value_min is not None and row.value_max is not None:
                    range_example = (
                        candidate_table.uid,
                        row.value_min + (row.value_max - row.value_min) // 2,
                    )
                    break
        if range_example is not None:
            range_resolution = self.resolve_enumeration_value(*range_example)
        else:
            range_resolution = None
        if range_resolution is not None and range_resolution.matches:
            value_row = range_resolution.matches[0]
            examples.append(
                EditionInspectionExample(
                    kind=EditionExampleKind.ENUMERATION_VALUE,
                    query=f"{range_resolution.table_uid}, {range_resolution.value}",
                    label=value_row.description or "<no description>",
                    status=range_resolution.status.value,
                    result=range_resolution,
                )
            )

        try:
            entity_values = self.values(kind=EditionValueKind.ENTITY_TYPE)
        except SisoRef010ValueError:
            entity_values = ()
        entity_hit = next(
            (
                value
                for value in sorted(entity_values, key=_stable_value_key)
                if value.tag == "category" and len(value.hierarchy_codes) == 4 and value.value is not None
            ),
            None,
        )
        if entity_hit is None:
            entity_hit = next(
                (
                    value
                    for value in sorted(entity_values, key=_stable_value_key)
                    if len(value.hierarchy_codes) in {4, 5, 6} and value.value is not None
                ),
                None,
            )
        if entity_hit is not None:
            entity_fields = entity_hit.hierarchy_codes[:7]
            resolution = self.resolve_entity(entity_fields)
            label = (
                " / ".join(row.description for row in resolution.matched_path if row.description)
                or "<no matching source description>"
            )
            examples.append(
                EditionInspectionExample(
                    kind=EditionExampleKind.ENTITY_RESOLUTION,
                    query=resolution.code,
                    label=label,
                    status=resolution.status.value,
                    result=resolution,
                )
            )
        return tuple(examples)

    def summary(self) -> EditionSummary:
        """Return counts for the edition's tables and inspectable values."""
        values = self._values
        enumeration_values = tuple(value for value in values if value.kind is EditionValueKind.ENUMERATION)
        entity_values = tuple(value for value in values if value.kind is EditionValueKind.ENTITY_TYPE)
        level_names = {4: "categories", 5: "subcategories", 6: "specifics", 7: "extras"}
        tag_names = {
            "category": "categories",
            "category_range": "categories",
            "subcategory": "subcategories",
            "subcategory_range": "subcategories",
            "specific": "specifics",
            "specific_range": "specifics",
            "extra": "extras",
            "extra_range": "extras",
        }
        entity_level = tuple(
            tag_names.get(value.tag, level_names.get(_entity_depth(value), "unresolved"))
            for value in entity_values
        )
        level_counts = Counter(entity_level)
        sources_with_change_requests = {
            id(value.source): value.source for value in values if value.source.change_requests
        }
        return EditionSummary(
            title=self.title,
            date=self.date,
            namespace=self.standard.namespace,
            enumeration_tables=len(self.standard.enumerations),
            enumeration_values=len(enumeration_values),
            enumeration_ranges=sum(value.value_min is not None for value in enumeration_values),
            entity_values=len(entity_values),
            entity_levels={
                name: level_counts.get(name, 0)
                for name in ("categories", "subcategories", "specifics", "extras")
            },
            unclassified_entity_rows=level_counts.get("unresolved", 0),
            deprecated_values=sum(value.deprecated for value in values),
            records_with_uuid=sum(bool(value.uuid) for value in values),
            distinct_uuid_values=len({value.uuid.casefold() for value in values if value.uuid}),
            distinct_value_identities=len({value.identity for value in values}),
            attached_reference_records=sum(value.reference_source is not None for value in values),
            change_request_entries=sum(
                len(source.change_requests) for source in sources_with_change_requests.values()
            ),
        )


@dataclass(frozen=True, slots=True)
class _SourceRecordSignature:
    """Comparable, context-free fields from one parsed source row."""

    tag: str
    value: int | None
    value_min: int | None
    value_max: int | None
    description: str | None
    table_uid: int | None
    applicability: str | None
    status: str | None
    deprecated: bool
    footnote: str | None
    attributes: tuple[tuple[str, str], ...]
    metadata: tuple[tuple[str, str], ...]
    change_requests: tuple[tuple[int, int], ...]

    def differing_fields(self, other: _SourceRecordSignature) -> tuple[str, ...]:
        """Return the semantic field names whose values differ."""
        fields: list[str] = []
        if self.tag != other.tag:
            fields.append("tag")
        if self.value != other.value:
            fields.append("value")
        if self.value_min != other.value_min:
            fields.append("value_min")
        if self.value_max != other.value_max:
            fields.append("value_max")
        if self.description != other.description:
            fields.append("description")
        if self.table_uid != other.table_uid:
            fields.append("table_uid")
        if self.applicability != other.applicability:
            fields.append("applicability")
        if self.status != other.status:
            fields.append("status")
        if self.deprecated != other.deprecated:
            fields.append("deprecated")
        if self.footnote != other.footnote:
            fields.append("footnote")
        if self.attributes != other.attributes:
            fields.append("attributes")
        if self.metadata != other.metadata:
            fields.append("metadata")
        if self.change_requests != other.change_requests:
            fields.append("change_requests")
        return tuple(fields)


def _source_record_signature(value: EditionValue) -> _SourceRecordSignature:
    """Fields that describe a source row, excluding its expanded hierarchy context."""
    return _SourceRecordSignature(
        tag=value.tag,
        value=value.value,
        value_min=value.value_min,
        value_max=value.value_max,
        description=value.description,
        table_uid=value.table_uid,
        applicability=value.applicability,
        status=value.status,
        deprecated=value.deprecated,
        footnote=value.footnote,
        attributes=tuple(sorted((key, item) for key, item in value.source.attributes if key != "uuid")),
        metadata=value.source.metadata,
        change_requests=tuple((request.minimum, request.maximum) for request in value.source.change_requests),
    )


def _identity_group(
    key: str,
    rows: Sequence[EditionValue],
    *,
    uuid: str | None,
) -> EditionIdentityGroup:
    by_source: dict[int, list[EditionValue]] = {}
    for row in rows:
        by_source.setdefault(id(row.source), []).append(row)
    signatures: dict[int, _SourceRecordSignature] = {
        source_id: _source_record_signature(source_rows[0]) for source_id, source_rows in by_source.items()
    }
    first_signature = next(iter(signatures.values()))
    conflict_fields = tuple(
        sorted(
            {
                field
                for signature in signatures.values()
                for field in first_signature.differing_fields(signature)
            }
        )
    )
    if len(by_source) == 1:
        classification = IdentityClassification.SOURCE_RECORD_REUSE
        message = "One XML source row is represented by multiple inspection records or hierarchy contexts."
    elif conflict_fields:
        classification = IdentityClassification.CONFLICTING_SOURCE_RECORDS
        message = (
            "Distinct source rows sharing this identifier have differing semantic fields."
            if uuid is not None
            else "Distinct source rows sharing this library key have differing semantic fields."
        )
    elif uuid is None:
        classification = IdentityClassification.LIBRARY_IDENTITY_COLLISION
        message = "Multiple XML source rows share one UUID-less library identity key."
    else:
        classification = IdentityClassification.DUPLICATE_SOURCE_IDENTIFIER
        message = "The same UUID is assigned to multiple distinct source rows with equivalent fields."

    identity_counts = Counter(row.identity for row in rows)
    contexts = tuple(sorted({_identity_context(row) for row in rows}))[:3]
    return EditionIdentityGroup(
        key=key,
        uuid=uuid,
        identity_keys=tuple(sorted(identity_counts)),
        classification=classification,
        occurrences=len(rows),
        repeated_uuid_occurrences=max(len(rows) - 1, 0) if uuid is not None else 0,
        repeated_identity_key_occurrences=sum(max(count - 1, 0) for count in identity_counts.values()),
        source_record_count=len(by_source),
        reference_context_occurrences=sum(row.reference_source is not None for row in rows),
        conflict_fields=conflict_fields,
        sample_contexts=contexts,
        message=message,
    )


def _identity_context(value: EditionValue) -> str:
    label = value.description or f"<{value.tag}>"
    if value.kind is EditionValueKind.ENUMERATION:
        return f"enumeration UID {value.table_uid} {value.table_name}: {label}"
    code = ".".join(map(str, value.hierarchy_codes))
    return f"entity {code}: {label}"


def _semantic_checks(
    diagnostics: EditionDiagnostics,
    identity: EditionIdentityDiagnostics,
) -> tuple[EditionSemanticCheck, ...]:
    descriptions = {
        "duplicate_table_uid": "Enumeration table UIDs were checked for duplicate definitions.",
        "unresolved_enumeration_reference": (
            "Entity subcategory cross-references were checked against table UIDs."
        ),
        "duplicate_uuid": "Source XML records were checked for repeated UUID attributes.",
        "duplicate_source_uid": "Source XML records were checked for repeated UID attributes.",
        "overlapping_values": "Scalar and ranged values were checked for overlaps within their source scope.",
        "possible_value_alias": (
            "Repeated scalar values were checked for reciprocal alias labels; candidates remain ambiguous."
        ),
        "missing_description": "Value rows were checked for absent descriptions; absence may be intentional.",
        "missing_uuid": "Value rows were checked for absent UUID attributes.",
    }
    checks = [
        EditionSemanticCheck(
            code=code,
            status=SemanticCheckStatus.CHECKED,
            finding_count=diagnostics.counts.get(code, 0),
            description=description,
        )
        for code, description in descriptions.items()
    ]
    identity_checks = (
        (
            "source_record_reuse",
            "Repeated inspection identities were checked for reuse of one parsed XML source row.",
            identity.source_record_reuse_groups,
        ),
        (
            "duplicate_source_identifier",
            "Repeated UUIDs were checked for assignment to multiple distinct XML source rows.",
            identity.duplicate_source_identifier_groups,
        ),
        (
            "conflicting_source_records",
            "Repeated identifiers were checked for differences in semantic source-row fields.",
            identity.conflicting_source_record_groups,
        ),
    )
    checks.extend(
        EditionSemanticCheck(
            code=code,
            status=SemanticCheckStatus.CHECKED if identity.checked else SemanticCheckStatus.NOT_RUN,
            finding_count=count if identity.checked else None,
            description=description,
        )
        for code, description, count in identity_checks
    )
    return tuple(checks)


def _contains(value: EditionValue, candidate: int) -> bool:
    if value.value is not None:
        return value.value == candidate
    return (
        value.value_min is not None
        and value.value_max is not None
        and value.value_min <= candidate <= value.value_max
    )


def _resolution_description(
    status: ResolutionStatus,
    *,
    requested_depth: int,
    matched_depth: int,
    unspecified: Sequence[str],
    unresolved: Sequence[str],
    ambiguous_count: int,
) -> str:
    if status is ResolutionStatus.EXACT:
        return "All seven requested components matched source records."
    if status is ResolutionStatus.PARTIAL:
        return (
            f"The supplied {requested_depth}-component prefix matched a known entity path; "
            "the caller did not request the remaining components."
        )
    if status is ResolutionStatus.UNSPECIFIED:
        return (
            f"Matched {matched_depth} source components; zero-filled components "
            f"({', '.join(unspecified)}) are unspecified in this edition."
        )
    if status is ResolutionStatus.AMBIGUOUS:
        return (
            f"Found {ambiguous_count} source candidates at matched depth {matched_depth}; "
            "no single interpretation was selected."
        )
    unresolved_text = ", ".join(unresolved) or "an unknown component"
    return (
        f"Matched {matched_depth} of {requested_depth} requested components; "
        f"unresolved component(s) {unresolved_text} have no source match in this edition."
    )


def _validate_limit(limit: int | None) -> None:
    if isinstance(limit, bool) or (
        limit is not None and (not isinstance(cast(object, limit), int) or limit < 0)
    ):
        raise ValueError("limit must be a nonnegative integer or None")


def _validate_nonnegative_integer(value: int, label: str) -> None:
    if isinstance(value, bool) or not isinstance(cast(object, value), int):
        raise SisoRef010TypeError(
            f"{label} must be an integer",
            code="invalid_integer_type",
            context={"field": label, "value": value},
        )
    if value < 0:
        raise SisoRef010ValueError(
            f"{label} must be nonnegative", code="negative_integer", context={"field": label, "value": value}
        )


def _collect_source_uuid(
    locations: MutableMapping[str, list[_SourceOccurrence]],
    source: SourceInfo,
    location: str,
    table_uid: int | None = None,
    table_name: str | None = None,
) -> None:
    uuid = source.get("uuid")
    if uuid:
        locations.setdefault(uuid.casefold(), []).append((location, table_uid, table_name))


def _collect_source_uid(
    locations: MutableMapping[str, list[_SourceOccurrence]],
    source: SourceInfo,
    location: str,
    table_uid: int | None = None,
    table_name: str | None = None,
) -> None:
    uid = source.get("uid")
    if uid:
        locations.setdefault(uid.casefold(), []).append((location, table_uid, table_name))


def _check_overlaps(
    entries: Iterable[ReferenceEntry],
    parent: str,
    add: Callable[..., None],
    *,
    table_uid: int | None = None,
    table_name: str | None = None,
) -> None:
    intervals: list[tuple[int, int, str, str, str | None, bool]] = []
    for index, entry in enumerate(entries):
        identity = (
            f"{entry.tag}[value={entry.value}]"
            if entry.value is not None
            else f"{entry.tag}[range={entry.value_min}..{entry.value_max}]"
            if entry.value_min is not None
            else f"{entry.tag}[index={index}]"
        )
        location = f"{parent}/{identity}"
        if entry.value is not None:
            intervals.append(
                (
                    entry.value,
                    entry.value,
                    location,
                    entry.description or entry.tag,
                    entry.source.get("uuid"),
                    True,
                )
            )
        elif entry.value_min is not None and entry.value_max is not None:
            intervals.append(
                (
                    entry.value_min,
                    entry.value_max,
                    location,
                    entry.description or entry.tag,
                    entry.source.get("uuid"),
                    False,
                )
            )
        _check_overlaps(
            entry.children,
            location,
            add,
            table_uid=table_uid,
            table_name=table_name,
        )
    intervals.sort()
    for index, left in enumerate(intervals):
        for right in intervals[index + 1 :]:
            if right[0] > left[1]:
                break
            if right[0] <= left[1]:
                add(
                    "overlapping_values",
                    DiagnosticSeverity.WARNING,
                    f"{left[3]!r} ({left[0]}..{left[1]}) overlaps {right[3]!r} ({right[0]}..{right[1]}).",
                    f"{left[2]} <> {right[2]}",
                    source_table_uid=table_uid,
                    source_table_name=table_name,
                )
                if (
                    left[5]
                    and right[5]
                    and left[0] == left[1] == right[0] == right[1]
                    and left[4] is not None
                    and right[4] is not None
                    and left[4].casefold() != right[4].casefold()
                    and _has_reciprocal_alias_labels(left[3], right[3])
                ):
                    add(
                        "possible_value_alias",
                        DiagnosticSeverity.INFO,
                        f"Scalar code {left[0]} has reciprocal alias descriptions across distinct UUIDs "
                        f"{left[4]!r} and {right[4]!r}: {left[3]!r} / {right[3]!r}. This is a review hint; "
                        "the lookup remains ambiguous.",
                        f"{left[2]} <> {right[2]}",
                        source_table_uid=table_uid,
                        source_table_name=table_name,
                    )


def _alias_description(description: str) -> tuple[str, str] | None:
    match = re.fullmatch(r"\s*(.*?)\s*\(\s*aka\s+([^()]*)\)\s*", description, flags=re.IGNORECASE)
    if match is None:
        return None
    primary = " ".join(re.findall(r"[a-z0-9]+", match.group(1).casefold()))
    alias = " ".join(re.findall(r"[a-z0-9]+", match.group(2).casefold()))
    return (primary, alias) if primary and alias and primary != alias else None


def _has_reciprocal_alias_labels(first: str, second: str) -> bool:
    first_alias = _alias_description(first)
    second_alias = _alias_description(second)
    return (
        first_alias is not None
        and second_alias is not None
        and first_alias[0] == second_alias[1]
        and first_alias[1] == second_alias[0]
    )


def _search_fields(value: EditionValue, normalized: str) -> tuple[str, ...]:
    source_attributes = " ".join(item for pair in value.source.attributes for item in pair)
    source_metadata = " ".join(item for pair in value.source.metadata for item in pair)
    reference_attributes = (
        " ".join(item for pair in value.reference_source.attributes for item in pair)
        if value.reference_source is not None
        else ""
    )
    reference_metadata = (
        " ".join(item for pair in value.reference_source.metadata for item in pair)
        if value.reference_source is not None
        else ""
    )
    table_attributes = (
        " ".join(item for pair in value.table_source.attributes for item in pair)
        if value.table_source is not None
        else ""
    )
    table_metadata = (
        " ".join(item for pair in value.table_source.metadata for item in pair)
        if value.table_source is not None
        else ""
    )
    fields = (
        ("description", value.description or ""),
        ("table_name", value.table_name or ""),
        ("applicability", value.applicability or ""),
        ("uuid", value.uuid or ""),
        ("status", value.status or ""),
        ("footnote", value.footnote or ""),
        ("annotation", " ".join(annotation.text for annotation in value.table_annotations)),
        ("source_attribute", source_attributes),
        ("source_metadata", source_metadata),
        ("reference_attribute", reference_attributes),
        ("reference_metadata", reference_metadata),
        ("table_attribute", table_attributes),
        ("table_metadata", table_metadata),
        ("path", " ".join(value.path)),
        ("hierarchy_code", " ".join(str(code) for code in value.hierarchy_codes)),
        ("value", _value_key(value.value, value.value_min, value.value_max)),
    )
    return tuple(name for name, text in fields if text and (not normalized or normalized in text.casefold()))


def _stable_value_key(value: EditionValue) -> tuple[object, ...]:
    return (
        value.kind.value,
        value.table_uid if value.table_uid is not None else -1,
        value.hierarchy_codes,
        value.value if value.value is not None else value.value_min if value.value_min is not None else -1,
        value.value_max if value.value_max is not None else -1,
        value.tag,
        value.description or "",
        value.uuid or "",
        value.path,
    )


def _entity_depth(value: EditionValue) -> int:
    """Return the hierarchy depth including a range's represented field."""
    if value.kind is not EditionValueKind.ENTITY_TYPE:
        return len(value.hierarchy_codes)
    if value.value is None and value.value_min is not None:
        return len(value.hierarchy_codes) + 1
    return len(value.hierarchy_codes)
