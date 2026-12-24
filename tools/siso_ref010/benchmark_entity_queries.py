"""Compare indexed entity queries with a full source-record scan."""

from __future__ import annotations

import argparse
from statistics import median
from time import perf_counter
from typing import NotRequired, TypedDict

from siso_ref010 import SisoRef010API
from siso_ref010.inspection import EditionValue


class _Sample(TypedDict):
    """Scalar keyword arguments used by the benchmark and its independent scan."""

    country: int
    entity_kind: NotRequired[int]
    category: NotRequired[int]
    text: NotRequired[str]


def _matches(row: EditionValue, sample: _Sample) -> bool:
    codes = row.hierarchy_codes
    if codes[2] not in (0, sample["country"]):
        return False
    if "entity_kind" in sample and codes[0] != sample["entity_kind"]:
        return False
    if "category" in sample:
        if len(codes) > 3:
            if codes[3] != sample["category"]:
                return False
        elif not (
            row.value_min is not None
            and row.value_max is not None
            and row.value_min <= sample["category"] <= row.value_max
        ):
            return False
    if text := sample.get("text"):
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

    cases: tuple[_Sample, ...] = (
        {"country": args.country},
        {"country": args.country, "entity_kind": args.entity_kind, "category": args.category},
        {"country": args.country, "text": args.text},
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
    for sample in cases:
        filter_labels = [f"{name}={value!r}" for name, value in sample.items()]
        indexed_times: list[float] = []
        scan_times: list[float] = []
        indexed_total = 0
        scan_total = 0
        for _ in range(args.iterations):
            started = perf_counter()
            indexed_total = api.query_entities(**sample, limit=0).total
            indexed_times.append((perf_counter() - started) * 1000)
            started = perf_counter()
            scan_total = sum(_matches(row, sample) for row in rows)
            scan_times.append((perf_counter() - started) * 1000)
        print(
            f"filters={', '.join(filter_labels)}: indexed median {median(indexed_times):.3f} ms; "
            f"full scan median {median(scan_times):.3f} ms; "
            f"matches indexed/scan={indexed_total}/{scan_total}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
