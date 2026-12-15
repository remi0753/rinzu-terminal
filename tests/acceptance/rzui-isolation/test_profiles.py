"""A control run must succeed before a sandbox denial is counted."""

import hashlib
import os
from pathlib import Path
import socket
import subprocess
from tempfile import TemporaryDirectory
import tty
import unittest

HERE = Path(__file__).resolve().parent
ROOT = Path(
    os.environ.get("RZUI_TEST_PROFILE_ROOT", HERE.parents[2] / "commands/rzui/compat")
).resolve()
PACKAGED = "RZUI_TEST_PROFILE_ROOT" in os.environ
PROFILES = ROOT / "rzui-tools" if PACKAGED else ROOT


def compile_probe(output):
    subprocess.run(
        ["/usr/bin/cc", "-Wall", "-Werror", HERE / "probe.c", "-o", output], check=True
    )


class Profiles(unittest.TestCase):
    @unittest.skipUnless(
        os.environ.get("RINZU_SOURCE"), "needs the Rinzu native headers"
    )
    def test_process_watch(self):
        with TemporaryDirectory() as directory:
            probe = Path(directory) / "reap"
            subprocess.run(
                [
                    "/usr/bin/cc",
                    "-Wall",
                    "-Werror",
                    "-I",
                    Path(os.environ["RINZU_SOURCE"]) / "include",
                    "-I",
                    HERE.parents[2] / "packages/rzui/native",
                    HERE / "reap.c",
                    "-o",
                    probe,
                ],
                check=True,
                timeout=30,
            )
            result = subprocess.run([probe], capture_output=True, timeout=3)
            self.assertEqual(result.returncode, 0, result)
            self.assertEqual(result.stdout, b"REAP 143\n")

    def test_reviewed_policy(self):
        # Revisit both the permission inventory and the probes on any change.
        self.assertEqual(
            hashlib.sha256((PROFILES / "vm.sb").read_bytes()).hexdigest(),
            "39efad13ba2275ff6c9ce51d5adae8601cc186d7ae33876a48c37c62b966cc5a",
        )

    def test_operations(self):
        with TemporaryDirectory() as directory, socket.socket() as listener:
            root = Path(directory).resolve()
            work = root / "private"
            work.mkdir()
            probe = work / "probe"
            compile_probe(probe)
            outside = root / "outside"
            outside.write_text("fixture")
            self.assertEqual({p.stem for p in PROFILES.glob("*.sb")}, {"vm"})
            inaccessible = [outside]
            for name in (
                "toolchain.tar.gz",
                "rinzu-script",
                "rinzu-declarations",
                "config.toml",
                "rzui.source-packages/runtime",
                "session/credential",
            ):
                path = work / name
                path.parent.mkdir(exist_ok=True)
                path.write_text("fixture")
                inaccessible.append(path)
            if PACKAGED:
                # Use the actual signed manager and adjacent SDK, too.
                inaccessible.extend(
                    [
                        ROOT / "rzui-tools/rzui",
                        next(
                            (ROOT / "rzui-tools/rzui.source-packages").rglob("*.dylib")
                        ),
                    ]
                )
            resources = work / "probe.resources"
            resources.mkdir()
            inside = resources / "fixture"
            inside.write_text("permitted")
            runtime = work / "probe.source-packages"
            runtime.mkdir()
            component = runtime / "manifest"
            component.write_text("runtime")
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            listener.settimeout(1)
            address = str(listener.getsockname()[1])

            def run(options, action, value):
                return subprocess.run(
                    [*options, probe, action, str(value)],
                    capture_output=True,
                    timeout=4,
                    env={},
                    cwd=work,
                ).returncode

            entry = work / "entry"
            entry.write_text("source")
            master, slave = os.openpty()
            self.addCleanup(os.close, master)
            self.addCleanup(os.close, slave)
            tty.setraw(slave)
            os.write(master, b"AB")
            output = work / "output"
            params = {"SCENE": probe, "INPUT": entry}
            args = ["/usr/bin/sandbox-exec"]
            for k, v in params.items():
                args.extend(("-D", f"{k}={v}"))
            args.extend(("-f", PROFILES / "vm.sb"))
            for action, value, allowed in [
                ("read", entry, True),
                ("read", probe, True),
                ("read", "/System/Library/CoreServices/SystemVersion.plist", True),
                ("read", "/dev/null", True),
                ("read", "/dev/urandom", True),
                ("sink", "-", True),
                ("sysctl", "-", True),
                ("read", os.ttyname(slave), False),
                ("read", inside, False),
                ("read", component, True),
                ("write", runtime / "unrelated", False),
                *(("read", path, False) for path in inaccessible),
                ("write", work / "session" / "new", False),
                ("write", output, False),
                ("write", work / "unrelated", False),
                ("write", root / "output", False),
                ("connect", address, False),
                ("exec", "-", False),
                ("fork", "-", False),
            ]:
                with self.subTest(action=action, value=value):
                    self.assertEqual(run([], action, value), 0)
                    if action == "connect":
                        listener.accept()[0].close()
                    if action == "write":
                        value.unlink()
                    result = run(args, action, value)
                    self.assertEqual(result, 0 if allowed else 1)
                    if action == "write":
                        self.assertEqual(value.exists(), allowed)
                        value.unlink(missing_ok=True)
                    if action == "connect":
                        with self.assertRaises(TimeoutError):
                            listener.accept()
                    resource = value
                    if action == "connect":
                        resource = "loopback"
                    elif value == os.ttyname(slave):
                        resource = "other-pty"
                    elif isinstance(value, Path):
                        if value.is_relative_to(root):
                            resource = value.relative_to(root)
                        else:
                            resource = (
                                "manager-runtime"
                                if value.suffix == ".dylib"
                                else "manager"
                            )
                    print(
                        "PROFILE",
                        action,
                        resource,
                        "allowed" if allowed else "denied",
                        flush=True,
                    )
            # The unrestricted control consumed A. The sandbox must leave B intact.
            os.set_blocking(slave, False)
            self.assertEqual(os.read(slave, 2), b"B")
            self.assertEqual(outside.read_text(), "fixture")


if __name__ == "__main__":
    unittest.main()
