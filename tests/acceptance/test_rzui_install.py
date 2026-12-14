"""Test offline installation and isolated script execution in a clean home."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import unittest

from cell_broker import ROOT, command
from test_cell_tool import broker_directory
from test_rzui_distribution import APP, SAMPLES, CLIENTS, contents

# The host can use a local Unix socket. Remote connections, the build checkout
# and developer tools are outside this deployment test's runtime environment.
OFFLINE = """(version 1)
(allow default)
(deny network-outbound (remote ip))
(deny file-read* (subpath (param "CHECKOUT")) (subpath (param "BUILD")))
(deny process-exec (literal "/usr/bin/cc") (literal "/usr/bin/clang")
 (literal "/usr/bin/xcrun") (literal "/usr/bin/curl") (literal "/usr/bin/git"))
"""


@unittest.skipUnless(APP.is_dir(), "set RZUI_APP_VM to a signed app")
class Installed(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name).resolve()
        self.home = self.work / "新しい HOME"
        self.home.mkdir(mode=0o700)
        self.stage = self.work / "移動した アプリ"
        self.stage.mkdir(mode=0o700)
        self.app = self.stage / APP.name
        shutil.copytree(APP, self.app, symlinks=True)
        self.sdk = self.app / "Contents/Resources/app/assets/cell-ui"
        self.tool = self.sdk / "tool.sh"
        self.env = {
            "PATH": "/usr/bin:/bin",
            "HOME": str(self.home),
            "TMPDIR": str(self.home),
            "RINZU_CELL_UI_TOOL": str(self.tool),
        }
        self.prefix = [
            "/usr/bin/sandbox-exec",
            "-D",
            f"CHECKOUT={ROOT.resolve()}",
            "-D",
            f"BUILD={APP}",
            "-p",
            OFFLINE,
        ]
        self.broker = broker_directory(self)
        self.cli = self.broker / "bin/rzui"
        self.env["RINZU_RZUI_TOOL"] = str(self.cli)

    def invocation(self, args):
        # macOS denies sandbox_apply from a sandboxed parent. The real CLI
        # starts its own deny-by-default worker for check and run. Exercise
        # its fail-closed path separately, never substituting a weaker policy.
        if args[0] == self.cli and args[1] in ("check", "run"):
            return args
        return [*self.prefix, *args]

    def call(self, *args, ok=True, **kw):
        result = subprocess.run(
            self.invocation(args),
            env=self.env,
            cwd=self.home,
            capture_output=True,
            timeout=15,
            **kw,
        )
        self.assertEqual(result.returncode == 0, ok, (args, result.stderr[:600]))
        return result.stdout if ok else result.stderr

    def install(self, broker, ok=True):
        address = broker / "attach"
        with socket.socket(socket.AF_UNIX) as listener:
            listener.bind(str(address))
            try:
                self.call(
                    "/bin/sh", self.tool, "install-rzui", address, "--reuse", ok=ok
                )
            finally:
                address.unlink()
        if ok:
            return (broker / "bin/rzui").resolve(strict=True)
        self.assertFalse((broker / "bin/rzui").exists())

    def play(
        self,
        args,
        *,
        panel=False,
        cells=56,
        pixels=False,
        size=(180, 180),
        layered=False,
    ):
        with command(
            self,
            self.invocation(args),
            cwd=self.home,
            directory=self.broker,
            env=self.env,
            timeout=12,
        ) as peer:
            peer.open(panel=panel, cells=cells, flags=5 if layered else 1)
            if layered:
                data, labels = peer.layers(size)
                self.assertEqual(labels[0, 2][-1], "軌")
            else:
                data = peer.frame(pixels=pixels, dimensions=size)
            self.assertTrue(data)
            peer.result()
            peer.key(53)
            peer.finish()
            return data

    def test_offline(self):
        self.call("/bin/cat", ROOT / "README.md", ok=False)
        self.call("/bin/cat", APP / "Contents/Info.plist", ok=False)
        self.assertTrue(
            self.install(self.broker).samefile(self.sdk / "rzui-tools/rzui")
        )
        capabilities = json.loads(self.call(self.cli, "capabilities", "--json"))
        self.assertEqual(capabilities["script"], {"run": False, "version": 2})
        self.assertEqual(capabilities["limits"]["startupMs"], 5000)
        project = self.home / "自分の 作品"
        self.call("/bin/sh", self.tool, "init", project)
        self.assertEqual(contents(project).keys(), {"main.rzui"})
        scene = project / "main.rzui"
        blocked = subprocess.run(
            [*self.prefix, self.cli, "check", scene],
            env=self.env,
            cwd=self.home,
            timeout=10,
            capture_output=True,
        )
        self.assertNotEqual(blocked.returncode, 0)
        denied = blocked.stderr
        self.assertIn(b"sandbox", denied)
        self.call(self.cli, "check", scene)
        self.call(self.cli, "check", "-", input=scene.read_bytes())
        self.assertIn(
            b"script.run unavailable", self.call(self.cli, "run", scene, ok=False)
        )
        self.assertIn(
            b"--trusted removed",
            self.call(self.cli, "run", "--trusted", "absent.rinzu", ok=False),
        )
        self.assertIn(
            b"tool.sh run removed",
            self.call("/bin/sh", self.tool, "run", "absent", ok=False),
        )
        self.assertIn(
            b"expected a .rzui", self.call(self.cli, "check", "absent.rinzu", ok=False)
        )
        self.env["RINZU_RZUI_DEVELOPMENT"] = "1"
        for value, code in [
            (b"fn draw() {}", b"RZV01"),
            (b"// rzui: 1\n", b"RZV01"),
            (b"rzui 3;", b"RZV02"),
        ]:
            for verb in ("check", "run"):
                self.assertIn(
                    code, self.call(self.cli, verb, "-", input=value, ok=False)
                )
        for name in SAMPLES:
            with self.subTest(name=name):
                script = self.sdk.parent / f"rzui/{name}.rzui"
                self.call(self.cli, "check", script)
                self.play(
                    [self.cli, "run", script],
                    panel=True,
                    pixels=name != "hello",
                    layered=name == "layers",
                )
        for name in CLIENTS:
            with self.subTest(name=name):
                cells = {"panel": 24, "ripples": 32, "flock": 56, "fluid": 56}.get(name)
                self.play(
                    ["/bin/sh", self.tool, "example", name],
                    panel=bool(cells),
                    cells=cells or 56,
                    pixels=name in ("ripples", "flock", "fluid"),
                    size=(48, 96) if name == "ripples" else (180, 180),
                )
        self.assertFalse(list(self.home.glob("rzui-*")))
        self.assertFalse(list(self.home.glob("rinzu-cell-ui.*")))
        subprocess.run(["rinzu", "bundle-verify", self.app], check=True)

    def test_prebuilt_abi(self):
        # Build the client once, independently, with an @executable_path rpath.
        supplied = os.environ.get("RZUI_TEST_CLIENT")
        binary = self.work / "client"
        if supplied:
            shutil.copy2(supplied, binary)
        else:
            subprocess.run(
                [
                    "/usr/bin/cc",
                    "-I",
                    self.sdk / "include",
                    ROOT / "examples/cell-ui/hello.c",
                    self.sdk / "librzui.1.dylib",
                    "-Wl,-rpath,@executable_path",
                    "-o",
                    binary,
                ],
                check=True,
            )
        shutil.copy2(self.sdk / "librzui.1.dylib", self.work / "librzui.1.dylib")
        self.assertIn(b"Hello from C", self.play([binary]))

    def test_shared(self):
        old = self.home / "Library/Caches/dev.rinzu.terminal.rzui-v1"
        old.mkdir(parents=True)
        (old / "marker").write_bytes(b"unused")
        self.stage.chmod(0o720)
        brokers = [self.broker, broker_directory(self)]
        with ThreadPoolExecutor(max_workers=2) as pool:
            tools = list(pool.map(self.install, brokers))
        expected = contents(self.sdk / "rzui-tools")
        for tool in tools:
            self.assertFalse(tool.samefile(self.sdk / "rzui-tools/rzui"))
            self.assertEqual(contents(tool.parent), expected)
        cached = self.install(broker_directory(self))
        self.assertTrue(
            cached.is_relative_to(
                self.home / "Library/Caches/dev.rinzu.terminal.rzui-v2"
            )
        )
        self.assertIn(cached, tools)
        policy = cached.with_name("vm.sb")
        policy.write_bytes(b"broken")
        replacement = self.install(broker_directory(self))
        self.assertFalse(replacement.is_relative_to(self.home))
        self.assertEqual(contents(replacement.parent), expected)
        self.assertEqual(policy.read_bytes(), b"broken")
        self.assertEqual(list(old.iterdir()), [old / "marker"])
        self.assertEqual((old / "marker").read_bytes(), b"unused")

    def test_tamper(self):
        fixed = self.sdk / "rzui-tools"
        policy = fixed / "vm.sb"
        seal = self.sdk / "rzui.sha256"
        original = policy.read_bytes()
        original_seal = seal.read_bytes()
        for fault in ("missing", "linked", "extra", "acl", "unsealed", "resealed"):
            with self.subTest(fault=fault):
                if fault == "missing":
                    policy.unlink()
                elif fault == "linked":
                    policy.unlink()
                    policy.symlink_to(ROOT / "commands/rzui/compat/vm.sb")
                elif fault == "extra":
                    (fixed / "extra").write_bytes(b"test")
                elif fault == "acl":
                    subprocess.run(
                        ["/bin/chmod", "+a", "everyone allow write", policy], check=True
                    )
                else:
                    policy.write_bytes(original + b"\n")
                    if fault == "resealed":
                        seal.write_text(
                            "".join(f"{v}  {k}\n" for k, v in contents(fixed).items())
                        )
                self.install(broker_directory(self), ok=False)
                if fault == "resealed":
                    self.call("/bin/sh", self.tool, "example", "hello", ok=False)
                    seal.write_bytes(original_seal)
                policy.unlink(missing_ok=True)
                policy.write_bytes(original)
                (fixed / "extra").unlink(missing_ok=True)
        self.install(broker_directory(self))


if __name__ == "__main__":
    unittest.main()
