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

    def start(self):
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
            return json.loads(line)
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
        self.assertEqual((code, err), (0, ""), (item, data, err))
        self.assertEqual(data["version"], 1)
        self.assertTrue(data["requestId"])
        return data

    def show(self):
        result = self.reply(command("show", "--ui", "-", view=VIEW))
        self.assertEqual(result["status"], "starting", result)
        return result["id"]

    @contextmanager
    def panel(self):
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
                self.assertIn("first", peer.text_frame())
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
                self.assertEqual(result.stdout, b"")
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
