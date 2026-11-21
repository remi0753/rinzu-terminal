"""Compare Rinzu packed/legacy construction and complete offscreen frames in AOT.

Run all repository formatters and checks first. Two warmups precede five samples;
the backend order alternates and every pair must paint identical bytes. This is
one local debug-toolchain workload, separate from the 60/120 Hz product gates.
All copies, binaries, caches, resource reports and logs are removed on exit.
"""

import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import statistics

import test_desktop as runner


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rinzu", type=Path, required=True)
    parser.add_argument(
        "--baseline-packed",
        type=Path,
        help="frozen pre-change packed.rinzu for the same fixture",
    )
    parser.add_argument(
        "--cells",
        type=int,
        nargs="+",
        default=[4096],
        help="cells per layer, multiples of 64, at most 32768",
    )
    args = parser.parse_args()
    if any(cells < 64 or cells > 32768 or cells % 64 for cells in args.cells):
        parser.error("cell counts must be multiples of 64 between 64 and 32768")
    cli = args.rinzu.resolve(strict=True)
    with runner.workspace() as work:
        project, _ = runner.stage(work, None)
        packed_source = project / "packages/desktop/src/packed.rinzu"
        if args.baseline_packed:
            shutil.copyfile(args.baseline_packed.resolve(strict=True), packed_source)
        print(
            "Packed source SHA-256:",
            hashlib.sha256(packed_source.read_bytes()).hexdigest(),
            flush=True,
        )
        fixture = project / "tests/cell-render"
        shutil.copytree(project / "modules", fixture / "modules", ignore=runner.IGNORE)
        home = work / "home"
        home.mkdir()
        env = os.environ | {
            "HOME": str(home),
            "TMPDIR": str(work),
            "RINZU_CACHE_DIR": str(work / "cache"),
            "XDG_CACHE_HOME": str(work / "xdg-cache"),
            "CLANG_MODULE_CACHE_PATH": str(work / "clang-cache"),
            "PYTHONPYCACHEPREFIX": str(work / "pycache"),
        }
        runner.run([cli, "modules", "sync", "--offline"], fixture, env)
        executable = work / "profile"
        runner.run([cli, "build", fixture, "--output", executable], project, env)
        artifacts = [path for path in work.iterdir() if path.name.startswith("profile")]
        shutil.rmtree(project)
        shutil.rmtree(work / "cache", ignore_errors=True)
        moved = work / "moved"
        moved.mkdir()
        for artifact in artifacts:
            artifact.rename(moved / artifact.name)
        for cells in args.cells:
            measure(moved / "profile", work, env, cells)


def measure(executable, work, env, cells):
    report = work / f"aot-{cells}.jsonl"
    settings = env | {
        "RINZU_PACKED_PROFILE": "1",
        "RINZU_PACKED_PROFILE_CELLS": str(cells),
        "RINZU_RESOURCE_REPORT": str(report),
    }
    settings.pop("RINZU_CACHE_DIR", None)
    settings.pop("RINZU_TOOLCHAIN_ROOT", None)
    stdout, stderr = runner.run([executable], work, settings)
    runner.resources(report)
    assert "PACKED-PROFILE:resources=0" in stdout, (stdout, stderr)
    rows = [
        tuple(map(int, match.groups()))
        for match in re.finditer(
            r"^PACKED-PROFILE:(\d+):(\d+):(\d+):(\d+):(\d+):(\d+)$",
            stdout,
            re.MULTILINE,
        )
    ]
    assert len(rows) == 5, (stdout, stderr)
    cold = re.search(
        r"^PACKED-PROFILE:cold:(\d+):(\d+):(\d+):(\d+)$", stdout, re.MULTILINE
    )
    assert cold, (stdout, stderr)
    assert all(row[4:] == (cells * 384, cells * 64) for row in rows), rows
    print(
        f"PASS: relocated AOT, {cells} backgrounds + {cells} atlas glyphs, two spans."
    )
    print("First cold build/frame ms:", tuple(map(int, cold.groups())))
    print("Samples [legacy build/frame ms, packed build/frame ms, bytes]:", rows)
    print(
        "Median build/frame ms:",
        [statistics.median(row[column] for row in rows) for column in range(4)],
    )
    print(f"Transfer bytes per frame: {cells * 384} -> {cells * 64} (6x smaller).")
    print("Paired pixels are byte exact; final native/runtime resources are zero.")


if __name__ == "__main__":
    main()
