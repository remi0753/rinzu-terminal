"""Compare the signed bundles through the same ABI without timing a display."""

import json
import os
from pathlib import Path
import socket
import shutil
import subprocess
import sys
import tempfile
import unittest

from cell_broker import command
from rzui_trials import ENGINES, SAMPLES, sample_bytes, sha
from test_cell_tool import broker_directory
from test_rzui_replay import orbit

LAUNCHER = Path(__file__).with_name("cell_launcher.py")


class Pair(unittest.TestCase):
    def isolation_failures(self, engine, sdk, cli, env, directory):
        # Omit or corrupt one profile in a private staging area. Restore
        # the signed profiles for the following session in this very pane.
        sample = sdk.parent / "rzui/hello.rzui"
        profiles = ("vm",) if engine == "vm" else ("parse", "drawing")
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            tool = folder / "tool.sh"
            tool.write_text('#!/bin/sh\n: > "$HOME/fallback"\nexit 42\n')
            options = dict(
                env, RINZU_CELL_UI_TOOL=str(tool), RINZU_RZUI_DEVELOPMENT="1"
            )
            source = sdk
            if engine == "vm":
                source = sdk / "rzui-tools"
                shutil.copy2(source / "rzui-vm", folder / "rzui-vm")
                options["RINZU_RZUI_TOOL"] = str(folder / "rzui")
            for stage in profiles:
                for name in profiles:
                    (folder / f"{name}.sb").write_bytes(
                        (source / f"{name}.sb").read_bytes()
                    )
                path = folder / f"{stage}.sb"
                path.unlink()
                for broken in (False, True):
                    if broken:
                        path.write_text("(invalid policy)")
                    for verb in ("check", "run"):
                        with self.subTest(stage=stage, broken=broken, verb=verb):
                            result = subprocess.run(
                                [cli, verb, sample],
                                env=options,
                                capture_output=True,
                                cwd=folder,
                                timeout=10,
                                check=False,
                            )
                            self.assertNotEqual(result.returncode, 0)
                            self.assertTrue(
                                b"sandbox" in result.stderr
                                or path.name.encode() in result.stderr,
                                result.stderr,
                            )
                            self.assertFalse((directory / "attach").exists())
                            self.assertFalse((Path(env["HOME"]) / "fallback").exists())
                            self.assertFalse(list(Path(env["TMPDIR"]).glob("rzui-*")))

    def session(self, engine, sample):
        app = Path(os.environ[f"RZUI_APP_{engine.upper()}"]).resolve(strict=True)
        root = app / "Contents/Resources/app"
        sdk = root / "assets/cell-ui"
        directory = broker_directory(self)
        address = directory / "attach"
        cli = directory / "bin/rzui"
        with tempfile.TemporaryDirectory() as work:
            env = dict(
                PATH="/usr/bin:/bin",
                HOME=work,
                TMPDIR=work,
                PYTHONDONTWRITEBYTECODE="1",
                RINZU_RZUI_TOOL=str(cli),
                RINZU_CELL_UI_TOOL=str(sdk / "tool.sh"),
                RINZU_RZUI_BENCH="rzui",
            )
            with socket.socket(socket.AF_UNIX) as listener:
                listener.bind(str(address))
                subprocess.run(
                    ["/bin/sh", sdk / "tool.sh", "install-rzui", address, "--reuse"],
                    env=env,
                    check=True,
                    timeout=10,
                )
            address.unlink()
            self.assertTrue(cli.samefile(sdk / "rzui-tools/rzui"))
            if sample == "hello":
                self.isolation_failures(engine, sdk, cli, env, directory)
            for condition in ("initial", "again", "modified", "checked"):
                capture = Path(work) / condition
                capture.mkdir()
                args = [
                    sys.executable,
                    LAUNCHER,
                    "--rzui",
                    cli,
                    "run",
                    "--compare",
                    root,
                    engine,
                    sample,
                    condition,
                    "1",
                ]
                with command(
                    self,
                    args,
                    env=dict(env, RINZU_UI_FPS_CAPTURE_DIR=str(capture)),
                    directory=directory,
                    cwd=work,
                    timeout=12,
                ) as peer:
                    peer.open(panel=True)
                    if sample == "hello":
                        expected = (
                            "Hallo, 世界" if condition == "modified" else "Hello, 世界"
                        )
                        self.assertEqual(peer.text_frame(), expected)
                    else:
                        pixels = peer.frame()
                        expected = orbit((90, 90), 0)[-180 * 180 * 4 :]
                        if condition == "modified":
                            expected = expected.replace(
                                bytes.fromhex("75dbceff"), bytes.fromhex("f27935ff")
                            )
                        self.assertEqual(sha(pixels), sha(expected))
                    peer.result()
                    peer.key(53)
                    peer.finish()
                info = json.loads((capture / "identity").read_text())
                self.assertEqual(info["install"], "direct")
                self.assertEqual(
                    info["source"], sha(sample_bytes(engine, sample, condition))
                )
                self.assertIn(f"compiler {engine}\n", (capture / "build").read_text())
                self.assertEqual((capture / "check").exists(), condition == "checked")
                self.assertFalse(list(Path(work).glob("rzui-*")))

    def test_signed_pair(self):
        for engine in ENGINES:
            for sample in SAMPLES:
                with self.subTest(engine=engine, sample=sample):
                    self.session(engine, sample)


if __name__ == "__main__":
    unittest.main()
