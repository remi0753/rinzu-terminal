"""Exercise the prebuilt VM through the normal broker and the macOS sandbox."""

from contextlib import closing
import ctypes
import fcntl
import json
import os
import resource
import select
import shutil
import socket
import struct
from pathlib import Path
import subprocess
import tempfile
import time
import tty
import unittest

from cell_broker import ROOT, command, read_exact
from rzui_language import EXAMPLES, cases
from rzui_replay import invocation, words
from test_cell_tool import broker_directory
from test_rzui_dev import ScriptInput
from test_rzui_vm_limits import runtime_cases, static_cases

TOOLS = Path(os.environ.get("RZUI_VM_TOOLS", ROOT / "build/commands"))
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
        self.assertIn("worker vm", (self.cwd / "trace").read_text())

    def test_declarative(self):
        from test_rzui_components import TABLE, encode, script

        page = dict(TABLE, version=1)
        path = self.cwd / "表.json"
        path.write_text(encode(page))
        for args, data in (((path,), b""), (("-",), path.read_bytes())):
            result = self.invoke("check", "--ui", *args, input=data)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, b"")
        # No script execution permission in the environment.
        with command(
            self,
            [self.cli, "run", "--ui", path],
            directory=self.broker,
            env=self.env,
            cwd=self.cwd,
        ) as peer:
            peer.open(panel=True, flags=0)
            self.assertEqual(peer.text_frame(), "番号名前>1山2✈️")
            peer.result()
            peer.quiet()
            down, up = (peer.packet(7, peer.id, k, 0, 0, 4, 2) for k in [8, 9])
            os.write(peer.writer, down + up)
            self.assertEqual(peer.text_frame(), "番号名前1山>2✈️")
            peer.result()
            peer.key(126)
            self.assertEqual(peer.text_frame(), "番号名前>1山2✈️")
            peer.result()
            peer.key(53)
            peer.finish()
        self.assertIn(
            b"script.run unavailable",
            self.invoke("run", "-", input=script(page).encode()).stderr,
        )

    def test_declarative_refusal(self):
        from test_rzui_components import TABLE, encode, script

        page = dict(TABLE, version=1)
        for bad in [
            dict(page, version=2),
            dict(page, path="/ignored"),
            dict(page, script="rzui 2;"),
            dict(page, columns=[]),
            dict(page, columns=["one"]),
            dict(page, rows=TABLE["rows"] * 2),
            dict(page, selection="none"),
            dict(page, version=True),
            dict(version=1, type="slider", value=101, id="x"),
            dict(version=1, type="progress", id="x", value=0.5),
            dict(version=1, type="button", id="山" * 43, label=""),
            dict(version=1, type="row", children=[page]),
            dict(version=1, type="graph", values=[-1]),
            dict(version=1, type="text", text="x", wrap=1),
            dict(version=1, type="column", children=[], gap=33),
        ]:
            for mode, data in [(("--ui", "-"), encode(bad)), (("-",), script(bad))]:
                with self.subTest(case=bad, mode=mode):
                    result = self.invoke("check", *mode, input=data.encode())
                    self.assertNotEqual(result.returncode, 0, result.stderr)
                    self.assertIn(
                        b"RZUI01" if len(mode) == 2 else b"RZV07", result.stderr
                    )
        for data in [
            b"\xff",
            b'{"version":1,"version":1,"type":"row","children":[]}',
            script(page).encode(),
            encode(page).encode() + b" " * 65536,
        ]:
            for verb in ["check", "run"]:
                result = self.invoke(verb, "--ui", "-", input=data)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(b"RZUI01", result.stderr)
        self.assertFalse((self.cwd / "trace").exists())

    def test_mixed_panel(self):
        source = self.cwd / "mixed.rzui"
        example = (EXAMPLES / "layers.rzui").read_text()
        source.write_text(example.replace("fps(30)", "fps(0)"))
        with self.launch(source) as peer:
            peer.open(panel=True, flags=1)
            _, err = peer.finish(1)
            self.assertIn(b"panel lacks layers support", err)
            self.assertEqual(os.read(peer.reader, 1), b"")
        with self.launch(source) as peer:
            peer.open(panel=True, flags=5)
            image, cells = peer.layers()
            self.assertEqual(cells[0, 2][-1], "軌")
            self.assertEqual(cells[1, 0][-1], ">")
            self.assertEqual(cells[0, 42][-1], "O")
            peer.result()
            first = peer.id

            def mouse(kind, x, y, frame=None):
                return peer.packet(7, frame or peer.id, kind, 0, 0, x, y)

            def click(x, y):
                os.write(peer.writer, mouse(8, x, y) + mouse(9, x, y))
                result = peer.layers()
                peer.result()
                return result

            # A wheel event has no coordinates. Its target is the displayed
            # selection, which is still the table on this particular frame.
            os.write(peer.writer, mouse(12, 55, 0))
            ignored, labels = peer.layers()
            self.assertEqual(ignored, image)
            self.assertEqual(labels[0, 42][-1], "O")
            peer.result()
            far, labels = click(4, 2)
            self.assertEqual(labels[2, 0][-1], ">")
            self.assertNotEqual(far, image)
            self.assertEqual(
                far.count(b"\xff\xff\xff\xff"), image.count(b"\xff\xff\xff\xff")
            )
            still, labels = click(55, 0)
            self.assertEqual(still, far)
            self.assertEqual(labels[0, 55][-1], "O")
            os.write(peer.writer, mouse(13, 0, 0, first))
            _, labels = peer.layers()
            self.assertEqual(labels[0, 55][-1], "O")
            peer.result()
            os.write(peer.writer, mouse(13, 0, 0))
            _, labels = peer.layers()
            self.assertEqual(labels[0, 54][-1], "O")
            peer.result()
            os.write(peer.writer, mouse(12, 0, 0))
            _, labels = peer.layers()
            self.assertEqual(labels[0, 55][-1], "O")
            peer.result()
            peer.resize(38, 18, flags=5)
            resized, labels = peer.layers()
            self.assertEqual(resized, far)
            self.assertEqual(labels[0, 37][-1], "O")
            peer.result()
            os.write(peer.writer, mouse(8, 3, 1, first) + mouse(9, 3, 1, first))
            stale, labels = peer.layers()
            self.assertEqual(stale, far)
            self.assertNotIn((1, 0), labels)
            peer.result()
            peer.key(53)
            peer.finish()
        with self.launch(EXAMPLES / "layers.rzui") as peer:
            peer.open(panel=True, flags=5)
            a, _ = peer.layers()
            peer.result()
            b, _ = peer.layers()
            self.assertNotEqual(a, b)
            peer.result()
            peer.key(53)
            peer.finish()

    def test_mixed_precision(self):
        source = self.cwd / "precision.rzui"
        source.write_text(
            """rzui 2;
        state px=0;
        state py=0;
        on setup(){layers(180,180);}
        on pointer(k,x,y,inside,id){ if inside {px=integer(x);py=integer(y);} }
        on draw(){clear(#000000);pixel(px,py,#ff00ff);}"""
        )
        with self.launch(source) as peer:
            peer.open(panel=True, flags=5)
            peer.layers()
            peer.result()
            for u, v in [(65535, 65535), (0, 0), (3400, 1710), (3520, 2000)]:
                peer.send(
                    7, peer.id, 10, u + 65536 * v, 0, u * 56 // 65536, v * 24 // 65536
                )
                body, labels = peer.layers()
                self.assertFalse(labels)
                index = (v * 180 // 65536 * 180 + u * 180 // 65536) * 4
                self.assertEqual(body[index : index + 4], b"\xff\x00\xff\xff")
                peer.result()
            peer.key(53)
            peer.finish()

    def test_policy(self):
        advertised = self.invoke("capabilities", "--json")
        self.assertEqual(advertised.returncode, 0, advertised.stderr)
        self.assertEqual(
            json.loads(advertised.stdout)["ui"],
            dict(version=1, maxInputBytes=65536, maxDepth=16, maxNodes=4096),
        )
        limits = json.loads(advertised.stdout)["limits"]
        self.assertEqual(
            limits,
            {
                "sourceBytes": 262144,
                "tokens": 8192,
                "identifierBytes": 128,
                "literalBytes": 4096,
                "expressionDepth": 32,
                "blockDepth": 32,
                "expressions": 4096,
                "instructions": 8192,
                "states": 128,
                "functions": 64,
                "locals": 128,
                "arguments": 8,
                "repeatCount": 1024,
                "callDepth": 16,
                "stack": 128,
                "instructionsPerHook": 100000,
                "gridAxis": 8192,
                "gridElements": 262144,
                "gridAccessesPerHook": 2097152,
                "eventsPerFrame": 64,
                "pendingEvents": 256,
                "eventTextBytes": 1024,
                "inputMs": 5000,
                "startupMs": 5000,
                "viewportMs": 4000,
                "responseMs": 2000,
                "workerRssBytes": 128 * 1024 * 1024,
                "checkCpuSeconds": 120,
                "cpuMsPerSecond": 800,
                "cpuBurstMs": 50,
                "fileKiB": 128,
                "diagnosticBytes": 65536,
                "frameBytes": 1048576,
                "maxFps": 60,
                "parameters": 64,
                "imageAxis": 8192,
                "imagePixels": 262140,
                "pixelWrites": 1048576,
                "textBytes": 1048576,
                "cellPlacements": 8192,
                "cellScans": 1048576,
                "clusterBytes": 64,
                "targets": 256,
                "targetBytes": 128,
                "requestBytes": 40 + 64 * (44 + 1024 + 128 + 128),
                "replyBytes": 1114112,
            },
        )
        self.assertTrue(all(type(value) is int for value in limits.values()))
        self.assertFalse((self.cwd / "trace").exists())
        self.env.update(
            RINZU_RZUI_TOOL=str(self.install_probe() / "rzui"),
            RINZU_RZUI_DEVELOPMENT="1",
        )
        for mode in ("check", "run"):
            # The fixed test probe reports the soft and hard limits, then exits.
            probed = self.invoke(mode, "-", input=b"R")
            self.assertNotEqual(probed.returncode, 0)
            soft, hard = resource.getrlimit(resource.RLIMIT_CPU)
            if mode == "check":
                soft = hard = limits["checkCpuSeconds"]
            size = limits["fileKiB"] * 1024
            self.assertIn(
                f"limits {soft} {hard} {size} {size}\n".encode(), probed.stderr
            )
        # Even an explicit development run cannot enable an agent capability.
        self.assertEqual(
            json.loads(self.invoke("capabilities", "--json").stdout),
            json.loads(advertised.stdout),
        )

    def test_viewport_deadline(self):
        with self.launch(EXAMPLES / "hello.rzui") as peer:
            self.assertEqual(peer.read(), (9, struct.pack("<HH", 1, 56)))
            start = time.monotonic()
            _, err = peer.finish(1)
            elapsed = time.monotonic() - start
            self.assertIn(b"viewport deadline exceeded", err)
            self.assertLess(elapsed, 4.25)
            self.assertEqual(os.read(peer.reader, 1), b"")
            print("viewport", round(elapsed * 1000, 2), "ms", flush=True)
        self.hello()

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

    def test_animation_resumes_until_pane_close(self):
        with self.launch(EXAMPLES / "orbit.rzui") as peer:
            peer.open(panel=True)
            peer.frame()
            peer.resize(1, 1, flags=3)
            peer.result(rejected=True)
            # A hidden panel can outlast the two-second frame deadline.
            peer.quiet(2.1)
            peer.resize(56, 24)
            resumed = peer.frame()
            peer.result()
            self.assertNotEqual(peer.frame(), resumed)
            peer.send(8)
            peer.finish()
            self.assertEqual(os.read(peer.reader, 1), b"")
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

    def install_probe(self):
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
        shutil.copy2(TOOLS / "vm.sb", directory / "vm.sb")
        return directory

    def observe_forks(self, args, env, packet=b"", *, control=False):
        # Hold the initial exec until the observer is armed. Even a very short
        # inspect must have an exit event. Exercise the observer without the
        # policy first so lack of permission to observe is never a pass.
        with (
            closing(select.kqueue()) as monitor,
            subprocess.Popen(
                ["/bin/sh", "-c", 'read -r go && exec "$@"', "observer", *args],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
                cwd=self.cwd,
            ) as child,
        ):
            watch = select.kevent(
                child.pid,
                filter=select.KQ_FILTER_PROC,
                flags=select.KQ_EV_ADD,
                fflags=select.KQ_NOTE_FORK | select.KQ_NOTE_EXIT,
            )
            try:
                monitor.control([watch], 0, 0)
                out, err = child.communicate(b"go\n" + packet, timeout=6)
            finally:
                if child.poll() is None:
                    child.kill()
            self.assertEqual(child.returncode, 0, err)
            self.assertEqual(out, b"" if control else words(4, 0))
            events = monitor.control([], 1, 1)
            self.assertEqual(len(events), 1)
            self.assertTrue(events[0].fflags & select.KQ_NOTE_EXIT)
            self.assertEqual(bool(events[0].fflags & select.KQ_NOTE_FORK), control)

    def test_private_resources(self):
        """Run the same manager first with an observable probe, then the real VM."""
        directory = self.install_probe()
        markers = (b"private-file-84", b"private-env-62", b"private-pty-51")
        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        tty.setraw(slave)
        os.write(master, markers[2])
        protected = self.cwd / "outside"
        protected.write_bytes(markers[0])
        file = self.enterContext(protected.open("rb"))
        for descriptor, expected in ((file.fileno(), 100), (slave, 101)):
            fd = fcntl.fcntl(descriptor, fcntl.F_DUPFD, expected)
            self.addCleanup(os.close, fd)
            self.assertEqual(fd, expected)
        self.env.update(
            RZUI_TEST_SECRET=markers[1].decode(), RINZU_RZUI_DEVELOPMENT="1"
        )
        fds = (100, 101)
        sample = self.cwd / "fixture.rzui"
        sample.write_text("F")
        control = subprocess.run(
            [directory / "rzui-vm", "inspect", sample],
            env=self.env,
            pass_fds=fds,
            capture_output=True,
            timeout=4,
        )
        self.assertEqual(control.returncode, 2)
        self.assertEqual(
            control.stderr, b"control: environment, file and PTY visible\n"
        )
        self.env["RINZU_RZUI_TOOL"] = str(directory / "rzui")
        for mode in ("check", "run"):
            result = self.invoke(mode, sample, pass_fds=fds)
            self.assertEqual(result.returncode, 1, result)
            self.assertIn(b"isolated: environment, file and PTY absent", result.stderr)

        self.env["RINZU_RZUI_TOOL"] = str(self.cli)
        self.env.pop("RINZU_RZUI_TRACE")
        listener = self.enterContext(socket.socket())
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        self.env["RZUI_TEST_PORT"] = str(listener.getsockname()[1])
        # Verify the external observer independently of the child under test.
        with socket.create_connection(listener.getsockname(), timeout=2):
            listener.accept()[0].close()

        def snapshot():
            return {
                p.relative_to(self.cwd): p.read_bytes() if p.is_file() else None
                for p in self.cwd.rglob("*")
            }

        baseline = snapshot()
        script = EXAMPLES / "hello.rzui"
        self.observe_forks([directory / "rzui-vm", "fork", "-"], {}, control=True)
        for mode in ("inspect", "run"):
            args, env = invocation(TOOLS / "rzui-vm", TOOLS / "vm.sb", script)
            args[-2] = mode
            self.observe_forks(args, env, words(4, 0) if mode == "run" else b"")
        checked = self.invoke("check", script, pass_fds=fds)
        self.assertEqual(checked.returncode, 0, checked.stderr)
        self.assertEqual(snapshot(), baseline)
        with self.launch(script, pass_fds=fds) as peer:
            peer.open(panel=True)
            frame = peer.text_frame()
            self.assertEqual(frame, "Hello, 世界")
            worker = int(
                subprocess.check_output(
                    ["/usr/bin/pgrep", "-P", str(peer.child.pid), "-x", "rzui-vm"],
                    timeout=3,
                )
            )
            with closing(select.kqueue()) as monitor:
                watch = select.kevent(
                    worker,
                    filter=select.KQ_FILTER_PROC,
                    flags=select.KQ_EV_ADD,
                    fflags=select.KQ_NOTE_FORK
                    | select.KQ_NOTE_EXEC
                    | select.KQ_NOTE_EXIT,
                )
                monitor.control([watch], 0, 0)
                peer.result()
                peer.quiet()
                peer.key(53)
                out, err = peer.finish()
                events = monitor.control([], 1, 1)
                self.assertEqual([e.fflags for e in events], [select.KQ_NOTE_EXIT])
            self.assertEqual(os.read(peer.reader, 1), b"")
        for output in (checked.stdout, checked.stderr, frame.encode(), out, err):
            for marker in markers:
                self.assertNotIn(marker, output)
        self.assertFalse(select.select([listener, master], [], [], 0.1)[0])
        self.assertEqual(snapshot(), baseline)
        self.assertEqual(protected.read_bytes(), markers[0])
        self.assertEqual(file.tell(), 0)
        os.set_blocking(slave, False)
        self.assertEqual(os.read(slave, 256), markers[2])
        with self.assertRaises(ProcessLookupError):
            os.kill(worker, 0)
        print(
            "PRIVATE check/run markers=0 files=0 connections=0 fork=0 exec=0 reaped=1"
        )

    def test_permits(self):
        directory = self.install_probe()
        case = self.cwd / "fault.rzui"
        diagnostics = {
            "P": "invalid drawing packet",
            "B": "invalid drawing packet",
            "T": "mismatched drawing permit",
            "G": "mismatched drawing permit",
            "V": "mismatched drawing permit",
            "r": "mismatched drawing permit",
            "L": "invalid script reply",
            "K": "selection requires a registered target",
            "D": "excessive script field",
            "I": "frame requires 20 bytes, limit 19 bytes",
        }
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
                            log = next(self.cwd.glob("rzui-*/diagnostics")).read_text()
                            pid = int(log.split(f"fixture {fault} ")[1].split()[0])
                            if fault == "c":
                                peer.resize(40, 20)
                                self.assertEqual(peer.text_frame(), "")
                                peer.result()
                            peer.send(8)
                            peer.finish()
                            reason = "resize" if fault == "c" else "close"
                        else:
                            _, err = peer.finish(1)
                            marker = f"fixture {fault} ".encode()
                            self.assertIn(marker, err)
                            reason = diagnostics["r" if fault == "r" else fault.upper()]
                            self.assertIn(reason.encode(), err)
                            pid = int(err.split(marker)[1].split()[0])
                        with self.assertRaises(ProcessLookupError):
                            os.kill(pid, 0)
                        self.assertEqual(
                            peer.id, int(fault.islower()) + int(fault == "c")
                        )
                        self.assertEqual(os.read(peer.reader, 1), b"")
                        print("PERMIT", fault, peer.id, reason, flush=True)
                    self.assertFalse(list(self.cwd.glob("rzui-*")))
                    self.env["RINZU_RZUI_TOOL"] = str(self.cli)
                    self.hello()

    def test_input_deadline(self):
        with subprocess.Popen(
            [self.cli, "check", "-"],
            cwd=self.cwd,
            env=self.env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        ) as child:
            start = time.monotonic()
            child.stdin.write(b"rzui 2;")
            child.stdin.flush()
            try:
                self.assertEqual(child.wait(timeout=7), 1)
                self.assertIn(b"input deadline", child.stderr.read())
                self.assertGreaterEqual(time.monotonic() - start, 5)
            finally:
                if child.poll() is None:
                    child.kill()
        path = self.cwd / "pipe.rzui"
        os.mkfifo(path)
        self.assertNotEqual(self.invoke("check", path).returncode, 0)

    def test_managed_limits(self):
        path = self.cwd / "limit.rzui"
        for delta in (-1, 0, 1):
            for name, source in static_cases(delta):
                with self.subTest(name=name, delta=delta):
                    path.write_text(source)
                    for arg in (path, "-"):
                        start = time.monotonic()
                        result = self.invoke(
                            "check", arg, input=source.encode() if arg == "-" else b""
                        )
                        self.assertEqual(
                            result.returncode, int(delta > 0), result.stderr
                        )
                        if delta > 0:
                            self.assertIn(b"RZV10", result.stderr)
                        print(
                            "LIMIT",
                            "pipe" if arg == "-" else "file",
                            name,
                            delta,
                            round((time.monotonic() - start) * 1000, 3),
                            flush=True,
                        )
            for name, source in runtime_cases(delta):
                with self.subTest(name=name, delta=delta):
                    path.write_text(source)
                    start = time.monotonic()
                    if delta > 0 and name in ("parameters", "fps", "image-width"):
                        # setup fails before the worker can ask for a panel.
                        self.env["RINZU_RZUI_DEVELOPMENT"] = "1"
                        try:
                            result = self.invoke("run", path)
                        finally:
                            del self.env["RINZU_RZUI_DEVELOPMENT"]
                        self.assertEqual(result.returncode, 1)
                        self.assertIn(b"RZV", result.stderr)
                    else:
                        with self.launch(path) as peer:
                            self.assertEqual(
                                peer.read(), (9, struct.pack("<HH", 1, 56))
                            )
                            peer.panel = True
                            peer.resize(80, 24)
                            if delta > 0:
                                _, err = peer.finish(1)
                                self.assertIn(b"RZV", err)
                                self.assertEqual(os.read(peer.reader, 1), b"")
                            else:
                                peer.frame(
                                    pixels=name in ("pixels", "circles", "image-width"),
                                    dimensions=(
                                        (8192 + delta, 1)
                                        if name == "image-width"
                                        else (510, 514)
                                    ),
                                )
                                # Queue the Result and Escape together so an
                                # animating worker cannot race the next frame.
                                end = peer.packet(6, peer.id, 0) + peer.packet(
                                    7, peer.id, 6, 53, 0, 0, 0
                                )
                                self.assertEqual(os.write(peer.writer, end), len(end))
                                peer.finish()
                    print(
                        "LIMIT",
                        "draw",
                        name,
                        delta,
                        round((time.monotonic() - start) * 1000, 3),
                        flush=True,
                    )
                    self.assertFalse(list(self.cwd.glob("rzui-*")))

    def test_repeated_maximum_frame(self):
        # Fill the entire ABI budget on every draw. Sample only our two
        # processes while the parent is deliberately holding the Result.
        proc = ctypes.CDLL("/usr/lib/libproc.dylib")
        path = self.cwd / "large.rzui"
        path.write_text(dict(runtime_cases(0))["pixels"])
        with self.launch(path) as peer:
            peer.open(panel=True)
            samples = []
            worker = None
            for n in range(97):
                pixels = peer.frame(dimensions=(510, 514))
                self.assertEqual(len(pixels) + 16, 1048576)
                if n % 8 == 0:
                    children = (ctypes.c_int * 2)()
                    parent = peer.child.pid
                    proc.proc_listchildpids(parent, children, ctypes.sizeof(children))
                    (current,) = [x for x in children if x > 0]
                    if worker is None:
                        worker = current
                    self.assertEqual(current, worker)
                    output = subprocess.check_output(
                        [
                            "/bin/ps",
                            "-p",
                            f"{parent},{worker}",
                            "-o",
                            "pid=,ppid=,rss=",
                        ],
                        text=True,
                    )
                    stats = {
                        pid: (ppid, rss)
                        for pid, ppid, rss in (
                            map(int, row.split()) for row in output.splitlines()
                        )
                    }
                    self.assertEqual(stats[worker][0], parent)
                    self.assertLessEqual(stats[worker][1] * 1024, 128 * 1024 * 1024)
                    samples.append((stats[parent][1], stats[worker][1]))
                if n < 96:
                    peer.key(0)
                peer.result()
            peer.key(53)
            peer.finish()
            self.assertEqual(os.read(peer.reader, 1), b"")
            with self.assertRaises(ProcessLookupError):
                os.kill(worker, 0)
            print("maximum frame RSS KiB", samples, flush=True)
        self.hello()

    def test_return_to_pty(self):
        path = self.cwd / "stop.rzui"
        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        # Reuse this slave and broker after the rejected draw as well.
        for delta in (0, 1, 0):
            path.write_text(dict(runtime_cases(delta))["fuel"])
            with command(
                self,
                [
                    "/bin/sh",
                    "-c",
                    '"$1" run "$2"\nstatus=$?\necho ready\nread -r input\n'
                    '/usr/bin/tty\n/usr/bin/printf "%s-%s\\n" "$status" "$input"',
                    "pty",
                    self.cli,
                    path,
                ],
                env=dict(self.env, RINZU_RZUI_DEVELOPMENT="1"),
                directory=self.broker,
                cwd=self.cwd,
                stdin=slave,
            ) as peer:
                peer.open(panel=True)
                if not delta:
                    peer.text_frame()
                    peer.result()
                    peer.key(53)
                self.assertEqual(read_exact(peer.child.stdout.fileno(), 6), b"ready\n")
                start = time.monotonic()
                os.write(master, b"marker\n")
                out, err = peer.finish()
                print(
                    "PTY",
                    delta,
                    round((time.monotonic() - start) * 1000, 3),
                    "ms",
                    flush=True,
                )
                self.assertEqual(out, f"{os.ttyname(slave)}\n{delta}-marker\n".encode())
                if delta:
                    self.assertIn(b"RZV10", err)
                self.assertEqual(os.read(peer.reader, 1), b"")

    def test_vm_only(self):
        # No toolchain, language front end, trusted entry point or cache.
        # The script can only use the VM and its own deployed runtime files.
        isolated = self.cwd / "vm-only"
        isolated.mkdir()
        for base in ("rzui", "rzui-vm"):
            shutil.copy2(TOOLS / base, isolated / base)
            for suffix in (".resources", ".source-packages"):
                shutil.copytree(TOOLS / (base + suffix), isolated / (base + suffix))
        self.cli = isolated / "rzui"
        self.env["RINZU_RZUI_TOOL"] = str(self.cli)
        shutil.copyfile(TOOLS / "vm.sb", isolated / "vm.sb")
        tool = isolated / "tool.sh"
        tool.write_text('#!/bin/sh\n: > "$HOME/fallback"\nexit 42\n')
        self.env.update(RINZU_CELL_UI_TOOL=str(tool), RINZU_RZUI_DEVELOPMENT="1")
        for i, invalid in enumerate((b"// rzui: 1\n", b"fn draw() {}")):
            name = f"old-{i}"
            source = self.cwd / f"{name}.rzui"
            source.write_bytes(invalid)
            for mode in ("check", "run"):
                for arg in (source, "-"):
                    with self.subTest(mode=mode, arg=arg, name=name):
                        result = self.invoke(
                            mode, arg, input=source.read_bytes() if arg == "-" else b""
                        )
                        self.assertEqual(result.returncode, 1, result.stderr)
                        self.assertIn(b"RZV01: migrate to rzui 2;", result.stderr)
                        self.assertFalse((self.cwd / "trace").exists())
            self.assertIn(
                b"--trusted removed", self.invoke("run", "--trusted", source).stderr
            )
        self.assertIn(
            b"RZV02", self.invoke("check", "-", input=b"rzui 3; on draw(){}").stderr
        )
        self.assertFalse((self.cwd / "fallback").exists())
        self.assertFalse((self.cwd / "Library").exists())
        self.hello()
        with self.launch(EXAMPLES / "orbit.rzui") as peer:
            peer.open(panel=True)
            peer.frame()
            peer.result()
            peer.key(53)
            peer.finish()
        self.assertFalse((self.cwd / "fallback").exists())
        self.assertFalse((self.cwd / "Library").exists())

    def test_missing_worker(self):
        # A legacy sibling must never serve as the missing VM.
        directory = self.cwd / "commands"
        directory.mkdir()
        for name in ("rinzu-script", "rinzu-declarations"):
            sentinel = directory / name
            sentinel.write_text(
                '#!/bin/sh\necho "unexpected legacy worker" >&2\nexit 42\n'
            )
            sentinel.chmod(0o700)
        self.env.update(
            RINZU_RZUI_TOOL=str(directory / "rzui"), RINZU_RZUI_DEVELOPMENT="1"
        )
        for mode in ("check", "run"):
            result = self.invoke(mode, EXAMPLES / "hello.rzui")
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn(b"unexpected legacy worker", result.stderr)
            self.assertFalse((self.cwd / "trace").exists())
            self.assertFalse(list(self.cwd.glob("rzui-*")))
        self.env["RINZU_RZUI_TOOL"] = str(self.cli)
        self.hello()

    def test_missing_policy(self):
        folder = self.cwd / "policy"
        folder.mkdir()
        shutil.copy2(TOOLS / "rzui-vm", folder / "rzui-vm")
        self.env.update(
            RINZU_RZUI_TOOL=str(folder / "rzui"), RINZU_RZUI_DEVELOPMENT="1"
        )
        for policy in (None, "(invalid policy)"):
            if policy:
                (folder / "vm.sb").write_text(policy)
            for mode in ("check", "run"):
                with self.subTest(policy=policy, mode=mode):
                    result = self.invoke(mode, EXAMPLES / "hello.rzui")
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(b"sandbox", result.stderr)
                    self.assertFalse((self.cwd / "trace").exists())
                    self.assertFalse(list(self.cwd.glob("rzui-*")))

    def test_supervision(self):
        directory = self.install_probe()
        case = self.cwd / "fault.rzui"
        self.env["RINZU_RZUI_DEVELOPMENT"] = "1"
        for mode, fault in (
            ("check", "W"),
            ("check", "M"),
            ("run", "W"),
            *(("run", c) for c in "SHMENAB"),
        ):
            with self.subTest(mode=mode, fault=fault):
                self.env["RINZU_RZUI_TOOL"] = str(directory / "rzui")
                case.write_text(fault)
                if mode == "check" or fault == "W":
                    start = time.monotonic()
                    result = self.invoke(mode, case)
                    duration = time.monotonic() - start
                    self.assertEqual(result.returncode, 1, result.stderr)
                    err = result.stderr
                else:
                    with self.launch(case) as peer:
                        start = time.monotonic()
                        peer.open(panel=True)
                        _, err = peer.finish(1)
                        duration = time.monotonic() - start
                        self.assertEqual(os.read(peer.reader, 1), b"")
                print(mode, fault, round(duration * 1000, 2), "ms", flush=True)
                marker = f"fixture {fault} ".encode()
                self.assertIn(marker, err)
                pid = int(err.split(marker)[1].split()[0])
                with self.assertRaises(ProcessLookupError):
                    os.kill(pid, 0)
                if fault in "WSH":
                    deadline = 5 if fault == "W" else 2
                    self.assertIn(b"deadline exceeded", err)
                    self.assertGreaterEqual(duration, deadline)
                    elapsed = duration
                    if fault == "W":
                        # The CLI can be cold. The 5 s deadline applies to the
                        # child, so also bound the interval since its entry.
                        entered = int(err.split(marker)[1].split()[1])
                        elapsed = (
                            time.clock_gettime_ns(time.CLOCK_UPTIME_RAW) - entered
                        ) / 1e9
                        print(
                            "since worker start",
                            round(elapsed * 1000, 2),
                            "ms",
                            flush=True,
                        )
                    self.assertLess(elapsed, deadline + 0.25)
                elif fault == "M":
                    self.assertIn(b"memory limit", err)
                    self.assertLess(duration, 2)
                elif fault in "NA":
                    self.assertIn(b"trailing script data", err)
                elif fault == "B":
                    self.assertIn(b"invalid drawing packet", err)
                self.assertFalse(list(self.cwd.glob("rzui-*")))
                self.env["RINZU_RZUI_TOOL"] = str(self.cli)
                self.hello()

    def test_idle_limit(self):
        self.env["RINZU_RZUI_TOOL"] = str(self.install_probe() / "rzui")
        case = self.cwd / "idle.rzui"
        case.write_text("J")
        with self.launch(case) as peer:
            peer.open(panel=True)
            self.assertEqual(peer.text_frame(), "")
            start = time.monotonic()
            peer.result()
            _, err = peer.finish(1)
            elapsed = time.monotonic() - start
            self.assertIn(b"memory limit exceeded", err)
            pid = int(err.split(b"fixture J ")[1].split()[0])
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)
            self.assertEqual(os.read(peer.reader, 1), b"")
            self.assertLess(elapsed, 2)
            print("IDLE", round(elapsed * 1000, 3), "ms", peer.id, flush=True)
        self.env["RINZU_RZUI_TOOL"] = str(self.cli)
        self.hello()

    def test_cpu_pacing(self):
        self.env["RINZU_RZUI_TOOL"] = str(self.install_probe() / "rzui")
        case = self.cwd / "cpu.rzui"
        case.write_text("C")
        target = 120000 if os.environ.get("RZUI_TEST_CPU_LIMIT") == "1" else 1600
        with self.launch(case) as peer:
            peer.open(panel=True)
            log = next(self.cwd.glob("rzui-*/diagnostics"))
            start = time.monotonic()
            while True:
                self.assertLess(time.monotonic() - start, 240)
                self.assertEqual(peer.text_frame(), "")
                report = log.read_bytes()
                last = int(report.rsplit(b"cpu ", 1)[1].split()[0])
                if last >= target:
                    break
                peer.result()
            elapsed = time.monotonic() - start
            self.assertGreaterEqual(elapsed, target / 800 - 0.1)
            self.assertIsNone(peer.child.poll())
            peer.result()
            peer.key(53)
            peer.finish()
            pid = int(report.split(b"fixture C ")[1].split()[0])
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)
            print(
                "CPU", last, "ms", peer.id, "frames", round(elapsed, 3), "s", flush=True
            )
        self.env["RINZU_RZUI_TOOL"] = str(self.cli)
        self.hello()

    def test_cancel(self):
        self.env["RINZU_RZUI_TOOL"] = str(self.install_probe() / "rzui")
        case = self.cwd / "fault.rzui"
        for fault in ("S", "H", "x"):
            case.write_text(fault)
            with self.subTest(fault=fault), self.launch(case) as peer:
                peer.open(panel=True)
                if fault == "x":
                    self.assertEqual(peer.text_frame(), "")
                    peer.result()
                peer.quiet(0.1)
                log = next(self.cwd.glob("rzui-*/diagnostics")).read_text()
                pid = int(log.split(f"fixture {fault} ")[1].split()[0])
                start = time.monotonic()
                peer.key(53)
                peer.finish()
                with self.assertRaises(ProcessLookupError):
                    os.kill(pid, 0)
                elapsed = time.monotonic() - start
                print("CANCEL", fault, round(elapsed * 1000, 3), "ms", flush=True)
                self.assertLess(elapsed, 0.25)
                self.assertEqual(os.read(peer.reader, 1), b"")
                self.assertFalse(list(self.cwd.glob("rzui-*")))
        self.env["RINZU_RZUI_TOOL"] = str(self.cli)
        self.hello()

    def test_pending_input(self):
        for count in (255, 256, 257):
            with (
                self.subTest(count=count),
                self.launch(EXAMPLES / "hello.rzui") as peer,
            ):
                peer.open(panel=True)
                peer.text_frame()
                # Withhold the ABI Result until all keys have arrived.
                for i in range(0, count, 32):
                    peer.keys(*([0] * min(32, count - i)))
                if count > 256:
                    _, err = peer.finish(1)
                    self.assertIn(b"excessive pending", err)
                else:
                    peer.quiet(0.1)
                    peer.result()
                    for i in range(0, count, 64):
                        self.assertEqual(peer.text_frame(), "Hello, 世界")
                        peer.result()
                    peer.key(53)
                    peer.finish()

    test_input_interrupt = ScriptInput.test_input_interrupt


if __name__ == "__main__":
    unittest.main()
