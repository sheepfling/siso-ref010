# Python API

`SisoRef010API` is the main entry point. It returns frozen Pydantic models and
does not print or exit the process.

## Start with the data you have

Choose one edition and reuse it. The examples below run in order with the
bundled v37 data. If you already have the decoded numbers, pass a tuple or list
in DIS order. Use named arguments when the field order is unfamiliar.

```python
from siso_ref010 import SisoRef010API

api = SisoRef010API.bundled(37)
aircraft = api.describe((1, 2, 225, 1, 3, 3, 4))
print(aircraft.description)  # F-16C Block 50/52
assert aircraft.is_exact
```

The same lookup with named fields gives you a reusable `EntityType` in
`named.entity`.

```python
named = api.describe_fields(
    kind=1,
    domain=2,
    country=225,
    category=1,
    subcategory=3,
    specific=3,
    extra=4,
)
assert named == aircraft
assert api.describe_key(named.entity.to_key()) == aircraft
assert api.describe_bytes(named.entity.to_bytes()) == aircraft
```

| Input | How to use it |
| --- | --- |
| Dotted text | `api.describe("1.2.225.1.3.3.4")` |
| Signed or unsigned 64-bit packed key | `api.describe_key(key)` |
| Eight bytes in network order | `api.describe_bytes(data)` |
| Contiguous prefix | `api.resolve_entity((1, 3, 153))` |
| Choices below a prefix | `api.children((1, 3, 153))` |
| Independent fields | `api.query_entities(country=153, category=6)` |
| Enumeration UID and value | `api.resolve_enumeration_value(4, 1)` |

The `EntityInput` type in `siso_ref010` covers integer sequences, dotted text,
`EntityType` and `EntityTypePrefix`. Pass all seven fields to `describe()`,
`encode_entity()` and `entity_history()`. Use `EntityType.from_key(key)` or
`EntityType.from_bytes(data)` to reuse a packed value across operations.

Use integers from 0 through 255, except for country, which allows 0 through
65535. Booleans and floats are rejected. Wire input accepts `bytes`,
`bytearray` and `memoryview` with exactly eight bytes. Catch `SisoRef010Error`
for a lookup failure and inspect its `code` and `context`.

### Check what actually matched

The short description can be the last known ancestor. In v37 both codes below
show the same ship. Only the second has an unrecognized nonzero extra.

```python
from siso_ref010 import EntityType

code = EntityType(1, 3, 153, 6, 4, 2, 0)
details = api.describe(code)
unknown = api.describe((1, 3, 153, 6, 4, 2, 255))
assert details.description == unknown.description == "F803 Tromp"
assert details.unspecified_components == ("extra",)
assert unknown.unresolved_components == ("extra",)
assert unknown.matched_depth == 6 and not unknown.is_exact
assert api.describe_exact((1, 2, 225, 1, 3, 3, 4)).is_exact
```

`describe_exact()` raises `SisoRef010ValueError` with code `entity_not_exact`
for unknown or unspecified fields. Errors for invalid inputs and ambiguous source rows remain distinct.
Exact means the edition resolves all seven fields. This can include a defined
zero, a generic country row, a range or a cross-reference. For the source rows
and match modes use `api.resolve_entity(code)`.

### Keep the original field depth

`resolve_entity()` and `explain_entity()` accept one through seven fields.
Leave trailing fields out to request a prefix. In v37, `(1, 3, 153, 6, 4, 2)`
omits extra. Appending zero explicitly supplies an unspecified extra. A zero
with a source-defined label retains that label.

```python
prefix = api.resolve_fields(kind=1, domain=3, country=153)
assert api.choices("categories", prefix.entity) == api.categories(1, 3, 153)
result = api.resolve_entity(code)
assert api.describe(result.entity) == details
```

`result.entity` preserves the request, including unknown values. A seven-field
request returns an `EntityType`. Shorter requests return an `EntityTypePrefix`,
even if resolution failed. Check `result.status` before relying on a match.
Explanations expose the same model as `explanation.typed_entity`. The dotted
`result.code` and `explanation.entity` strings remain available.

### Wildcard lookups

Use `query_entities()` to find matching source rows. Pass only the
fields you know. In this example, kind and country are fixed but domain can
be anything. All three forms return the same page.

