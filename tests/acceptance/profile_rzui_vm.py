"""Time the checked examples in an isolated copy of the AOT worker.

Build before measuring. Use the ordinary worker for the baseline, and stop
other builds and UI tests before collecting wall times. The extra timings
are written to the probe's diagnostic stream, never to the scene protocol.
"""

import argparse
from contextlib import nullcontext
import csv
from pathlib import Path
import shutil
from statistics import median
import subprocess
import tempfile
import unittest

from analyze_cell_fps import percentile95
from cell_broker import ROOT
from rzui_replay import replay


def build(path):
    path = path.resolve()
    if path.exists() or path.is_symlink():
        raise ValueError("use a fresh output path")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        for item in (
            "commands/rzui/vm",
            "commands/rzui/scene/clock",
            "packages/rzui-runtime",
            "packages/rzui-drawing",
            "packages/rzui-vm",
        ):
            shutil.copytree(
                ROOT / item,
                tree / item,
                ignore=shutil.ignore_patterns(
                    ".rinzu", "build", "rinzu.lock", "__pycache__"
                ),
            )
        patch = Path(__file__).resolve().parent / "rzui-vm/profile.patch"
        subprocess.run(["git", "apply", patch], cwd=tree, check=True)
        subprocess.run(
            ["rinzu", "build", "commands/rzui/vm", "--output", path],
            cwd=tree,
            check=True,
        )


def read_timings(log, times):
    """Refuse partial, repeated, out-of-order or impossible subintervals."""
    log.seek(0)
    marks = iter(line.split()[1:] for line in log if line.startswith(b"RZ-PROFILE "))

    def next_mark(kind, size):
        fields = next(marks, [])
        if len(fields) != size + 1 or fields[0] != kind:
            raise ValueError(f"incomplete or reordered timing at {kind}")
        values = tuple(map(int, fields[1:]))
        if min(values) < 0:
            raise ValueError("negative time")
        return values

    for ticket, row in times.items():
        for name in ("update", "draw"):
            total, grids, draw = next_mark(name.encode(), 3)
            if total < grids + draw or total > row["request_to_ready"]:
                raise ValueError("inconsistent hook timing")
            row[name] = total
            row[name + "_grid"] = grids
            row[name + "_raster"] = draw
            row[name + "_vm"] = total - grids - draw
        (row["pack"],) = next_mark(b"pack", 1)
        actual, row["encode"], row["write"] = next_mark(b"sent", 3)
        if (
            actual != ticket
            or row["update"] + row["draw"] + row["pack"] > row["request_to_ready"]
        ):
            raise ValueError("inconsistent frame timing")
    if next(marks, None) is not None:
        raise ValueError("unexpected probe record")


def measure(name, worker, expected=None):
    timing = {}

    def observe(ticket, elapsed, issued, completed, received):
        if ticket != len(timing) + 1 or not issued <= completed <= received:
            raise ValueError("invalid frame clock or ticket")
        timing[ticket] = dict(
            dt_us=elapsed,
            request_to_ready=completed - issued,
            ready_to_read=received - completed,
            roundtrip=received - issued,
        )

    with tempfile.TemporaryFile() as log:
        try:
            frames = replay(
                unittest.TestCase(),
                name,
                worker,
                ROOT / "commands/rzui/compat/vm.sb",
                ROOT / f"examples/rzui-vm/{name}.rzui",
                vm=True,
                expected=expected,
                diagnostics=log,
                observe=observe,
            )
            if expected is not None:
                read_timings(log, timing)
        except Exception:
            log.seek(0)
            print(log.read()[-750:].decode(errors="replace"))
            raise
    return frames, timing


def report(name, trial, plain, detailed, writer):
    if list(plain) != list(detailed):
        raise ValueError("frame count mismatch")
    rows = []
    for ticket, values in detailed.items():
        if plain[ticket]["dt_us"] != values["dt_us"]:
            raise ValueError("mismatched elapsed time")
        if values["dt_us"] != 16667:
            continue
        row = {f"base_{k}": v for k, v in plain[ticket].items() if k != "dt_us"}
        row.update({k: v for k, v in values.items() if k != "dt_us"})
        rows.append(row)
        if writer:
            writer.writerow([name, trial, ticket, *row.values()])
    if len(rows) != 180:
        raise ValueError("expected 180 active frames")
    print(f"{name} trial={trial} frames={len(rows)} median/p95/max in ms")
    for key in rows[0]:
        column = [r[key] / 1e6 for r in rows]
        print(
            f"{key:24} {median(column):8.4f} {percentile95(column):8.4f} {max(column):8.4f}"
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, help="build only the probe worker")
    parser.add_argument("--worker", type=Path, help="ordinary worker")
    parser.add_argument("--probe", type=Path, help="instrumented worker")
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--csv", type=Path, help="save active-frame timings in ns")
    args = parser.parse_args()
    if args.build:
        if args.worker or args.probe or args.csv:
            parser.error("use --build separately")
        build(args.build)
        return
    if not args.worker or not args.probe or args.trials < 1:
        parser.error("specify two workers and a positive trial count")
    with args.csv.open("x", newline="") if args.csv else nullcontext() as stream:
        writer = csv.writer(stream, lineterminator="\n") if stream else None
        for trial in range(1, args.trials + 1):
            for name in ("flock", "fluid"):
                baseline, plain = measure(name, args.worker)
                _, detailed = measure(name, args.probe, baseline)
                if writer and trial == 1 and name == "flock":
                    writer.writerow(
                        [
                            "scene",
                            "trial",
                            "ticket",
                            *["base_" + k + "_ns" for k in plain[1] if k != "dt_us"],
                            *[k + "_ns" for k in detailed[1] if k != "dt_us"],
                        ]
                    )
                report(name, trial, plain, detailed, writer)


if __name__ == "__main__":
    main()
