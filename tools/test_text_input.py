"""Check Rinzu input ownership in unit, JIT and source/cache-removed AOT runs.

Format and check all repository files before running. Each execution removes all
copied inputs, binaries, caches and reports on success or failure.
"""

import argparse
import json
import os
from pathlib import Path
import shutil

import test_desktop as runner

ROOT = Path(__file__).resolve().parents[1]


def aot_resources(path):
    records = [json.loads(line) for line in path.read_text().splitlines()]
    categories = {row["id"]: row for row in records[-1]["categories"]}
    for name in (
        "managed",
        "task",
        "future",
        "pending_operation",
        "transport",
        "native_calls",
        "callback_scoped",
        "callback_in_flight",
        "foreign_queue",
    ):
        row = categories[name]
        if name == "callback_in_flight" and row["status"] == "unsupported":
            assert row["live"] is None, row
            print(
                "AOT: native callback pool not linked; its in-flight counter is unsupported",
                flush=True,
            )
        else:
            assert row["live"] == 0, (name, row)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rinzu", type=Path, required=True)
    parser.add_argument(
        "--skip-unit",
        action="store_true",
        help="omit already accepted unchanged package units",
    )
    args = parser.parse_args()
    cli = args.rinzu.resolve(strict=True)
    with runner.workspace() as work:
        project = work / "project"
        package = project / "packages/text-input"
        fixture = project / "tests/text-input"
        shutil.copytree(ROOT / "packages/text-input", package, ignore=runner.IGNORE)
        shutil.copytree(ROOT / "tests/text-input", fixture, ignore=runner.IGNORE)
        home = work / "home"
        home.mkdir()
        env = os.environ | {
            "HOME": str(home),
            "TMPDIR": str(work),
            "XDG_CACHE_HOME": str(work / "xdg"),
            "RINZU_CACHE_DIR": str(work / "cache"),
            "CLANG_MODULE_CACHE_PATH": str(work / "clang"),
        }
        if not args.skip_unit:
            stdout, _ = runner.run([cli, "test", package, "--unit"], work, env)
            print(stdout, end="", flush=True)
        jit_report = work / "jit.jsonl"
        expected = "TEXT-INPUT:512:commits=512:bytes=3584:keys=0\n"
        stdout, _ = runner.run(
            [
                cli,
                "run",
                fixture,
                "--resource-report",
                jit_report,
                "--resource-interval-ms",
                "0",
            ],
            work,
            env,
        )
        assert stdout == expected, stdout
        runner.resources(jit_report)
        executable = work / "acceptance"
        runner.run([cli, "build", fixture, "--output", executable], work, env)
        shutil.rmtree(project)
        shutil.rmtree(work / "cache")
        moved = work / "moved"
        moved.mkdir()
        executable = executable.rename(moved / "acceptance")
        report = work / "aot.jsonl"
        settings = env | {"RINZU_RESOURCE_REPORT": str(report)}
        settings.pop("RINZU_TOOLCHAIN_ROOT", None)
        settings.pop("RINZU_CACHE_DIR", None)
        stdout, _ = runner.run([executable], moved, settings)
        assert stdout == expected, stdout
        aot_resources(report)
        print(
            "PASS: input ownership, UTF-16 bounds, retry, revocation and zero tracked resources in JIT/relocated AOT",
            flush=True,
        )


if __name__ == "__main__":
    main()
