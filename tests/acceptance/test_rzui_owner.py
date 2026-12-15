"""Real controlling PTYs, actual short-lived commands and a test panel broker."""

import array
from contextlib import contextmanager, ExitStack
import fcntl
import errno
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
import traceback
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
    server = None
    for line in sys.stdin:
        item = json.loads(line)
        if isinstance(item, dict) and "rpc" in item:
            if server is None:
                server = subprocess.Popen(
                    [cli, "mcp"],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
            messages = item["rpc"]
            if messages is None:
                server.stdin.close()
                result = server.wait(timeout=6)
                print(
                    json.dumps(
                        [
                            result,
                            server.stdout.read().decode(),
                            server.stderr.read().decode(),
                        ]
                    ),
                    flush=True,
                )
                server = None
                continue
            for message in messages:
                server.stdin.write(
                    json.dumps(
                        message, ensure_ascii=False, separators=(",", ":")
                    ).encode()
                    + b"\n"
                )
            server.stdin.flush()
            replies = []
            for _ in range(item.get("read", 1)):
                packet = server.stdout.readline()
                if not packet:
                    raise RuntimeError(("MCP closed", server.stderr.read()[:180]))
                replies.append(json.loads(packet))
            print(json.dumps({"replies": replies}), flush=True)
            continue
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
        if isinstance(item, dict) and "raw" in item:
            with socket.socket(socket.AF_UNIX) as wire:
                wire.settimeout(5)
                wire.connect(owner)
                wire.sendall(bytes.fromhex(item["raw"]))
                wire.shutdown(socket.SHUT_WR)
                with wire.makefile("rb") as incoming:
                    reply = json.loads(incoming.read())
            print(json.dumps(reply), flush=True)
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


def retained_processes(host):
    """Inspect only the terminal-owned manager and its worker, outside the VM."""

    def child(pid, name):
        return int(
            subprocess.check_output(
                ["/usr/bin/pgrep", "-P", str(pid), "-x", name], timeout=2
            )
        )

    manager = child(host, "rzui")
    worker = child(manager, "rzui-vm")
    assert os.getsid(manager) == os.getsid(worker) == manager
    # Only the manager has the terminal control socket. Pipes for the
    # frame stream are expected, but neither a tty nor any socket is.
    listing = subprocess.check_output(
        ["/usr/sbin/lsof", "-nP", "-p", str(worker), "-Fftn"], timeout=3
    ).splitlines()
    assert {b"f0", b"f1", b"f2"} <= set(listing)
    assert not any(
        s.startswith((b"n/dev/tty", b"tunix", b"tIPv", b"tSOCK")) for s in listing
    )
    return manager, worker


def reaped(pids):
    end = time.monotonic() + 2
    for pid in pids:
        while True:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            assert time.monotonic() < end, "display process still alive"
            time.sleep(0.02)


def retained(stage, root):
    """Run in successive real zsh foreground groups, including another tab."""
    cli = os.environ["RINZU_RZUI_TOOL"]
    path = root / "view.json"
    identity = root / "identity"

    def run(*args, status=0, **options):
        result = subprocess.run(
            [cli, *args], capture_output=True, timeout=12, **options
        )
        answer = json.loads(result.stdout)
        expected = 7 if answer.get("status") == "failed" else status
        assert result.returncode == expected, (args, answer, result.stderr)
        return answer

    def available(busy):
        end = time.monotonic() + 5
        while time.monotonic() < end:
            info = run("capabilities", "--json")
            assert info["available"] and info["session"]["keep"], info
            assert info["script"]["run"] is False
            if info["session"]["busy"] is busy:
                return
            time.sleep(0.03)
        raise AssertionError(info)

    def state(key, expected):
        end = time.monotonic() + 7
        while time.monotonic() < end:
            reply = run("status", "--keep", key)
            if reply["status"] == expected:
                return reply
            if reply["status"] == "failed":
                raise AssertionError(reply)
            time.sleep(0.03)
        raise AssertionError(reply)

    if stage == "begin":
        available(False)
        path.write_text(json.dumps(VIEW))
        with socket.socket(socket.AF_UNIX) as pending:
            pending.settimeout(2)
            pending.connect(os.environ["RINZU_UI_SOCKET"])
            pending.sendall(b"RZUK\x01")
            assert pending.recv(1) == b"\x00"
            pending.sendall((128).to_bytes(4, "little") + b'{"version":')
            available(True)
        available(False)
        # A control queued behind a withdrawn or timed-out show cannot
        # inherit its reservation or start the VM.
        with socket.socket(socket.AF_UNIX) as pending:
            pending.settimeout(3)
            pending.connect(os.environ["RINZU_UI_SOCKET"])
            pending.sendall(b"RZUK\x01")
            assert pending.recv(1) == b"\x00"
            pending.sendall((4096).to_bytes(4, "little"))
            available(True)
            with socket.socket(socket.AF_UNIX) as queued:
                queued.settimeout(3)
                queued.connect(os.environ["RINZU_UI_SOCKET"])
                queued.sendall(b"RZUC\x01")
                available(False)
                assert pending.recv(1) == b""
                try:
                    assert queued.recv(1) == b""
                except ConnectionResetError:
                    pass
        assert (
            run(
                "show",
                "--keep",
                "--script",
                "-",
                input=b"rzui 2;",
                status=3,
                env=dict(os.environ, RINZU_RZUI_DEVELOPMENT="1"),
            )["status"]
            == "unavailable"
        )
        available(False)
        with ExitStack() as stack:
            children = [
                stack.enter_context(
                    subprocess.Popen(
                        [cli, "show", "--keep", "--ui", path],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                    )
                )
                for _ in range(2)
            ]
            replies = [
                json.loads(child.communicate(timeout=8)[0]) for child in children
            ]
        assert sorted(x.returncode for x in children) == [0, 4], replies
        assert sorted(x["status"] for x in replies) == ["busy", "starting"], replies
        key = next(x["id"] for x in replies if x["status"] == "starting")
        identity.write_text(key)
        (root / "group").write_text(str(os.getpgrp()))
    else:
        key = identity.read_text()
        assert str(os.getpgrp()) != (root / "group").read_text()
        if stage == "edit":
            assert state(key, "active")["revision"] == 1
            available(True)
            host = int(
                subprocess.check_output(
                    ["/bin/ps", "-o", "ppid=", "-p", str(os.getsid(0))], timeout=2
                )
            )
            (root / "processes").write_text(json.dumps(retained_processes(host)))
            assert run("show", "--keep", "--ui", path, status=4)["status"] == "busy"
            assert (
                run("status", "--keep", key, preexec_fn=os.setpgrp, status=3)["status"]
                == "unavailable"
            )
            assert (
                run("close", "--keep", key, start_new_session=True, status=3)["status"]
                == "unavailable"
            )
            assert run("close", "--keep", "stale", status=2)["status"] == "unknown"
            patch = json.dumps({"rows": VIEW["rows"][::-1]}).encode()
            reply = run(
                "update",
                "--keep",
                key,
                "--if-revision",
                "1",
                "--data",
                "-",
                input=patch,
            )
            assert reply["status"] == "applied" and reply["revision"] == 2, reply
        elif stage == "foreign":
            available(False)
            for op in ["status", "close"]:
                assert run(op, "--keep", key, status=3)["status"] == "unavailable"
        elif stage == "finish":
            assert state(key, "active")["revision"] == 2
            assert run("close", "--keep", key)["status"] == "closed"
            available(False)
            reaped(json.loads((root / "processes").read_text()))
            new = run("show", "--keep", "--ui", path)["id"]
            assert new != key
            state(new, "active")
            assert run("close", "--keep", key, status=2)["status"] == "unknown"
            assert run("close", "--keep", new)["status"] == "closed"
            available(False)
            invalid = run(
                "show", "--keep", "--ui", "-", input=b'{"version":1,"type":"absent"}'
            )
            assert invalid["status"] == "starting"
            assert state(invalid["id"], "failed")["reason"]
            available(False)
        else:
            raise ValueError(stage)
    (root / stage).write_text("ok")


def controlling():
    os.setsid()
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)