```python
page = api.query_entities(kind=1, country=153, text="Tromp")
assert page == api.query_entities((1, None, 153), text="Tromp")
assert page == api.query_entities("1.*.153", text="Tromp")
assert [row.description for row in page.values] == ["Tromp Class", "F803 Tromp"]
```

- Omit a keyword or pass `None` to leave that field unconstrained.
- For ordered input, pass one to seven numbers with `None` for gaps, or use
  `*` for an entire dotted field. Omitted trailing fields are wildcards.
  The order is kind, domain, country, category, subcategory, specific, extra.
- You can also pass an `EntityType` or `EntityTypePrefix` directly. A prefix
  leaves the remaining fields open.
- Choose one pattern or named inclusions. Either accepts exclusions,
  `text`, `glob`, `limit` and `offset`.
- Zero selects code zero. A nonzero country also includes generic country-zero
  rows. Numeric filters match source ranges that contain the supplied value.

A wildcard also admits rows that end before that field. For example, the
following pattern returns the F-16C parent **and** its four variants.
Use `children()` for just the choices one level down.

```python
family = api.query_entities("1.2.225.1.3.3.*")
assert family.total == 5
assert len(api.children((1, 2, 225, 1, 3, 3)).items) == 4
assert api.query_entities("1.2.225.1.3.3.0").total == 0
```

Use `api.query_entities("*", limit=10)` to browse the first ten rows.
`page.total` counts all matches. If `page.truncated` is true, repeat the
filters with `offset=page.offset + page.returned` and a positive limit.
The default page size is 100. Use `limit=None` for all matches or `limit=0`
for a count only.

The original `entity_kind` keyword still works. Supply only one spelling.
Both `page.kind` and `page.entity_kind` expose the filter. The serialized name
remains `entity_kind`. A scalar entity row in `page.values` provides
`row.entity` at its source depth. A range has no single code and returns
`None`. Inspect `value_min` and `value_max` to choose a member.

### Combining filters

Use a set for alternatives and a Python `range` for consecutive codes.
The stop value is exclusive, so `range(1, 10)` selects 1 through 9.
Each field must match, but any value within that field will do.

```python
all_matches = api.query_entities(country={153, 225}, glob="F-16*")
assert all_matches.total == 25  # Includes three generic fuel tanks in category 20.

fighters = api.query_entities(country={153, 225}, category=range(1, 10), glob="F-16*")
assert fighters.total == 22

dutch = api.query_entities(country={153, 225}, exclude_country={0, 225}, glob="F-16*")
assert [row.description for row in dutch.values] == ["F-16A MLU"]

last_block = api.query_entities("1.2.225.1.3.3.*", exclude_extra=range(1, 4), glob="*Block*")
assert [row.description for row in last_block.values] == ["F-16C Block 50/52"]
```

- All seven named fields accept one integer or an iterable of integers.
  The query consumes each iterable once and keeps a snapshot of distinct
  codes. An empty inclusion matches nothing. An empty exclusion skips nothing.
- Prefix a field with `exclude_` to remove actual source codes. Use
  `exclude_country=0` to remove generic rows, even with a nonzero country
  filter. Excluding an extra leaves rows without an extra in the results.
- A source range counts once if any code in it satisfies the inclusion and
  survives the exclusions. Filtering precedes counting and pagination.
  Rows keep their source order.
- `text` searches for a literal substring in descriptions, paths and numbers.
  `glob` matches the whole description. Use `*` for any number of characters,
  `?` for one character and `[AB]` for either A or B. Both ignore case.
  Supply both to require both matches.

For annotations, import `EntityCodeInput` from `siso_ref010.api`.
Scalar result filters remain integers, strings or `None`. A multi-code or
excluded field carries an `EntityCodeFilter` with `include` and `exclude` sets.
When using a glob, `page.text` carries an `EntityTextFilter` with `glob` and
`text`. Both types are public in `siso_ref010.query_backend`.

### Browse codes and tables

Use `kinds()`, `domains(kind)` and `countries()` to choose the first three
fields. Continue with `categories()`, `subcategories()`, `specifics()` and
`extras()`, passing all preceding fields in DIS order or by name. These
return the same `Choices` as `choices(collection, prefix)`. Inspect each
item's `value`, `description` and `ambiguous` flag.

