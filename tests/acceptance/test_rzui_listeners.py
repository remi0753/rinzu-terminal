"""Exercise the terminal's actual PTY listeners without opening a window."""

import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time
import unittest

from cell_broker import ROOT, registered_directory

CLI = Path(os.environ.get("RZUI_VM_TOOLS", ROOT / "build/commands")) / "rzui"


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
            '[toolchain]\nversion = "0.7.0"\n[dependencies]\n'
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
            self.assertEqual(path.parent.parent, Path(f"/tmp/rinzu-ui-{os.geteuid()}"))
            self.assertRegex(path.parent.name, rf"^{host.pid}\.\d+\.\d+\.[aq]$")
            self.assertIn(path.name, ("attach", "query"))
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

    def capabilities(self, env):
        result = subprocess.run(
            [CLI, "capabilities", "--json"],
            capture_output=True,
            check=True,
            timeout=4,
            env=env,
        )
        self.assertEqual(result.stderr, b"")
        return json.loads(result.stdout)

    def test_independent_server(self):
        # The server is not descended from either host. Even with an old
        # address, discovery can see the live host but cannot claim a pane.
        old, attach, query = self.start_host()
        self.stop(old)
        self.wait_removed(attach.parent, query.parent)
        fresh, _, _ = self.start_host()
        try:
            for env in (
                {},
                dict(RINZU_UI_SOCKET=str(attach), RINZU_CELL_UI_QUERY=str(query)),
            ):
                info = self.capabilities(env)
                self.assertFalse(info["available"])
                self.assertEqual(info["reason"], "denied")
                self.assertNotIn("session", info)
                self.assertNotIn("/tmp/", json.dumps(info))
        finally:
            self.stop(fresh)

    def test_registered_parent_precedes_live_foreign_terminal(self):
        # The variables point to a live, unrelated terminal. Only this
        # parent can receive the probe, even with two registrations.
        foreign, attach, query = self.start_host()
        try:
            with (
                registered_directory(query=True) as local,
                socket.socket(socket.AF_UNIX) as server,
            ):
                server.bind(str(local / "query"))
                server.listen()
                server.settimeout(3)
                env = dict(RINZU_UI_SOCKET=str(attach), RINZU_CELL_UI_QUERY=str(query))
                with subprocess.Popen(
                    [CLI, "capabilities", "--json"], env=env, stdout=subprocess.PIPE
                ) as cli:
                    with server.accept()[0] as client:
                        client.settimeout(2)
                        self.assertEqual(
                            client.recv(5, socket.MSG_WAITALL), b"RZUQ\x01"
                        )
                        client.sendall(b"RZUQ\x01\x00\x15")
                    out, _ = cli.communicate(timeout=4)
                    self.assertEqual(cli.returncode, 0)
                    self.assertTrue(json.loads(out)["available"])
        finally:
            self.stop(foreign)

    def test_socket_peer_must_match_registration(self):
        host, attach, query = self.start_host()
        query.rename(query.with_name("original"))
        with socket.socket(socket.AF_UNIX) as fake:
            fake.bind(str(query))
            fake.listen()
            fake.setblocking(False)
            self.assertFalse(self.capabilities({})["available"])
            # Another terminal may already have answered the liveness probe.
            # A replacement must never receive the query packet or any data.
            try:
                conn, _ = fake.accept()
            except BlockingIOError:
                pass
            else:
                with conn:
                    conn.settimeout(1)
                    self.assertEqual(conn.recv(1), b"")
            self.stop(host)
            self.wait_removed(attach.parent)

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
