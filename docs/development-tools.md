# Development tools

Tools are grouped by the system they serve:

## `tools.siso_ref010`

These maintain or verify this library's edition data, package, public APIs, and
performance. Examples include:

- `build_standards_pack`: generate or check the compressed editions pack.
- `check_bundled_standards`, `check_bundled_edges`, and `check_standards_xsd`:
  validate bundled edition data and API behavior.
- `check_standards_provenance`: compare local editions with recorded upstream
  sources.
- `check_installed` and `installed_consumer_smoke`: verify built distributions.
- `build_diff_reports` and `package_diff_reports`: generate comparison
  artifacts.
- `benchmark_entity_queries`, `benchmark_snapshot_loading`,
  `benchmark_cold_start`, and `benchmark_steady_state`: measure query behavior, loading latency, and
  fresh-process allocation peaks. See [cold-start performance](cold-start-performance.md)
  for alternatives and measurement limits, and
  [exact lookups and steady-state memory](lookup-performance.md) for ongoing
  before/after latency and retained-memory comparisons.
- `standard_metadata`: typed models shared by the metadata tools.

Run a tool from the repository root with `python -m`, for example:

```sh
python -m tools.siso_ref010.check_bundled_standards
python -m tools.siso_ref010.build_standards_pack --check
```

Historical XSD inputs used by the library checks are in
`tools/siso_ref010/standards-xsds/`.

## `tools.repo_hygiene`

These check selected high-confidence repository conventions and generated-file
hygiene. The hygiene checker reports only the patterns it currently recognizes;
it is a focused regression check, not a general detector for every durability
or hardcoding problem. This group includes `check_repository_hygiene`, its
acknowledgement baseline, and the Markdown/link checker invoked by pre-commit.

```sh
python -m tools.repo_hygiene.check_repository_hygiene
python -m tools.repo_hygiene.check_markdown
```

## Public API checks

Keep each public module's static `__all__` immediately after imports.
Ruff checks export ordering and Google-style docstrings. The tests in
`tests/test_public_api.py` also inspect re-exports, annotated types,
Pydantic field descriptions and default validation. Run them with
`python -m pytest tests/test_public_api.py`.

### Public type ownership

Expose the original domain type from its owner or through an intentional
public re-export. Check identity across supported import paths. Keep a
separate representation only when it serves a distinct contract.

The pack builder and reader share `SnapshotEdition` and `SnapshotIndex`
from `siso_ref010.snapshots`. Importing them must work before the index
exists. The public `siso_ref010.catalog` module reads the index for its
version constants, so core lookup code imports the catalog implementation
directly. `BundledEdition` retains the public summary fields used by API
clients, while `SnapshotEdition` includes the pack offset.

### Import direction and timing

Import dependencies at module scope. Keep shared models independent of their
consumers. Only the package entry point and tools may depend on the CLI from
outside it. The runtime package must remain independent of the tools.
`tests/test_dependencies.py` checks these boundaries and detects cycles in
explicit imports, including imports inside guards. Run it alongside the
public API tests to check runtime annotation resolution.

Ruff enforces `PLC0415`. The benchmark drivers have a narrow exception for
imports under measurement and for parent-only edition discovery. A cold
child must start its clock or allocation trace before loading the library.
The benchmark workload imports its dependencies eagerly when the timed
stage starts. The steady-state driver runs unchanged against a selected
checkout, so it loads that checkout inside the trace. Platform-specific
RSS measurement uses the standard `resource` module where available.

### Environment and configuration

The library and CLI define no application environment variables. Select an
edition and source through the Python API or CLI arguments. If a setting is
added, resolve it once at that boundary and pass typed values inward. Keep
one declaration for its name, default, validation and precedence. A settings
model can own that declaration. Exclude secrets from output and diagnostics.

`tools/siso_ref010/_environment.py` selects the system, temporary directory
and locale variables passed to benchmark and offline consumer processes.
Benchmarks keep executable lookup for Git and load the requested checkout.
Offline checks use the virtual environment's executables and disable pip
configuration files. Neither child environment inherits credentials or
overrides for Python's home or import path. The steady-state driver imports
the helper next to the script when comparing with an older checkout.

