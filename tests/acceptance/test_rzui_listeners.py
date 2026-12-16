"""Exercise the terminal's actual PTY listeners without opening a window."""

import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time
import unittest

from cell_broker import ROOT


class ListenerLifetime(unittest.TestCase):
    def start_host(self, graceful=False):
        project = Path(self.enterContext(tempfile.TemporaryDirectory()))
        ready = project / "ready"
        # SIGKILL also prevents the compiler from cleaning its native objects.
        scratch = project / "tmp"
        scratch.mkdir()
        pty = os.path.relpath(ROOT / "packages/pty", project.resolve())
        (project / "src").mkdir()
        shutil.copyfile(
            Path(__file__).with_name("listener-host.rinzu"), project / "src/main.rinzu"
        )
        (project / "rinzu.toml").write_text(
            '[package]\nname = "listener_host"\nlanguage = "0.5"\n'
            '[toolchain]\nversion = "0.6.2"\n[dependencies]\n'
            f'"rinzu_terminal.pty" = {{ path = "{pty}" }}\n'
        )
        host = subprocess.Popen(
            ["rinzu", "run", "."],
            cwd=project,
            env=dict(
                os.environ,
                TMPDIR=str(scratch),
                RINZU_CACHE_DIR=str(scratch / "cache"),
                RINZU_EVIDENCE_OUTPUT="/dev/null",
                RZUI_LISTENERS_READY=str(ready),
                RZUI_LISTENERS_EXIT=str(int(graceful)),
            ),
        )
        self.addCleanup(self.stop, host)
        deadline = time.monotonic() + 90
        while not ready.exists():
            self.assertIsNone(host.poll(), "listener host exited before startup")
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.02)
        attach, query = map(Path, ready.read_text().splitlines())
        for path in (attach, query):
            self.assertRegex(str(path), r"^/tmp/rinzu-ui\.\w{6}/(attach|query)$")
            self.addCleanup(self.remove_fixture, path.parent)
            self.assertTrue(path.is_socket())
        return host, attach, query

    @staticmethod
    def remove_fixture(directory):
        if directory.exists():
            shutil.rmtree(directory)

    @staticmethod
    def stop(host):
        if host.poll() is None:
            host.kill()
        host.wait(timeout=5)

    def wait_removed(self, *paths):
        deadline = time.monotonic() + 3
        while any(path.exists() for path in paths):
            self.assertLess(time.monotonic(), deadline, "orphaned socket directory")
            time.sleep(0.02)

    def test_abrupt_exit(self):
        host, attach, query = self.start_host()
        self.stop(host)
        self.wait_removed(attach.parent, query.parent)

    def test_normal_exit(self):
        host, attach, query = self.start_host(graceful=True)
        self.assertEqual(host.wait(timeout=5), 0)
        self.assertFalse(attach.parent.exists())
        self.assertFalse(query.parent.exists())

    def test_replaced_socket(self):
        host, attach, query = self.start_host()
        # The guard visits attach before query. Wait for the latter to
        # disappear before checking that the replacement survived.
        attach.rename(attach.with_name("original"))
        with socket.socket(socket.AF_UNIX) as other:
            other.bind(str(attach))
            other.listen()
            self.stop(host)
            self.wait_removed(query.parent)
            self.assertTrue(attach.is_socket())
            with socket.socket(socket.AF_UNIX) as client:
                client.connect(str(attach))


if __name__ == "__main__":
    unittest.main()
