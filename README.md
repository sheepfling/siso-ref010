# siso-ref010

An independent, offline Python toolkit for SISO-REF-010 and DIS Entity Types.
Choose a standard edition, look up or query its entity codes, inspect its
enumerations, and compare changes across editions.

The Python code is MIT licensed.
The bundled SISO XML keeps its own source terms. See the
[provenance registry](src/siso_ref010/data/standards/PROVENANCE.json),
[source notice](SISO-DATA-NOTICE.txt), and [release readiness](docs/release-readiness.md).

## Quick start

Use Python 3.11 or newer. For the `0.1.0` release on PyPI, run
`python -m pip install siso-ref010==0.1.0`.

From a checkout, run `python -m pip install .`. For a downloaded wheel, replace
`.` with the path to the `.whl` file. Check the installed version with
`python -m siso_ref010 --version`. If you're upgrading from `0.1.0a0`, see the
[migration notes](CHANGELOG.md#upgrading-from-010a0).

### Look up a code

Run this in your terminal to check the installation. The expected output is
`F-16C Block 50/52`.

```sh
python -m siso_ref010 describe 1 2 225 1 3 3 4
```

In Python, pass the seven DIS numbers directly. Their order is kind, domain,
country, category, subcategory, specific, extra.

```python
from siso_ref010 import SisoRef010API

api = SisoRef010API()
result = api.describe((1, 2, 225, 1, 3, 3, 4))
print(result.description)  # F-16C Block 50/52
print(result.is_exact)  # True
```

Reuse `api` for subsequent lookups. It loads the newest bundled edition.
To pin the data, use `SisoRef010API.bundled(37)` or put `--standard-version 37`
before the CLI command. List available editions with `python -m siso_ref010 versions`.

### Find a code by name

Search returns the code alongside the label. Here the last zero fills an
unspecified field. A short description can still be useful when only part of
a code matches.

```python
from siso_ref010 import SisoRef010API

api = SisoRef010API()
for hit in api.search("F803 Tromp").hits:
    print(hit.entity, hit.description)  # 1.3.153.6.4.2.0 F803 Tromp
```

### Fill in a missing field

If you know the first six numbers, leave the seventh out and ask for the
available choices. Supplying zero would ask about a particular value.

```python
from siso_ref010 import SisoRef010API

api = SisoRef010API()
for choice in api.children((1, 2, 225, 1, 3, 3)).items:
    print(choice.value, choice.description)
```

```text
1 F-16C Block 25
2 F-16C Block 30/32
3 F-16C Block 40/42
4 F-16C Block 50/52
```

### Wildcard lookups

Know the kind and country but missing the domain? Pass just the fields you
know. This finds both Tromp records across all domains in v37.

```python
from siso_ref010 import SisoRef010API

api = SisoRef010API.bundled(37)
page = api.query_entities(kind=1, country=153, text="Tromp")
for row in page.values:
    print(row.hierarchy_codes, row.description)
```

```text
(1, 3, 153, 6, 1) Tromp Class
(1, 3, 153, 6, 4, 2) F803 Tromp
```

For ordered fields, use `(1, None, 153)` or `"1.*.153"` as the first argument
to `query_entities()`. Omitted fields are wildcards. Zero is a real code.

```sh
python -m siso_ref010 query "1.*.153" --text Tromp
```

### More than one code

Find F-16 descriptions in either of two countries. Keep categories 1 through
9 and skip generic country-zero rows. In v37 this gives 22 matches.

```python
from siso_ref010 import SisoRef010API

api = SisoRef010API.bundled(37)
page = api.query_entities(country={153, 225}, category=range(1, 10), exclude_country=0, glob="F-16*")
assert page.total == 22
print(page.values[0].description)  # F-16A MLU
```

```sh
python -m siso_ref010 query --country 153,225 --category 1-9 --exclude-country 0 --glob "F-16*"
```

Use `text="F-16"` for a literal substring anywhere in the row and
`glob="F-16*"` for a description starting with F-16. Both ignore case.
See the [Python filters](docs/api.md#combining-filters) and
[CLI filters](docs/cli.md#combining-filters) for more examples.

## Common tasks

| Starting point | Python | After `python -m siso_ref010` |
| --- | --- | --- |
| Name | `api.search("F803 Tromp")` | `search "F803 Tromp"` |
| Dotted code | `api.describe("1.2.225.1.3.3.4")` | `describe 1.2.225.1.3.3.4` |
| All fields must match | `api.describe_exact(code)` | `describe 1 2 225 1 3 3 4 --exact` |
| Eight network-order bytes | `api.describe_bytes(data)` | `describe --wire 010200e101030304` |
| Packed integer | `api.describe_key(key)` | `describe --key 0x010200e101030304` |
| Prefix | `api.resolve_entity((1, 3, 153))` | `inspect entity 1 3 153` |
| Next field | `api.categories(1, 3, 153)` | `list categories 1 3 153` |
| Wildcards | `api.query_entities(country=153, text="Tromp")` | `query --country 153 --text Tromp` |
| Enumeration | `api.resolve_enumeration("DIS-PDU Type", 1)` | `inspect resolve "DIS-PDU Type" 1` |
| Stream of codes | `api.iter_descriptions(codes)` | `describe --jsonl` |
| Edition changes | `api.compare_editions(35, 37)` | `compare 35 37` |

Try the [runnable Python example](examples/api_usage.py) with
`python -m examples.api_usage` from the repository root. See the
[Python guide](docs/api.md#start-with-the-data-you-have) for named fields,
the [simulation cookbook](docs/consumer-integration.md) for wire data and
[batch processing](docs/api.md#describe-a-batch), and the
[CLI guide](docs/cli.md) for JSON output.

## Inspect source XML

The package bundles original XML for editions v20–v37 in a compressed archive.
It can also parse an XML file supplied by the caller. This example reads a
bundled edition and builds the optional lookup catalog:

```python
from siso_ref010.catalog import ReferenceCatalog
from siso_ref010.parsing import EntityTypeXmlParser
from siso_ref010.sources import BUNDLED_STANDARD_SOURCE

standard = EntityTypeXmlParser.from_bytes(BUNDLED_STANDARD_SOURCE.read_xml(37))
entity_kinds = standard.enumeration("Entity Kind")
catalog = ReferenceCatalog(standard)
print(entity_kinds.entries[0].description)
print(catalog.search_description("F803 Tromp"))
```

The [parser guide](docs/parser.md) describes the retained source model. Use
`python -m siso_ref010 dump 37 --output edition-v37.xml` to export the original
XML bytes.

## Development

Create and activate a virtual environment, then install the development
dependencies and run the local gate:

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
python -m tools.ci
```

The full local gate checks all bundled editions and applicable XSDs, runs the
test suite and static checks, and verifies wheel and source-distribution
installs offline. XSD validation requires `xmllint` from libxml2. See the
[release checklist](docs/release-readiness.md),
[source provenance](docs/provenance.md),
[consumer example](docs/consumer-integration.md),
[architecture](docs/architecture.md), and [changelog](CHANGELOG.md).
