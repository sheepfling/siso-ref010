# Code layout

The package follows the data from the source standard to the user-facing API:

```mermaid
flowchart LR
    Source["StandardSource"] --> XML["versioned XML bytes"]
    XML --> Parser["parsing/xml.py"]
    Parser --> Standard["EntityTypeStandard"]
    Standard --> Projection["build_catalog_data()"]
    Projection --> Data["CatalogData"]
    Data --> Catalog["ReferenceCatalog"]
    Catalog --> API["SisoRef010API"]
    Standard --> QueryBackend["EntityQueryBackend"]
    QueryBackend --> API
    API --> CLI["cli/"]
```

## Modules

- `sources.py` defines the versioned retrieval protocol and the bundled XZ source.
- `snapshots.py` verifies the index and compressed pack, then retrieves one
  edition's XML bytes on demand.
- `models/standard.py` defines immutable Pydantic models for the source XML.
- `parsing/xml.py` converts XML into an `EntityTypeStandard` and reports source errors.
  Its `PathInput` alias is shared by the file loaders and exported from `parsing`.
- `projection.py` contains the transformations from a standard to lookup indexes.
  `build_catalog_data()` returns a frozen `CatalogData` with read-only mappings
  and typed `CatalogChild` records keyed by entity prefix.
- `_catalog.py` implements `ReferenceCatalog` over the immutable `CatalogData`
  projection. `catalog.py` exports the catalog API and reads the bundled
  versions from the index. Building the index only needs `snapshots.py`
  and must work without those constants.
- `models/_fields.py` defines the wire order, widths and decimal syntax.
  `models/_inputs.py` normalizes complete codes and contiguous prefixes.
- `models/entity.py` defines the seven-field DIS `EntityType` and its key,
  string, and byte representations. It owns `EntityInput` for lookup calls.
- `models/codes.py` defines nominal integer types so kind, country, domain, and
  hierarchy-code mappings remain distinct to static type checkers.
- `api.py` combines catalog operations into immutable Pydantic results.
  Each API caches up to 512 `EntityDescription` results by numeric fields.
  A lookup returns a fresh result with the caller's entity and independent
  field tracking. The first lookup after a catalog rebuild replaces the cache.
- `query_backend.py` defines the swappable source-record query contract and the
  default in-memory implementation with per-field postings and range indexes.
- `inspection.py` queries the preserved edition source model for table, row,
  UUID, metadata, and hierarchy evidence without flattening away source ranges.
- `comparison.py` builds histories and identity-aware pairwise differences by
  reading editions through the versioned source interface.
- `cli/` is a one-way adapter over the Python API. The public package does not
  import it. `_arguments.py` builds the command parser, `_app.py` dispatches and
  handles process exits, `_text.py` presents human output, and `_output.py`
  serializes JSON results and errors. The current `argparse` frontend has no
  extra runtime dependencies; a Typer/Rich frontend can replace these adapters
  without changing the API result models.

## Processing rule

Data transformations take explicit inputs and return new data models. The
projection does not mutate the parsed standard or an existing catalog. When a
catalog is reinitialized, it builds the replacement projection first and then
swaps it in, so failed builds leave the existing catalog usable. Query caches
stay inside the lookup facade and do not change the projected data.

Retrieval, parsing, and projection are separate steps: `StandardSource` selects
bytes by version; the parser constructs the source model; the projection builds
the lookup view. `SisoRef010API.iter_editions()` applies one query to selected
versions without eagerly parsing every edition.

Descriptions and hierarchy choices use the mapping indexes in
`ReferenceCatalog`. The inspector resolves a code by following matching
branches in source order, including generic country entries and references.
It indexes the kind and country tables on first use. A single description
does not materialize the full set of edition rows.

Structured entity searches go through the independent
`EntityQueryBackend` protocol. `MappingEntityQueryBackend` is the default and
scans rows until warmup, retaining at most the last limited page. Warmup
releases that page and indexes each field while retaining source order.
Bundled `CatalogData` projections use a `WeakValueDictionary`: live catalogs can
share an immutable projection, while unused editions can be released. Each catalog
instance keeps its own mutable query caches.
An alternate backend receives the edition inspector and an immutable query
request and returns a count plus a page of source records. This lets another in-memory
index or database implementation replace query execution without changing the
public result model or CLI.

An `EntityQueryRequest` preserves the original scalar fields. For alternatives or
exclusions, use `EntityCodeFilter.matches()` with `country=True` on the country
field and `matches_range()` on source intervals. Rows ending before a filtered
field qualify only when that field has no inclusion. Apply `request.substring`
to the searchable row and `request.description_glob` to the description alone.
Both are case-folded. Count each matching source row once before pagination.

Compare warm indexed queries with an independent scan of scalar samples using
`python -m tools.siso_ref010.benchmark_entity_queries`. Timings depend on the host.

`SisoRef010API.warmup()` builds the selected query backend's indexes explicitly.
The CLI's global `--warmup` flag does this in the same process before executing
the requested API-backed command; the in-memory cache does not persist between
separate CLI invocations. Without warmup, the mapping backend scans source rows
for a query instead of paying index construction during that request.

Measure cold compressed-snapshot retrieval, API construction, and process
startup through the first `info()` result for selected editions with
`python -m tools.siso_ref010.benchmark_snapshot_loading`. Each sample runs in a fresh
process so the edition cache cannot make later samples appear cold. The tool
prints measurements for the current machine; the results are not stored as
project performance guarantees. The bundled archive is one solid XZ stream:
seeking to an older release can decompress earlier editions first.

`comparison.py` flattens source-backed entity and enumeration values into
versioned records. It matches unique UUIDs first, then code paths or
table/value keys, and reports changes without mutating the parsed source or
lookup projection. History and pairwise-diff operations load only requested
editions.
