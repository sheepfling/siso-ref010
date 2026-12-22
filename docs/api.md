# Python API

`SisoRef010API` is the main entry point. It returns frozen Pydantic models and
does not print or exit the process.

The supported top-level imports are `SisoRef010API`, `BundledEdition`,
`BundledStandards`, `EntityType`,
`EntityTypePrefix`, `Collection`, the field-code `NewType`s, the key conversion
functions, and the `SisoRef010Error` exception family. They are listed in
`siso_ref010.__all__`. Import parser, catalog, inspection, comparison, and
reporting details from their corresponding modules; those specialized contracts
are outside the top-level compatibility promise.

Within the `0.1.x` release line, the supported Python names, behavior, and
documented result attributes remain compatible. Additive changes are allowed;
an incompatible change requires a new minor version and migration notes. CLI
JSON and edition-diff projections have separate `schema_version` fields. Their
field meanings and required structure remain stable within their schema
version; consumers should ignore unknown additive fields.

```python
from siso_ref010 import SisoRef010API

api = SisoRef010API()
fields = (1, 3, 153, 6, 4, 2, 0)
entity = api.describe(fields)
print(entity.description)
```

## Start with the data you have

Use a tuple for ordered fields or an `EntityType` for named fields. Both forms
use the same DIS field widths. The following examples use the same entity.

```python
from siso_ref010 import EntityType, SisoRef010API

api = SisoRef010API.bundled(37)
code = EntityType(kind=1, domain=3, country=153, category=6, subcategory=4, specific=2, extra=0)
details = api.describe(code)
assert api.describe_key(code.to_key()) == details
assert api.describe_bytes(code.to_bytes()) == details
assert api.describe("1.3.153.6.4.2.0") == details
```

| Input | How to use it |
| --- | --- |
| Seven fields in DIS order | `api.describe((1, 3, 153, 6, 4, 2, 0))` |
| Signed or unsigned 64-bit packed key | `api.describe_key(key)` |
| Eight bytes in network order | `api.describe_bytes(data)` |
| Contiguous prefix | `api.resolve_entity((1, 3, 153))` |
| Choices below a prefix | `api.choices("categories", (1, 3, 153))` |
| Independent fields | `api.query_entities(country=153, category=6)` |
| Enumeration UID and value | `api.resolve_enumeration_value(4, 1)` |

`describe()`, `encode_entity()` and `entity_history()` require all seven fields.
`resolve_entity()` and `explain_entity()` also accept shorter tuples or an
`EntityTypePrefix`. Leave trailing fields out of a tuple to request a prefix.
For example, `(1, 3, 153, 6, 4, 2)` omits extra. Appending zero explicitly
supplies an unspecified extra. Use `query_entities()` to skip an earlier field.

## Choose an edition

The default is the newest bundled edition. List editions, select one, or use a
custom XML source:

```python
available = SisoRef010API.bundled_versions()
editions = SisoRef010API.bundled_editions()
api = SisoRef010API.bundled(35)
custom = SisoRef010API.from_xml("./SISO-REF-010.xml")
```

`bundled_versions()` and `bundled_editions()` read the packaged index only; each
edition record includes `version`, `title`, `date`, `source_sha256`, and
`source_byte_length`. Neither operation decompresses or parses XML. `bundled(version)` loads
and parses one edition. `api.inspector` exposes source records and diagnostics;
methods that enumerate values may materialize and filter the selected source
collection before applying a result limit.

`SisoRef010API.from_source(source, version)` loads an edition through a
`StandardSource`. `iter_editions(versions=...)` constructs an API for each
selected edition and is intended for cross-edition work, not lightweight version
discovery.

## Look up and inspect

| Need | Method |
| --- | --- |
| Describe an entity code | `api.describe(code)` |
| Resolve a full code or prefix | `api.resolve_entity(code)` |
| Filter by independent DIS fields | `api.query_entities(country=153, text="Tromp")` |
| Search entity descriptions | `api.search("F803")` (defaults to 100 hits) |
| List valid hierarchy choices | `api.choices(collection, prefix)` |
| Explain the source rows behind a code | `api.explain_entity(code)` |
| Inspect edition tables, rows, and diagnostics | `api.inspector` |
| Resolve an enumeration by name | `api.resolve_enumeration("PDU Type", 1)` |

`describe()` requires a complete seven-field entity code. Use `resolve_entity()`
or `explain_entity()` when you have a shorter prefix.

For a display label, use `api.describe(code).description`. The catalog's
`qualified_description` labels missing source rows as unknown, even for a zero
such as `Unknown extra 0`. Use `api.explain_entity(code).resolution` to distinguish
an unspecified zero from an unrecognized value.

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
history = SisoRef010API.entity_history("1.3.153.6.4.2.0")
diff = SisoRef010API.compare_editions(35, 37)
summary = diff.summary()
changes = diff.concise()
queue = diff.review_queue(limit=50)
```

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
