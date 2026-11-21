"""Compare production sRGB mask/color draws to the qualified Rinzu CPU oracle.

Run every repository formatter and format check before this test. Isolated inputs,
outputs, binaries, reports and caches are removed on success and failure.
"""

import argparse
import os
from pathlib import Path
import shutil

import test_desktop as runner


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rinzu", type=Path, required=True)
    parser.add_argument("--sdk", type=Path)
    args = parser.parse_args()
    cli = args.rinzu.resolve(strict=True)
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
        fixture = project / "tests/gpu-color"
        snapshots = []
        for mode in ("jit", "aot"):
            prefix = work / mode
            report = work / (mode + ".jsonl")
            settings = env | {
                "RINZU_GPU_COLOR_OUTPUT": str(prefix),
                "RINZU_RESOURCE_REPORT": str(report),
            }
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
                binary = work / "colors"
                runner.run(
                    [cli, "build", fixture, "--output", binary], work, env, timeout=900
                )
                artifacts = [p for p in work.iterdir() if p.name.startswith("colors")]
                shutil.rmtree(project)
                shutil.rmtree(work / "sdk", ignore_errors=True)
                shutil.rmtree(work / "cache", ignore_errors=True)
                moved = work / "moved"
                moved.mkdir()
                for path in artifacts:
                    path.rename(moved / path.name)
                settings.pop("RINZU_CACHE_DIR", None)
                settings.pop("RINZU_TOOLCHAIN_ROOT", None)
                command = [moved / "colors"]
            stdout, stderr = runner.run(command, work, settings, timeout=900)
            for scale in (1, 2):
                assert (
                    f"GPU-COLOR:{scale}x:4096:p3:mask:straight:linear:delta=" in stdout
                ), (stdout, stderr)
            assert "GPU-COLOR:resources=0" in stdout, (stdout, stderr)
            runner.resources(report)
            snapshots.append(
                [Path(str(prefix) + f"-{scale}.rgba").read_bytes() for scale in (1, 2)]
            )
            print(mode + ": " + stdout, end="", flush=True)
        assert snapshots[0] == snapshots[1], "JIT and relocated AOT readbacks differ"
        print(
            "PASS: production P3/linear GPU colors at 1x/2x, source/cache-removed AOT, zero resources",
            flush=True,
        )


if __name__ == "__main__":
    main()
