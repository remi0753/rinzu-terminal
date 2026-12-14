"""Time fixed CLI/MCP requests up to first presentation, independently of agent generation."""

import argparse
from contextlib import contextmanager
import csv
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

from analyze_rzui_startup import launches, unique
from compare_rzui import capture_session
from rzui_trials import identity, sha


HELLO = "22c34bb3e5098c1440b7a25bce682bfab1afddf1b0c34550cb0562e20102ed98"
VIEW = {"version": 1, "type": "text", "text": "Hello, 世界"}
# Use the signed display test's existing three-launch sequence, plus an
# independent early component launch with a new HOME and a new workspace.
CONDITIONS = {
    "initial": "script",
    "again": "repeat",
    "modified": "component-warm",
    "same": "component",
}


def stamp():
    return time.clock_gettime_ns(time.CLOCK_UPTIME_RAW)


def launch_owner(cli, root, sample, condition, trial):
    """Invoked in the foreground PTY by cell_launcher.py."""
    if not cli.samefile(root / "assets/cell-ui/rzui-tools/rzui"):
        raise ValueError("expected the bundled CLI")
    args = [str(cli), "agent"]
    if CONDITIONS[condition] in ("script", "repeat"):
        path = root / "assets/rzui/hello.rzui"
        if sha(path.read_bytes()) != HELLO:
            raise ValueError("refusing an unreviewed script")
        args.extend(["--sample", str(path)])
    else:
        os.environ.pop("RINZU_RZUI_DEVELOPMENT", None)
    args.extend(
        [
            "--",
            sys.executable,
            __file__,
            "--driver",
            str(cli),
            str(root),
            sample,
            condition,
            trial,
        ]
    )
    os.execv(cli, args)


