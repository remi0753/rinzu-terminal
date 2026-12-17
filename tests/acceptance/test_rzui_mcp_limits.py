"""4C. Run the identical reviewed boundary vectors on both control adapters."""

import json
import os
from pathlib import Path
import select
import shutil
import struct
import subprocess
import time
import unittest

from test_rzui_discovery import invoke
from test_rzui_mcp import ToolCase
from test_rzui_owner import CLI, VIEW, command
from test_rzui_vm_limits import runtime_cases, static_cases


def elapsed(start):
    return round((time.monotonic() - start) * 1000, 3)


class Limits(ToolCase):
    def test_static(self):
        self.begin()
        for delta in (-1, 0, 1):
            for name, source in static_cases(delta):
                with self.subTest(name=name, delta=delta):
                    begin = time.monotonic()
                    cli = invoke(
                        "check", "-", "--json", data=source.encode(), env=self.env
                    )
                    short = elapsed(begin)
                    start = time.monotonic()
                    check = self.tool("check", script=source)
                    remote = elapsed(start)
                    self.assertEqual(json.loads(cli.stdout), check)
                    self.assertEqual(
                        (cli.returncode, cli.stderr), (2 if delta > 0 else 0, b"")
                    )
                    if delta > 0:
                        self.assertEqual(check["diagnostics"][0]["code"], "RZV10")
                    else:
                        self.assertEqual(check["diagnostics"], [])
                    print("CHECK", name, delta, short, remote, flush=True)
        self.assertFalse(select.select([self.listener], [], [], 0.02)[0])
        self.shutdown()
        self.finish()

    def approve_fixture(self, source):
        # The owner reads the test vector before launching the driver.
        # Neither the MCP client nor the agent receives a grant to run
        # any other input. Each invocation uses a new, independent owner.
        path = self.root / "fixed.rzui"
        path.write_text(source)
        self.env["RINZU_RZUI_DEVELOPMENT"] = "1"
        self.start(path)
        self.begin()

    def start_source(self, mode, source):
        if mode == "mcp":
            response = self.tool("show", script=source)
        else:
            request = command("show", "--script", "-")
            request["input"] = source
            response = self.reply(request)
        self.assertEqual(response["status"], "starting", response)
        return response["id"]

    def ended(self, mode, session, expected):
        for _ in range(20):
            state = (
                self.tool("status", id=session)
                if mode == "mcp"
                else self.reply(command("status", session))
            )
            if state["status"] not in ("starting", "active"):
                break
            time.sleep(0.012)
        self.assertEqual(state["status"], expected, state)
        self.assertFalse(list(self.root.glob("rzui-*")))
        self.assertFalse(select.select([self.listener], [], [], 0)[0])
        self.assertEqual(self.send("talk"), "conversation")
        return state

    def test_runtime(self):
        self.finish()
        for delta in (-1, 0, 1):
            for name, source in runtime_cases(delta):
                with self.subTest(name=name, delta=delta):
                    self.approve_fixture(source)
                    diagnostics = []
                    for mode in ("cli", "mcp"):
                        begin = time.monotonic()
                        session = self.start_source(mode, source)
                        if not (
                            delta > 0 and name in ("fps", "parameters", "image-width")
                        ):
                            with self.connection() as peer:
                                self.assertEqual(
                                    peer.read(), (9, struct.pack("<HH", 1, 56))
                                )
                                peer.panel = True
                                peer.resize(80, 24)
                                if delta <= 0:
                                    peer.frame(
                                        pixels=name
                                        in ("pixels", "circles", "image-width"),
                                        dimensions=(
                                            (8192 + delta, 1)
                                            if name == "image-width"
                                            else (510, 514)
                                        ),
                                    )
                                    end = peer.packet(6, peer.id, 0) + peer.packet(
                                        7, peer.id, 6, 53, 0, 0, 0
                                    )
                                    self.assertEqual(
                                        os.write(peer.writer, end), len(end)
                                    )
                                self.closed(peer)
                        final = self.ended(
                            mode, session, "failed" if delta > 0 else "closed"
                        )
                        self.assertEqual(final["acceptedFrame"], 0 if delta > 0 else 1)
                        if delta > 0:
                            self.assertIn("RZV", final["reason"])
                        diagnostics.append(final["reason"])
                        print(
                            "DRAW",
                            mode,
                            name,
                            delta,
                            elapsed(begin),
                            final["acceptedFrame"],
                            final["status"],
                            flush=True,
                        )
                    self.assertEqual(diagnostics[0], diagnostics[1])
                    self.shutdown()
                    self.finish()

    def test_invalid_ui(self):
        self.begin()
        for name, ui in (
            ("version", dict(VIEW, version=True)),
            ("extra", dict(VIEW, script="rzui 2;")),
            ("rows", dict(VIEW, rows=VIEW["rows"] * 2)),
            ("shape", dict(VIEW, columns=[])),
            ("selection", dict(VIEW, selection="none")),
        ):
            with self.subTest(case=name):
                data = json.dumps(ui).encode()
                cli = invoke("check", "--ui", "-", "--json", data=data, env=self.env)
                check = self.tool("check", ui=ui)
                self.assertEqual(cli.returncode, 2)
                self.assertEqual(json.loads(cli.stdout), check)
                self.assertEqual(check["status"], "invalid")
                self.assertEqual(check["diagnostics"][0]["code"], "RZUI01")
                self.assertEqual(self.tool("show", ui=ui)["status"], "invalid")
                print("UI", name, check["diagnostics"][0]["code"], flush=True)
        self.assertFalse(select.select([self.listener], [], [], 0.05)[0])
        self.shutdown()
        self.finish()

    def test_forbidden(self):
        self.begin()
        for source in (
            "import rinzu.io;",
            "native { }",
            'read("/tmp/no");',
            'write("x","y");',
            'connect("localhost");',
            'spawn("sh");',
            'env("HOME");',
            'exec("true");',
            'run("x");',
            'eval("1");',
            'open("file");',
            "fork();",
        ):
            data = f"rzui 2; on draw() {{ {source} }}"
            check = self.tool("check", script=data)
            cli = invoke("check", "-", "--json", data=data.encode(), env=self.env)
            self.assertEqual(check, json.loads(cli.stdout))
            self.assertEqual(check["status"], "invalid")
            self.assertEqual(self.tool("show", script=data)["status"], "unavailable")
            self.assertEqual(
                self.tool("show", ui=VIEW, trusted=True)["status"], "invalid"
            )
        self.assertFalse(self.tool("capabilities")["script"]["run"])
        self.assertFalse(select.select([self.listener], [], [], 0.05)[0])
        self.shutdown()
        self.finish()

    def test_policy_failure(self):
        self.finish()
        tools = self.root / "broken"
        tools.mkdir()
        alias = tools / "rzui"
        alias.symlink_to(CLI)
        self.env["RINZU_RZUI_TOOL"] = str(alias)
        source = "rzui 2; on draw() {}"
        for issue in ("worker", "profile", "malformed"):
            if issue == "profile":
                shutil.copy2(CLI.with_name("rzui-vm"), tools / "rzui-vm")
            if issue == "malformed":
                (tools / "vm.sb").write_text("(invalid profile)")
            self.approve_fixture(source)
            check = self.tool("check", script=source)
            cli = invoke("check", "-", "--json", data=source.encode(), env=self.env)
            self.assertNotEqual(cli.returncode, 0)
            self.assertEqual(json.loads(cli.stdout), check)
            self.assertEqual(check["status"], "invalid")
            self.assertEqual(check["diagnostics"][0]["code"], "unavailable")
            for mode in ("cli", "mcp"):
                for attempt in (1, 2):
                    sid = self.start_source(mode, source)
                    final = self.ended(mode, sid, "failed")
                    self.assertEqual(final["acceptedFrame"], 0)
                    print(
                        "POLICY",
                        issue,
                        mode,
                        attempt,
                        final["status"],
                        final["acceptedFrame"],
                        flush=True,
                    )
            self.assertFalse(select.select([self.listener], [], [], 0.05)[0])
            self.assertFalse(self.tool("capabilities")["script"]["run"])
            self.shutdown()
            self.finish()

    def test_watchdogs(self):
        self.finish()
        folder = self.root / "probe"
        folder.mkdir()
        (folder / "rzui").symlink_to(CLI)
        self.env["RINZU_RZUI_TOOL"] = str(folder / "rzui")
        subprocess.run(
            [
                "/usr/bin/cc",
                "-Wall",
                "-Werror",
                Path(__file__).parent / "rzui-isolation/probe.c",
                "-o",
                folder / "rzui-vm",
            ],
            check=True,
        )
        shutil.copy2(CLI.with_name("vm.sb"), folder / "vm.sb")
        for fault in "WSHMENAB":
            with self.subTest(fault=fault):
                self.approve_fixture(fault)
                try:
                    if fault in "WM":
                        start = time.monotonic()
                        report = self.tool("check", script=fault)
                        self.assertEqual(report["status"], "invalid")
                        self.assertEqual(
                            report["diagnostics"][0]["code"], "unavailable"
                        )
                        print("WATCH check", fault, elapsed(start), flush=True)
                        self.assertLess(elapsed(start), 5250 if fault == "W" else 2000)
                    start = time.monotonic()
                    session = self.start_source("mcp", fault)
                    if fault != "W":
                        with self.connection() as peer:
                            start = time.monotonic()
                            peer.open(panel=True)
                            self.closed(peer)
                            until_close = elapsed(start)
                    state = self.ended("mcp", session, "failed")
                    duration = elapsed(start) if fault == "W" else until_close
                    self.assertEqual(state["acceptedFrame"], 0)
                    print("WATCH show", fault, duration, state["reason"], flush=True)
                    if fault in "WSH":
                        self.assertIn("deadline exceeded", state["reason"])
                        deadline = 5000 if fault == "W" else 2000
                        self.assertTrue(deadline <= duration < deadline + 250, duration)
                    elif fault == "M":
                        self.assertIn("memory limit", state["reason"])
                        self.assertLess(duration, 2000)
                finally:
                    self.shutdown()
                    self.finish()

    def test_maximum_series(self):
        self.finish()
        source = dict(runtime_cases(0))["pixels"]
        self.approve_fixture(source)
        session = self.start_source("mcp", source)
        with self.connection() as peer:
            peer.open(panel=True)
            stats = []
            for n in range(97):
                pixels = peer.frame(dimensions=(510, 514))
                self.assertEqual(len(pixels) + 16, 1048576)
                if n % 8 == 0:
                    current = self.worker()
                    if not n:
                        worker = current
                    self.assertEqual(current, worker)
                    group = f"{self.owner.pid},{worker}"
                    rows = subprocess.check_output(
                        ["/bin/ps", "-p", group, "-o", "pid=,rss="], text=True
                    )
                    memory = dict(
                        tuple(map(int, line.split())) for line in rows.splitlines()
                    )
                    self.assertLessEqual(memory[worker] * 1024, 134217728)
                    stats.append([memory[self.owner.pid], memory[worker]])
                if n < 96:
                    peer.key(0)
                    peer.result()
                else:
                    end = peer.packet(6, peer.id, 0) + peer.packet(
                        7, peer.id, 6, 53, 0, 0, 0
                    )
                    self.assertEqual(os.write(peer.writer, end), len(end))
            self.closed(peer)
        print("SERIES", json.dumps(stats), flush=True)
        state = self.ended("mcp", session, "closed")
        self.assertEqual(state["acceptedFrame"], 97)
        with self.assertRaises(ProcessLookupError):
            os.kill(worker, 0)
        self.shutdown()
        self.finish()

    def test_input_timeout(self):
        with subprocess.Popen(
            [CLI, "mcp"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=self.env,
        ) as child:
            start = time.monotonic()
            try:
                child.stdin.write(b'{"jsonrpc":"2.0"')
                child.stdin.flush()
                self.assertEqual(child.wait(timeout=7), 1)
                self.assertGreaterEqual(elapsed(start), 5000)
                self.assertIn(b"deadline", child.stderr.read())
                self.assertEqual(child.stdout.read(), b"")
                print("PARTIAL", elapsed(start), flush=True)
            finally:
                if child.poll() is None:
                    child.kill()
        self.finish()


if __name__ == "__main__":
    unittest.main()
