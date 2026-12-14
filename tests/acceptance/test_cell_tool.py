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
        fixed = self.tool.with_name("rzui-tools")

        def install(*opts):
            return subprocess.run(
                ["/bin/sh", self.tool, "install-rzui", self.broker / "attach", *opts],
                capture_output=True,
                timeout=5,
            ).returncode

        for fault in (
            "digest",
            "renamed",
            "extra",
            "symlink",
            "hardlink",
            "duplicate",
            "missing",
            "writable",
            "file-acl",
            "directory-acl",
            "manifest-acl",
            "not-executable",
            "link-root",
            "link-seal",
            "valid",
        ):
            with self.subTest(fault=fault):
                manifest = files.copy()
                if fault == "duplicate":
                    manifest[-1] = manifest[0]
                seal.write_text("".join(f"{digest}  {name}\n" for name in manifest))
                fixed.mkdir()
                for name in reversed(files):
                    shutil.copy(sample, fixed / name)
                item = fixed / files[-1]
                if fault == "digest":
                    item.write_bytes(b"changed")
                elif fault == "renamed":
                    item.rename(fixed / "renamed")
                elif fault == "extra":
                    shutil.copy(sample, fixed / "unexpected")
                elif fault == "missing":
                    item.unlink()
                elif fault in ("symlink", "hardlink"):
                    item.unlink()
                    if fault == "symlink":
                        item.symlink_to("rzui")
                    else:
                        os.link(fixed / "rzui", item)
                elif fault == "writable":
                    item.chmod(0o666)
                elif fault in ("file-acl", "directory-acl", "manifest-acl"):
                    target = {
                        "file-acl": item,
                        "directory-acl": fixed,
                        "manifest-acl": seal,
                    }[fault]
                    right = "add_file" if target.is_dir() else "write"
                    subprocess.run(
                        ["/bin/chmod", "+a", f"everyone allow {right}", target],
                        check=True,
                    )
                elif fault == "not-executable":
                    (fixed / "rinzu-script").chmod(0o600)
                elif fault == "link-root":
                    fixed.symlink_to(fixed.rename(self.root / "outside"))
                elif fault == "link-seal":
                    seal.symlink_to(seal.rename(self.root / "manifest"))
                if fault == "valid":
                    with ThreadPoolExecutor(max_workers=2) as pool:
                        results = list(pool.map(lambda _: install("--reuse"), range(2)))
                    self.assertEqual(results.count(0), 1)
                    shutil.rmtree(self.broker / "bin")
                else:
                    for opts in ([], ["--reuse"]):
                        self.assertNotEqual(install(*opts), 0)
                        self.assertFalse((self.broker / "bin").exists())
                seal.unlink()
                if fixed.is_symlink():
                    fixed.unlink()
                else:
                    shutil.rmtree(fixed)

    def test_fixed_tools_across_sessions(self):
        home = self.root / "一時 home"
        home.mkdir(mode=0o700)
        sdk = self.tool.parent
        fixed = sdk / "rzui-tools"
        commands = ("rzui", "rinzu-script", "rinzu-declarations")
        library = "rinzu-script.resources/runtime"
        names = (*commands, library)
        for name in names:
            path = fixed / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"first")
            path.chmod(0o700)
        digest = hashlib.sha256(b"first").hexdigest()
        (sdk / "rzui.sha256").write_text(
            "".join(f"{digest}  {name}\n" for name in names)
        )

        def install(broker, reuse=True):
            with socket.socket(socket.AF_UNIX) as listener:
                listener.bind(str(broker / "attach"))
                subprocess.run(
                    [
                        "/bin/sh",
                        self.tool,
                        "install-rzui",
                        broker / "attach",
                        *(["--reuse"] if reuse else []),
                    ],
                    check=True,
                    env=dict(HOME=str(home), PATH="/usr/bin:/bin"),
                    timeout=5,
                )
            return broker / "bin"

        brokers = [broker_directory(self) for _ in range(2)]
        with ThreadPoolExecutor(max_workers=2) as pool:
            slots = list(pool.map(install, brokers))
        for slot in slots:
            self.assertEqual({p.name for p in slot.iterdir()}, set(commands))
            for name in commands:
                self.assertTrue((slot / name).is_symlink())
                self.assertTrue((slot / name).samefile(fixed / name))
        self.assertEqual(list(home.iterdir()), [])

        def private_copy(reuse=True):
            private = install(broker_directory(self), reuse)
            self.assertEqual(private.stat().st_mode & 0o777, 0o700)
            self.assertFalse((private / "rzui").is_symlink())
            self.assertFalse((private / "rzui").samefile(fixed / "rzui"))
            (private / library).write_bytes(b"changed")
            self.assertEqual((fixed / library).read_bytes(), b"first")

        private_copy(False)
        # Typical macOS home ACLs deny deletion. An extra grant on a
        # parent must preclude a direct link even if its mode is 0755.
        try:
            subprocess.run(
                ["/bin/chmod", "+a", "everyone deny delete", sdk.parent], check=True
            )
            direct = install(broker_directory(self)) / "rzui"
            self.assertTrue(direct.samefile(fixed / "rzui"))
            subprocess.run(
                ["/bin/chmod", "+a", "everyone allow delete_child", sdk.parent],
                check=True,
            )
            fallback = install(broker_directory(self)) / "rzui"
            self.assertTrue(fallback.resolve().is_relative_to(home.resolve()))
            self.assertFalse(fallback.samefile(fixed / "rzui"))
        finally:
            subprocess.run(["/bin/chmod", "-N", sdk.parent], check=True)

        # A writable ancestor precludes a direct link. Do not make every
        # reopening pay for a fresh runtime under a shared install root.
        sdk.parent.chmod(0o770)
        shared = install(broker_directory(self)) / "rzui"
        self.assertTrue(shared.is_symlink())
        self.assertTrue(shared.resolve().is_relative_to(home.resolve()))
        self.assertFalse(shared.samefile(fixed / "rzui"))
        self.assertTrue(shared.samefile(install(broker_directory(self)) / "rzui"))
        tools = shared.resolve().parent
        self.assertEqual(tools.stat().st_mode & 0o777, 0o700)
        image = tools / library
        image.write_bytes(b"corrupted")
        private_copy()
        self.assertEqual(image.read_bytes(), b"corrupted")
        image.write_bytes(b"first")
        image.chmod(0o666)
        private_copy()
        image.chmod(0o600)
        alias = self.root / "alias"
        os.link(image, alias)
        private_copy()
        alias.unlink()
        alias = tools / "unexpected"
        alias.symlink_to(self.root / "hello")
        private_copy()
        alias.unlink()
        home.chmod(0o770)
        private_copy()
        home.chmod(0o700)
        self.assertTrue(shared.samefile(install(broker_directory(self)) / "rzui"))
        for version in (b"second", b"third", b"fourth", b"fifth"):
            (fixed / library).write_bytes(version)
            updated = hashlib.sha256(version).hexdigest()
            (sdk / "rzui.sha256").write_text(
                "".join(f"{digest}  {name}\n" for name in commands)
                + f"{updated}  {library}\n"
            )
            current = install(broker_directory(self)) / "rzui"
            self.assertEqual(current.is_symlink(), version != b"fifth")
            self.assertEqual((current.resolve().parent / library).read_bytes(), version)
            self.assertEqual(image.read_bytes(), b"first")
        sdk.parent.chmod(0o755)
        self.assertTrue(
            (install(broker_directory(self)) / "rzui").samefile(fixed / "rzui")
        )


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