@contextmanager
def adapter(cli, mode):
    if mode == "cli":

        def invoke(action, **args):
            data = None
            if action == "status":
                parameters = [args["id"]]
            else:
                ui = "ui" in args
                data = (
                    json.dumps(args["ui"], ensure_ascii=False) if ui else args["script"]
                ).encode()
                parameters = (
                    ["--ui"] if ui else ([] if action == "check" else ["--script"])
                )
                parameters.append("-")
                if action == "check":
                    parameters.append("--json")
            response = subprocess.run(
                [cli, action, *parameters],
                input=data,
                stdout=subprocess.PIPE,
                check=True,
                timeout=7,
            )
            return json.loads(response.stdout)

        yield invoke
        return
    if mode != "mcp":
        raise ValueError(mode)
    from test_rzui_mcp import call, initialize, READY, stream

    with subprocess.Popen(
        [cli, "mcp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE
    ) as child:

        def send(request):
            child.stdin.write(stream(request))
            child.stdin.flush()
            if "id" not in request:
                return
            body = json.loads(child.stdout.readline())
            if body.get("id") != request["id"] or "result" not in body:
                raise ValueError(body)
            return body["result"]

        seq = 1

        def invoke(action, **args):
            nonlocal seq
            seq += 1
            reply = send(call(action, seq, **args))
            if reply["isError"]:
                raise ValueError(reply)
            return reply["structuredContent"]

        try:
            send(initialize())
            send(READY)
            yield invoke
            child.stdin.close()
            if child.wait(timeout=3):
                raise ValueError("stdio server failed")
        finally:
            if child.poll() is None:
                child.kill()


def drive(cli, root, sample, condition, trial):
    # The manager keeps its own trace. Descendant checks must never replace it.
    for key in ("RINZU_RZUI_TRACE", "RINZU_RZUI_METRICS", "RINZU_RZUI_DEVELOPMENT"):
        os.environ.pop(key, None)
    signal.alarm(24)
    folder = Path(os.environ["RINZU_UI_FPS_CAPTURE_DIR"])
    home = Path.home()
    if CONDITIONS[condition] in ("script", "repeat"):
        data = (Path(root) / "assets/rzui/hello.rzui").read_bytes()
        if sha(data) != HELLO:
            raise ValueError("script changed")
        arguments = {"script": data.decode()}
    else:
        arguments = {"ui": VIEW}
        data = json.dumps(VIEW, ensure_ascii=False).encode()
    with adapter(cli, sample.removeprefix("control-")) as invoke:
        check = stamp()
        approved = invoke("check", **arguments)
        if approved["status"] != "ok" or approved["diagnostics"]:
            raise ValueError(approved)
        show = stamp()
        started = invoke("show", **arguments)
        if started["status"] != "starting":
            raise ValueError(started)
        info = dict(
            sample=sample,
            condition=condition,
            trial=int(trial),
            check=check,
            show=show,
            source=sha(data),
            home=identity(home),
            cli=identity(Path(cli)),
        )
        for name, doc in (("identity", info), ("startup", {"exec": show})):
            pending = folder / (name + ".pending")
            pending.write_text(json.dumps(doc))
            pending.rename(folder / name)
        # The display fixture clicks and presses Esc only after the Metal
        # callback. Keep polling off the path to first presentation.
        deadline = time.monotonic() + 9
        while not (folder / "finish").exists():
            if time.monotonic() >= deadline:
                raise TimeoutError("waiting for display")
            time.sleep(0.02)
        while time.monotonic() < deadline:
            report = invoke("status", id=started["id"])
            if report["status"] == "closed" and report["acceptedFrame"] >= 1:
                break
            if report["status"] not in ("starting", "active"):
                raise ValueError(report)
            time.sleep(0.02)
        else:
            raise TimeoutError("session did not close")
    (home / (condition + ".done")).write_text("closed")


def measurements(text, home, sample, trial, first):
    plan = json.loads(unique(text, "RZUI-PLAN "))
    if unique(text, "RINZU_RESULT=") != "0" or plan["home"] != identity(home):
        raise ValueError("display test failed")
    sequence = ["initial", "again", "modified"] if first == "initial" else ["same"]
    parts = text.split("RZUI-SCENE ")[1:]
    for condition, section, (name, _, times) in zip(
        sequence, parts, launches(text), strict=True
    ):
        info = json.loads(unique(section, "RZUI-IDENTITY "))
        expected = (
            HELLO
            if condition in ("initial", "again")
            else sha(json.dumps(VIEW, ensure_ascii=False).encode())
        )
        for key, value in dict(
            condition=condition,
            trial=trial,
            sample=sample,
            home=identity(home),
            cli=plan["bundled"],
            source=expected,
        ).items():
            if info[key] != value:
                raise ValueError((key, info))
        if (
            name != condition
            or unique(section, "worker ") != "vm"
            or (home / (name + ".done")).read_text() != "closed"
        ):
            raise ValueError("unexpected workload or incomplete session")
        check, show = info["check"], info["show"]
        request, shown = map(int, unique(section, "CELL-FIRST ").split())
        frame, presented = map(int, unique(section, "RZUI-DISPLAY ").split())
        if (
            (frame, presented) != (1, shown)
            or not request <= check < show < shown
            or int(unique(section, "exec ")) != show
        ):
            raise ValueError("timestamps or frame do not match")
        yield dict(
            adapter=sample.removeprefix("control-"),
            trial=trial,
            condition=CONDITIONS[name],
            manifest=plan["manifest"],
            source=expected,
            frame=frame,
            check_ms=(show - check) / 1e6,
            check_shown_ms=(shown - check) / 1e6,
            show_shown_ms=times["exec-shown"],
            show_manager_ms=times["exec-start"],
            prepared_built_ms=times["prepared-built"],
            submit_shown_ms=times["submit-shown"],
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--app", type=Path, required=True, help="signed display test bundle"
    )
    parser.add_argument("--trials", type=int, default=20)
    parser.add_argument("--csv", type=Path, required=True)
    args = parser.parse_args()
    app = args.app.resolve(strict=True)
    if args.trials < 1:
        parser.error("expected a positive trial count")
    subprocess.run(["rinzu", "bundle-verify", app], check=True)
    with args.csv.open("x", newline="") as output:
        writer = None
        for trial in range(1, args.trials + 1):
            order = ["control-cli", "control-mcp"]
            if trial % 2 == 0:
                order.reverse()
            for sample in order:
                for first in ("initial", "same"):
                    with tempfile.TemporaryDirectory() as tmp:
                        home = Path(tmp) / "home"
                        home.mkdir(mode=0o700)
                        log = Path(tmp) / "session.log"
                        plan = dict(
                            engine="vm", sample=sample, condition=first, trial=trial
                        )
                        try:
                            text = capture_session(app, home, plan, log, embedded=True)
                            rows = list(measurements(text, home, sample, trial, first))
                        except Exception:
                            if log.is_file():
                                print(log.read_text()[-5000:], file=sys.stderr)
                            raise
                        for row in rows:
                            if writer is None:
                                writer = csv.DictWriter(
                                    output, fieldnames=list(row), lineterminator="\n"
                                )
                                writer.writeheader()
                            writer.writerow(row)
                            output.flush()
                            print(
                                trial,
                                sample,
                                row["condition"],
                                row["check_shown_ms"],
                                row["show_shown_ms"],
                                flush=True,
                            )


if __name__ == "__main__":
    if sys.argv[1:2] == ["--driver"]:
        drive(*sys.argv[2:])
    else:
        main()
