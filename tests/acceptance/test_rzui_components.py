"""Compare the two inputs through the AOT worker, including every target and cell."""

import io
import json
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from rzui_replay import words
from test_rzui_vm import WORKER

TABLE = dict(
    type="table",
    columns=["番号", "名前"],
    selection="single",
    rows=[dict(id="first", cells=["1", "山"]), dict(id="last", cells=["2", "✈️"])],
)
PAGE = dict(
    version=1,
    type="column",
    padding=1,
    gap=1,
    children=[
        TABLE,
        dict(
            type="row",
            gap=1,
            children=[
                dict(type="slider", id="speed", value=25),
                dict(type="button", id="ok", label="開く"),
            ],
        ),
        dict(
            type="row",
            gap=1,
            children=[
                dict(type="progress", id="done", value=50),
                dict(type="graph", values=[0, 50, 100]),
            ],
        ),
    ],
)


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def script(page, draw=""):
    return f"rzui 2; on setup() {{ components({encode(encode(page))}); }} on draw() {{ {draw} }}"


def key(code, selected, frame=1, generation=1, revision=1):
    text = selected.encode()
    return words(6, code, 0, 0, 0, 0, 0, generation, frame, revision, len(text)) + text


def pointer(kind, target, x, y):
    data = target.encode()
    return words(kind, 0, 0, x, y, 0, len(data)) + data + words(0, 0, 0, 0)


def parse_frame(body):
    buf = io.BytesIO(body)

    def u32():
        return struct.unpack("<I", buf.read(4))[0]

    def text():
        return buf.read(u32()).decode()

    header = tuple(u32() for _ in range(4))
    buf.read(8)  # worker timestamp
    count, revision, selected = u32(), u32(), text()
    targets = [(u32(), u32(), u32(), u32(), text()) for _ in range(count)]
    assert u32() == 0
    cells = {}
    for _ in range(u32()):
        row, col = u32(), u32()
        assert (row, col) not in cells
        cells[row, col] = (u32(), u32(), u32(), u32(), text())
    assert not buf.read()
    return header, revision, selected, targets, cells