`children()` accepts a prefix, resolution, search hit, scalar entity row or a
choice with a path. From a domain it lists the global countries with the
selected kind and domain attached. A choice from `countries()` alone lacks
those parents. Supply them with `categories(kind, domain, country)`. For
a range, select a concrete value first. Extra is the last field.

```python
assert api.children(prefix) == api.categories(kind=1, domain=3, country=153)
for choice in api.children(prefix).items:
    print(choice.value, choice.description)

for table in api.enumeration_tables("PDU Type"):
    print(table.uid, table.name)
    for row in api.enumeration_rows(table.uid, value=1):
        print(row.description)
```

`enumeration_tables()` lists all tables. Its optional query matches a
case-insensitive substring of the name or applicability. Use
`find_enumeration_tables()` for an exact name. Omitting `value` lists all
rows for the UID. Duplicate definitions and ranges remain visible.

Pass a table, UID or exact name to `resolve_enumeration()`. A table object
selects by UID in the current edition. All three forms expose `.status`,
`.is_exact` and `.match`. A single range match provides a row but sets
`is_exact` to false. Missing or ambiguous matches return `None` for `.match`.

```python
pdu = api.resolve_enumeration("DIS-PDU Type", 1)
if pdu.match is not None:
    print(pdu.match.description)  # Entity State

table = api.find_enumeration_tables("DIS-PDU Type")[0]
by_uid = api.resolve_enumeration(table.uid, 1)
assert by_uid == api.resolve_enumeration(table, 1)
assert by_uid.match == api.resolve_enumeration(table.name, 1).match
```

## Describe a batch

`describe_many()` consumes an iterable once and returns a tuple in input
order, including duplicates. By default it raises the first lookup error.
The exception's `context["index"]` identifies the zero-based input position.
Use `errors="collect"` to keep the other results. Exceptions raised by the
input iterator still propagate.

```python
from siso_ref010 import EntityLookupError

for item in api.describe_many([code, (1, 3), code.to_string()], errors="collect"):
    if isinstance(item, EntityLookupError):
        print(item.index, item.code, item.message, item.context)
    else:
        print(item.display_description)
```