Source builds are a separate integration boundary. `setup.py` prepends
`src` to the pack builder's `PYTHONPATH` and preserves the build frontend's
environment so its isolated dependencies remain available. The source
distribution intentionally omits repository tools.

### Constants and shared state

Use `Final` for module constants and `_UPPER_CASE` for module-private names.
A constant shared between modules may use `UPPER_CASE` inside a private
module. It stays internal to the package. Declare supported constants in
the public module's `__all__`. Use immutable values where contents must
stay stable. `Final` alone only checks reassignment.

- `BUNDLED_STANDARD_SOURCE` is a stateless default. The two public catalog
  version constants describe the index at catalog import time.
- Package data is fixed during a process. Snapshot loading caches the index
  and successful pack verification once and retains at most four XML
  payloads to avoid repeated decompression.
- Bundled catalogs share projections under a lock to avoid duplicate
  construction. Weak references release unused editions. Keep caches tied
  to individual API instances when results depend on their chosen catalog.

Review changes to public constants, configuration names, defaults,
precedence and observable state lifetimes for compatibility.

### Python 3.11 compatibility exception

This project retains Python 3.11 support for existing consumers. Raising
the minimum to the engineering baseline of 3.12 would exclude supported
installations. Python 3.11 cannot parse native type aliases or type
parameters. Use `TypeAlias` and `TypeVar` until the minimum is raised in
a breaking release. Derive choices from direct literal aliases with
`get_args(Alias)` on this baseline. Use `Self` for factories that construct
the receiving class. Change the package metadata, Ruff, both Pyright
projects, CI endpoints and installation guide together at that point.

### Constructor and data contracts

Use Pydantic's generated constructor unless the supported Python input
differs from the stored model. `EntityType` accepts positional integers
in wire order. `EntityTypePrefix` accepts integer keywords while preserving
the distinction between omitted fields and explicit nulls for
`exclude_unset`. Both models expose nominal codes after validation.
Keep the runtime and static call signatures in sync and test both.

Preserve domain values through lookups. Use explicit result and error
variants for structured output, then serialize at the CLI boundary. Review
changes to diagnostics, required fields, aliases, stored types and output
formats for compatibility. Record breaking changes in the changelog.

### Named records, snapshots and copying

Use named fields for distinct roles, including records stored inside
collections. Use a named tuple for positional compatibility and a dataclass
with keyword-only fields for ordinary internal records. Construct and read
records by name. Public record types need an import path and tests for
field access and existing unpacking behavior. Keep dictionary contracts
at boundaries such as JSON envelopes and typed keyword forwarding.

Use the catalog constructor when subclassing so initialization can establish
additional state. Only the base catalog can reuse a bundled projection by
skipping initialization.

The following positional formats support existing callers and protocols.

- Catalog mappings accept ordinary `(kind, domain)` keys. Requiring a
  nominal key type would invalidate existing typed dictionary lookups.
- XML attributes and metadata retain ordered name/value pairs, including
  duplicate metadata. These pairs interoperate with `dict()`, existing
  `SourceInfo` constructors and the published two-item JSON arrays.
- Edition diff schema 5 stores change-request bounds as two-item arrays.
  Keep `ChangeRequest` objects in inspection and project their bounds when
  preparing the serialized diff record.
- DIS paths are variable-length code sequences in wire order. Full
  seven-position results expose named fields. Python also defines the
  positional pickle reduction protocol used by the exception types.

Reuse immutable records and ordered results. Take a snapshot when retaining
a one-shot prefix, sharing a read-only index or hashing a mutable byte buffer.
Copying a Pydantic model with `model_copy(update=...)` requires trusted
updates. Search hits retain typed source records. Separate XML occurrences
need independent Pydantic field tracking, as described in the
[parser memory notes](cold-start-performance.md#parser-strategy-and-compatibility).

## Shared orchestration

`tools.ci` coordinates repository checks and package verification. It remains
at the top level because it runs both tool groups along with pytest, Ruff, and
Pyright. These tools and the repository's tests are for a source checkout; the
published sdist intentionally omits them and contains only what is needed to
build and install the library.
