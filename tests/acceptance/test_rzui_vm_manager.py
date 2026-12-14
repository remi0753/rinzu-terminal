"""Exercise the prebuilt VM through the normal broker and the macOS sandbox."""

import fcntl
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

from cell_broker import ROOT, command
from rzui_language import EXAMPLES, cases
from test_cell_tool import broker_directory
from test_rzui_dev import ScriptInput

TOOLS = Path(os.environ.get("RZUI_VM_TOOLS", ROOT / "build/vm"))
TOOL = Path(os.environ.get("RZUI_VM_TOOL", ROOT / "commands/rzui/compat/tool.sh"))


class Manager(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.cwd = Path(home.name)
        self.broker = broker_directory(self)
        self.cli = TOOLS / "rzui"
        self.env = dict(
            HOME=home.name,
            TMPDIR=home.name,
            PATH="/usr/bin:/bin",
            RINZU_CELL_UI_TOOL=str(TOOL),
            RINZU_RZUI_TOOL=str(self.cli),
            RZUI_TEST_SECRET="synthetic",
            RINZU_RZUI_TRACE=str(self.cwd / "trace"),
        )

    def tearDown(self):
        self.assertFalse(list(self.cwd.glob("rzui-*")))
        self.assertFalse((self.broker / "attach").exists())
        self.assertFalse((self.broker / "toolchain").exists())

    def invoke(self, *args, **kw):
        return subprocess.run(
            [self.cli, *args],
            cwd=self.cwd,
            env=self.env,
            capture_output=True,
            timeout=10,
            **kw,
        )

    def launch(self, path, **kw):
        return command(
            self,
            [self.cli, "run", path],
            directory=self.broker,
            env=dict(self.env, RINZU_RZUI_DEVELOPMENT="1"),
            cwd=self.cwd,
            **kw,
        )

    def hello(self):
        with self.launch(EXAMPLES / "hello.rzui") as peer:
            peer.open(panel=True)
            self.assertEqual(peer.text_frame(), "Hello, 世界")
            peer.result()
            peer.quiet()
            peer.key(53)
            peer.finish()
        self.assertIn("compiler vm", (self.cwd / "trace").read_text())

    def test_panel(self):
        hello = EXAMPLES / "hello.rzui"
        result = self.invoke("capabilities", "--json")
        self.assertEqual(
            json.loads(result.stdout)["script"], {"run": False, "version": 2}
        )
        self.assertNotEqual(self.invoke("run", hello).returncode, 0)
        result = self.invoke("check", hello)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.hello()
        with self.launch(EXAMPLES / "orbit.rzui") as peer:
            peer.open(panel=True)
            first = peer.frame()
            peer.send(7, peer.id, 8, 0, 0, 4, 8)
            peer.result()
            self.assertNotEqual(peer.frame(), first)
            peer.resize(40, 20)
            peer.quiet()
            peer.result(rejected=True)
            peer.frame()
            peer.result()
            peer.key(53)
            peer.finish()
        self.hello()

    def test_diagnostics(self):
        self.env["RINZU_RZUI_DEVELOPMENT"] = "1"
        path = self.cwd / "入力.rzui"
        for name, data, expected in cases():
            path.write_bytes(data)
            for arg in (str(path), "-"):
                for mode in ("check", "run") if expected else ("check",):
                    with self.subTest(case=name, arg=arg, mode=mode):
                        result = self.invoke(
                            mode, arg, input=data if arg == "-" else b""
                        )
                        self.assertEqual(
                            result.returncode, int(expected is not None), result.stderr
                        )
                        if expected:
                            self.assertIn(f"{arg}:{expected}:".encode(), result.stderr)
                        self.assertFalse(list(self.cwd.glob("rzui-*")))

    def test_permits(self):
        # Install a probe in place of the VM in this test session only.
        directory = self.cwd / "faults"
        directory.mkdir()
        subprocess.run(
            [
                "/usr/bin/cc",
                "-Wall",
                "-Werror",
                ROOT / "tests/acceptance/rzui-isolation/probe.c",
                "-o",
                directory / "rzui-vm",
            ],
            check=True,
        )
        case = self.cwd / "fault.rzui"
        with tempfile.TemporaryFile() as private:
            fd = fcntl.fcntl(private, fcntl.F_DUPFD, 100)
            self.addCleanup(os.close, fd)
            self.assertEqual(fd, 100)
            for fault in "PTGVLBKDIrtgvlbpcx":
                with self.subTest(fault=fault):
                    self.env["RINZU_RZUI_TOOL"] = str(directory / "rzui")
                    case.write_text(fault)
                    with self.launch(case, pass_fds=(fd,)) as peer:
                        peer.open(panel=True, limit=19 if fault == "I" else 1048576)
                        if fault.islower():
                            self.assertEqual(peer.text_frame(), "")
                            if fault == "g":
                                peer.generation = 2
                                os.write(
                                    peer.writer,
                                    peer.packet(6, peer.id, 0)
                                    + peer.packet(11, 2, 50, 20, 1048576, 1),
                                )
                            else:
                                peer.result()
                        if fault in "cx":
                            peer.quiet(0.08)
                            if fault == "c":
                                peer.resize(40, 20)
                                self.assertEqual(peer.text_frame(), "")
                                peer.result()
                            peer.send(8)
                            peer.finish()
                        else:
                            _, err = peer.finish(1)
                            marker = f"fixture {fault} ".encode()
                            self.assertIn(marker, err)
                            if fault in "rtgvTGV":
                                self.assertIn(b"mismatched drawing permit", err)
                            pid = int(err.split(marker)[1].split()[0])
                            with self.assertRaises(ProcessLookupError):
                                os.kill(pid, 0)
                        self.assertEqual(os.read(peer.reader, 1), b"")
                    self.assertFalse(list(self.cwd.glob("rzui-*")))
                    self.env["RINZU_RZUI_TOOL"] = str(self.cli)
                    self.hello()

    test_input_interrupt = ScriptInput.test_input_interrupt


if __name__ == "__main__":
    unittest.main()
