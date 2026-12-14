"""macOS resource diagnostics for RZUI. Run apart from the input latency trials."""

import argparse
import ctypes
import json
import os
import shutil
import socket
import statistics
import subprocess
import tarfile
import tempfile
import time
import unittest
from pathlib import Path

from cell_broker import ROOT
from test_cell_tool import broker_directory


def files(root):
    """Use Darwin stat's logical length. Never follow links when totaling."""
    lines = subprocess.check_output(
        [
            "/usr/bin/find",
            str(root),
            "(",
            "-type",
            "f",
            "-o",
            "-type",
            "l",
            ")",
            "-exec",
            "/usr/bin/stat",
            "-f",
            "%z %N",
            "{}",
            "+",
        ],
        text=True,
    )
    for line in lines.splitlines():
        count, name = line.split(" ", 1)
        yield Path(name), int(count)


def totals(entries):
    n = size = links = 0
    for path, length in entries:
        if path.is_symlink():
            links += 1
        else:
            n += 1
            size += length
    return {"files": n, "links": links, "bytes": size}


def dependencies(entries):
    # Inspect every embedded Mach-O, including dynamically loaded SDK files.
    images = []
    for path, size in entries:
        if size < 4 or path.is_symlink():
            continue
        with path.open("rb") as src:
            if src.read(4) in (
                bytes.fromhex(x)
                for x in ("cffaedfe", "cafebabe", "cafebabf", "feedfacf")
            ):
                images.append(path)
    names = set()
    for offset in range(0, len(images), 80):
        result = subprocess.check_output(
            ["/usr/bin/otool", "-L", *images[offset : offset + 80]], text=True
        )
        for label in result.splitlines():
            if label.startswith("\t"):
                name = label.strip().split(" (compatibility version")[0]
                # The outer loop also scans relative dependencies in the app.
                if name.startswith("@") and not any(
                    x.name == Path(name).name for x in images
                ):
                    raise ValueError(f"unresolved {name}")
                names.add(name)
    return {"images": len(images), "loads": sorted(names)}


def installation(sdk, home, shared):
    test = unittest.TestCase()
    try:
        broker = broker_directory(test)
        exe = sdk / "tool.sh"
        if shared:
            # Place a copy of just the signed installation inputs under a
            # group-writable ancestor, itself inside this private directory.
            parent = home.parent / "shared"
            parent.mkdir()
            parent.chmod(0o720)
            dest = parent / "cell-ui"
            dest.mkdir()
            for name in ("tool.sh", "rzui.sha256"):
                shutil.copy2(sdk / name, dest / name)
            shutil.copytree(sdk / "rzui-tools", dest / "rzui-tools")
            exe = dest / "tool.sh"
        with socket.socket(socket.AF_UNIX) as listener:
            listener.bind(str(broker / "attach"))
            subprocess.run(
                ["/bin/sh", exe, "install-rzui", broker / "attach", "--reuse"],
                check=True,
                env={"HOME": str(home), "PATH": "/usr/bin:/bin"},
            )
        actual = (broker / "bin/rzui").resolve(strict=True)
        if shared != actual.is_relative_to(home) or (
            not shared and not actual.samefile(sdk / "rzui-tools/rzui")
        ):
            raise ValueError("unexpected installation")
        return {"slot": totals(files(broker / "bin")), "expanded": totals(files(home))}
    finally:
        test.doCleanups()


