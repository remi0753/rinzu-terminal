"""A control run must succeed before a sandbox denial is counted."""

import os
from pathlib import Path
import socket
import subprocess
from tempfile import TemporaryDirectory
import unittest

HERE = Path(__file__).resolve().parent
PROFILES = Path(
    os.environ.get("RZUI_TEST_PROFILE_ROOT", HERE.parents[2] / "commands/rzui/compat")
).resolve()
STAGES = {
    "dev": {"parse", "drawing", "vm"},
    "jit": {"parse", "drawing"},
    "vm": {"vm"},
}[os.environ.get("RZUI_TEST_PROFILE_VARIANT", "dev")]


def compile_probe(output):
    subprocess.run(
        ["/usr/bin/cc", "-Wall", "-Werror", HERE / "probe.c", "-o", output], check=True
    )


class Profiles(unittest.TestCase):
    def test_operations(self):
        with TemporaryDirectory() as directory, socket.socket() as listener:
            root = Path(directory).resolve()
            work = root / "private"
            work.mkdir()
            probe = work / "probe"
            compile_probe(probe)
            outside = root / "outside"
            outside.write_text("fixture")
            self.assertEqual({p.stem for p in PROFILES.glob("*.sb")}, STAGES)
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
            if STAGES != {"vm", "parse", "drawing"}:
                # Use the actual signed archive, manager and adjacent SDK, too.
                inaccessible.extend(
                    [
                        PROFILES / "toolchain.tar.gz",
                        PROFILES / "rzui-tools/rzui",
                        next(
                            (PROFILES / "rzui-tools/rzui.source-packages").rglob(
                                "*.dylib"
                            )
                        ),
                    ]
                )
                if "parse" in STAGES:
                    inaccessible.extend(
                        PROFILES / "rzui-tools" / name
                        for name in ("rinzu-script", "rinzu-declarations")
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
            output = work / "output"
            for stage, params in (
                ("parse", {"PARSER": probe, "INPUT": entry, "OUTPUT": output}),
                ("drawing", {"SCENE": probe, "INPUT": entry}),
                ("vm", {"SCENE": probe, "INPUT": entry}),
            ):
                if stage not in STAGES:
                    continue
                args = ["/usr/bin/sandbox-exec"]
                for k, v in params.items():
                    args.extend(("-D", f"{k}={v}"))
                args.extend(("-f", PROFILES / f"{stage}.sb"))
                for action, value, allowed in [
                    ("read", entry, True),
                    ("read", inside, stage == "drawing"),
                    ("read", component, stage == "vm"),
                    ("write", runtime / "unrelated", False),
                    *(("read", path, False) for path in inaccessible),
                    ("write", work / "session" / "new", False),
                    ("write", output, stage == "parse"),
                    ("write", work / "unrelated", False),
                    ("write", root / "output", False),
                    ("connect", address, False),
                    ("exec", "-", False),
                    ("fork", "-", False),
                ]:
                    with self.subTest(stage=stage, action=action, value=value):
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
            self.assertEqual(outside.read_text(), "fixture")


if __name__ == "__main__":
    unittest.main()
