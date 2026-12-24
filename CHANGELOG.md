# Changelog

## Unreleased

- Accept separate numeric fields in `inspect entity`, `key` and `history --entity`.
  Show collection-specific `list` examples in help and error messages.
- Walk through exact lookups, name searches, prefix choices and wire bytes in the
  quick start, Python examples and CLI guide.
- Add named fields to edition iteration, entity and prefix tuples, and domain rows. Indexing, tuple equality and unpacking still work. Breaking change for direct typed construction of `CatalogData`. The `domain_rows` type now requires `siso_ref010.projection.DomainRow(kind, choice)`. Replace exact `type(result) is tuple` checks with `isinstance(result, tuple)`.
- Read edition numbers lazily. Pass a tuple to `iter_editions` if later changes to a mutable version list should be ignored. Search hits now share source metadata with inspected values.
- Expose named `SearchPath` and `QualifiedLabels` results from the catalog.
- Reject unknown Python review filters with `invalid_review_filter` instead of silently returning an empty page. The CLI uses the same domains.
- Breaking change for malformed `EntityType` calls. Native Python argument binding raises `TypeError` for missing or unexpected fields. Callers that handled only Pydantic `ValidationError` for these cases must also handle `TypeError`. Valid positional, keyword and mixed calls are unchanged.
- Document public results in JSON Schema and validate model defaults.
- Breaking change for callers that mutate exception diagnostics. Error codes and contexts are final, and the context mapping is read-only. Use `dict(exc.context)` to make a writable copy.
- Report match status and depth on descriptions. Add `describe_exact()`,
  `iter_descriptions()`, typed hierarchy navigation and search source depth.
- Accept numeric CLI fields, packed keys, wire hex and JSON Lines. Add
  `--exact` and the `--kind` query alias. CLI `--qualified` now shows
  unspecified zeros. The Python `qualified_description` remains available.
- Validate field widths on inspection and prefix paths. Bound description
  caching and visit matching source branches during resolution.
- Accept numeric field tuples for entity lookups, choices, encoding and history.
  Add `describe_key()` and `describe_bytes()` for packed keys and DIS Entity Type bytes.
- Add named lookups, typed results, hierarchy navigation and enumeration browsing.
  Support `kind` alongside the existing `entity_kind` filter.
- Add ordered batch descriptions with optional per-item errors and a display label
  that distinguishes missing zeros from unknown nonzero values. Keep legacy labels.
- Keep packed keys through description search and decode only the requested hits.
- Stream completed XML tables and entity branches to reduce cold-start memory while preserving the full source model, validation, ordering, and exact XML retrieval.
- Share immutable change-request annotations within a parse, and add reproducible cold-start benchmarks with all-edition model-parity checks.
- Compact validated source-model field tracking and share repeated XML tag strings without sharing mutable field sets.
- Track first and repeated exact-code lookup latency alongside current RSS and retained Python allocations, both before and after optional structured-query warmup.
- Use absolute repository links in the package description while retaining local README links in the checkout.

## 0.1.0a0

- Add entity and enumeration value histories and pairwise edition diffs with JSON/text CLI output, filters, and UUID-based move/recode recognition.
- Retain enumeration table description/header annotations for inspection and comparison.
- Derive the package version from Git tags with setuptools-scm; expose the source edition on each selected API instance.
- Use Pydantic v2 for bounded entity fields, validated source records, and automatic model serialization.
- Use Pydantic `model_dump()` directly for API and CLI JSON output, including nested seven-field entity values.
- Use named keyword arguments for low-level `create_key()` calls and expose the info result as `CatalogInfo`.
- Build immutable `CatalogData` through a functional projection, leaving `EntityTypeCatalog` as a lookup facade.
- Use nominal integer code types and an `EntityTypePrefix` model to keep field domains distinct in APIs and lookup maps.
- Parse SISO-REF-010 into a structured source model that retains all enum tables, entity hierarchy, ranges, metadata, change requests, and cross-references.
- Build entity lookup choices from the Entity Types hierarchy, resolving subcategory enumeration references instead of mixing unrelated category tables into the catalog.
- Remove flattened JSON catalog import/export and the CLI parse-to-JSON command; alternate data sources are loaded directly from XML.
- Add the v37 C2 Logical Object entity kind to the source-aligned kind model.
- Use official SISO-REF-010-v37 XML and XSD as packaged source data.
- Load the bundled lookup catalog directly from the XML.
- Remove the embedded catalog snapshot, copied JavaScript source, and comparison harness.
- Add typed Python exceptions and validate the packaged XML against its XSD in CI.
