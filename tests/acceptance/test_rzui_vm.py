"""Build the AOT worker before running the VM conformance suite."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from cell_broker import ROOT
from rzui_language import cases, EXAMPLES
from test_rzui_replay import replay
from rzui_replay import words, event
from rzui_simulation import instrument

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

    def test_fixed_images(self):
        # The oracle follows image_frame, including the one-based frame ID.
        # Exercise every wrap position and two changes of phase.
        source = (Path(__file__).parent / "rzui-input/field-vm.rzui").read_text()
        source = source.replace("samples = 60;", "samples = 200;")
        packets = []
        presses = {190, 201}
        for i in range(1, 209):
            events = [event(10, 3, 4)] if i == 9 else []
            if i in presses:
                events = [event(8, 3, 4), event(9, 3, 4)]
            body = words(1, i, 1, 1, 36, 36, 1, 1048576, 16667, len(events)) + b"".join(
                events
            )
            packets.extend([words(len(body)), body, words(12, 2, i, 1)])
        with tempfile.TemporaryDirectory() as home:
            path = Path(home) / "fixed.rzui"
            path.write_text(source)
            result = subprocess.run(
                [WORKER, "run", path],
                cwd=home,
                input=b"".join(packets) + words(4, 0),
                capture_output=True,
                timeout=10,
                env={"RINZU_EVIDENCE_OUTPUT": "/dev/null"},
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            rows = [
                bytes(
                    c
                    for x in range(180)
                    for c in ((x + y) % 256, (x + y) * 3 % 256, 192, 255)
                )
                for y in range(180)
            ]
            self.assertEqual(result.stdout[:8], words(4, 0))
            pos = 8
            phase = 0
            seen = set()
            for i in range(1, 209):
                length = int.from_bytes(result.stdout[pos : pos + 4], "little")
                frame = result.stdout[pos + 4 : pos + 4 + length]
                self.assertEqual(frame[:16], words(i, 1, 1, 0 if i in (8, 208) else 60))
                self.assertEqual(length, 129652 + (25 if i in presses else 0))
                if i in presses:
                    self.assertIn(b"press", frame[:-129600])
                    phase = (phase + 90) % 180
                k = (i + phase) % 180
                seen.add(k)
                self.assertTrue(
                    frame[-129600:] == b"".join(rows[k:] + rows[:k]),
                    f"wrong fixed frame {i}",
                )
                pos += 4 + length
            self.assertEqual(pos, len(result.stdout))
            self.assertEqual(len(seen), 180)

    def test_instrumented_scenes(self):
        for name in ("flock", "fluid"):
            result = subprocess.run(
                [WORKER, "check", "-"],
                input=instrument(name).encode(),
                capture_output=True,
                timeout=5,
                env={"RINZU_EVIDENCE_OUTPUT": "/dev/null"},
            )
            self.assertEqual(result.returncode, 0, result.stderr)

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