def inventory(app):
    sdk = app / "Contents/Resources/app/assets/cell-ui"
    archive = sdk / "toolchain.tar.gz"
    entries = list(files(app))
    tools = [pair for pair in entries if pair[0].is_relative_to(sdk / "rzui-tools")]
    compiler = [
        pair
        for pair in tools
        if pair[0].relative_to(sdk / "rzui-tools").parts[0].startswith("rinzu-")
    ]
    worker = [
        pair
        for pair in tools
        if pair[0].relative_to(sdk / "rzui-tools").parts[0].startswith("rzui-vm")
    ]
    members = []
    if archive.exists():
        with tarfile.open(archive) as tar:
            members = tar.getmembers()
    with tempfile.TemporaryDirectory() as work:
        home = Path(work).resolve() / "home"
        home.mkdir(mode=0o700)
        direct = installation(sdk, home, False)
        shared = installation(sdk, home, True)
    return {
        "bundle": totals(entries),
        "tools": totals(tools),
        "compiler": totals(compiler),
        "worker": totals(worker),
        "manager": totals(x for x in tools if x not in compiler and x not in worker),
        "archive": archive.stat().st_size if archive.exists() else 0,
        "unpacked": {
            "files": sum(t.isfile() for t in members),
            "links": sum(t.issym() or t.islnk() for t in members),
            "bytes": sum(t.size for t in members if t.isfile()),
        },
        "direct": direct,
        "shared": shared,
        "dependencies": dependencies(entries),
    }


