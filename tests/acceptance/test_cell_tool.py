"""Exercise packaged command reuse without requiring the full app bundle."""

import hashlib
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
