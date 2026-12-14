"""Real controlling PTYs, actual short-lived commands and a test panel broker."""

import array
from contextlib import contextmanager, ExitStack
import fcntl
import json
import os
from pathlib import Path
import select
import signal
import socket
import subprocess
import sys
import tempfile
import termios
import time
import tty
import unittest

from cell_broker import Broker, ROOT
from test_cell_tool import broker_directory

CLI = Path(os.environ.get("RZUI_VM_TOOLS", ROOT / "build/commands")) / "rzui"
VIEW = {
    "version": 1,
    "type": "table",
    "selection": "single",
    "columns": ["title"],
    "rows": [{"id": "a", "cells": ["first"]}, {"id": "b", "cells": ["next"]}],
}


SCHEMA = ROOT / "commands/rzui/spec/control.schema.json"


def validator():
    if os.environ.get("RZUI_TEST_SCHEMA") != "1":
        return None
    from jsonschema import Draft202012Validator

    schema = json.loads(SCHEMA.read_text())
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def driver():
    # No test channel inherited across the wrapper. The agent's only
    # connection to the test runner is its real conversation PTY.
    owner = os.environ["RINZU_RZUI_OWNER"]
    cli = os.environ["RINZU_RZUI_TOOL"]
    print(json.dumps([owner, os.getpid(), os.getpgrp(), sys.argv[2]]), flush=True)
    for line in sys.stdin:
        item = json.loads(line)
        if item == "exit":
            print('"bye"', flush=True)
            return 37
        if item == "background":
            with subprocess.Popen(["/bin/sleep", "3"], preexec_fn=os.setpgrp) as other:
                signal.signal(signal.SIGTTOU, signal.SIG_IGN)
                try:
                    os.tcsetpgrp(0, other.pid)
                    time.sleep(0.3)
                finally:
                    os.tcsetpgrp(0, os.getpgrp())
                    other.terminate()
            print('"foreground"', flush=True)
            continue
        if item == "talk":
            print('"conversation"', flush=True)
            continue
        requests = item if isinstance(item, list) else [item]
        jobs = []
        with ExitStack() as stack:
            for request in requests:
                env = dict(os.environ, **request.get("environment", {}))
                child = stack.enter_context(
                    subprocess.Popen(
                        [cli, *request["args"]],
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        env=env,
                        start_new_session=request.get("detached", False),
                    )
                )
                jobs.append((child, request))
            result = []
            for child, request in jobs:
                data = request.get("input", "")
                out, err = child.communicate(data.encode(), timeout=15)
                result.append(
                    [child.returncode, json.loads(out) if out else None, err.decode()]
                )
        print(json.dumps(result), flush=True)
    return 2


def controlling():
    os.setsid()
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)


def command(*args, view=None, **opts):
    return dict(args=args, input="" if view is None else json.dumps(view), **opts)


