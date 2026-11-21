"""Measure Main-owned two-surface admission and display-paced product frames.

Run all repository formatters/checks first. Latency is model damage to completed
GPU work; it is not an OS key event or optical presentation measurement. JIT and
source/cache-removed relocated AOT use real Metal surfaces on the current screen.
All staged inputs, readbacks, binaries, caches and reports are removed on exit.
"""

import argparse
import json
import math
import os
from pathlib import Path
import shutil
import statistics
import subprocess

import test_desktop as runner


def percentile(values, proportion):
    return sorted(values)[math.ceil(len(values) * proportion) - 1]


def verify(stdout):
    latencies = {"baseline": [], "busy": []}
    cadence, paint, gpu = [], [], []
    source = None
    for line in stdout.splitlines():
        fields = line.split(":")
        if fields[0] == "FRAME-LATENCY":
            latencies[fields[1]].append(int(fields[2]))
        elif fields[0] == "FRAME-CADENCE":
            cadence.append(float(fields[1]) * 1000)
            paint.append(int(fields[2]))
            gpu.append(int(fields[3]))
        elif fields[0] == "FRAME-SOURCE":
            source = dict(
                kind=int(fields[1]), maximumFPS=int(fields[2]), period=float(fields[3])
            )
    assert len(latencies["baseline"]) == 20 and len(latencies["busy"]) == 40, latencies
    assert len(cadence) == 120 and all(value > 0 for value in cadence), cadence
    assert source and source["maximumFPS"] > 0 and source["period"] > 0, source
    assert "FRAME-ADMISSION:fair:bounded:idle:hidden:resumed:" in stdout, stdout
    assert "FRAME-ADMISSION:resources=0" in stdout, stdout
    baseline = percentile(latencies["baseline"], 0.95)
    busy = percentile(latencies["busy"], 0.95)
    nominal = 1000 / source["maximumFPS"]
    return dict(
        source=source,
        modelToGpuCompletionMs=dict(
            baselineP95=baseline, busyP95=busy, ratio=busy / max(1, baseline)
        ),
        productCallbackIntervalMs=dict(
            median=statistics.median(cadence),
            maximum=max(cadence),
            p95AbsoluteJitter=percentile(
                [abs(value - nominal) for value in cadence], 0.95
            ),
        ),
        retainedPaintMs=dict(p95=percentile(paint, 0.95), maximum=max(paint)),
        gpuCompletionWaitMs=dict(p95=percentile(gpu, 0.95), maximum=max(gpu)),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rinzu", type=Path, required=True)
    parser.add_argument("--sdk", type=Path)
    args = parser.parse_args()
    cli = args.rinzu.resolve(strict=True)
    keeper = subprocess.Popen(["/usr/bin/caffeinate", "-di"])
    try:
        with runner.workspace() as work:
            project, _ = runner.stage(work, args.sdk)
            home = work / "home"
            home.mkdir()
            env = os.environ | {
                "HOME": str(home),
                "TMPDIR": str(work),
                "RINZU_CACHE_DIR": str(work / "cache"),
                "CLANG_MODULE_CACHE_PATH": str(work / "clang"),
            }
            fixture = project / "tests/frame-admission"
            binary = work / "admission"
            runner.run(
                [cli, "build", fixture, "--output", binary],
                work,
                env,
                timeout=900,
            )
            artifacts = [p for p in work.iterdir() if p.name.startswith("admission")]
            for mode in ("jit", "aot"):
                report = work / f"{mode}.jsonl"
                settings = env | {"RINZU_RESOURCE_REPORT": str(report)}
                if mode == "jit":
                    command = [
                        cli,
                        "run",
                        fixture,
                        "--resource-report",
                        report,
                        "--resource-interval-ms",
                        "0",
                    ]
                else:
                    shutil.rmtree(project)
                    if (work / "sdk").exists():
                        shutil.rmtree(work / "sdk")
                    shutil.rmtree(work / "cache", ignore_errors=True)
                    moved = work / "moved"
                    moved.mkdir()
                    for path in artifacts:
                        path.rename(moved / path.name)
                    settings.pop("RINZU_CACHE_DIR", None)
                    settings.pop("RINZU_TOOLCHAIN_ROOT", None)
                    command = [moved / "admission"]
                stdout, stderr = runner.run(command, work, settings, timeout=900)
                measurement = verify(stdout)
                runner.resources(report)
                print(
                    f"PASS: {mode} actual two-surface fairness, idle/hidden zero work, resumed current pixels, zero resources",
                    flush=True,
                )
                print(
                    f"MEASUREMENT:{mode}:" + json.dumps(measurement, sort_keys=True),
                    flush=True,
                )
    finally:
        keeper.terminate()
        keeper.wait(timeout=10)


if __name__ == "__main__":
    main()
