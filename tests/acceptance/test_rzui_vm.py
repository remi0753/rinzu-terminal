"""Build the AOT worker before running the VM conformance suite."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from cell_broker import ROOT
from rzui_language import cases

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


if __name__ == "__main__":
    unittest.main()
