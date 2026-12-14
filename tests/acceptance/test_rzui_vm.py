"""Build the AOT worker before running the VM conformance suite."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from cell_broker import ROOT
from rzui_language import cases, EXAMPLES
from test_rzui_replay import replay
from rzui_replay import words

WORKER = Path(os.environ.get("RZUI_VM", ROOT / "build/commands/rzui-vm"))


class Language(unittest.TestCase):
    def test_sources(self):
        with tempfile.TemporaryDirectory() as home:
            path = Path(home) / "入力.rzui"
            for name, data, expected in cases():
                path.write_bytes(data)
                for arg in (str(path), "-"):
                    for mode in ("check", "run") if expected else ("check",):
                        with self.subTest(case=name, arg=arg, mode=mode):
                            result = subprocess.run(
                                [WORKER, mode, arg],
                                cwd=home,
                                env=dict(
                                    HOME=home,
                                    TMPDIR=home,
                                    PATH="/nonexistent",
                                    RINZU_EVIDENCE_OUTPUT="/dev/null",
                                ),
                                input=data if arg == "-" else b"",
                                capture_output=True,
                                timeout=5,
                            )
                            self.assertEqual(result.stdout, b"")
                            self.assertEqual(
                                result.returncode,
                                int(expected is not None),
                                result.stderr,
                            )
                            if expected is None:
                                self.assertEqual(result.stderr, b"")
                            else:
                                self.assertTrue(
                                    result.stderr.startswith(
                                        f"{arg}:{expected}:".encode()
                                    ),
                                    result.stderr,
                                )
                            self.assertEqual(list(path.parent.iterdir()), [path])


class Scenes(unittest.TestCase):
    def test_replay(self):
        for name in ("hello", "orbit"):
            for trial in range(2):
                with self.subTest(name=name, trial=trial):
                    replay(
                        self,
                        [WORKER, "run", EXAMPLES / f"{name}.rzui"],
                        dict(RINZU_EVIDENCE_OUTPUT="/dev/null"),
                        name,
                    )

    def test_partial_frame_is_never_published(self):
        packet = words(40, 1, 1, 1, 1, 80, 24, 1, 1048576, 0, 0)
        with tempfile.TemporaryDirectory() as home:
            path = Path(home) / "failure.rzui"
            for expr in ("1 / 0", "2147483647 + 1", "point(1.0, 2.0)[2]"):
                with self.subTest(expr=expr):
                    path.write_text(
                        'rzui 2; on draw(){ text(1,1,"partial",#ffffff); let bad = '
                        + expr
                        + "; }"
                    )
                    result = subprocess.run(
                        [WORKER, "run", path],
                        env=dict(RINZU_EVIDENCE_OUTPUT="/dev/null"),
                        input=packet,
                        capture_output=True,
                        timeout=5,
                    )
                    self.assertEqual(result.returncode, 1, result.stderr)
                    self.assertIn(b"RZV11", result.stderr)
                    self.assertEqual(result.stdout, words(4, 0))


if __name__ == "__main__":
    unittest.main()
