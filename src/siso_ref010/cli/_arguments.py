"""Build the supported command-line argument tree."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from itertools import chain
from pathlib import Path
from typing import Final, NoReturn, get_args

from .._version import __version__
from ..api import Collection, EntityCodeInput
from ..comparison import (
    ApplicationMigration,
    ChangeAction,
    ChangeCategory,
    ComparisonScope,
    Compatibility,
    ReviewPriority,
    SemanticMeaning,
)
from ..inspection import DiagnosticSeverity, EditionValueKind
from ..models._fields import NAMES
from ._output import write_json_error

_EXAMPLE: Final[str] = "1 2 225 1 3 3 4"
_CODE_HELP: Final[str] = f"Dotted code or seven decimal fields: {' '.join(NAMES)}"


def entity_argument(parts: Sequence[str]) -> str | list[int]:
    """Leave dotted text intact and pass separate fields to the API at their original depth."""
    if len(parts) == 1:
        return parts[0]
    if not all(part.isascii() and part.isdecimal() for part in parts):
        raise ValueError("Use one dotted code or separate unsigned decimal fields.")
    return [int(part) for part in parts]


def _query_codes(token: str) -> EntityCodeInput:
    """Parse inclusive spans lazily so the API can reject out-of-width codes early."""
    try:
        return int(token)
    except ValueError:
        pass
    spans: list[range] = []
    for item in token.split(","):
        start, separator, end = item.strip().partition("-")
        if not separator:
            end = start
        if not all(part.isascii() and part.isdecimal() for part in (start, end)):
            raise argparse.ArgumentTypeError("Use a code, a comma list or inclusive ranges, e.g. 1,3-5.")
        low, high = int(start), int(end)
        if low > high:
            raise argparse.ArgumentTypeError(f"Range {item} must be in ascending order.")
        spans.append(range(low, high + 1))
    return chain.from_iterable(spans)


def list_example(collection: Collection) -> str:
    """Show exactly the parents required for the selected collection."""
    return " ".join(["list", collection.value, *_EXAMPLE.split()[: collection.parent_count]])


class _ArgumentParser(argparse.ArgumentParser):
    json_errors = False

    def error(self, message: str) -> NoReturn:
        if self.json_errors:
            write_json_error(message, "ArgumentError", None)
            self.exit(2)
        super().error(message)


def _output_options(
    parser: argparse.ArgumentParser,
    *,
    root: bool = False,
    include_text: bool = True,
) -> None:
    group = parser.add_mutually_exclusive_group()
    default = None if root else argparse.SUPPRESS
    group.add_argument(
        "--json",
        dest="output_format",
        action="store_const",
        const="json",
        default=default,
        help="Versioned JSON result on stdout; structured errors on stderr",
    )
    if include_text:
        group.add_argument(
            "--text",
            dest="output_format",
            action="store_const",
            const="text",
            default=default,
            help="Human-readable text output",
        )


def build_parser(*, json_errors: bool = False) -> _ArgumentParser:
    parser = _ArgumentParser(
        # Older argparse versions display __main__.py for a module invocation.
        prog="python -m siso_ref010" if Path(sys.argv[0]).name == "__main__.py" else None,
        description="Look up DIS Entity Types and inspect SISO-REF-010 editions offline.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=f"Examples\n  %(prog)s describe {_EXAMPLE}\n  %(prog)s search 'F803 Tromp'"
        '\n  %(prog)s query "1.*.153" --text Tromp'
        "\n  %(prog)s inspect tables --query 'PDU Type'\n  %(prog)s list categories 1 3 153"
        "\n\nPython API: from siso_ref010 import SisoRef010API",
    )
    parser.json_errors = json_errors
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    standard_source = parser.add_mutually_exclusive_group()
    standard_source.add_argument("--xml", type=Path, help="Use a different SISO-REF-010 XML source")
    standard_source.add_argument(
        "--standard-version", type=int, help="Use a bundled SISO-REF-010 edition, such as 35"
    )
    parser.add_argument(
        "--warmup",
        action="store_true",
        help="Build the selected edition's entity-query indexes before running the command",
    )
    _output_options(parser, root=True)
    commands = parser.add_subparsers(dest="command", required=True)
    describe = commands.add_parser(
        "describe",
        help="Describe a seven-field entity type",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=f"Examples\n  %(prog)s {_EXAMPLE} --exact\n  %(prog)s 1.3.153.6.4.2.0 --qualified"
        "\n  %(prog)s --wire 0103009906040200\n  %(prog)s --jsonl < entities.jsonl",
    )
    describe.add_argument("entity", nargs="*", help=_CODE_HELP)
    inputs = describe.add_mutually_exclusive_group()
    inputs.add_argument("--key", help="Signed, unsigned or hexadecimal packed key")
    inputs.add_argument("--wire", help="Eight network-order bytes in hexadecimal")
    inputs.add_argument(
        "--jsonl", action="store_true", help="Read JSON strings or integer arrays from stdin, one per line"
    )
    describe.add_argument("--exact", action="store_true", help="Reject unknown and unspecified fields")
    describe.add_argument(
        "--qualified", action="store_true", help="Use full description in text/default output"
    )
    search = commands.add_parser("search", help="Search descriptions (case-insensitive substring)")
    search.add_argument("query")
    search.add_argument("--limit", type=int, default=20, help="Maximum results, 0 means all (default: 20)")
    query = commands.add_parser(
        "query",
        help="Find entity records by wildcard pattern, fields or text",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Omit any field for a wildcard. Zero is a value. Choose a pattern or named fields."
        "\nUse one code, comma lists (153,225) or inclusive ranges (1-9) for named fields."
        "\nExclusions work with either form. Use --exclude-country 0 to skip generic rows.",
        epilog="Equivalent examples\n  %(prog)s --kind 1 --country 153 --text Tromp"
        '\n  %(prog)s "1.*.153" --text Tromp'
        '\n\nMore filters\n  %(prog)s --country 153,225 --category 1-9 --exclude-country 225 --glob "F-16*"',
    )
    query.add_argument(
        "pattern",
        nargs="?",
        help=f"Quote a dotted pattern with * for any field. Order: {', '.join(NAMES)}. "
        "Trailing fields are optional.",
    )
    for name in NAMES:
        options = ["--entity-kind", "--kind"] if name == "kind" else [f"--{name}"]
        help_text = f"DIS {name} codes"
        if name == "country":
            help_text += ", including generic country-zero rows"
        query.add_argument(*options, type=_query_codes, metavar="CODES", help=help_text)
        query.add_argument(
            f"--exclude-{name}", type=_query_codes, metavar="CODES", help=f"Skip these {name} codes"
        )
    query.add_argument("--text", help="Literal substring of a description, path or codes (case-insensitive)")
    query.add_argument("--glob", help='Whole description pattern, e.g. "F-16*" (case-insensitive)')
    query.add_argument("--limit", type=int, default=100, help="Maximum results, 0 means all")
    query.add_argument("--offset", type=int, default=0, help="Skip this many matching records")
    listing = commands.add_parser(
        "list",
        help="List choices beneath a parent prefix",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Examples\n"
        + "\n".join(f"  {parser.prog} {list_example(collection)}" for collection in Collection),
    )
    listing.add_argument("collection", choices=tuple(Collection))
    listing.add_argument(
        "parents",
        nargs="*",
        type=int,
        help=f"Supply only the preceding fields in order: {', '.join(NAMES[:-1])}",
    )
    key = commands.add_parser("key", help="Encode an entity or decode a decimal/0x 64-bit key")
    key.add_argument("value", nargs="+", help=_CODE_HELP)
    key.add_argument("--decode", action="store_true", help="Decode one decimal or 0x-prefixed key")
    info = commands.add_parser("info", help="Source, version and actual catalog counts")
    versions = commands.add_parser("versions", help="List bundled SISO-REF-010 editions")
    history = commands.add_parser("history", help="Inspect one entity or enumeration value across editions")
    history_target = history.add_mutually_exclusive_group(required=True)
    history_target.add_argument("--entity", nargs="+", help=_CODE_HELP)
    history_target.add_argument("--enum-uid", type=int, help="Enumeration table UID")
    history.add_argument("--value", type=int, help="Enumeration value (requires --enum-uid)")
    history.add_argument("--versions", nargs="+", type=int, help="Editions to inspect; defaults to all")
    compare = commands.add_parser("compare", help="Compare values between two SISO-REF-010 editions")
    compare.add_argument("from_version", type=int)
    compare.add_argument("to_version", type=int)
    compare.add_argument("--scope", choices=get_args(ComparisonScope), default="all")
    comparison_filter = compare.add_mutually_exclusive_group()
    comparison_filter.add_argument("--entity-prefix", help="Filter entities by dotted code prefix")
    comparison_filter.add_argument("--enum-uid", type=int, help="Filter to one enumeration table UID")
    compare.add_argument("--limit", type=int, default=100, help="Maximum detail records; 0 means all")
    compare.add_argument(
        "--detail",
        choices=("summary", "concise", "audit", "review-queue"),
        help="Select output detail (defaults to summary for text and JSON)",
    )
    compare.add_argument("--offset", type=int, default=0, help="Review-queue page offset")
    compare.add_argument("--priority", choices=get_args(ReviewPriority), help="Filter review-queue priority")
    compare.add_argument(
        "--wire-encoding",
        "--compatibility",
        dest="wire_encoding",
        choices=get_args(Compatibility),
        help="Filter review-queue wire-encoding assessment (--compatibility is an alias)",
    )
    compare.add_argument(
        "--identifier-resolution",
        choices=get_args(Compatibility),
        help="Filter review-queue identifier-resolution assessment",
    )
    compare.add_argument(
        "--semantic-meaning",
        choices=get_args(SemanticMeaning),
        help="Filter review-queue semantic-meaning assessment",
    )
    compare.add_argument(
        "--application-migration",
        choices=get_args(ApplicationMigration),
        help="Filter review-queue application-migration assessment",
    )
    compare.add_argument(
        "--action",
        choices=get_args(ChangeAction),
        help="Filter review-queue action",
    )
    compare.add_argument(
        "--category",
        choices=get_args(ChangeCategory),
        help="Filter by change category; includes matching low-priority records",
    )
    compare.add_argument(
        "--material-only", action="store_true", help="Hide changes assessed as non-material in all dimensions"
    )
    inspect = commands.add_parser("inspect", help="Inspect one edition's tables, values, and metadata")
    inspection = inspect.add_subparsers(dest="inspect_action", required=True)
    summary = inspection.add_parser("summary", help="Count values and metadata in the selected edition")
    report = inspection.add_parser("report", help="Build an edition overview with identity and diagnostics")
    report.add_argument("--audit", action="store_true", help="Include complete table and diagnostic rows")
    report.add_argument(
        "--format",
        choices=("text", "markdown", "json"),
        dest="report_format",
        help="Select the report renderer",
    )
    diagnostics = inspection.add_parser(
        "diagnostics", help="Group source findings; add --details to list individual findings"
    )
    diagnostics.add_argument("--details", action="store_true", help="List individual findings")
    diagnostics.add_argument("--limit", type=int, default=100, help="Maximum detailed findings, 0 means all")
    diagnostics.add_argument(
        "--offset", type=int, default=0, help="Skip detailed findings (requires --details)"
    )
    diagnostics.add_argument("--code", help="Filter by diagnostic code")
    diagnostics.add_argument("--table-uid", type=int, help="Filter findings attached to one source table")
    diagnostics.add_argument("--severity", choices=tuple(DiagnosticSeverity))
    tables = inspection.add_parser("tables", help="List enumeration tables and their annotations")
    tables.add_argument("--query", help="Filter table name or applicability")
    values = inspection.add_parser("values", help="List source values with optional metadata filters")
    values.add_argument("--kind", choices=tuple(EditionValueKind))
    values.add_argument("--table-uid", type=int, help="Limit to one enumeration table")
    values.add_argument("--status", help="Match an exact source status attribute")
    deprecated = values.add_mutually_exclusive_group()
    deprecated.add_argument("--deprecated", dest="deprecated", action="store_true")
    deprecated.add_argument("--not-deprecated", dest="deprecated", action="store_false")
    values.set_defaults(deprecated=None)
    values.add_argument("--limit", type=int, default=100, help="Maximum results, 0 means all")
    value_search = inspection.add_parser("search", help="Search source values and metadata")
    value_search.add_argument("query")
    value_search.add_argument("--limit", type=int, default=100, help="Maximum results, 0 means all")
    value_search.add_argument("--offset", type=int, default=0, help="Skip this many results")
    enum_value = inspection.add_parser("value", help="Resolve a value in one enumeration table")
    enum_value.add_argument("table_uid", type=int)
    enum_value.add_argument("value", type=int)
    enum_resolve = inspection.add_parser("resolve", help="Resolve a value by exact enumeration table name")
    enum_resolve.add_argument("name", help="Exact table name; matching ignores case and outer whitespace")
    enum_resolve.add_argument("value", type=int)
    uuid_lookup = inspection.add_parser("uuid", help="Find source values by UUID")
    uuid_lookup.add_argument("uuid")
    entity = inspection.add_parser("entity", help="Explain the hierarchy path for one entity code")
    entity.add_argument("entity", nargs="+", help="Dotted code or one to seven decimal fields in DIS order")
    dump = commands.add_parser("dump", help="Write original XML bytes from bundled editions")
    dump.add_argument("version", nargs="?", type=int, help="Edition number to write to stdout or --output")
    dump.add_argument("--all", action="store_true", help="Write every bundled edition")
    dump.add_argument("--output", type=Path, help="File path for one edition; refuses to overwrite")
    dump.add_argument("--output-dir", type=Path, help="Directory for --all; refuses to overwrite files")
    inspect_commands = (
        summary,
        report,
        diagnostics,
        tables,
        values,
        value_search,
        enum_value,
        enum_resolve,
        uuid_lookup,
        entity,
    )
    for child in (
        describe,
        search,
        query,
        listing,
        key,
        info,
        versions,
        history,
        compare,
        inspect,
        *inspect_commands,
        dump,
    ):
        child.json_errors = json_errors
    for child in (describe, search, query, listing, key, info, versions, history, compare, *inspect_commands):
        # ``query --text`` is a search filter; that spelling takes precedence
        # over the optional output-format override on this one subcommand.
        _output_options(child, include_text=child is not query)
    return parser
