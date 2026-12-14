"""Exercise packaged command reuse without requiring the full app bundle."""

import hashlib
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tarfile
import tempfile
import unittest

from cell_broker import LIBRARY, ROOT, command

SOURCE_TOOL = ROOT / "commands/rzui/compat/tool.sh"


def broker_directory(test):
    path = Path(
        subprocess.check_output(
            ["/usr/bin/mktemp", "-d", "/tmp/rinzu-ui.XXXXXX"], text=True
        ).strip()
    )
    test.addCleanup(shutil.rmtree, path)
    return path


class PackagedCommand(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.tool = self.root / "assets/cell-ui/tool.sh"
        examples = self.tool.parent / "examples"
        examples.mkdir(parents=True)
        shutil.copyfile(SOURCE_TOOL, self.tool)
        command = self.root / "hello"
        command.write_text('#!/bin/sh\nprintf "%s\\n" "$0" "$RINZU_EVIDENCE_OUTPUT"\n')
        command.chmod(0o700)
        with tarfile.open(examples / "hello.tar", "w") as archive:
            archive.add(command, "hello")
        digest = hashlib.sha256(command.read_bytes()).hexdigest()
        (examples / "hello.sha256").write_text(f"{digest}  hello\n")
        self.broker = broker_directory(self)
        listener = socket.socket(socket.AF_UNIX)
        self.addCleanup(listener.close)
        listener.bind(str(self.broker / "attach"))
        self.slot = self.broker / "hello"

    def launch(self):
        result = subprocess.run(
            ["/bin/sh", self.tool, "example", "hello"],
            env=dict(
                os.environ,
                RINZU_UI_SOCKET=str(self.broker / "attach"),
                TMPDIR=str(self.root),
            ),
            text=True,
            capture_output=True,
            timeout=5,
            check=True,
        )
        executable, output = result.stdout.splitlines()
        self.assertEqual(output, os.environ.get("RINZU_EVIDENCE_OUTPUT", "/dev/null"))
        return Path(executable)

    def test_reuse_and_corruption(self):
        command = self.launch()
        self.assertEqual(command, self.slot / "hello")
        inode = command.stat().st_ino
        self.assertEqual(self.launch().stat().st_ino, inode)
        command.write_text("#!/bin/sh\nexit 1\n")
        fallback = self.launch()
        self.assertNotEqual(command, fallback)
        self.assertFalse(fallback.parent.exists())

    def test_concurrent_writer_and_link_are_never_used(self):
        self.slot.mkdir()
        (self.slot / "hello").symlink_to(self.root / "hello")
        self.assertFalse(self.launch().parent.exists())
        (self.slot / ".ready").touch()
        self.assertFalse(self.launch().parent.exists())

    def test_install_rzui_verifies_paths_and_every_digest(self):
        files = ["rzui", "rinzu-script", "rinzu-declarations", "a file"]
        sample = self.root / "hello"
        digest = hashlib.sha256(sample.read_bytes()).hexdigest()
        seal = self.tool.with_name("rzui.sha256")
        archive = self.tool.with_name("rzui.tar")

        def install():
            return subprocess.run(
                ["/bin/sh", self.tool, "install-rzui", self.broker / "attach"],
                capture_output=True,
                timeout=5,
            ).returncode

        for fault in ("digest", "renamed", "extra", "symlink", "duplicate", "valid"):
            with self.subTest(fault=fault):
                manifest = files.copy()
                if fault == "duplicate":
                    manifest[-1] = manifest[0]
                seal.write_text("".join(f"{digest}  {name}\n" for name in manifest))
                with tarfile.open(archive, "w") as tar:
                    for name in reversed(files[:3]):
                        tar.add(sample, name)
                    item = self.root / fault
                    if fault == "symlink":
                        item.symlink_to("rzui")
                    else:
                        item.write_bytes(
                            b"changed" if fault == "digest" else sample.read_bytes()
                        )
                    tar.add(item, "renamed" if fault == "renamed" else files[-1])
                    if fault == "extra":
                        tar.add(sample, "unexpected")
                if fault == "valid":
                    with ThreadPoolExecutor(max_workers=2) as pool:
                        results = list(pool.map(lambda _: install(), range(2)))
                    self.assertEqual(results.count(0), 1)
                else:
                    self.assertNotEqual(install(), 0)
                shutil.rmtree(self.broker / "bin", ignore_errors=False)

    def test_fixed_tools_across_sessions(self):
        home = self.root / "一時 home"
        home.mkdir(mode=0o700)
        sdk = self.tool.parent
        commands = ("rzui", "rinzu-script", "rinzu-declarations")
        library = "rinzu-script.resources/runtime"

        def package(content):
            sample = self.root / "sample"
            sample.write_bytes(content)
            sample.chmod(0o700)
            digest = hashlib.sha256(content).hexdigest()
            names = (*commands, library)
            with tarfile.open(sdk / "rzui.tar", "w") as tar:
                for name in names:
                    tar.add(sample, name)
            (sdk / "rzui.sha256").write_text(
                "".join(f"{digest}  {name}\n" for name in names)
            )

        def install(broker):
            with socket.socket(socket.AF_UNIX) as listener:
                listener.bind(str(broker / "attach"))
                subprocess.run(
                    [
                        "/bin/sh",
                        self.tool,
                        "install-rzui",
                        broker / "attach",
                        "--reuse",
                    ],
                    check=True,
                    env=dict(HOME=str(home), PATH="/usr/bin:/bin"),
                    timeout=5,
                )
            return broker / "bin/rzui"

        package(b"first")
        brokers = [broker_directory(self) for _ in range(2)]
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = list(pool.map(install, brokers))
        self.assertEqual([p.read_bytes() for p in first], [b"first", b"first"])
        shared = next(p.resolve() for p in first if p.is_symlink())
        again = install(broker_directory(self))
        self.assertTrue(again.samefile(shared))
        self.assertEqual({p.name for p in again.parent.iterdir()}, set(commands))
        self.assertTrue(shared.is_relative_to(home.resolve()))
        self.assertEqual(shared.parent.stat().st_mode & 0o777, 0o700)

        def private():
            path = install(broker_directory(self))
            self.assertFalse(path.is_symlink())
            self.assertEqual(path.read_bytes(), b"first")

        image = shared.parent / library
        image.write_bytes(b"damaged")
        private()
        self.assertEqual(image.read_bytes(), b"damaged")
        image.write_bytes(b"first")
        image.chmod(0o666)
        private()
        image.chmod(0o600)
        extra = shared.parent / "unexpected"
        extra.symlink_to(self.root / "hello")
        private()
        extra.unlink()
        alias = self.root / "other"
        os.link(image, alias)
        private()
        alias.unlink()
        home.chmod(0o770)
        private()
        home.chmod(0o700)
        self.assertTrue(install(broker_directory(self)).samefile(shared))
        package(b"updated")
        updated = install(broker_directory(self))
        self.assertFalse(updated.samefile(shared))
        self.assertEqual(updated.read_bytes(), b"updated")
        for version in (b"third", b"fourth"):
            package(version)
            self.assertTrue(install(broker_directory(self)).is_symlink())
        package(b"fifth")
        last = install(broker_directory(self))
        self.assertFalse(last.is_symlink())
        self.assertEqual(last.read_bytes(), b"fifth")
        self.assertEqual(again.read_bytes(), b"first")


class RealCommands(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.tool = SOURCE_TOOL
        self.env = dict(os.environ, TMPDIR=str(self.root))
        self.env.pop("RINZU_EVIDENCE_OUTPUT", None)
        self.env.pop("RINZU_UI_SOCKET", None)

    def run_to_escape(
        self, args, *, panel=False, directory=None, report=None, cwd=None
    ):
        settings = self.env.copy()
        if report:
            settings["RINZU_EVIDENCE_OUTPUT"] = str(report)
        with command(
            self, args, env=settings, directory=directory, cwd=cwd, timeout=90
        ) as broker:
            broker.open(panel)
            broker.frame()
            broker.result()
            broker.key(53)
            stdout, stderr = broker.finish()
        for data in (stdout, stderr):
            self.assertNotRegex(data, rb"(?m)^RINZU_")
        if report:
            self.assertIn(b"RINZU_REPORT_COMPLETE=1", report.read_bytes())

    def check_failure(self, args):
        result = subprocess.run(args, env=self.env, capture_output=True, timeout=10)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"foreground Rinzu Terminal pane", result.stderr)
        self.assertNotRegex(result.stderr, rb"(?m)^RINZU_")

    def test_starter_binary_and_runner(self):
        project = self.root / "my pane 日本語"
        subprocess.run(["/bin/sh", self.tool, "init", project], check=True)
        sdk = project / "vendor/assets/cell-ui"
        self.assertEqual(
            (project / "rinzu.toml").read_bytes(),
            (ROOT / "templates/cell-ui/rinzu.toml").read_bytes(),
        )
        self.assertEqual(
            {entry.name for entry in sdk.iterdir()},
            {"src", "include", "rinzu.toml", "librzui.1.dylib"},
        )
        binary = self.root / "starter-app"
        subprocess.run(["rinzu", "build", project, "--output", binary], check=True)
        self.run_to_escape([binary])
        self.run_to_escape([binary], report=self.root / "explicit-report")
        self.check_failure([binary])
        self.run_to_escape(["/bin/sh", self.tool, "run", "."], cwd=project)

    def test_source_example_from_other_directory(self):
        # Include a shared package dependency in the temporary checkout.
        self.run_to_escape(
            ["/bin/sh", self.tool, "example", "flock"], panel=True, cwd=self.root
        )
        self.assertEqual(list(self.root.glob("rinzu-cell-ui.*")), [])

    @unittest.skipUnless(LIBRARY.exists(), "run ./scripts/build-cell-ui.sh first")
    def test_example_reports(self):
        broker = broker_directory(self)
        tool = self.root / "assets/cell-ui/tool.sh"
        examples = tool.parent / "examples"
        examples.mkdir(parents=True)
        shutil.copyfile(self.tool, tool)
        for name in ("table", "flock", "fluid"):
            with self.subTest(name=name):
                binary = self.root / name
                subprocess.run(
                    [
                        "rinzu",
                        "build",
                        ROOT / "examples/cell-ui" / name,
                        "--output",
                        binary,
                    ],
                    check=True,
                )
                with tarfile.open(examples / f"{name}.tar", "w") as archive:
                    for suffix in ("", ".resources", ".source-packages"):
                        archive.add(self.root / (name + suffix), name + suffix)
                digest = hashlib.sha256(binary.read_bytes()).hexdigest()
                (examples / f"{name}.sha256").write_text(f"{digest}  {name}\n")
                args = ["/bin/sh", tool, "example", name]
                panel = name != "table"
                self.run_to_escape([binary], panel=panel)
                self.check_failure([binary])
                self.run_to_escape(args, panel=panel, directory=broker)
                self.assertTrue((broker / name / ".ready").exists())
                self.run_to_escape(args, panel=panel, directory=broker)
                self.run_to_escape(
                    args,
                    panel=panel,
                    directory=broker,
                    report=self.root / f"{name}.session",
                )
                self.run_to_escape(args, panel=panel)
                self.check_failure(args)
                self.run_to_escape(
                    args, panel=panel, report=self.root / f"{name}.report"
                )
                self.assertEqual(list(self.root.glob("rinzu-cell-ui.*")), [])


if __name__ == "__main__":
    unittest.main()
