"""Exercise phase 5 input/permission routes in JIT and relocated signed AOT.

The native fixture targets only its owned test apps, a private OS pasteboard and
an observed URL adapter. It never reads the user's clipboard or opens a browser.
All inputs, applications, cache and reports are removed on every exit path.
"""

import argparse
import os
from pathlib import Path
import shutil
import json

import test_desktop as runner


def build_focus_helper(work, project, rinzu, env):
    helper = work / "focus-helper"
    (helper / "src").mkdir(parents=True)
    shutil.copyfile(
        project / "tests/desktop-bridge/fixtures/focus.rinzu", helper / "src/main.rinzu"
    )
    helper.joinpath("rinzu.toml").write_text(
        '[package]\nname = "rinzu_terminal_focus_fixture"\nlanguage = "0.5"\n\n'
        '[dependencies]\n"rinzu.macos" = { path = "../sdk" }\n'
        '"rinzu_terminal.desktop_test" = { path = '
        + json.dumps(os.path.relpath(project / "tests/desktop-bridge", helper))
        + " }\n"
    )
    helper.joinpath("macos-app.json").write_text(
        json.dumps(
            {
                "schema": "rinzu.macos-app-v1",
                "identifier": "dev.rinzu.terminal-focus-fixture",
                "name": "Rinzu Focus Fixture",
                "version": "0.1.0",
                "build": "1",
                "minimumSystemVersion": "14.0",
            }
        )
    )
    bundle = work / "Rinzu Focus Fixture.app"
    runner.run([rinzu, "bundle", helper, "--output", bundle], work, env, timeout=600)
    runner.run([rinzu, "bundle-verify", bundle], work, env)
    return bundle


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rinzu", type=Path, required=True)
    parser.add_argument("--sdk", type=Path, required=True)
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--jit-only", action="store_true")
    parser.add_argument("--close-sheet-only", action="store_true")
    args = parser.parse_args()
    with runner.workspace() as work:
        project, fixture = runner.stage(work, args.sdk)
        if args.close_sheet_only:
            shutil.copyfile(
                project / "tests/desktop/fixtures/close-sheet.rinzu",
                fixture / "src/main.rinzu",
            )
        home = work / "home"
        (home / "sub").mkdir(parents=True)
        env = os.environ | {
            "HOME": str(home),
            "TMPDIR": str(work),
            "RINZU_CACHE_DIR": str(work / "cache"),
            "CLANG_MODULE_CACHE_PATH": str(work / "clang"),
            "XDG_CACHE_HOME": str(work / "xdg"),
            "RINZU_PHASE3_HOME": str(home),
            "RINZU_TERMINAL_RESOURCE_ROOT": str(project),
            "RINZU_PHASE5_INTERACTIONS": "1",
            "RINZU_PHASE3_MODE": "close",
        }
        if args.check_only:
            output, errors = runner.run(
                [args.rinzu, "check", fixture], project, env, timeout=900
            )
            print(output, errors, flush=True)
            return
        helper = None
        if not args.close_sheet_only:
            helper = build_focus_helper(work, project, args.rinzu, env)
            env["RINZU_PHASE5_FOCUS_HELPER"] = str(
                helper / "Contents/MacOS/rinzu_terminal_focus_fixture"
            )
        report = work / "jit.jsonl"
        output, _ = runner.run(
            [
                args.rinzu,
                "run",
                fixture,
                "--resource-report",
                report,
                "--resource-interval-ms",
                "0",
            ],
            project,
            env,
            timeout=1200,
        )
        expected = runner.marker(output)
        runner.resources(report)
        helper_reports = list(home.glob("focus-*.jsonl"))
        assert len(helper_reports) == (
            0 if args.close_sheet_only else 2
        ), helper_reports
        for helper_report in helper_reports:
            runner.resources(helper_report)
        print("PASS JIT " + expected, flush=True)
        if args.jit_only:
            return
        bundle = work / "Rinzu Interaction Acceptance.app"
        runner.run(
            [args.rinzu, "bundle", fixture, "--output", bundle],
            project,
            env,
            timeout=1200,
        )
        runner.run([args.rinzu, "bundle-verify", bundle], project, env)
        shutil.rmtree(project)
        shutil.rmtree(work / "cache")
        moved = work / "relocated"
        moved.mkdir()
        relocated = Path(shutil.move(bundle, moved / bundle.name))
        moved_helper = (
            Path(shutil.move(helper, moved / helper.name)) if helper else None
        )
        report = work / "aot.jsonl"
        settings = env | {
            "RINZU_RESOURCE_REPORT": str(report),
            "RINZU_TERMINAL_RESOURCE_ROOT": str(work / "absent"),
        }
        if moved_helper:
            settings["RINZU_PHASE5_FOCUS_HELPER"] = str(
                moved_helper / "Contents/MacOS/rinzu_terminal_focus_fixture"
            )
        settings.pop("RINZU_TOOLCHAIN_ROOT", None)
        settings.pop("RINZU_CACHE_DIR", None)
        output, _ = runner.run(
            [relocated / "Contents/MacOS/rinzu_terminal_desktop_acceptance"],
            moved,
            settings,
            timeout=600,
        )
        assert runner.marker(output) == expected, output
        runner.resources(report)
        helper_reports = list(home.glob("focus-*.jsonl"))
        assert len(helper_reports) == (
            0 if args.close_sheet_only else 4
        ), helper_reports
        for helper_report in helper_reports:
            runner.resources(helper_report)
        print("PASS relocated signed AOT " + expected, flush=True)


if __name__ == "__main__":
    main()
