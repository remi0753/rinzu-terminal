"""Run the app's own CLI, with no development compiler or working checkout on PATH."""

from concurrent.futures import ThreadPoolExecutor
import fcntl
import json
import os
import re
from pathlib import Path
import signal
import socket
import subprocess
import tempfile
import time
import unittest

from cell_broker import ROOT, command
from rzui_replay import replay
from test_cell_tool import broker_directory
from test_rzui_dev import ScriptInput

ASSETS = Path(
    os.environ.get(
        "RZUI_TEST_ASSETS",
        ROOT / "build/Rinzu Terminal.app/Contents/Resources/app/assets",
    )
)


class Sources(unittest.TestCase):
    @unittest.skipUnless(
        (ROOT / "docs/rzui-script.md").is_file(), "optional local design document"
    )
    def test_design_examples(self):
        doc = (ROOT / "docs/rzui-script.md").read_text()
        hello = doc.split("<<'RZUI'\n", 1)[1].split("\nRZUI\n", 1)[0] + "\n"
        orbit = doc.split("```rzui\n", 1)[1].split("```", 1)[0]
        self.assertEqual(hello, (ROOT / "examples/rzui-vm/hello.rzui").read_text())
        self.assertEqual(orbit, (ROOT / "examples/rzui-vm/orbit.rzui").read_text())

    def test_readme_links(self):
        for path in (ROOT / "README.md", ROOT / "examples/cell-ui/README.md"):
            for link in re.findall(r"\]\(([^)]+)\)", path.read_text()):
                if "://" in link:
                    continue
                file, _, anchor = link.partition("#")
                target = (path.parent / file) if file else path
                with self.subTest(readme=path, link=link):
                    self.assertTrue(target.exists(), link)
                    if anchor:
                        headings = re.findall(r"^#+ (.+)$", target.read_text(), re.M)
                        self.assertIn(
                            anchor,
                            [heading.lower().replace(" ", "-") for heading in headings],
                        )