Use `iter_descriptions()` to read one input per iteration for a continuous
feed. Both methods default to the same match policy as `describe()`.
Pass `exact=True` for the policy of `describe_exact()`. See the
[streaming example](consumer-integration.md#process-a-stream).

## Choose an edition

The default is the newest bundled edition. You can list editions without
loading them and select one explicitly.

```python
available = SisoRef010API.bundled_versions()
editions = SisoRef010API.bundled_editions()
older = SisoRef010API.bundled(35)
print(older.info().data_version)  # SISO-REF-010-v35
```

`bundled_versions()` and `bundled_editions()` read the packaged index only; each
edition record includes `version`, `title`, `date`, `source_sha256`, and
`source_byte_length`. Neither operation decompresses or parses XML. `bundled(version)` loads
and parses one edition. `api.inspector` exposes source records and diagnostics;
methods that enumerate values may materialize and filter the selected source
collection before applying a result limit.

To load your own XML file, use `SisoRef010API.from_xml(path)`.
`SisoRef010API.from_source(source, version)` loads an edition through a
`StandardSource`. `iter_editions(versions=...)` constructs an API for each
selected edition and is intended for cross-edition work, not lightweight version
discovery.

## Look up and inspect

| Need | Method |
| --- | --- |
| Describe an entity code | `api.describe(code)` |
| Resolve a full code or prefix | `api.resolve_entity(code)` |
| Wildcard lookup | `api.query_entities(country=153, text="Tromp")` |
| Search entity descriptions | `api.search("F803")` (defaults to 100 hits) |
| List valid hierarchy choices | `api.choices(collection, prefix)` |
| Explain the source rows behind a code | `api.explain_entity(code)` |
| Inspect edition tables, rows, and diagnostics | `api.inspector` |
| Resolve an enumeration by name | `api.resolve_enumeration("DIS-PDU Type", 1)` |

`describe()` requires a complete seven-field entity code. Use `resolve_entity()`
or `explain_entity()` when you have a shorter prefix.

Use `details.description` for the short label or `details.display_description`
for the hierarchy. The display label reports missing zero fields as unspecified
and missing nonzero fields as unknown. The historical `qualified_description`
retains labels such as `Unknown extra 0`. CLI `--qualified` uses `display_description`.

Resolution results distinguish exact, partial, unspecified, unknown, and
ambiguous values. An ambiguous lookup returns its candidates instead of
choosing one.

`resolve_enumeration_value()` distinguishes a missing UID (`table_not_found`),
a duplicated UID (`ambiguous_table`), an absent value in a known table
(`unknown`), and multiple matching rows (`ambiguous_value`). Its `table` field
is set only for a unique UID; `tables` and `matches` preserve the alternatives.
Name-based resolution returns one value result per distinct UID.
For table-only lookup, `api.inspector.enumeration_tables_by_uid(uid)` returns
zero, one, or several definitions; `enumeration_table(uid)` returns a table
only when the UID is unique.

`describe()` raises `ambiguous_entity_description` when its code maps to
multiple source rows. Use `resolve_entity()` or `explain_entity()` to inspect
those candidates. `choices()` keeps duplicate hierarchy codes as separate
items and marks each one with `ambiguous=True`.
Country choices preserve duplicate numeric codes in the same way. The catalog's
`get_country_name()` and `get_all_countries()` raise `ambiguous_country_name`
when the selected edition assigns multiple source descriptions to a code;
`api.choices("countries")` keeps all of those candidates.
For hierarchy choices, rows are overlaid per code in source order. When a code
appears in both the requested country and country zero, the scope whose latest
source row occurs later wins; duplicate rows in that winning scope remain
visible as ambiguous candidates. Codes found in only one scope remain
available. `choices()`, `resolve_entity()`, and `describe()` use this same rule.
Kind and domain choices also preserve duplicate codes. Their catalog dictionary
getters raise `ambiguous_enumeration_name` when a code has multiple source rows.

Description search returns one hit per entity code. It matches text at any
hierarchy level and displays the deepest effective description for that code.
Each hit preserves the effective depth in `source_depth`. Use `hit.source_entity`
for the original prefix or full entity and `hit.entity` for the zero-padded
seven-field representation. Pass the hit directly to `api.children(hit)` to
continue browsing a prefix.
The default result limit is 100; pass `limit=None` to return every match. A
limit bounds the returned page, not the catalog search work.
If multiple source rows at that depth share the code,
`SearchHit.description` is `None`, `candidate_descriptions` contains those
equally specific labels, and `ambiguous` is `True`.
At the lower-level catalog, `search_descriptions()` returns every equally
specific candidate; the singular `search_description()` returns strings only
for unambiguous codes and raises `ambiguous_entity_description` if a match has
multiple candidates. Use the plural method to inspect those alternatives.

## Compare editions

```python
history = SisoRef010API.entity_history(result.entity, versions=(35, 37))
diff = SisoRef010API.compare_editions(35, 37, entity_prefix=prefix.entity)
summary = diff.summary()
changes = diff.concise()
queue = diff.review_queue(limit=50)
```

`entity_prefix` accepts three through seven fields, starting with kind, domain
and country. `history.entity` provides the requested entity for an entity
history and returns `None` for enumeration histories.

`EditionDiff` is the complete audit model. Its methods return the summary,
concise, and pageable review-queue Pydantic models.

History points include `match_status`. When a code or table UID is ambiguous,
they retain the matching source rows in `candidates` or `table_candidates`
instead of selecting one description or identifier.

## Serialize results

```python
payload = changes.model_dump(mode="json", by_alias=True)
schema = type(changes).model_json_schema(mode="serialization", by_alias=True)
```

The report models contain their report type and schema version. The Python
models are the source for generated JSON Schema; the project does not maintain
a separate handwritten schema file.

`EntityTypeXmlParser.from_file(path)` and `.from_string(xml)` return a frozen
`EntityTypeStandard` that retains source attributes, hierarchy, ranges,
cross-references, annotations, and copyright text. `ReferenceCatalog` projects
that source model into lookup indexes.

Entity fields use distinct integer `NewType` aliases such as `KindCode` and
`CountryCode`. `EntityType.to_key()`, `to_bytes()`, `encode_entity()`, and
`decode_key()` provide DIS encoding operations and enforce field widths.

Package errors inherit from familiar `ValueError`, `TypeError`, or `IndexError`
classes and include a stable error code and structured context.

## Public imports and compatibility

Each public module lists its supported imports in `__all__`. Start with
`siso_ref010` for lookups and import specialized types from the relevant
module. A type used by several modules needs only one supported public path.

| What you need to annotate | Supported import |
| --- | --- |
| Lookup inputs and batch errors | `from siso_ref010 import EntityInput, EntityLookupError` |
| Signed and unsigned packed keys | `from siso_ref010 import EntityKey` |
| Pack index and edition records | `from siso_ref010.snapshots import SnapshotIndex, SnapshotEdition` |
| Files accepted by the XML loaders | `from siso_ref010.parsing import PathInput` |
| A source you implement | `from siso_ref010.sources import StandardSource` |
| A query backend you implement | `from siso_ref010.query_backend import EntityQueryBackend` |
| A returned description | `from siso_ref010.api import EntityDescription` |
| A resolution and its status | `from siso_ref010.inspection import EntityResolution, ResolutionStatus` |
| A comparison filter | `from siso_ref010.comparison import ComparisonScope` |

Public parameter types, return types, attributes, aliases and their supported
import paths are part of the compatibility contract. Incompatible changes to
them are breaking changes. A public re-export remains supported even if the
implementation lives in a private module. For example, import the CLI entry
point with `from siso_ref010.cli import main`.

Names outside `__all__` and modules prefixed with an underscore are internal
to that import path. Ordinary dependency imports keep their conventional names.
Use standard library and third-party types from their own public modules.

Construct `EntityType` with all seven integers in wire order, by keyword
or with a mix of both. Python raises `TypeError` for missing, extra or
duplicate arguments. Handle `SisoRef010TypeError` for noninteger codes and
`SisoRef010ValueError` for out-of-range codes. Use `EntityTypePrefix` for
a partial path. Import `EntityPrefixFields` from `siso_ref010.models.entity`
to annotate a dictionary of prefix keywords. Trailing omissions and explicit
`None` have the same lookup depth, but only supplied keys appear in
`model_dump(exclude_unset=True)`.

## Named records and collection ownership

The following results support named access, indexing and tuple unpacking.
Use `isinstance(result, tuple)` if you need to recognize tuple subclasses.

| Operation | Public type | Fields |
| --- | --- | --- |
| `SisoRef010API.iter_editions()` item | `siso_ref010.api.EditionAPI` | `version`, `api` |
| `entity.as_tuple()` | `siso_ref010.models.entity.EntityFields` | Seven named DIS codes in wire order |
| `prefix.as_tuple()` | `siso_ref010.models.entity.EntityPrefixValues` | Seven positions with omitted codes set to `None` |
| `catalog.data.domain_rows` item | `siso_ref010.projection.DomainRow` | `kind`, `choice` |

`iter_editions(versions=...)` reads the next version only when you request
the next result. Pass a tuple of versions if you need a snapshot of a
mutable input. Code that constructs `CatalogData` directly should supply
`DomainRow(kind, choice)` for each domain row.

For catalog searches, import `SearchPath` and `QualifiedLabels` from
`siso_ref010.catalog`. Each value in `catalog.search_paths(query)` has
`depth` and `labels`. For a complete entity, `catalog.qualified_labels(entity)`
provides `legacy` and `display` text. These records also unpack in that order.

Catalog indexes and inspector results are read-only snapshots. A search hit
can share the original source model and its annotations with other results.
Treat them as read-only, including Pydantic's field-tracking sets. The
dictionary returned by `get_all_domains()` belongs to the caller and can
be edited without changing the catalog.

## Models and diagnostics

Public Pydantic models describe their fields in `model_json_schema()`. Pass
`mode="serialization", by_alias=True` to inspect the JSON output, including
computed fields. A nullable field can still be required.

Treat `SisoRef010Error.code` and `.context` as final. The context is a
read-only shallow copy, so nested objects can still change. If you used
to update the mapping or pass it to a JSON encoder, use `dict(exc.context)`
to get a writable copy.

Version `0.1.0` sets the stable API baseline. See the
[migration notes](../CHANGELOG.md#upgrading-from-010a0) for changes from the alpha.
Within the `0.1.x` line, supported Python names, behavior and documented result
attributes remain compatible. Additive changes are allowed. An incompatible
change requires a new minor version and migration notes.

CLI JSON and edition-diff projections have separate `schema_version` fields. Their
field meanings and required structure remain stable within their schema
version; consumers should ignore unknown additive fields.
