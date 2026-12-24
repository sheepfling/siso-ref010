# Command line

Run `siso-ref010` or `python -m siso_ref010`. Start with help:

```sh
python -m siso_ref010 --help
python -m siso_ref010 versions
python -m siso_ref010 --standard-version 37 describe 1.3.153.6.4.2.0
```

Use `--standard-version VERSION` to choose a bundled edition, or `--xml PATH`
to read a separate XML file. `--warmup` builds entity-query indexes before a
query. The default edition is the newest one in the bundle.

## Commands

| Command | Purpose |
| --- | --- |
| `describe CODE` | Describe a complete seven-field DIS entity code. |
| `query [filters]` | Filter by any combination of entity fields and text. |
| `search TEXT` | Search entity descriptions. |
| `list COLLECTION [PARENTS...]` | List choices below an entity prefix. |
| `inspect ...` | Inspect source tables, values, ranges, UUIDs, or diagnostics. |
| `history ...` | Follow an entity or enumeration value across editions. |
| `compare FROM TO` | Summarize or inspect differences between editions. |
| `key VALUE` | Encode or decode a DIS entity key. |
| `dump VERSION` | Write the original XML bytes for an edition. |

Use `inspect entity PREFIX` for a one-to-seven-field code prefix. `describe`
requires all seven fields and reports an error for an incomplete code.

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
python -m siso_ref010 --standard-version 37 describe 1 2 225 1 3 3 4 --exact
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