class Owner(unittest.TestCase):
    def setUp(self):
        self.schema = validator()
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.broker = broker_directory(self)
        self.path = self.broker / "attach"
        self.listener = self.enterContext(socket.socket(socket.AF_UNIX))
        self.listener.bind(str(self.path))
        self.listener.listen()
        self.listener.settimeout(6)
        self.env = dict(
            PYTHONDONTWRITEBYTECODE="1",
            HOME=str(self.root),
            TMPDIR=str(self.root),
            PATH="/usr/bin:/bin",
            RINZU_UI_SOCKET=str(self.path),
            RINZU_RZUI_TOOL=str(CLI),
            RINZU_CELL_UI_TOOL=str(ROOT / "commands/rzui/compat/tool.sh"),
        )
        self.start()

    def start(self, sample=None):
        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        self.master = master
        tty.setraw(slave)
        try:
            self.owner = self.enterContext(
                subprocess.Popen(
                    [
                        CLI,
                        "agent",
                        *(["--sample", sample] if sample else []),
                        "--",
                        sys.executable,
                        Path(__file__).resolve(),
                        "--agent",
                        "保った引数",
                    ],
                    env=self.env,
                    stdin=slave,
                    stdout=slave,
                    stderr=slave,
                    cwd=self.root,
                    preexec_fn=controlling,
                )
            )

            def stop(child):
                if child.poll() is None:
                    child.terminate()
                    try:
                        child.wait(timeout=4)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait()

            self.addCleanup(stop, self.owner)
        finally:
            os.close(slave)
        self.buffer = bytearray()
        self.address, self.agent, group, argv = self.line()
        self.assertEqual(group, self.owner.pid)
        self.assertEqual(argv, "保った引数")
        self.assertTrue(Path(self.address).is_socket())

    def line(self):
        while b"\n" not in self.buffer:
            self.assertTrue(select.select([self.master], [], [], 16)[0], self.buffer)
            part = os.read(self.master, 65536)
            self.assertTrue(part, self.buffer)
            self.buffer.extend(part)
        line, _, self.buffer = self.buffer.partition(b"\n")
        try:
            data = json.loads(line)
            if self.schema and isinstance(data, list):
                for row in data:
                    if isinstance(row, list) and row[1] is not None:
                        self.schema.validate(row[1])
            return data
        except ValueError:
            self.fail(line.decode(errors="replace"))

    def write(self, obj):
        data = (json.dumps(obj) + "\n").encode()
        while data:
            data = data[os.write(self.master, data) :]

    def send(self, obj):
        self.write(obj)
        return self.line()

    def reply(self, item):
        code, data, err = self.send(item)[0]
        expect = {
            "unknown": 2,
            "invalid": 2,
            "unavailable": 3,
            "busy": 4,
            "conflict": 4,
            "cancelled": 5,
            "timeout": 6,
            "failed": 7,
            "disconnected": 7,
        }
        self.assertIsInstance(data, dict, (item, code, err))
        self.assertEqual(
            (code, err), (expect.get(data["status"], 0), ""), (item, data, err)
        )
        self.assertEqual(data["version"], 1)
        self.assertTrue(data["requestId"])
        return data

    def show(self):
        result = self.reply(command("show", "--ui", "-", view=VIEW))
        self.assertEqual(result["status"], "starting", result)
        return result["id"]

    @contextmanager
    def panel(self, expected="first"):
        client, _ = self.listener.accept()
        with client:
            client.settimeout(3)
            self.assertEqual(client.recv(5, socket.MSG_WAITALL), b"RZUI\x01")
            incoming, writer = os.pipe()
            reader, outgoing = os.pipe()
            try:
                try:
                    rights = array.array("i", (incoming, outgoing))
                    client.sendmsg(
                        [b"\x00"], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, rights)]
                    )
                finally:
                    os.close(incoming)
                    os.close(outgoing)
                peer = Broker(self, self.owner, reader, writer)
                peer.open(panel=True)
                self.assertIn(expected, peer.text_frame())
                peer.result()
                yield peer
            finally:
                os.close(writer)
                os.close(reader)

    def closed(self, peer):
        self.assertTrue(select.select([peer.reader], [], [], 3)[0])
        self.assertEqual(os.read(peer.reader, 128), b"")

    def finish(self):
        self.assertEqual(self.send("exit"), "bye")
        self.assertEqual(self.owner.wait(timeout=4), 37)
        self.assertFalse(Path(self.address).exists())
        self.assertFalse(list(self.root.glob("rzui-*")))

    def test_persistent(self):
        self.assertFalse(select.select([self.listener], [], [], 0.1)[0])
        first = self.show()
        with self.panel() as peer:
            self.assertEqual(self.send("talk"), "conversation")
            self.assertEqual(self.reply(command("status", first))["status"], "active")
            peer.key(125)
            peer.text_frame()
            peer.result()
            self.assertEqual(self.reply(command("close", first))["status"], "closed")
            self.closed(peer)
        second = self.show()
        self.assertNotEqual(first, second)
        with self.panel() as peer:
            self.assertEqual(self.reply(command("close", first))["status"], "closed")
            self.assertEqual(self.reply(command("status", second))["status"], "active")
            self.finish()
            self.closed(peer)
        self.start()
        self.assertEqual(self.reply(command("close", second))["status"], "unknown")
        self.show()
        with self.panel() as peer:
            self.finish()
            self.closed(peer)

    def test_competing_requests(self):
        self.assertEqual(
            self.reply(command("show", "--script", "-"))["status"], "unavailable"
        )
        show = command("show", "--ui", "-", view=VIEW)
        self.write([show, show])
        with self.panel() as peer:
            results = self.line()
            self.assertEqual(
                sorted(r[1]["status"] for r in results), ["busy", "starting"], results
            )
            current = next(r[1]["id"] for r in results if r[1]["status"] == "starting")
            self.assertEqual(
                self.reply(command("close", "missing"))["status"], "unknown"
            )
            self.assertEqual(self.reply(show)["status"], "busy")
            for item in [
                command("close", current, detached=True),
                command(
                    "close",
                    current,
                    environment={"RINZU_UI_SOCKET": str(self.path) + "-other"},
                ),
            ]:
                self.assertNotEqual(self.send(item)[0][0], 0)
            # A different real PTY with the original environment and path.
            master, slave = os.openpty()
            try:
                result = subprocess.run(
                    [CLI, "close", current],
                    env=dict(self.env, RINZU_RZUI_OWNER=self.address),
                    stdin=slave,
                    capture_output=True,
                    preexec_fn=controlling,
                    timeout=5,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(json.loads(result.stdout)["status"], "unavailable")
            finally:
                os.close(master)
                os.close(slave)
            with socket.socket(socket.AF_UNIX) as outsider:
                outsider.settimeout(3)
                outsider.connect(self.address)
                try:
                    outsider.sendall(
                        json.dumps(
                            dict(version=1, op="close", id=current, requestId="x")
                        ).encode()
                    )
                    outsider.shutdown(socket.SHUT_WR)
                    self.assertEqual(outsider.recv(256), b"")
                except (ConnectionResetError, BrokenPipeError):
                    pass
            self.assertFalse(select.select([self.listener], [], [], 0.1)[0])
            self.assertEqual(self.reply(command("status", current))["status"], "active")
            peer.quiet()
            self.finish()
            self.closed(peer)

    def test_foreground(self):
        current = self.show()
        with self.panel() as peer:
            self.assertEqual(self.send("background"), "foreground")
            self.closed(peer)
            self.assertFalse(Path(self.address).exists())
            self.assertNotEqual(self.send(command("status", current))[0][0], 0)
            self.finish()

    def sample(self):
        self.finish()
        scene = ROOT / "tests/acceptance/rzui-input/data.rzui"
        self.env["RINZU_RZUI_DEVELOPMENT"] = "1"
        self.start(scene)
        self.assertEqual(
            self.reply(
                command("show", "--script", str(ROOT / "examples/rzui-vm/hello.rzui"))
            )["status"],
            "unavailable",
        )
        result = self.reply(command("show", "--script", str(scene)))
        self.assertEqual(result["status"], "starting", result)
        return result["id"]

    def change(self, peer, session, revision, values):
        self.write(
            command(
                "update",
                session,
                "--if-revision",
                str(revision),
                "--data",
                "-",
                view=values,
            )
        )
        while True:
            ready = select.select([peer.reader, self.master], [], [], 5)[0]
            self.assertTrue(ready)
            if self.master in ready:
                return self.line()[0]
            peer.text_frame()
            peer.result()

    def worker(self):
        rows = subprocess.check_output(
            ["/bin/ps", "-axo", "pid=,ppid=,comm="], text=True
        )
        workers = []
        for row in rows.splitlines():
            if "rzui-vm" in row and row.split()[1] == str(self.owner.pid):
                workers.append(int(row.split()[0]))
        self.assertEqual(len(workers), 1, workers)
        return workers[0]

    def test_script(self):
        session = self.sample()
        with self.panel() as peer:
            worker = self.worker()
            code, applied, err = self.change(peer, session, 1, {"speed": 0})
            self.assertEqual((code, err), (0, ""), applied)
            self.assertEqual((applied["status"], applied["revision"]), ("applied", 2))
            self.assertEqual(applied["schema"]["parameters"]["speed"]["maximum"], 4)
            self.assertIn("first", peer.text_frame())
            peer.result()
            code, next_result, err = self.change(
                peer, session, 2, {"rows": [{"name": "updated", "x": 0}]}
            )
            self.assertEqual((code, next_result["revision"]), (0, 3), err)
            self.assertIn("updated", peer.text_frame())
            peer.result()
            self.assertEqual(self.worker(), worker)
            events = self.reply(command("events", session, "--after", "0"))["events"]
            scripted = [e for e in events if e["source"] == "script"]
            self.assertEqual([e["name"] for e in scripted].count("confirmed"), 1)
            self.assertFalse(any(e["source"] == "user" for e in events))
            phases = [
                (e["revision"], e["value"]) for e in scripted if e["name"] == "phase"
            ]
            at_change = next(v for r, v in phases if r == 2)
            self.assertGreater(at_change, 0)
            self.assertEqual(at_change, max(v for r, v in phases if r == 1))
            self.assertTrue(all(v == at_change for r, v in phases if r > 1))
            print("data", phases, "same worker and connection", flush=True)
            self.assertFalse(select.select([self.listener], [], [], 0)[0])
            self.assertEqual(self.reply(command("close", session))["status"], "closed")
            with self.assertRaises(ProcessLookupError):
                os.kill(worker, 0)
        self.finish()

    def test_update(self):
        session = self.show()
        with self.panel() as peer:
            status = self.reply(command("status", session))
            self.assertEqual(
                (
                    status["acceptedFrame"],
                    status["revision"],
                    status["acceptedRevision"],
                ),
                (1, 1, 1),
            )
            self.assertIsNone(status["displayedFrame"])
            self.assertIsNone(status["displayedRevision"])
            patch = {"rows": [{"id": "b", "cells": ["new"]}, VIEW["rows"][0]]}
            result = self.reply(
                command(
                    "update", session, "--if-revision", "1", "--data", "-", view=patch
                )
            )
            self.assertEqual(
                (
                    result["status"],
                    result["revision"],
                    result["acceptedFrame"],
                    result["acceptedRevision"],
                ),
                ("applied", 2, 1, 1),
            )
            self.assertIn("new", peer.text_frame())
            peer.result()
            current = self.reply(command("status", session))
            self.assertEqual(
                (
                    current["acceptedFrame"],
                    current["acceptedRevision"],
                    current["selection"],
                ),
                (2, 2, "a"),
            )
            peer.key(36)
            peer.text_frame()
            peer.result()
            result = self.reply(command("events", session, "--after", "0"))
            self.assertEqual(
                [item["source"] for item in result["events"]], ["manager", "user"]
            )
            self.assertEqual(result["events"][-1]["itemId"], "a")
            self.assertFalse(
                self.reply(command("events", session, "--after", "2"))["events"]
            )
            self.assertEqual(self.reply(command("close", session))["status"], "closed")
            self.closed(peer)
        self.finish()

    def test_ask(self):
        self.write(command("ask", "--ui", "-", view=VIEW))
        with self.panel() as peer:
            peer.key(125)
            peer.text_frame()
            peer.result()
            peer.keys(36, 36)
            peer.text_frame()
            peer.result()
            code, result, error = self.line()[0]
            self.assertEqual((code, error), (0, ""))
            self.assertEqual(
                (
                    result["status"],
                    result["source"],
                    result["itemId"],
                    result["revision"],
                ),
                ("confirmed", "user", "b", 1),
            )
            self.closed(peer)
        self.finish()

    def test_schema(self):
        definitions = json.loads(SCHEMA.read_text())["$defs"]
        ops = {
            kind["properties"]["op"]["const"]
            for kind in definitions["request"]["oneOf"]
        }
        self.assertEqual(ops, {"ask", "show", "status", "close", "events", "update"})
        for kind in definitions["request"]["oneOf"]:
            self.assertFalse(kind["additionalProperties"])
            self.assertEqual(kind["properties"]["version"]["const"], 1)
        if self.schema:
            common = dict(version=1, requestId="client")
            for fields in (
                dict(op="show", ui=VIEW),
                dict(op="show", script=""),
                dict(op="ask", ui=VIEW, timeoutMs=500),
                dict(op="status", id="s"),
                dict(op="close", id="s"),
                dict(op="update", id="s", ifRevision=1, data={"speed": 1}),
                dict(op="events", id="s", after=0),
            ):
                example = {**common, **fields}
                self.schema.validate(example)
                for defect in ({"version": 2}, {"requestId": ""}, {"unused": 0}):
                    self.assertFalse(self.schema.is_valid({**example, **defect}))
        self.finish()

    def test_single(self):
        self.finish()
        from cell_broker import command as single

        scene = self.root / "question.json"
        scene.write_text(json.dumps(VIEW))
        with single(
            self,
            [CLI, "ask", "--ui", scene],
            env=self.env,
            directory=broker_directory(self),
        ) as panel:
            panel.open(panel=True)
            panel.text_frame()
            panel.result()
            panel.key(36)
            panel.text_frame()
            panel.result()
            out, err = panel.finish()
            self.assertEqual((json.loads(out)["itemId"], err), ("a", b""))

    def test_agent_signal(self):
        self.show()
        with self.panel() as peer:
            os.kill(self.agent, signal.SIGTERM)
            self.closed(peer)
            self.assertEqual(self.owner.wait(timeout=3), 128 + signal.SIGTERM)
            self.assertFalse(Path(self.address).exists())
            self.assertFalse(list(self.root.glob("rzui-*")))
        self.start()
        self.show()
        with self.panel() as peer:
            self.finish()
            self.closed(peer)

    def test_wrapper_signal(self):
        self.show()
        with self.panel() as peer:
            self.owner.terminate()
            self.closed(peer)
            self.assertEqual(self.owner.wait(timeout=3), 128 + signal.SIGTERM)
            with self.assertRaises(ProcessLookupError):
                os.kill(self.agent, 0)
            self.assertFalse(Path(self.address).exists())
            self.assertFalse(list(self.root.glob("rzui-*")))

    def test_pane_destroyed(self):
        self.show()
        with self.panel() as peer:
            self.path.unlink()
            self.closed(peer)
            self.finish()


if __name__ == "__main__":
    if sys.argv[1:2] == ["--agent"]:
        sys.exit(driver())
    unittest.main()