class Monitor:
    """Sample only the test app and children named by its own foreground launcher."""

    def __init__(self, terminal, directory, app):
        self.proc = ctypes.CDLL("/usr/lib/libproc.dylib")
        scale = (ctypes.c_uint32 * 2)()
        if ctypes.CDLL(None).mach_timebase_info(ctypes.byref(scale)):
            raise OSError("mach timebase")
        self.ns = scale[0] / scale[1]
        self.directory = directory
        self.app = app
        self.roles = {terminal: "terminal"}
        self.stats = {}
        self.peaks = []
        self.stamps = []
        self.maps = {}
        self.parents = {}

    def lines(self, name):
        path = self.directory / name
        return path.read_text().splitlines() if path.exists() else []

    def discover(self):
        for row in self.lines("children"):
            launcher, cli, _ = map(int, row.split())
            self.roles[cli] = "cli"
            self.parents[cli] = launcher
            children = (ctypes.c_int * 16)()
            if self.proc.proc_listchildpids(cli, children, ctypes.sizeof(children)) > 0:
                for child in children:
                    if child > 0:
                        self.roles[child] = "child"
                        self.parents[child] = cli

    def mappings(self, pid):
        rows = subprocess.run(
            ["/usr/sbin/lsof", "-a", "-d", "txt", "-p", str(pid), "-Fn"],
            check=False,
            capture_output=True,
            text=True,
        )
        return sorted(
            {
                str(Path(line[1:]).relative_to(self.app))
                for line in rows.stdout.splitlines()
                if line.startswith("n/") and Path(line[1:]).is_relative_to(self.app)
            }
        )

    def sample(self, inspect):
        self.stamps.append(time.monotonic())
        self.discover()
        rows = subprocess.run(
            [
                "/bin/ps",
                "-p",
                ",".join(map(str, self.roles)),
                "-o",
                "pid=,ppid=,rss=,time=,comm=",
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        combined = 0
        for row in rows.stdout.splitlines():
            pid, parent, rss, cpu, name = row.split(None, 4)
            pid = int(pid)
            if (
                int(rss) == 0
                or pid not in self.roles
                or (pid in self.parents and int(parent) != self.parents[pid])
            ):
                continue
            role = self.roles[pid]
            # Darwin rusage_info_v2 starts with a 16-byte UUID, then
            # process user and system CPU times in mach absolute units.
            cost = (ctypes.c_uint64 * 20)()
            if self.proc.proc_pid_rusage(pid, 2, ctypes.byref(cost)) != 0:
                continue
            if inspect and role != "terminal" and not self.maps.get(pid):
                self.maps[pid] = self.mappings(pid)
            combined += int(rss)
            prev = self.stats.get(pid, {})
            self.stats[pid] = {
                "role": role,
                "parent": int(parent),
                "image": Path(name).name,
                "rssKiB": max(prev.get("rssKiB", 0), int(rss)),
                "userMs": cost[2] * self.ns / 1e6,
                "systemMs": cost[3] * self.ns / 1e6,
                "psTime": cpu,
                "samples": prev.get("samples", 0) + 1,
            }
        self.peaks.append(combined)

    def report(self, expected, cost):
        exits = []
        for row in self.lines("exits"):
            pid, status, user, system, rss = row.split()
            if int(status):
                raise ValueError(row)
            exits.append(
                {
                    "pid": int(pid),
                    "userMs": 1000 * float(user),
                    "systemMs": 1000 * float(system),
                    "rssBytes": int(rss),
                }
            )
        if len(exits) != expected or {e["pid"] for e in exits} != {
            int(s.split()[1]) for s in self.lines("children")
        }:
            raise ValueError(f"missing launcher exits: {exits}")
        for pid in set(self.roles) | set(self.parents.values()):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                continue
            raise ValueError(f"process still present: {pid}")
        return {
            "stats": self.stats,
            "unsampled": list(self.roles.keys() - self.stats.keys()),
            "wait4": exits,
            "terminalWait4": {
                "userMs": cost.ru_utime * 1000,
                "systemMs": cost.ru_stime * 1000,
            },
            "medianPeriodMs": 1000
            * statistics.median(b - a for a, b in zip(self.stamps, self.stamps[1:])),
            "peakKiB": max(self.peaks),
            "maps": self.maps,
        }


def input_result(path):
    from analyze_rzui import series

    _, section = path.read_text().split("RZUI-SCENE ")
    info = series(section)
    if len(info["panel"]) != 10 or len(info["keys"]) != 10:
        raise ValueError("incorrect response count")
    report = {
        key: info[key]
        for key in (
            "window",
            "resolution",
            "submitted",
            "accepted",
            "displayed",
            "drained",
            "missing",
            "dropped",
            "pending",
            "fps",
            "panel",
            "keys",
        )
    }
    lines = section.splitlines()
    press = [int(line.split()[1]) for line in lines if line.startswith("RZUI-PRESS ")]
    marked = [
        line.split()
        for line in lines
        if line.startswith("F ") and line.endswith(" 129681")
    ]
    if len(marked) != len(press):
        raise ValueError("missing marked frames")
    report["pressToDone"] = [
        (int(row[4]) - stamp) / 1e6 for stamp, row in zip(press, marked)
    ]
    report["submitToShown"] = [
        latency - (int(row[6]) - stamp) / 1e6
        for latency, stamp, row in zip(info["panel"], press, marked)
    ]
    return report


def trace(app, engine, run, *, embedded=False):
    from analyze_rzui_startup import comparison_session
    from compare_rzui import display_runner, inventory as app_info
    from rzui_trials import identity as inode

    runner, host = display_runner(app, embedded=embedded)
    if not runner:
        raise ValueError("set RINZU_RZUI_DISPLAY_RUNNER or use --embedded")
    playback = run in ("input", "playback")
    with tempfile.TemporaryDirectory() as work:
        folder = Path(work).resolve()
        home = folder / "home"
        home.mkdir(mode=0o700)
        plan = {"engine": engine, "sample": "orbit", "condition": "initial", "trial": 1}
        env = dict(
            os.environ,
            RINZU_RZUI_TEST_ROOT=str(ROOT),
            RINZU_TERMINAL_RESOURCE_ROOT=str(app / "Contents/Resources/app"),
            RINZU_TERMINAL_CELL_TRACE="1",
            RINZU_TERMINAL_CELL_PANEL="right",
            RINZU_TERMINAL_CELL_EXAMPLE="rzui",
            RINZU_TERMINAL_CELL_REPEAT="",
            RINZU_RZUI_TEST_USAGE=str(folder),
            RINZU_TERMINAL_CELL_TRACE_DIR=str(folder),
            RINZU_RZUI_TEST_STARTUP_HOME=str(home),
            RINZU_RZUI_ENGINE=engine,
            RINZU_RZUI_SAMPLE="orbit",
            RINZU_RZUI_CONDITION="initial",
            RINZU_RZUI_TRIAL="1",
            RINZU_RZUI_TEST_STARTUP="" if playback else "compare",
            RINZU_RZUI_TEST_FIXED="1" if playback else "",
            RINZU_RZUI_TEST_INPUT="1" if playback else "",
            RINZU_RZUI_ORBIT_INPUT=engine if playback else "",
            RINZU_TERMINAL_CELL_DURATION="30" if playback else "",
        )
        log = folder / "output"
        if run == "input":
            env.update(RINZU_TERMINAL_CELL_REPEAT="1", RINZU_RZUI_TEST_USAGE="")
            with log.open("w") as output:
                subprocess.run(
                    [runner],
                    cwd=ROOT,
                    stdout=output,
                    stderr=subprocess.STDOUT,
                    env=env,
                    check=True,
                    timeout=240,
                )
            if log.read_text().splitlines().count(f"compiler {engine}") != 3:
                raise ValueError("expected three trials with the requested engine")
            trials = [
                input_result(folder / f"script-field-{i}.log") for i in range(1, 4)
            ]
            if len({row["window"][0] for row in trials}) != 3:
                raise ValueError("duplicate trial")
            return {"trials": trials}
        launch = time.clock_gettime_ns(time.CLOCK_UPTIME_RAW)
        with (
            log.open("w") as output,
            subprocess.Popen(
                [runner],
                cwd=ROOT,
                stdout=output,
                stderr=subprocess.STDOUT,
                env=env,
            ) as terminal,
        ):
            monitor = Monitor(terminal.pid, folder, app)
            start = time.monotonic()
            due = start
            period = 0.05 if playback else 0.01
            while True:
                pid, status, cost = os.wait4(terminal.pid, os.WNOHANG)
                if pid:
                    terminal.returncode = os.waitstatus_to_exitcode(status)
                    break
                if time.monotonic() - start > 160:
                    terminal.terminate()
                    raise TimeoutError("profile")
                monitor.sample(playback and time.monotonic() - start > 3)
                due = max(due + period, time.monotonic())
                time.sleep(max(0, due - time.monotonic()))
            if terminal.returncode:
                raise RuntimeError(log.read_text()[-1400:])
        if log.read_text().splitlines().count(f"compiler {engine}") != (
            1 if playback else 3
        ):
            raise ValueError("wrong engine")
        if playback:
            from analyze_rzui import series

            result = series(
                (folder / "script-field-1.log").read_text().split("RZUI-SCENE ")[1]
            )
            if len(result["panel"]) != 10:
                raise ValueError("missing input")
        else:
            expected = dict(plan, **app_info(app), home=inode(home), host=host)
            comparison_session(
                "RZUI-PLAN "
                + json.dumps(expected, separators=(",", ":"))
                + f"\nRZUI-PROCESS {launch}\n"
                + log.read_text()
            )
        report = monitor.report(1 if playback else 3, cost)
        worker = "rzui-vm" if engine == "vm" else "rinzu-script"
        observed = {
            item["parent"]
            for item in monitor.stats.values()
            if item["role"] == "child" and item["image"].strip("()") == worker
        }
        report["unconfirmedWorkers"] = [
            e["pid"] for e in report["wait4"] if e["pid"] not in observed
        ]
        if playback and not any(
            monitor.roles[pid] == "child"
            and any(Path(path).name == worker for path in paths)
            for pid, paths in monitor.maps.items()
        ):
            raise ValueError(f"worker not observed {report}")
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--a", type=Path, required=True)
    parser.add_argument("--b", type=Path, required=True)
    parser.add_argument(
        "--embedded", action="store_true", help="run each app's signed display fixture"
    )
    parser.add_argument(
        "--measure",
        choices=("inventory", "reopen", "playback", "input"),
        nargs="+",
        default=["inventory", "reopen", "playback"],
    )
    args = parser.parse_args()
    if args.embedded:
        if args.a.samefile(args.b):
            raise ValueError("the two builds must be distinct")
        for source in (args.a, args.b):
            subprocess.run(
                ["rinzu", "bundle-verify", source.resolve(strict=True)],
                check=True,
                stdout=subprocess.DEVNULL,
            )
    for run in args.measure:
        for engine, source in (("jit", args.a), ("vm", args.b)):
            app = source.resolve(strict=True)
            result = (
                inventory(app)
                if run == "inventory"
                else trace(app, engine, run, embedded=args.embedded)
            )
            print(json.dumps(dict(engine=engine, run=run, **result)), flush=True)


if __name__ == "__main__":
    main()