def command(*args, view=None, **opts):
    return dict(args=args, input="" if view is None else json.dumps(view), **opts)


class PanelCase(unittest.TestCase):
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
            RINZU_CELL_UI_TOOL=os.environ.get(
                "RZUI_VM_TOOL", str(ROOT / "commands/rzui/compat/tool.sh")
            ),
        )
        self.start()

    def start(self, sample=None, *, allow=None, ttl=30000):
        master, slave = os.openpty()
        controller = self.enterContext(os.fdopen(master, "r+b", buffering=0))
        self.master = controller.fileno()
        tty.setraw(slave)
        try:
            # Only the driver's JSON replies travel on the test PTY. A runtime
            # warning from the owner is not a reply and can arrive mid-line.
            diagnostics = self.enterContext(tempfile.TemporaryFile(dir=self.root))
            self.owner = subprocess.Popen(
                [
                    CLI,
                    *(
                        ["delegate", "--allow", allow, "--ttl-ms", str(ttl)]
                        if allow
                        else ["agent"]
                    ),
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
                stderr=diagnostics,
                cwd=self.root,
                preexec_fn=controlling,
            )

            def stop(child):
                # A Darwin session leader can wait for the slave to drain
                # on exit. Release the test master before reaping failures.
                controller.close()
                if child.poll() is None:
                    child.terminate()
                    try:
                        child.wait(timeout=4)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait(timeout=4)
                diagnostics.seek(0)
                for line in diagnostics:
                    self.assertTrue(
                        line.startswith(b"rinzu warning: long-managed "), line[:160]
                    )
                    self.assertNotIn(b"synthetic-owner-env-62", line)
                    print("OWNER runtime-warning", flush=True)

            self.addCleanup(stop, self.owner)
        finally:
            os.close(slave)
        self.buffer = bytearray()
        self.address, self.agent, group, argv = self.line()
        self.assertEqual(group, self.agent if allow else self.owner.pid)
        if allow:
            self.assertEqual(os.getsid(self.agent), self.agent)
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
                    if (
                        isinstance(row, list)
                        and isinstance(row[1], dict)
                        and "requestId" in row[1]
                    ):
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
            "expired": 6,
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

    @contextmanager
    def panel(self, expected="first"):
        with self.connection() as peer:
            peer.open(panel=True)
            self.assertIn(expected, peer.text_frame())
            peer.result()
            yield peer

    @contextmanager
    def connection(self):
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
                yield peer
            finally:
                os.close(writer)
                os.close(reader)

    def closed(self, peer):
        self.assertTrue(select.select([peer.reader], [], [], 3)[0])
        self.assertEqual(os.read(peer.reader, 128), b"")

    def wait_owner(self, timeout=4):
        # Keep servicing the PTY as a real terminal does. The session
        # leader can be waiting for trailing diagnostics to drain on exit.
        deadline = time.monotonic() + timeout
        output = bytearray(self.buffer)
        self.buffer.clear()
        while self.owner.poll() is None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            if not select.select([self.master], [], [], min(0.04, remaining))[0]:
                continue
            try:
                data = os.read(self.master, 65536)
            except OSError as e:
                if e.errno != errno.EIO:
                    raise
                break
            if not data:
                break
            if len(output) < 16384:
                output.extend(data[: 16384 - len(output)])
        if output:
            print("PTY exit", repr(bytes(output)[:320]), flush=True)
        return self.owner.wait(timeout=max(0, deadline - time.monotonic()))

    def finish(self):
        self.assertEqual(self.send("exit"), "bye")
        self.assertEqual(self.wait_owner(), 37)
        self.assertFalse(Path(self.address).exists())
        self.assertFalse(list(self.root.glob("rzui-*")))


class Delegation(PanelCase):
    def grant(self, allowed="show,status,close", ttl=30000):
        self.finish()
        self.query = self.enterContext(socket.socket(socket.AF_UNIX))
        self.query.settimeout(3)
        target = str(self.broker / "query")
        self.query.bind(target)
        self.query.listen()
        self.env["RINZU_CELL_UI_QUERY"] = target
        self.start(allow=allowed, ttl=ttl)

    def test_scope(self):
        self.grant()
        self.write(command("capabilities", "--json"))
        with self.query.accept()[0] as query:
            query.settimeout(3)
            self.assertEqual(query.makefile("rb").read(), b"RZUQ\x01")
            query.sendall(b"RZUQ\x01\x00\x05")
        code, info, err = self.line()[0]
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(info["available"], info)
        self.assertFalse(info["session"]["busy"])
        self.assertEqual(info["delegation"]["operations"], ["show", "status", "close"])
        self.assertTrue(0 < info["delegation"]["remainingMs"] <= 30000)
        self.assertFalse(info["script"]["run"])
        self.assertFalse(select.select([self.listener], [], [], 0.04)[0])
        current = self.show()
        with self.panel() as peer:
            for request in [
                command(
                    "update", current, "--if-revision", "1", "--data", '{"rows":[]}'
                ),
                command("events", current, "--after", "0"),
                command("ask", "--ui", "-", view=VIEW),
                command("close", current, detached=True),
                command(
                    "events",
                    current,
                    "--after",
                    "0",
                    environment={"RINZU_RZUI_DELEGATED": "0"},
                ),
            ]:
                self.assertEqual(self.reply(request)["status"], "unavailable", request)
            self.assertEqual(self.reply(command("status", current))["revision"], 1)
            self.assertEqual(self.reply(command("close", current))["status"], "closed")
            self.closed(peer)
        self.finish()

    def test_grant_expiry(self):
        self.grant(ttl=1800)
        current = self.show()
        with self.panel() as peer:
            self.assertEqual(self.reply(command("status", current))["status"], "active")
            self.closed(peer)
            self.assertFalse(Path(self.address).exists())
            self.assertEqual(self.send("talk"), "conversation")
            self.assertEqual(
                self.reply(command("status", current))["status"], "unavailable"
            )
            info = self.send(command("capabilities", "--json"))[0][1]
            self.assertFalse(info["available"])
            self.assertNotIn("delegation", info)
            self.assertNotIn("session", info)
        self.finish()

    def test_reject_unscoped(self):
        for scope, ttl in [("run", 400), ("status", 0), ("", 1000), ("close", 3600001)]:
            code, data, err = self.send(
                command(
                    "delegate",
                    "--allow",
                    scope,
                    "--ttl-ms",
                    str(ttl),
                    "--",
                    "/usr/bin/false",
                )
            )[0]
            self.assertNotEqual(code, 0)
            self.assertTrue(err)
            self.assertIsNone(data)
        self.finish()


class Owner(PanelCase):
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

    def test_keep_unavailable(self):
        missing = {"RINZU_UI_SOCKET": str(self.root / "absent")}
        reply = self.reply(
            command("show", "--keep", "--ui", "-", view=VIEW, environment=missing)
        )
        self.assertEqual(reply["status"], "unavailable")
        self.write(command("show", "--keep", "--ui", "-", view=VIEW))
        with self.listener.accept()[0] as legacy:
            self.assertEqual(legacy.recv(5), b"RZUK\x01")
            legacy.sendall(b"\x01")
        code, data, err = self.line()[0]
        self.assertEqual((code, data["status"], err), (3, "unavailable", ""))
        self.assertFalse(select.select([self.listener], [], [], 0.1)[0])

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
            try:
                peer.text_frame()
            except EOFError:
                return self.line()[0]
            peer.result()

    def edit(self, session, patch, rev=1, token=None):
        suffix = ["--request-id", token] if token else []
        return command(
            "update",
            session,
            "--if-revision",
            str(rev),
            "--data",
            "-",
            *suffix,
            view=patch,
        )

    def test_replay(self):
        show = command("show", "--ui", "-", "--request-id", "start", view=VIEW)
        first = self.reply(show)
        session = first["id"]
        with self.panel() as peer:
            self.assertEqual(self.reply(show), first)
            change = self.edit(session, {"rows": VIEW["rows"][::-1]}, token="update")
            applied = self.reply(change)
            self.assertEqual(applied["revision"], 2)
            peer.text_frame()
            peer.result()
            self.assertEqual(self.reply(change), applied)
            reuse = self.edit(session, {"rows": []}, rev=2, token="update")
            self.assertEqual(self.reply(reuse)["status"], "invalid")
            self.assertEqual(
                self.reply(self.edit(session, {"rows": []}))["status"], "conflict"
            )
            peer.quiet()
            change_a = self.edit(session, {"rows": VIEW["rows"]}, rev=2)
            change_b = self.edit(session, {"rows": [VIEW["rows"][1]]}, rev=2)
            self.write([change_a, change_b])
            peer.text_frame()
            peer.result()
            result = self.line()
            self.assertEqual(
                sorted(r[1]["status"] for r in result), ["applied", "conflict"]
            )
            self.assertEqual(self.reply(command("status", session))["revision"], 3)
            peer.quiet()
            close = command("close", session, "--request-id", "stop")
            closed = self.reply(close)
            self.assertEqual(closed["status"], "closed")
            self.closed(peer)
        self.assertEqual(self.reply(close), closed)
        self.assertEqual(self.reply(show), first)
        self.assertFalse(select.select([self.listener], [], [], 0.1)[0])
        self.finish()

    def test_close_during_update(self):
        for revision in (1, 2):
            with self.subTest(revision=revision):
                session = self.show()
                with self.panel() as peer:
                    child = self.worker()
                    peer.resize(1, 1, flags=3)
                    peer.quiet()
                    before = self.reply(command("status", session))
                    self.assertEqual(before["status"], "hidden")
                    change = self.edit(
                        session, {"rows": VIEW["rows"][::-1]}, rev=revision
                    )
                    self.write([change, command("close", session)])
                    updated, closed = [row[1] for row in self.line()]
                    self.assertIn(
                        updated["status"],
                        ("applied" if revision == 1 else "conflict", "closed"),
                    )
                    self.assertEqual(closed["status"], "closed")
                    self.assertEqual(
                        closed["revision"], 1 + int(updated["status"] == "applied")
                    )
                    self.assertEqual(closed["acceptedFrame"], before["acceptedFrame"])
                    self.assertEqual(closed["acceptedRevision"], 1)
                    self.closed(peer)
                    with self.assertRaises(ProcessLookupError):
                        os.kill(child, 0)
                replacement = self.show()
                self.assertNotEqual(replacement, session)
                with self.panel() as peer:
                    self.assertEqual(self.reply(change)["status"], "closed")
                    self.assertEqual(
                        self.reply(command("close", session))["status"], "closed"
                    )
                    self.assertEqual(
                        self.reply(command("status", replacement))["revision"], 1
                    )
                    peer.quiet()
                    self.assertEqual(
                        self.reply(command("close", replacement))["status"], "closed"
                    )
                    self.closed(peer)
                print(
                    "RACE",
                    revision,
                    updated["status"],
                    closed["acceptedFrame"],
                    flush=True,
                )
        self.finish()

    def test_bad_requests(self):
        session = self.show()
        with self.panel() as peer:
            initial = self.reply(command("status", session))
            valid = dict(
                version=1,
                op="update",
                id=session,
                requestId="probe",
                ifRevision=1,
                data={"rows": []},
            )
            defects = [
                {"version": 0},
                {"version": 2},
                {"op": "eval"},
                {"ifRevision": True},
                {"requestId": ""},
                {"flags": 1},
                {"data": {"version": 1}},
                {"data": {"rows": False}},
                {"data": {"rows": VIEW["rows"] * 2}},
                {"data": {"rows": [[]]}},
                {"data": {"unknown": True}},
            ]
            raw = [
                b"{",
                b"\xff",
                b'{"version":1,"version":1}',
                b'{"version":1}[]',
                b"[" * 40 + b"]" * 40,
            ]
            raw += [json.dumps({**valid, **item}).encode() for item in defects]
            for request in raw:
                with self.subTest(size=len(request)):
                    response = self.send({"raw": request.hex()})
                    self.assertEqual(response["status"], "invalid")
                    if self.schema:
                        self.schema.validate(response)
            for bad in ({"rows": "X" * 65536}, {"rows": [[]] * 4096}):
                self.assertEqual(
                    self.reply(self.edit(session, bad))["status"], "invalid"
                )
            after = self.reply(command("status", session))
            self.assertEqual({**after, "requestId": "x"}, {**initial, "requestId": "x"})
            peer.quiet()
            self.finish()
            self.closed(peer)

    def test_hidden_and_stale_input(self):
        session = self.show()
        with self.panel() as peer:
            first = peer.id
            peer.resize(1, 1, flags=3)
            self.assertEqual(self.reply(command("status", session))["status"], "hidden")
            update = self.reply(self.edit(session, {"rows": VIEW["rows"][::-1]}))
            self.assertEqual(
                (update["status"], update["revision"], update["acceptedRevision"]),
                ("applied", 2, 1),
            )
            peer.quiet()
            peer.resize(30, 8)
            self.assertIn("next", peer.text_frame())
            peer.result()
            peer.send(7, peer.id, 8, 0, 0, 1, 1)
            peer.text_frame()
            # Freeze a pre-update Result. The release may not be
            # reinterpreted against a new row at the same coordinates.
            old = peer.id
            self.write(self.edit(session, {"rows": VIEW["rows"]}, rev=2))
            time.sleep(0.07)
            peer.result()
            response = self.line()[0][1]
            self.assertEqual(response["revision"], 3)
            peer.send(7, old, 9, 0, 0, 1, 1)
            peer.key(36, frame=first)
            peer.text_frame()
            peer.result()
            while select.select([peer.reader], [], [], 0.08)[0]:
                peer.text_frame()
                peer.result()
            events = self.reply(command("events", session, "--after", "0"))
            self.assertEqual(
                [e["source"] for e in events["events"]], ["manager", "manager"]
            )
            self.finish()
            self.closed(peer)

    def test_bad_patch_and_hook_failure(self):
        session = self.sample()
        with self.panel() as peer:
            child = self.worker()
            # Serialise updates without an animation race, including the
            # invalid cases. No reactivation is needed for the data hook.
            peer.resize(1, 1, flags=3)
            for _ in range(4):
                if not select.select([peer.reader], [], [], 0.08)[0]:
                    break
                kind, body = peer.read()
                self.assertEqual(kind, 3)
                old_id = int.from_bytes(body[4:8], "little")
                peer.send(4, old_id)
                peer.read()
                peer.send(6, old_id, 1)
            before = self.reply(command("status", session))
            self.assertEqual(before["status"], "hidden")
            for patch in [
                {"speed": -1},
                {"speed": 4.01},
                {"speed": False},
                {"enabled": 0},
                {"rows": [{"x": 1}]},
                {"rows": [{"name": "X" * 33, "x": 1}]},
                {"rows": [{"name": "a", "x": 1}] * 3},
                {"rows": [{"name": "a", "x": 1, "unknown": 0}]},
                {"speed": 1, "unregistered": 2},
            ]:
                result = self.reply(self.edit(session, patch))
                self.assertEqual(
                    (result["status"], result["revision"]), ("invalid", 1), patch
                )
            prior = self.reply(command("events", session, "--after", "0"))
            self.assertEqual([e["name"] for e in prior["events"]].count("confirmed"), 2)
            peer.quiet()
            result = self.reply(self.edit(session, {"speed": 0, "enabled": False}))
            self.assertEqual(
                (result["status"], result["revision"]), ("failed", 1), result
            )
            self.assertTrue(result["reason"])
            self.assertNotIn(str(self.root), result["reason"])
            self.closed(peer)
            with self.assertRaises(ProcessLookupError):
                os.kill(child, 0)
            after = self.reply(
                command("events", session, "--after", str(prior["next"]))
            )
            self.assertEqual(
                [(e["source"], e["status"], e["revision"]) for e in after["events"]],
                [("manager", "failed", 1)],
            )
            failed = self.reply(command("status", session))
            self.assertEqual(failed["status"], "failed")
            for key in ("acceptedFrame", "acceptedRevision", "revision"):
                self.assertEqual(failed[key], before[key])
            print(
                "UPDATE",
                failed["status"],
                failed["revision"],
                failed["acceptedFrame"],
                after["events"][0]["source"],
                flush=True,
            )
        self.show()
        with self.panel() as peer:
            self.finish()
            self.closed(peer)

    def test_slow_reader(self):
        session = self.show()
        with self.panel() as peer:
            for _ in range(70):
                peer.key(36)
                peer.text_frame()
                peer.result()
            cursor = 0
            seq = []
            for page in range(4):
                result = self.reply(command("events", session, "--after", str(cursor)))
                self.assertEqual(result["dropped"], page == 0)
                self.assertEqual(result["more"], page < 3)
                self.assertEqual(len(result["events"]), 16)
                cursor = result["next"]
                seq.extend(e["seq"] for e in result["events"])
            self.assertEqual(seq, list(range(7, 71)))
            self.finish()
            self.closed(peer)

    def test_question_endings(self):
        for ending, expected, status in [
            ("cancel", 5, "cancelled"),
            ("timeout", 6, "timeout"),
            ("disconnect", 7, "disconnected"),
            ("click", 0, "confirmed"),
        ]:
            with self.subTest(ending=ending):
                deadline = "600" if ending == "timeout" else "6000"
                self.write(
                    command("ask", "--ui", "-", "--timeout-ms", deadline, view=VIEW)
                )
                with self.panel() as peer:
                    peer.key(36, frame=0)
                    peer.text_frame()
                    peer.result()
                    self.assertFalse(select.select([self.master], [], [], 0.06)[0])
                    if ending == "cancel":
                        peer.key(53)
                    elif ending == "disconnect":
                        with open(os.devnull, "wb") as f:
                            os.dup2(f.fileno(), peer.writer)
                    elif ending == "click":
                        down, up = (
                            peer.packet(7, peer.id, k, 0, 0, 1, 2) for k in (8, 9)
                        )
                        os.write(peer.writer, down + up)
                        peer.text_frame()
                        peer.result()
                    code, result, error = self.line()[0]
                    self.assertEqual(
                        (code, result["status"], error), (expected, status, "")
                    )
                    if ending == "click":
                        self.assertEqual(
                            (result["source"], result["itemId"]), ("user", "b")
                        )
                    else:
                        self.assertNotIn("itemId", result)
                    self.closed(peer)
        self.finish()

    def test_untrusted_notifications(self):
        marker = "synthetic-owner-env-62"
        self.env["RZUI_TEST_SECRET"] = marker
        session = self.sample()
        with self.panel() as peer:
            requested = self.reply(command("ask", "--ui", "-", view=VIEW))
            self.assertEqual(requested["status"], "busy")
            notifications = self.reply(command("events", session, "--after", "0"))[
                "events"
            ]
            self.assertEqual(sum(e["name"] == "confirmed" for e in notifications), 2)
            self.assertTrue(all(e["source"] == "script" for e in notifications))
            self.assertNotIn(marker, json.dumps(notifications))
            self.assertEqual(self.reply(command("close", session))["status"], "closed")
        raw = {
            "version": 1,
            "requestId": "forge",
            "op": "ask",
            "script": "not controls",
        }
        self.assertEqual(
            self.send({"raw": json.dumps(raw).encode().hex()})["status"], "invalid"
        )
        self.write(command("ask", "--ui", "-", view=VIEW))
        with self.panel() as peer:
            self.assertFalse(select.select([self.master], [], [], 0.12)[0])
            peer.key(36)
            peer.text_frame()
            peer.result()
            reply = self.line()[0][1]
            self.assertEqual(
                (reply["status"], reply["source"], reply["itemId"]),
                ("confirmed", "user", "a"),
            )
            print(
                "CONFIRM",
                len(notifications),
                notifications[0]["source"],
                reply["status"],
                reply["source"],
                flush=True,
            )
            self.closed(peer)
        self.finish()

    def test_question_agent_exit(self):
        self.write(command("ask", "--ui", "-", view=VIEW))
        with self.panel() as peer:
            worker = self.worker()
            os.kill(self.agent, signal.SIGTERM)
            self.closed(peer)
            self.assertEqual(self.wait_owner(5), 128 + signal.SIGTERM)
            self.assertFalse(Path(self.address).exists())
            with self.assertRaises(ProcessLookupError):
                os.kill(worker, 0)
            self.assertFalse(list(self.root.glob("rzui-*")))

    @unittest.skipUnless(
        os.environ.get("RZUI_TEST_EXPIRY") == "1",
        "wait for the public 60 s replay deadline",
    )
    def test_expiration(self):
        call = command("show", "--ui", "-", "--request-id", "old", view=VIEW)
        session = self.reply(call)["id"]
        with self.panel() as peer:
            self.assertEqual(self.reply(command("close", session))["status"], "closed")
            self.closed(peer)
        time.sleep(60.1)
        self.assertEqual(self.reply(call)["status"], "expired")
        self.assertEqual(self.reply(command("status", session))["status"], "unknown")
        self.assertFalse(select.select([self.listener], [], [], 0.1)[0])
        self.finish()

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
            self.assertEqual([e["name"] for e in scripted].count("confirmed"), 2)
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
        # Agent exit can race registration of the owner's process watch.
        # Exercise both the first display and fresh owners on this broker.
        for attempt in range(5):
            self.show()
            with self.panel() as peer:
                worker = self.worker()
                os.kill(self.agent, signal.SIGTERM)
                self.closed(peer)
                status = self.wait_owner(3)
                self.assertEqual(status, 128 + signal.SIGTERM)
                with self.assertRaises(ProcessLookupError):
                    os.kill(worker, 0)
                self.assertFalse(Path(self.address).exists())
                self.assertFalse(list(self.root.glob("rzui-*")))
                print("SIGNAL", attempt + 1, status, flush=True)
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
            self.assertEqual(self.wait_owner(3), 128 + signal.SIGTERM)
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
    if sys.argv[1:2] == ["--inspect-kept"]:
        host, manager = map(int, sys.argv[2:4])
        observed, worker = retained_processes(host)
        assert observed == manager
        print(worker, end="")
        sys.exit(0)
    if sys.argv[1:2] == ["--reaped"]:
        reaped([int(x) for x in sys.argv[2:]])
        sys.exit(0)
    if sys.argv[1:2] == ["--kept"]:
        folder = Path(sys.argv[3])
        try:
            retained(sys.argv[2], folder)
        except BaseException:
            (folder / "failure").write_text(traceback.format_exc())
            raise
        sys.exit(0)
    unittest.main()