class Components(unittest.TestCase):
    def render(self, source, frames, mode="run"):
        packets = []
        for i, (generation, cols, rows, events) in enumerate(frames, 1):
            body = words(
                1, i, generation, 1, cols, rows, 0, 1048576, 0, len(events)
            ) + b"".join(events)
            packets.extend((words(len(body)), body, words(12, 2, i, 1)))
        with tempfile.TemporaryDirectory() as home:
            path = Path(home) / "input"
            path.write_text(source)
            result = subprocess.run(
                [WORKER, mode, path],
                input=b"".join(packets) + words(4, 0),
                capture_output=True,
                cwd=home,
                timeout=10,
                env=dict(RINZU_EVIDENCE_OUTPUT="/dev/null"),
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        stream = io.BytesIO(result.stdout)
        self.assertEqual(stream.read(8), words(4, 0))
        replies = []
        for _ in frames:
            size = struct.unpack("<I", stream.read(4))[0]
            replies.append(parse_frame(stream.read(size)))
        self.assertEqual(stream.read(), b"")
        return replies

    def both(self, page, frames):
        replies = self.render(encode(page), frames, "run-ui")
        self.assertEqual(self.render(script(page), frames), replies)
        return replies

    def test_limits(self):
        # A graph has seven fixed nodes: root, three keys and their values.
        for delta in [-1, 0, 1]:
            leaf = dict(type="text", text="")
            if delta == 0:
                leaf = dict(type="column", children=[])
            if delta == 1:
                leaf = dict(type="column", children=[leaf])
            for _ in range(7):
                leaf = dict(type="row", children=[leaf])
            docs = {
                "depth": dict(leaf, version=1),
                "nodes": dict(type="graph", version=1, values=[0] * (4089 + delta)),
                "targets": dict(
                    version=1,
                    type="row",
                    children=[
                        dict(type="button", id=str(i), label="")
                        for i in range(256 + delta)
                    ],
                ),
                "id": dict(version=1, type="button", label="", id="x" * (128 + delta)),
                "columns": dict(TABLE, version=1, rows=[], columns=[""] * (32 + delta)),
                "gap": dict(version=1, type="row", gap=32 + delta, children=[]),
                "padding": dict(version=1, type="row", padding=32 + delta, children=[]),
                "value": dict(type="slider", version=1, id="x", value=100 + delta),
                "bytes": dict(type="text", version=1, text=""),
            }
            for name, page in docs.items():
                body = encode(page).encode()
                if name == "bytes":
                    body = body.ljust(65536 + delta)
                with self.subTest(limit=name, delta=delta):
                    result = subprocess.run(
                        [WORKER, "inspect-ui", "-"],
                        input=body,
                        capture_output=True,
                        timeout=5,
                        env=dict(RINZU_EVIDENCE_OUTPUT="/dev/null"),
                    )
                    self.assertEqual(result.returncode, int(delta > 0), result.stderr)
                    self.assertEqual(result.stdout, b"" if delta > 0 else words(4, 0))
                    if delta > 0:
                        self.assertIn(b"RZUI01", result.stderr)

    def test_shared_tree(self):
        frames = [
            (1, 23, 16, []),
            (1, 23, 16, [key(125, "first")]),
            (2, 2, 1, []),
            (3, 23, 16, []),
            (
                3,
                23,
                16,
                [
                    pointer(8, "speed", 2, 6),
                    pointer(10, "speed", 10, 6),
                    pointer(9, "speed", 10, 6),
                ],
            ),
            (3, 23, 16, [key(123, "speed", 5, 3)]),
            (3, 23, 16, [pointer(8, "ok", 14, 6), pointer(9, "ok", 14, 6)]),
        ]
        out = self.both(PAGE, frames)
        self.assertEqual(
            [v[2] for v in out], ["first", "last", "", "last", "speed", "speed", "ok"]
        )
        self.assertEqual(out[2][1:], (0, "", [], {}))
        self.assertEqual(out[1][1:], out[3][1:])
        self.assertEqual(
            out[0][3],
            [
                (1, 2, 21, 1, "first"),
                (1, 3, 21, 1, "last"),
                (1, 6, 10, 1, "speed"),
                (12, 6, 10, 1, "ok"),
            ],
        )
        cells = out[0][4]
        self.assertEqual(cells[2, 12], (2, 0x70E1BB, 0x101722, 0, "山"))
        self.assertEqual(cells[3, 12][-1], "✈️")
        self.assertEqual(cells[6, 3][-1], "O")
        self.assertEqual(out[4][4][6, 10][-1], "O")
        self.assertEqual(out[5][4][6, 9][-1], "O")
        self.assertEqual("".join(cells[11, i][-1] for i in range(1, 11)), "█████░░░░░")
        self.assertEqual("".join(cells[11, i][-1] for i in range(12, 15)), "▁▄█")

    def test_wrap_and_clip(self):
        for wrap in [True, False]:
            page = dict(
                version=1, type="text", text="e\u0301山🙂\n" + ("abc" * 100), wrap=wrap
            )
            out = self.both(page, [(1, 4, 3, []), (2, 1, 1, []), (3, 4, 3, [])])
            cells = out[0][4]
            self.assertEqual(out[0][1:], out[2][1:])
            self.assertEqual(cells[0, 0][-1], "e\u0301")
            self.assertEqual(cells[0, 1][0], 2)
            self.assertEqual(list(out[1][4]), [(0, 0)])
            if wrap:
                self.assertEqual(cells[1, 0][-1], "🙂")
                self.assertEqual(cells[1, 0][0], 2)
                self.assertEqual(cells[2, 3][-1], "a")
                self.assertEqual(len(cells), 7)
            else:
                self.assertEqual(len(cells), 2)
        for empty in [
            dict(type="text", text=""),
            dict(type="row", children=[]),
            dict(type="graph", values=[]),
            dict(TABLE, rows=[]),
        ]:
            out = self.both(dict(empty, version=1), [(1, 12, 2, [])])
            self.assertEqual(out[0][1:4], (0, "", []))

    def test_confirmation(self):
        page = dict(TABLE, version=1)
        events = [
            [],
            [pointer(8, "last", 4, 2), pointer(9, "last", 4, 2), key(36, "first")],
            [key(36, "first")],
            [key(36, "last", 2, revision=2)],
            [key(36, "last", 2, generation=2)],
            [key(36, "last", 5)],
            [key(36, "last", 5)],
            [key(126, "last", 7), key(76, "last", 7)],
            [pointer(8, "last", 4, 2), pointer(11, "", 0, 0)],
        ]
        source = script(
            page,
            'if activated("last") { text(0,5,"B",#ffffff); } if activated("first") { text(0,5,"A",#ffffff); }',
        )
        out = self.render(source, [(1, 20, 6, event) for event in events])
        self.assertEqual(
            [v[4].get((5, 0), ("",))[-1] for v in out],
            ["", "B", "", "", "", "B", "", "A", ""],
        )

    def test_script_values(self):
        source = script(
            PAGE, 'if isSelected("first") { setControl("done",controlValue("speed")); }'
        )
        cells = self.render(source, [(1, 23, 16, [])])[0][4]
        self.assertEqual("".join(cells[11, i][-1] for i in range(1, 11)), "██░░░░░░░░")


if __name__ == "__main__":
    unittest.main()
