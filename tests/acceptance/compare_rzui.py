"""Run the same visible right-panel startup test on two separately built apps."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from analyze_rzui_startup import compare, comparison_session, summarize
from rzui_trials import ROOT, ENGINES, SAMPLES, identity, sha

CONDITIONS = ("initial", "shared", "same", "reopen", "checked")


def inventory(app):
    root = app / "Contents/Resources/app/assets/cell-ui"
    cli = root / "rzui-tools/rzui"
    return dict(
        app=identity(app),
        bundled=identity(cli),
        manifest=sha((root / "rzui.sha256").read_bytes()),
    )


def display_runner(app, *, embedded):
    harness = os.environ.get("RINZU_RZUI_DISPLAY_RUNNER")
    if embedded:
        marker = app / "Contents/Resources/app/assets/rzui-display-test.txt"
        if marker.read_text() != "displayFps 1\n":
            raise ValueError("expected a signed display test bundle")
        return str(app / "Contents/MacOS/rinzu_terminal"), "embedded"
    return harness, "external" if harness else "test"


def run_session(app, home, plan, path, *, embedded=False):
    harness, host = display_runner(app, embedded=embedded)
    expected = dict(plan, **inventory(app), home=identity(home), host=host)
    env = dict(
        os.environ,
        RINZU_RZUI_TEST_ROOT=str(ROOT),
        RINZU_TERMINAL_RESOURCE_ROOT=str(app / "Contents/Resources/app"),
        RINZU_TERMINAL_CELL_TRACE="1",
        RINZU_TERMINAL_CELL_PANEL="right",
        RINZU_TERMINAL_CELL_EXAMPLE="rzui",
        RINZU_TERMINAL_CELL_REPEAT="",
        RINZU_RZUI_TEST_STARTUP="compare",
        RINZU_RZUI_TEST_STARTUP_HOME=str(home),
        RINZU_RZUI_ENGINE=plan["engine"],
        RINZU_RZUI_SAMPLE=plan["sample"],
        RINZU_RZUI_CONDITION=plan["condition"],
        RINZU_RZUI_TRIAL=str(plan["trial"]),
    )
    with path.open("x") as output:
        print(
            "RZUI-PLAN",
            json.dumps(expected, separators=(",", ":")),
            file=output,
            flush=True,
        )
        print(
            "RZUI-PROCESS",
            time.clock_gettime_ns(time.CLOCK_UPTIME_RAW),
            file=output,
            flush=True,
        )
        subprocess.run(
            [harness]
            if harness
            else [
                "rinzu",
                "test",
                "tests/acceptance/cell-ui-fps.test.rinzu",
                "--timeout-ms",
                "600000",
            ],
            cwd=ROOT,
            env=env,
            stdout=output,
            stderr=subprocess.STDOUT,
            timeout=620,
            check=True,
        )
    rows = comparison_session(path.read_text())
    for row in rows:
        print(path.name, row["condition"], row["ms"]["exec-shown"], "ms", flush=True)


def run(args, work):
    apps = {"jit": args.a.resolve(strict=True), "vm": args.b.resolve(strict=True)}
    if apps["jit"].samefile(apps["vm"]):
        raise ValueError("the two builds must be distinct")
    for app in apps.values():
        subprocess.run(["rinzu", "bundle-verify", app], check=True)
    order = tuple(ENGINES)
    logs = []
    for sample in args.samples:
        for condition in args.conditions:
            for trial in range(1, args.trials + 1):
                for engine in order:
                    label = f"{engine}-{sample}-{condition}"
                    tag = f"{label}-{trial}"
                    home = work / ("home-" + (label if condition == "reopen" else tag))
                    if not home.exists():
                        home.mkdir(mode=0o700)
                    if condition != "reopen" and any(home.iterdir()):
                        raise ValueError("nonempty trial home")
                    fresh = condition in ("initial", "shared", "checked")
                    parent = work / (tag if fresh else label)
                    app = parent / "Rinzu Terminal.app"
                    if fresh or not app.exists():
                        parent.mkdir(mode=0o700)
                        if condition == "shared":
                            # Exercise the shared-parent rule inside private work.
                            parent.chmod(0o720)
                        shutil.copytree(apps[engine], app, symlinks=True)
                    plan = dict(
                        engine=engine, sample=sample, condition=condition, trial=trial
                    )
                    if trial == 1 and condition == "reopen":
                        # Establish the first session in this home, kept apart
                        # from the reopened-session measurements.
                        run_session(
                            app,
                            home,
                            dict(plan, condition="same"),
                            args.logs / (label + ".setup"),
                            embedded=args.embedded,
                        )
                    path = args.logs / (tag + ".log")
                    run_session(app, home, plan, path, embedded=args.embedded)
                    logs.append(path)
                order = order[::-1]
    if args.trials >= 3:
        summarize(
            compare(
                (path.read_text() for path in logs),
                conditions=args.conditions,
                samples=args.samples,
                trials=args.trials,
            )
        )
    else:
        print("Smoke run only. At least three paired trials are required.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--a", type=Path, required=True)
    parser.add_argument("--b", type=Path, required=True)
    parser.add_argument("--logs", type=Path, required=True)
    parser.add_argument(
        "--embedded",
        action="store_true",
        help="start the display test inside each signed display fixture bundle",
    )
    parser.add_argument("--samples", choices=SAMPLES, nargs="+", default=SAMPLES)
    parser.add_argument(
        "--conditions", choices=CONDITIONS, nargs="+", default=CONDITIONS
    )
    parser.add_argument("--trials", type=int, default=3)
    args = parser.parse_args()
    if args.trials < 1:
        parser.error("positive number of trials required")
    args.logs.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="rzui-compare.") as directory:
        run(args, Path(directory).resolve())


if __name__ == "__main__":
    main()
