"""Compare indexed entity queries with a full source-record scan."""

from __future__ import annotations

import argparse
from collections.abc import Iterable
from statistics import median
from time import perf_counter

from siso_ref010 import SisoRef010API
from siso_ref010.inspection import EditionValue
from siso_ref010.query_backend import EntityFieldFilters, EntityQueryRequest


def _matches(row: EditionValue, fields: EntityFieldFilters, text: str | None) -> bool:
    codes = row.hierarchy_codes
    for index, requested in enumerate(fields):
        if requested is None:
            continue
        if index < len(codes):
            actual = codes[index]
            if actual != requested and not (index == 2 and actual == 0 and requested != 0):
                return False
        elif not (
            index == len(codes)
            and row.value_min is not None
            and row.value_max is not None
            and row.value_min <= requested <= row.value_max
        ):
            return False
    if text:
        searchable = " ".join(
            (
                row.description or "",
                *row.path,
                *(str(code) for code in codes),
                *(str(code) for code in (row.value, row.value_min, row.value_max) if code is not None),
            )
        ).casefold()
        if text.casefold() not in searchable:
            return False
    return True


def _scan_total(rows: Iterable[EditionValue], fields: EntityFieldFilters, text: str | None) -> int:
    return sum(_matches(row, fields, text) for row in rows)


def _indexed_total(api: SisoRef010API, request: EntityQueryRequest) -> int:
    return api.query_entities(
        entity_kind=request.entity_kind,
        domain=request.domain,
        country=request.country,
        category=request.category,
        subcategory=request.subcategory,
        specific=request.specific,
        extra=request.extra,
        text=request.text,
        limit=request.limit,
        offset=request.offset,
    ).total


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", type=int, help="Bundled edition to query (default: latest)")
    parser.add_argument(
        "--country", type=int, default=153, help="Representative query country (default: 153)"
    )
    parser.add_argument("--entity-kind", type=int, default=1, help="Representative entity kind (default: 1)")
    parser.add_argument("--category", type=int, default=6, help="Representative category (default: 6)")
    parser.add_argument("--text", default="Tromp", help="Representative search text (default sample: Tromp)")
    parser.add_argument("--iterations", type=int, default=100, help="Warm queries per case (default: 100)")
    args = parser.parse_args()
    if args.iterations < 1:
        parser.error("--iterations must be positive")

    version = SisoRef010API.bundled_versions().default_version if args.version is None else args.version

    start = perf_counter()
    one_off_api = SisoRef010API.bundled(version)
    construction_ms = (perf_counter() - start) * 1000
    cached_start = perf_counter()
    api = SisoRef010API.bundled(version)
    cached_construction_ms = (perf_counter() - cached_start) * 1000
    one_off_start = perf_counter()
    one_off = one_off_api.query_entities(country=args.country, text=args.text, limit=20)
    one_off_ms = (perf_counter() - one_off_start) * 1000
    warmup_start = perf_counter()
    warmup = api.warmup()
    warmup_ms = (perf_counter() - warmup_start) * 1000
    rows = api.inspector.entity_values()

    country = EntityQueryRequest(
        entity_kind=None,
        domain=None,
        country=args.country,
        category=None,
        subcategory=None,
        specific=None,
        extra=None,
        text=None,
        limit=0,
        offset=0,
    )
    cases = (
        country,
        country._replace(entity_kind=args.entity_kind, category=args.category),
        country._replace(text=args.text),
    )
    print(f"edition v{version}: {len(rows):,} source entity records")
    print(
        "Representative sample: "
        f"entity_kind={args.entity_kind}, country={args.country}, "
        f"category={args.category}, text={args.text!r}"
    )
    print(f"API construction plus catalog projection: {construction_ms:.3f} ms")
    print(f"another API instance from the process cache: {cached_construction_ms:.3f} ms")
    print(f"first one-off query without warmup: {one_off_ms:.3f} ms ({one_off.total} matches)")
    print(f"explicit query-backend warmup: {warmup_ms:.3f} ms ({warmup.indexed_records or 0:,} indexed rows)")
    for request in cases:
        fields = request.fields
        filter_labels = [f"{name}={value}" for name, value in fields._asdict().items() if value is not None]
        if request.text is not None:
            filter_labels.append(f"text={request.text!r}")
        indexed_times: list[float] = []
        scan_times: list[float] = []
        indexed_total = 0
        scan_total = 0
        for _ in range(args.iterations):
            started = perf_counter()
            indexed_total = _indexed_total(api, request)
            indexed_times.append((perf_counter() - started) * 1000)
            started = perf_counter()
            scan_total = _scan_total(rows, fields, request.text)
            scan_times.append((perf_counter() - started) * 1000)
        print(
            f"filters={', '.join(filter_labels)}: indexed median {median(indexed_times):.3f} ms; "
            f"full scan median {median(scan_times):.3f} ms; "
            f"matches indexed/scan={indexed_total}/{scan_total}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
