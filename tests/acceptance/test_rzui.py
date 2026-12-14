"""Run the app's own CLI, with no development compiler or working checkout on PATH."""

from concurrent.futures import ThreadPoolExecutor
import fcntl
import json
import os
import re
from pathlib import Path
import shutil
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
        orbit = doc.split("```rinzu\n", 1)[1].split("```", 1)[0]
        self.assertEqual(hello, (ROOT / "examples/rzui/hello.rzui").read_text())
        self.assertEqual(orbit, (ROOT / "examples/rzui/orbit.rzui").read_text())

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

    def invoke(self, *args, **kwargs):
        return subprocess.run(
            [self.cli, *args],
            cwd=self.cwd,
            env=self.env,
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
            for name in ("rzui", "rinzu-script", "rinzu-declarations"):
                self.assertTrue(
                    (self.cli.parent / name).samefile(
                        ASSETS / "cell-ui/rzui-tools" / name
                    )
                )
            self.assertFalse((ASSETS / "cell-ui/rzui.tar").exists())
            self.assertFalse(
                (self.root / "Library/Caches/dev.rinzu.terminal.rzui-v1").exists()
            )
            path.write_text(f'fn draw(c: rzui.Canvas) {{ c.text(0,0,"{label}",0); }}')
            with self.launch("run", path) as peer:
                peer.open(panel=True)
                self.assertEqual(peer.text_frame(), label)
                peer.result()
                peer.key(53)
                peer.finish()
            self.assertFalse(list(self.root.glob("rzui-*")))
        self.assertEqual(fixed[0], fixed[1])
        self.assertFalse(list(fixed[0].parent.rglob("entry")))

    def test_trusted(self):
        inputs = self.root / "入力 files"
        inputs.mkdir()
        for name in ("hello", "table", "ripples"):
            path = inputs / f"{name} 例.rinzu"
            path.write_bytes(
                (
                    ASSETS.parent / "examples/cell-ui" / name / "src/main.rinzu"
                ).read_bytes()
            )
            path.chmod(0o400)
        inputs.chmod(0o500)
        self.addCleanup(inputs.chmod, 0o700)
        for name, mode, action in (
            ("hello", "first", "build"),
            ("table", "verified", "build"),
            ("ripples", "verified", "build"),
            ("ripples", "verified", "hit"),
            ("ripples", "private", "build"),
        ):
            if mode == "private":
                self.env["RINZU_RZUI_FRESH"] = "1"
            path = inputs / f"{name} 例.rinzu"
            original = path.read_bytes()
            with self.launch("run", "--trusted", path) as peer:
                panel = name == "ripples"
                peer.open(panel, cells=32)
                peer.frame(dimensions=(48, 96))
                peer.result()
                peer.key(53)
                stdout, stderr = peer.finish()
                self.assertEqual((stdout, stderr), (b"", b""))
            self.assertEqual(path.read_bytes(), original)
            marks = dict(line.split() for line in self.trace.read_text().splitlines())
            print(name, marks, flush=True)
            self.assertEqual((marks["toolchain"], marks["compiler"]), (mode, action))
        self.assertEqual(len(list(inputs.iterdir())), 3)

    def test_parallel(self):
        path = ASSETS.parent / "examples/cell-ui/hello/src/main.rinzu"
        original = path.read_bytes()
        directories = [self.broker, broker_directory(self)]

        def launch(directory):
            env = dict(self.env, RINZU_RZUI_TRACE=str(directory / "trace"))
            with command(
                self,
                [self.cli, "run", "--trusted", path],
                directory=directory,
                env=env,
                cwd=self.cwd,
                timeout=120,
            ) as peer:
                peer.open()
                self.assertTrue(peer.frame())
                peer.result()
                peer.key(53)
                peer.finish()

        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(launch, directories))
        self.assertEqual(path.read_bytes(), original)

    def test_explicit_only(self):
        bad = self.root / "syntax.rinzu"
        bad.write_text("fn main( {")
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
        self.assertIn(b":1:", result.stderr)

    def test_diagnostics(self):
        report = self.invoke("capabilities", "--json")
        self.assertFalse(json.loads(report.stdout)["script"]["run"])
        self.assertNotEqual(self.invoke("run", "-", input=b"fn main(){}").returncode, 0)
        for text, code in [
            ("fn draw(bad:Int) {}", "RZUI03"),
            ("fn main() {}", "RZUI01"),
            ("class rzuiState {value:Int}", "RZUI01"),
            ("import rinzu.io;", "RZUI01"),
            ('native { fn pid() -> CInt symbol "getpid"; }', "RZUI01"),
            ("// rzui: 0\nfn draw(canvas:rzui.Canvas){}", "RZUI05"),
            ("fn draw(canvas:rzui.Canvas) {\n    missing();\n}", "-:2:5:"),
            ("fn draw(canvas:rzui.Canvas) {\n    let = ;\n}", "-:2:"),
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
            source = (ROOT / f"examples/rzui/{name}.rzui").read_bytes()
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
            self.assertIn("compiler jit", self.trace.read_text())
            self.assertFalse((self.broker / "toolchain").exists())

    def test_script_edits(self):
        # A new body on every invocation must never need a build, even
        # with application caching disabled and no compiler archive.
        self.env.update(RINZU_RZUI_DEVELOPMENT="1", RINZU_RZUI_FRESH="1")
        tool = self.root / "isolated/tool.sh"
        tool.parent.mkdir()
        for filename in ("tool.sh", "parse.sb", "drawing.sb"):
            shutil.copyfile(ASSETS / "cell-ui" / filename, tool.parent / filename)
        self.env["RINZU_CELL_UI_TOOL"] = str(tool)
        path = self.root / "fresh.rzui"
        pack = self.cli.parent / "rinzu-script.resources/jit-functions.bin"
        original = pack.read_bytes()
        self.assertTrue(original)
        for letter in ("X", "Y", "Z"):
            path.write_text(
                f'fn draw(canvas:rzui.Canvas){{canvas.text(0,0,"{letter}",0xffffff);}}'
            )
            started = time.monotonic()
            with self.launch("run", path) as peer:
                peer.open(panel=True)
                self.assertTrue(peer.frame(pixels=False).endswith(letter.encode()))
                elapsed = (time.monotonic() - started) * 1000
                peer.result()
                peer.key(53)
                peer.finish()
            marks = dict(line.split() for line in self.trace.read_text().splitlines())
            self.assertEqual(
                (marks["toolchain"], marks["compiler"]), ("embedded", "jit")
            )
            self.assertFalse((self.broker / "toolchain").exists())
            self.assertEqual(pack.read_bytes(), original)
            print("edit", letter, "first_frame_ms", round(elapsed, 1), flush=True)
        path.write_text("fn draw(canvas:rzui.Canvas){\n    missing();\n}")
        result = self.invoke("run", path)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(f"{path}:2:5:".encode(), result.stderr)

    def test_broken_runtime(self):
        self.env.update(RINZU_RZUI_DEVELOPMENT="1")
        root = self.cli.parent / "rinzu-script.resources"
        manifest = root / "source-packages/manifest.json"
        image = root / "jit-runtime.dylib"
        for target in (manifest, image):
            original = target.read_bytes()
            target.write_bytes(b"broken")
            for verb in ("check", "run"):
                result = self.invoke(verb, ASSETS / "rzui/hello.rzui")
                self.assertNotEqual(result.returncode, 0)
                self.assertTrue(result.stderr)
                self.assertFalse((self.broker / "toolchain").exists())
            target.write_bytes(original)

        # Checking source is independent of the optional machine code.
        pack = root / "jit-functions.bin"
        code = bytearray(pack.read_bytes())
        code[0] ^= 1
        pack.write_bytes(code)
        script = ASSETS / "rzui/hello.rzui"
        self.assertEqual(self.invoke("check", script).returncode, 0)
        rejected = self.invoke("run", script)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn(b"invalid prepared script functions", rejected.stderr)

    def test_simulations(self):
        self.env["RINZU_RZUI_DEVELOPMENT"] = "1"
        vm = os.environ.get("RZUI_VM")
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
                (entry,) = self.root.glob("rzui-*/entry")
                source = self.root / "replay"
                shutil.copyfile(entry, source)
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
                            self.cli.parent / "rinzu-script",
                            ASSETS / "cell-ui/drawing.sb",
                            source,
                            expected=reference,
                        )
                        if reference is None:
                            reference = frames
                        if vm and name == "flock":
                            replay(
                                self,
                                case,
                                Path(vm),
                                ROOT / "commands/rzui/compat/vm.sb",
                                ROOT / f"examples/rzui-vm/{name}.rzui",
                                vm=True,
                                expected=reference,
                            )

    def test_cache_inputs(self):
        # Stage isolated, synthetic resources, with concurrent publishers.
        sdk = self.root / "assets/cell-ui"
        sdk.mkdir(parents=True)
        tool = sdk / "tool.sh"
        shutil.copyfile(ASSETS / "cell-ui/tool.sh", tool)
        for name in ("toolchain.sha256", "rzui.sha256"):
            (sdk / name).write_text(name)
        address = self.broker / "attach"
        with socket.socket(socket.AF_UNIX) as sock:
            sock.bind(str(address))
            env = dict(self.env, RINZU_UI_SOCKET=str(address))
            work = self.root / "fixture"
            work.mkdir(mode=0o700)
            for name in (
                "src",
                "cell-ui",
                "rzui-drawing",
                "scene.resources",
                "scene.source-packages",
            ):
                (work / name).mkdir()
            for name in (
                "src/main.rinzu",
                "cell-ui/sdk",
                "rzui-drawing/sdk",
                "rinzu.toml",
                "scene",
            ):
                (work / name).write_text(name)
            (work / "scene").chmod(0o700)

            def call(action):
                subprocess.run(
                    ["/bin/sh", tool, "cache-rzui", action, "trusted-v1"],
                    cwd=work,
                    env=env,
                    check=True,
                )

            def lookup():
                (work / "cached").write_text("")
                call("lookup")
                return (work / "cached").read_text()

            self.assertFalse(lookup())
            with ThreadPoolExecutor(max_workers=2) as pool:
                list(pool.map(call, ["publish", "publish"]))
            hit = lookup()
            self.assertTrue(hit)
            for item in [
                work / "src/main.rinzu",
                work / "cell-ui/sdk",
                work / "rzui-drawing/sdk",
                sdk / "rzui.sha256",
                sdk / "toolchain.sha256",
            ]:
                original = item.read_bytes()
                item.write_bytes(original + b"revision")
                self.assertFalse(lookup(), item)
                item.write_bytes(original)
                self.assertEqual(lookup(), hit)
            Path(hit).write_bytes(b"broken")
            self.assertFalse(lookup())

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
        scene = self.cli.parent / "rinzu-script"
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
                    (self.cli.parent / "rinzu-script.resources/case").write_text(case)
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
        path = self.root / "hello.rinzu"
        path.write_text("fn main() {}")
        with subprocess.Popen(
            [self.cli, "run", "--trusted", path],
            env=self.env,
            cwd=self.cwd,
            stderr=subprocess.PIPE,
        ) as child:
            deadline = time.monotonic() + 10
            while (
                not list(self.root.glob("rzui-*/src"))
                and child.poll() is None
                and time.monotonic() < deadline
            ):
                time.sleep(0.005)
            child.send_signal(signal.SIGINT)
            child.communicate(timeout=5)
            self.assertNotEqual(child.returncode, 0)


if __name__ == "__main__":
    unittest.main()