class Packaged(ScriptInput, unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cwd = self.root / "empty"
        self.cwd.mkdir()
        self.broker = broker_directory(self)
        tool = ASSETS / "cell-ui/tool.sh"
        self.trace = self.root / "trace"
        self.env = dict(
            HOME=str(self.root),
            TMPDIR=str(self.root),
            LC_ALL="en_US.UTF-8",
            PATH="/usr/bin:/bin:/usr/sbin:/sbin",
            RINZU_CELL_UI_TOOL=str(tool),
            RINZU_RZUI_TRACE=str(self.trace),
        )
        self.install(self.broker)

    def install(self, broker, *options):
        address = broker / "attach"
        start = time.monotonic()
        with socket.socket(socket.AF_UNIX) as listener:
            listener.bind(str(address))
            subprocess.run(
                [
                    "/bin/sh",
                    self.env["RINZU_CELL_UI_TOOL"],
                    "install-rzui",
                    address,
                    *options,
                ],
                check=True,
                env=self.env,
            )
        address.unlink()
        self.broker = broker
        self.cli = broker / "bin/rzui"
        self.env["RINZU_RZUI_TOOL"] = str(self.cli)
        self.assertTrue(os.access(self.cli, os.X_OK))
        self.assertFalse((self.broker / "toolchain").exists())
        print("install_ms", round((time.monotonic() - start) * 1000, 2), flush=True)

    def tearDown(self):
        self.assertEqual(list(self.cwd.iterdir()), [])
        self.assertEqual(list(self.root.glob("rzui-*")), [])

    def invoke(self, *args, trace=None, **kwargs):
        env = self.env if trace is None else dict(self.env, RINZU_RZUI_TRACE=str(trace))
        return subprocess.run(
            [self.cli, *args],
            cwd=self.cwd,
            env=env,
            capture_output=True,
            timeout=120,
            **kwargs,
        )

    def launch(self, *args, **options):
        return command(
            self,
            [self.cli, *args],
            directory=self.broker,
            env=self.env,
            cwd=self.cwd,
            **options,
            timeout=120,
        )

    def test_reopen_with_fixed_tools(self):
        self.env["RINZU_RZUI_DEVELOPMENT"] = "1"
        path = self.root / "example.rzui"
        fixed = []
        for label in ("X", "Y"):
            self.install(broker_directory(self), "--reuse")
            self.assertTrue(self.cli.is_symlink())
            fixed.append(self.cli.resolve())
            for name in ("rzui", "rzui-vm"):
                self.assertTrue(
                    (self.cli.parent / name).samefile(
                        ASSETS / "cell-ui/rzui-tools" / name
                    )
                )
            self.assertFalse((ASSETS / "cell-ui/rzui.tar").exists())
            self.assertFalse(
                (self.root / "Library/Caches/dev.rinzu.terminal.rzui-v1").exists()
            )
            path.write_text(f'rzui 2; on draw() {{ text(0,0,"{label}",#ffffff); }}')
            with self.launch("run", path) as peer:
                peer.open(panel=True)
                self.assertEqual(peer.text_frame(), label)
                peer.result()
                peer.key(53)
                peer.finish()
            self.assertFalse(list(self.root.glob("rzui-*")))
        self.assertEqual(fixed[0], fixed[1])
        self.assertFalse(list(fixed[0].parent.rglob("entry")))

    def test_retired_modes(self):
        bad = self.root / "syntax.rinzu"
        bad.write_text("fn main() {}")
        for args in (
            ("run", bad),
            ("check", "--trusted", bad),
            ("run", "--trusted", "-"),
            ("run", "--trusted", bad),
        ):
            result = self.invoke(*args)
            self.assertNotEqual(result.returncode, 0)
            self.assertTrue(result.stderr)
            self.assertNotIn(b"RINZU_REPORT", result.stderr)
            if args[:2] == ("run", "--trusted"):
                self.assertIn(b"--trusted removed", result.stderr)
            self.assertFalse((self.broker / "attach").exists())

    def test_parallel(self):
        self.env["RINZU_RZUI_DEVELOPMENT"] = "1"
        paths = [self.root / f"入力 {letter}.rzui" for letter in ("甲", "乙")]
        originals = {}
        for path in paths:
            originals[path] = (
                f'rzui 2; on draw() {{text(0,0,"{path.stem}",#ffffff);}}'.encode()
            )
            path.write_bytes(originals[path])
        # Each invocation atomically installs its own timing record.
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(
                pool.map(
                    lambda path: self.invoke(
                        "check", path, trace=path.with_suffix(".trace")
                    ),
                    paths,
                )
            )
        for path, result in zip(paths, results):
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(path.read_bytes(), originals[path])
            self.assertIn("worker vm", path.with_suffix(".trace").read_text())
        self.assertFalse(self.trace.exists())

    def test_diagnostics(self):
        report = self.invoke("capabilities", "--json")
        self.assertFalse(json.loads(report.stdout)["script"]["run"])
        self.assertNotEqual(self.invoke("run", "-", input=b"fn main(){}").returncode, 0)
        for text, code in [
            ("fn draw(bad:Int) {}", "RZV01"),
            ("fn main() {}", "RZV01"),
            ("// rzui: 0\nfn draw(canvas:rzui.Canvas){}", "RZV02"),
            ("rzui 2; on draw() {\n    missing();\n}", "-:2:5:"),
            ("rzui 2; on draw() {\n    let = ;\n}", "-:2:9:"),
            ("x" * 262145, "256 KiB"),
        ]:
            with self.subTest(code=code):
                result = self.invoke("check", "-", input=text.encode())
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(code.encode(), result.stderr)
        self.assertNotEqual(
            self.invoke("run", "--trusted", ASSETS / "rzui/hello.rzui").returncode, 0
        )

    def test_documented_scripts(self):
        self.env["RINZU_RZUI_DEVELOPMENT"] = "1"
        for name in ("hello", "orbit"):
            source = (ROOT / f"examples/rzui-vm/{name}.rzui").read_bytes()
            path = ASSETS / f"rzui/{name}.rzui"
            self.assertEqual(path.read_bytes(), source)
            for arg in ("-", path):
                with (
                    self.subTest(name=name, stdin=arg == "-"),
                    tempfile.TemporaryFile() as stream,
                ):
                    result = self.invoke(
                        "check", arg, input=source if arg == "-" else None
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    if arg == "-":
                        stream.write(source)
                        stream.seek(0)
                    with self.launch("run", arg, stdin=stream) as peer:
                        peer.open(panel=True)
                        first = peer.frame(pixels=name == "orbit")
                        peer.result()
                        if name == "hello":
                            self.assertIn("世".encode(), first)
                            peer.quiet()
                            peer.resize(40, 20)
                            self.assertEqual(first, peer.frame(pixels=False))
                            peer.result()
                            peer.quiet()
                        else:
                            peer.send(7, peer.id, 8, 0, 0, 4, 8)
                            peer.send(7, peer.id, 9, 0, 0, 4, 8)
                            for _ in range(3):
                                frame = peer.frame()
                                peer.result()
                            self.assertNotEqual(first, frame)
                        peer.key(53)
                        peer.finish()

        # A late rejection of a cancelled frame must not reject the next one.
        with self.launch("run", ASSETS / "rzui/hello.rzui") as peer:
            peer.open(panel=True)
            peer.frame(pixels=False)
            peer.resize(32, 12)
            peer.quiet()
            peer.result(rejected=True)
            peer.frame(pixels=False)
            peer.result(rejected=True)
            _, err = peer.finish(1)
            self.assertIn(b"rejected", err)
            self.assertIn("worker vm", self.trace.read_text())
            self.assertFalse((self.broker / "toolchain").exists())

    def test_script_edits(self):
        self.env["RINZU_RZUI_DEVELOPMENT"] = "1"
        scene = self.cli.parent / "rzui-vm"
        original = scene.read_bytes()
        source = self.root / "input.rzui"
        for value in ("A", "界", "B"):
            source.write_text(f'rzui 2; on draw() {{ text(0,0,"{value}",#ffffff); }}')
            with self.launch("run", source) as peer:
                peer.open(panel=True)
                self.assertEqual(peer.text_frame(), value)
                peer.result()
                peer.key(53)
                peer.finish()
            self.assertIn("worker vm", self.trace.read_text())
            self.assertTrue(scene.read_bytes() == original)
            self.assertFalse(list(self.root.glob("rzui-*")))

    def test_broken_runtime(self):
        self.env["RINZU_RZUI_DEVELOPMENT"] = "1"
        for name in ("vm.sb", "rzui-vm"):
            victim = self.cli.parent / name
            self.assertFalse(victim.is_symlink())
            backup = victim.rename(self.root / name)
            try:
                for verb in ("check", "run"):
                    result = self.invoke(verb, ASSETS / "rzui/hello.rzui")
                    self.assertNotEqual(result.returncode, 0)
                    self.assertTrue(result.stderr)
                    self.assertFalse((self.broker / "toolchain").exists())
            finally:
                backup.rename(victim)
        self.assertEqual(self.invoke("check", ASSETS / "rzui/hello.rzui").returncode, 0)

    def test_simulations(self):
        self.env["RINZU_RZUI_DEVELOPMENT"] = "1"
        for name in ("flock", "fluid"):
            path = ASSETS / f"rzui/{name}.rzui"
            started = time.monotonic()
            with self.launch("run", path) as peer:
                peer.open(panel=True)
                peer.frame()
                print(
                    name,
                    "first_frame_ms",
                    round((time.monotonic() - started) * 1000, 1),
                    flush=True,
                )
                # All keys arrive before the previous Result.
                peer.keys(49, 49, 49)
                peer.result()
                paused = peer.frame()
                peer.result()
                peer.quiet()
                peer.send(11, 2, 1, 1, 1048576, 3)
                peer.quiet()
                peer.generation = 2
                peer.resize(36, 36)
                self.assertEqual(peer.frame(), paused)
                peer.result()
                peer.key(49)
                peer.frame()
                peer.result()
                peer.key(53)
                peer.finish()
            self.assertFalse((self.broker / "toolchain").exists())
            self.assertFalse(list(self.broker.glob("drawing-*/scene")))
            cases = ("fluid", "fluid-edges") if name == "fluid" else ("flock",)
            for case in cases:
                reference = None
                for trial in range(2):
                    with self.subTest(case=case, trial=trial + 1):
                        frames = replay(
                            self,
                            case,
                            self.cli.parent / "rzui-vm",
                            self.cli.parent / "vm.sb",
                            path,
                            expected=reference,
                        )
                        if reference is None:
                            reference = frames
                if case == "fluid":
                    # A late frame followed by an early frame still earns two
                    # steps. A full three-tick interval adds only one more.
                    replay(
                        self,
                        case,
                        self.cli.parent / "rzui-vm",
                        self.cli.parent / "vm.sb",
                        path,
                        intervals=(30000, 6000, 50000),
                        expected=reference,
                    )

    def test_worker_failures(self):
        self.env.update(RINZU_RZUI_DEVELOPMENT="1", RZUI_TEST_SECRET="synthetic")
        path = ASSETS / "rzui/hello.rzui"
        with self.launch("run", path) as peer:
            peer.open(panel=True)
            peer.frame(pixels=False)
            peer.result()
            peer.key(53)
            peer.finish()
        # Install a deliberately faulty peer *only* in the disposable broker.
        scene = self.cli.parent / "rzui-vm"
        self.assertFalse(scene.is_symlink())
        scene.unlink()
        path = self.root / "fault.rzui"
        subprocess.run(
            [
                "/usr/bin/cc",
                "-Wall",
                "-Werror",
                ROOT / "tests/acceptance/rzui-isolation/probe.c",
                "-o",
                scene,
            ],
            check=True,
        )
        with tempfile.TemporaryFile() as secret:
            fd = fcntl.fcntl(secret, fcntl.F_DUPFD, 100)
            self.addCleanup(os.close, fd)
            self.assertEqual(fd, 100)
            for case in "PTGVLBESHMIKD":
                with self.subTest(case=case):
                    path.write_text(case)
                    with self.launch("run", path, pass_fds=(fd,)) as peer:
                        peer.open(panel=True, limit=19 if case == "I" else 1048576)
                        start = time.monotonic()
                        stdout, stderr = peer.finish(1)
                        self.assertLess(time.monotonic() - start, 4)
                        self.assertEqual(stdout, b"")
                        self.assertIn(f"fixture {case} ".encode(), stderr, stderr)
                        if case == "I":
                            self.assertIn(b"requires 20 bytes, limit 19", stderr)
                        pid = int(
                            stderr.split(f"fixture {case} ".encode())[1].split()[0]
                        )
                        with self.assertRaises(ProcessLookupError):
                            os.kill(pid, 0)
                        self.assertEqual(os.read(peer.reader, 1), b"")
                    self.assertEqual(list(self.root.glob("rzui-*")), [])

    def test_interrupt(self):
        self.env["RINZU_RZUI_DEVELOPMENT"] = "1"
        with self.launch("run", ASSETS / "rzui/orbit.rzui") as peer:
            peer.open(panel=True)
            peer.frame()
            peer.child.send_signal(signal.SIGINT)
            _, err = peer.finish(1)
            self.assertIn(b"interrupt", err.lower())


if __name__ == "__main__":
    unittest.main()
