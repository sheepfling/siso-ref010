# Command line

Run `siso-ref010` or `python -m siso_ref010`. Use `--help` at any level,
including `python -m siso_ref010 list --help` for examples of each collection.

## From a prefix to a complete code

Suppose your decoder gives you six fields. Inspect the prefix and list the
possible values of the last field.

```sh
python -m siso_ref010 inspect entity 1 2 225 1 3 3
python -m siso_ref010 list extras 1 2 225 1 3 3
```

In v37, the first command identifies the F-16C and reports that extra was
omitted. The second shows the four choices.

```text
1: F-16C Block 25
2: F-16C Block 30/32
3: F-16C Block 40/42
4: F-16C Block 50/52
```

Choose `4` for Block 50/52. Require a complete match, then encode the same
numbers to get the network-order bytes `010200e101030304`.

```sh
python -m siso_ref010 --standard-version 37 describe 1 2 225 1 3 3 4 --exact
python -m siso_ref010 key 1 2 225 1 3 3 4
```

To see why the edition matters, compare this code across two editions.

```sh
python -m siso_ref010 history --entity 1 2 225 1 3 3 4 --versions 35 37
```

Edition 35 recognizes the F-16C but leaves extra 4 unknown. Edition 37
identifies the specific variant. The default for single-edition commands
is the newest bundled edition. Put `--standard-version VERSION` or `--xml PATH`
before the command to choose another source.

## Start from a name

Search for a label, then paste the dotted result into `describe`. The
qualified label shows that the final zero means an unspecified extra here.

```sh
python -m siso_ref010 search "F803 Tromp"
python -m siso_ref010 describe 1.3.153.6.4.2.0 --qualified
```

## Wildcard lookups

Use `query` and leave out any field you want to match freely. If you have
a dotted code, replace each unknown field with `*` and quote the pattern
so the shell passes it through. These commands are equivalent.

```sh
python -m siso_ref010 query --kind 1 --country 153 --text Tromp
python -m siso_ref010 query "1.*.153" --text Tromp
```

In v37 both find `1.3.153.6.1` (Tromp Class) and `1.3.153.6.4.2` (F803 Tromp).
The wildcard skips domain. The omitted fields after country are also free.

| Goal | After `python -m siso_ref010` |
| --- | --- |
| Any country, domain 2, extra 4 | `query "*.2.*.*.*.*.4" --limit 5` |
| A parent and its descendants | `query "1.2.225.1.3.3.*"` |
| Only the next choices | `list extras 1 2 225 1 3 3` |
| First ten rows in source order | `query "*" --limit 10` |

Use one to seven dotted fields or named inclusions. Zero is a value.
A nonzero country filter also includes generic country-zero rows.
Use `--text` for a literal case-insensitive substring. Add `--json` for
structured output. The default page size is 100. Use `--offset` to skip
matches or `--limit 0` to return all of them.

## Combining filters

Each named field accepts a code, a comma list, inclusive ranges or a mixture
such as `1,3-5`. Alternatives within a field are combined with OR. Different
fields must all match. Exclude codes with `--exclude-<field>` in either form.

```sh
python -m siso_ref010 query --country 153,225 --category 1-9 --exclude-country 0 --glob "F-16*"
python -m siso_ref010 query "1.2.225.1.3.3.*" --exclude-extra 1-3 --glob "*Block*"
```

In v37 the first command returns 22 rows across the two countries. The
second leaves only F-16C Block 50/52. Exclusions remove actual source codes.
Use `--exclude-country 0` to drop generic rows. An excluded extra leaves
parent rows eligible, which is why the second example also requires `Block`.

Quote `--glob` patterns so the shell leaves them intact. Matching covers the
whole description and ignores case. Use `*` for any number of characters,
`?` for one and `[AB]` for A or B. A separate `--text` filter must also
match if supplied. Filtering happens before pagination.

In JSON, scalar filters keep their original values. A field with several
codes or exclusions has sorted `include` and `exclude` arrays, with
`include: null` for an open field. A glob puts both `glob` and the optional
literal `text` inside `result.text`.

## Commands

