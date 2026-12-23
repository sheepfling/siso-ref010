"""Measure fresh-process loading stages, with separate timing and allocation passes."""

from __future__ import annotations

import argparse
import gc
import json
import platform
import subprocess
import sys
import tracemalloc
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from statistics import median
from time import perf_counter
from typing import Any

from ._environment import checkout_environment

if sys.platform != "win32":
    import resource


class Measurements:
    """Timings exclude the explicit collections used to measure retained allocations."""

    def __init__(self, trace: bool) -> None:
        self.trace = trace
        self.stages: dict[str, dict[str, float | None]] = {}
        if trace:
            tracemalloc.start()

    @contextmanager
    def stage(self, name: str) -> Generator[None]:
        gc.collect()
        if self.trace:
            tracemalloc.reset_peak()
        started = perf_counter()
        yield
        elapsed = (perf_counter() - started) * 1000
        gc.collect()
        row: dict[str, float | None] = {"elapsed_ms": elapsed, "process_peak_rss_mib": _peak_rss()}
        if self.trace:
            retained, peak = tracemalloc.get_traced_memory()
            row.update(retained_mib=retained / 2**20, peak_mib=peak / 2**20)
        self.stages[name] = row


def _peak_rss() -> float | None:
    if sys.platform == "win32":
        return None

    unit = 1 if sys.platform == "darwin" else 1024
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * unit / 2**20


def measure_child(version: int, strategy: str, trace: bool) -> dict[str, Any]:
    """Run exactly one edition/strategy in a fresh interpreter."""
    measurements = Measurements(trace)
    # Loading the package and Pydantic is the operation timed by this stage.
    with measurements.stage("imports"):
        from . import _cold_start_workload  # noqa: PLC0415

    result = _cold_start_workload.run(version, strategy, trace, measurements.stage)
    return {**result, "stages": measurements.stages}


def sample(version: int, strategy: str, trace: bool) -> dict[str, Any]:
    command = [sys.executable, "-m", __spec__.name if __spec__ else __name__, "--child", str(version)]
    command.extend(("--strategy", strategy))
    if trace:
        command.append("--trace")
    env = checkout_environment(Path(__file__).resolve().parents[2])
    started = perf_counter()
    child = subprocess.run(command, env=env, check=True, capture_output=True, text=True)
    result: dict[str, Any] = json.loads(child.stdout)
    result["process_elapsed_ms"] = (perf_counter() - started) * 1000
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--versions", nargs="+", type=int)
    parser.add_argument("--iterations", type=int, default=3)
    parser.add_argument(
        "--strategies", nargs="+", choices=("stream", "tree", "tree-cached"), default=["stream"]
    )
    parser.add_argument("--output", type=Path, help="Write machine-readable raw samples")
    parser.add_argument("--child", type=int, help=argparse.SUPPRESS)
    parser.add_argument(
        "--strategy", choices=("stream", "tree", "tree-cached"), default="stream", help=argparse.SUPPRESS
    )
    parser.add_argument("--trace", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.child is not None:
        print(json.dumps(measure_child(args.child, args.strategy, args.trace)))
        return 0
    if args.iterations < 1:
        parser.error("--iterations must be positive")
    # Only the parent can read the index without warming the child process.
    from siso_ref010.snapshots import available_snapshot_versions  # noqa: PLC0415

    available = available_snapshot_versions()
    versions = args.versions or tuple(
        dict.fromkeys((available[0], available[len(available) // 2], available[-1]))
    )
    if any(version not in available for version in versions):
        parser.error(f"versions must be bundled: {available}")
    samples: list[dict[str, Any]] = []
    print("Fresh processes; separate untraced timing and tracemalloc allocation passes.", flush=True)
    for version in versions:
        for strategy in args.strategies:
            timed = [sample(version, strategy, False) for _ in range(args.iterations)]
            traced = [sample(version, strategy, True) for _ in range(args.iterations)]
            samples.extend((*timed, *traced))
            for stage in timed[0]["stages"]:
                times = [row["stages"][stage]["elapsed_ms"] for row in timed]
                retained = [row["stages"][stage]["retained_mib"] for row in traced]
                peaks = [row["stages"][stage]["peak_mib"] for row in traced]
                print(
                    f"v{version} {strategy} {stage}: {median(times):.2f} ms "
                    f"({min(times):.2f}–{max(times):.2f}); "
                    f"retained {median(retained):.2f} MiB; peak {median(peaks):.2f} MiB",
                    flush=True,
                )
    if args.output:
        args.output.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "python": sys.version,
                    "platform": platform.platform(),
                    "samples": samples,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