| Command | Purpose |
| --- | --- |
| `versions` | List bundled editions without loading their XML. |
| `info` | Show the installed version, selected data source and catalog counts. |
| `describe CODE` | Describe a complete seven-field DIS entity code. |
| `query [PATTERN] [options]` | Find rows by wildcard pattern, numeric filters or text. |
| `search TEXT` | Search entity descriptions. |
| `list COLLECTION [PARENTS...]` | List choices below an entity prefix. |
| `inspect ...` | Inspect source tables, values, ranges, UUIDs, or diagnostics. |
| `history --entity CODE` or `history --enum-uid UID` | Follow an entity or enumeration value across editions. |
| `compare FROM TO` | Summarize or inspect differences between editions. |
| `key VALUE` | Encode or decode a DIS entity key. |
| `dump VERSION` | Write the original XML bytes for an edition. |

Use separate numbers or one dotted code for `describe`, `key` and
`history --entity`. All three take seven fields in DIS order. For a prefix,
`inspect entity` accepts either form with one through seven fields.
Use separate numbers for `list` parents and dotted text for
`compare --entity-prefix`. Use `--warmup` before `query` to build its indexes
in advance.

Use `inspect report --format markdown` for a readable edition report, and add
`--audit` to include source rows and individual findings. Comparison output
defaults to a summary in both text and JSON; select `--detail concise`, `audit`,
or `review-queue` for more detail. The review queue supports filters such as `--priority high`,
`--scope enumeration_table`, and `--category relationship`.

## Describe numeric input

Choose one input form. The first three commands describe the same Entity Type.

```sh
python -m siso_ref010 describe 1 3 153 6 4 2 0 --qualified
python -m siso_ref010 describe --key 0x0103009906040200
python -m siso_ref010 describe --wire 0103009906040200
python -m siso_ref010 query --kind 1 --country 153 --text Tromp
```

`--key` accepts signed or unsigned decimal and hexadecimal with a `0x`
prefix. `--wire` takes the eight network-order bytes in hex. In queries,
`--kind` is an alias for `--entity-kind`.

The short label can come from an ancestor. Text output warns on stderr
about unknown fields. `--qualified` shows missing zeros as unspecified
and preserves source-defined zeros. For scripts, `--json` includes
`status`, `is_exact`, `matched_depth`, `unresolved_components` and
`unspecified_components`. Use `--exact` to require all seven fields
to resolve. An unknown or unspecified suffix then causes exit status 2.

## Stream JSON Lines

```sh
printf '%s\n' '[1,2,225,1,3,3,4]' '"1.3.153.6.4.2.0"' | python -m siso_ref010 describe --jsonl
```

Each input line must be a JSON array of seven integers or a quoted dotted
code. Each output line on stdout has `schema_version`, `command`, a zero-based
`index` and exactly one of `result` or `error`. A successful line contains
the same result as `describe --json`. A failed line includes `type`, `code`,
`message` and `context` inside `error`. Use `code` for programmatic handling.
Invalid lines, including blank lines, produce error records in place.
Processing continues to the end of input.
The exit status is 2 if any line failed, otherwise 0. Add `--exact` to reject
incomplete matches. Use `--jsonl` alone as the output format.

## Output

Human-readable text is the default. Add `--json` for a machine-readable result
with `schema_version`, `command`, and `result` fields. Single-command errors go to stderr. JSON
errors use the same versioned envelope and include a stable error code when
available. The JSON output is generated from the Python Pydantic result models.
The envelope schema is currently version 1. Additive result fields keep the
same version; an incompatible envelope change increments it. Edition-diff
details carry their own schema version and evolve independently.
Description search labels duplicate entity codes as ambiguous and displays all
source-description candidates.
Entity inspection and history output list ambiguous source rows, including the
table name when duplicate enumeration UIDs are involved. Text-mode errors also
show candidate descriptions when available.

The executable CLI writes text and JSON to stdout/stderr as UTF-8 on all
supported Python versions. Redirected output can therefore be decoded as UTF-8
even on Python versions before 3.15, whose default text encoding may depend on
the system locale.

```sh
python -m siso_ref010 --standard-version 37 describe 1.3.153.6.4.2.0 --json
python -m siso_ref010 compare 35 37 --detail review-queue --priority high --json
```

See `python -m siso_ref010 COMMAND --help` for command-specific options.
