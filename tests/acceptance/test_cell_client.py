"""Exercise the published dylib against a local broker with real pipe handoff."""

import array
from concurrent.futures import ThreadPoolExecutor
import ctypes as c
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import unittest

from cell_broker import HEADER, LIBRARY, ROOT, command, read_exact, registered_directory


@unittest.skipUnless(LIBRARY.exists(), "run ./scripts/build-cell-ui.sh first")
class Client(unittest.TestCase):
    def setUp(self):
        lib = self.lib = c.CDLL(str(LIBRARY))
        self.handle = c.c_void_p()
        self.event = (c.c_uint32 * 269)()
        self.frame = c.c_uint32()
        self.addCleanup(lib.rzui_close, self.handle)
        self.assertEqual(lib.rzui_abi_version(), 1)

    def read(self):
        magic, version, kind, length = HEADER.unpack(
            read_exact(self.reader, HEADER.size)
        )
        self.assertEqual((magic, version), (b"RZUI", 1))
        return kind, read_exact(self.reader, length)

    def send(self, kind, *values):
        body = struct.pack(f"<{len(values)}I", *values)
        os.write(self.writer, HEADER.pack(b"RZUI", 1, kind, len(body)) + body)
        return self.lib.rzui_next(self.handle, 5, self.event)

    def connect(self, panel=True):
        incoming, self.writer = os.pipe()
        self.reader, outgoing = os.pipe()
        for fd in (self.writer, self.reader):
            self.addCleanup(os.close, fd)
        try:
            with (
                registered_directory() as path,
                socket.socket(socket.AF_UNIX) as listener,
            ):
                address = str(path / "attach")
                listener.bind(address)
                listener.listen()
                listener.settimeout(2)
                with ThreadPoolExecutor(max_workers=1) as pool:
                    args = (
                        (self.lib.rzui_open_panel, 1, 24)
                        if panel
                        else (self.lib.rzui_open_default,)
                    )
                    result = pool.submit(*args, c.byref(self.handle))
                    conn, _ = listener.accept()
                    with conn:
                        self.assertEqual(conn.recv(5, socket.MSG_WAITALL), b"RZUI\x01")
                        rights = array.array("i", (incoming, outgoing))
                        conn.sendmsg(
                            [b"\x00"], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, rights)]
                        )
                    self.assertEqual(result.result(), 0)
        finally:
            os.close(incoming)
            os.close(outgoing)
        self.assertEqual(
            self.read(), (9, struct.pack("<HH", 1, 24)) if panel else (1, bytes(4))
        )

    def submit(self, generation, shell=None):
        return self.lib.rzui_submit(
            self.handle, generation, shell, None, c.c_size_t(0), c.byref(self.frame)
        )

    def test_support_without_environment(self):
        helper = ROOT / "examples/ui-support"
        launch = "import runpy, sys; runpy.run_path(sys.argv[1])['attach']()"
        with command(self, [sys.executable, "-c", launch, helper], env={}) as peer:
            peer.finish()

    def test_invalid_requests(self):
        for edge, cells in ((0, 1), (3, 24), (2, 0), (1, 256)):
            self.assertEqual(
                self.lib.rzui_open_panel(edge, cells, c.byref(self.handle)), -1
            )
            self.assertFalse(self.handle.value)

    def test_rinzu_submission_and_selection(self):
        with tempfile.TemporaryDirectory() as temp:
            program = Path(temp) / "probe"
            subprocess.run(
                [
                    "rinzu",
                    "build",
                    str(Path(__file__).parent / "cell-client"),
                    "--output",
                    str(program),
                ],
                check=True,
            )
            with command(self, [program]) as broker:
                self.assertEqual(broker.read(), (9, struct.pack("<HH", 1, 24)))
                broker.send(11, 1, 24, 12, 1048576, 1)
                self.assertEqual(broker.read(), (3, struct.pack("<3I", 1, 1, 18)))
                broker.send(7, 1, 8, 0, 0, 1, 0)
                broker.send(11, 2, 24, 15, 1048576, 1)
                broker.send(6, 1, 1)
                self.assertEqual(broker.read(), (3, struct.pack("<3I", 2, 2, 20)))
                broker.send(4, 2)
                self.assertEqual(
                    broker.read(),
                    (10, struct.pack("<4I", 2, 2, 1, 1) + bytes(range(1, 5))),
                )
                broker.send(6, 2, 0)
                broker.send(7, 2, 9, 0, 0, 1, 1)
                broker.key(0, 2, text="界a" * 256)
                broker.key(1, 2, text="b")
                broker.send(8)
                broker.finish()
            for edge, number, cells in (("right", 1, 24), ("bottom", 2, 6)):
                env = dict(os.environ, RINZU_UI_TRACKED_PANEL=edge)
                with (
                    self.subTest(edge=edge),
                    command(self, [program], env=env) as broker,
                ):
                    broker.open(panel=True, edge=number, cells=cells)
                    broker.frame(pixels=False)
                    broker.result()
                    broker.send(7, 1, 8, 0, 0, 0, 0)
                    broker.send(8)
                    stdout, _ = broker.finish()
                    self.assertEqual(stdout, b"Press item\nReset\n")

    def test_table_keyboard_selection(self):
        with tempfile.TemporaryDirectory() as temp:
            program = Path(temp) / "table"
            subprocess.run(
                [
                    "rinzu",
                    "build",
                    ROOT / "examples/cell-ui/table",
                    "--output",
                    program,
                ],
                check=True,
            )
            for codes in ((125, 36), (125, 36, 36)):
                with self.subTest(codes=codes), command(self, [program]) as broker:
                    broker.open()
                    broker.frame()
                    broker.result()
                    broker.keys(*codes)
                    opened = broker.frame()
                    self.assertIn(b"> lint", opened)
                    self.assertIn(b"Opened lint", opened)
                    self.assertEqual(opened.count(b"Opened "), 1)
                    broker.result()
                    broker.quiet()
                    broker.key(53)
                    broker.finish()

            for timing in ("pending", "accepted", "current", "repeated"):
                with self.subTest(timing=timing), command(self, [program]) as broker:
                    broker.open()
                    self.assertIn(b"> compile", broker.frame())
                    broker.result()
                    broker.key(125)
                    selected = broker.frame()
                    self.assertIn(b"> lint", selected)
                    self.assertNotIn(b"Opened", selected)
                    expected = b"lint"
                    if timing == "repeated":
                        # Keep the first selection in flight for the whole burst.
                        broker.key(125, 1)
                        broker.key(125, 1)
                        broker.key(126, 1)
                        expected = b"integration"
                    if timing in ("accepted", "current"):
                        broker.result()
                        broker.key(36, 2 if timing == "current" else 1)
                    else:
                        broker.key(36, 1)
                        broker.result()
                    opened = broker.frame()
                    self.assertIn(b"> " + expected, opened)
                    self.assertIn(b"Opened " + expected, opened)
                    self.assertEqual(opened.count(b"Opened "), 1)
                    broker.result()
                    broker.quiet()
                    broker.key(53)
                    broker.finish()

            with command(self, [program]) as broker:
                broker.open()
                broker.frame()
                broker.result()
                # In a one-item viewport the next item has never been shown.
                broker.resize(44, 4)
                self.assertNotIn(b"lint", broker.frame())
                broker.result()
                broker.keys(125, 36)
                scrolled = broker.frame()
                self.assertIn(b"> lint", scrolled)
                self.assertIn(b"Enter again to open lint", scrolled)
                self.assertNotIn(b"Opened", scrolled)
                broker.result()
                broker.key(36)
                self.assertIn(b"Opened lint", broker.frame())
                broker.result()
                broker.quiet()
                broker.key(53)
                broker.finish()

            for change in ("resize", "stale", "reject", "disconnect", "changed"):
                with self.subTest(change=change), command(self, [program]) as broker:
                    broker.open()
                    broker.frame()
                    broker.result()
                    broker.key(125)
                    self.assertNotIn(b"Opened", broker.frame())
                    if change != "stale":
                        broker.key(36, 1)
                    if change == "disconnect":
                        broker.send(8)
                        broker.finish()
                        self.assertEqual(os.read(broker.reader, 1), b"")
                        continue
                    if change == "reject":
                        broker.result(rejected=True)
                        _, stderr = broker.finish(status=1)
                        self.assertIn(b"terminal rejected", stderr)
                        self.assertEqual(os.read(broker.reader, 1), b"")
                        continue
                    expected = b"lint"
                    if change == "changed":
                        broker.key(125, 1)
                        expected = b"integration"
                        broker.result()
                    else:
                        broker.resize(44, 10)
                        broker.result(rejected=True)
                        if change == "stale":
                            self.assertNotIn(b"Opened", broker.frame())
                            broker.result()
                            broker.key(36, 1)
                    warning = broker.frame()
                    self.assertIn(b"Enter again", warning)
                    self.assertNotIn(b"Opened", warning)
                    broker.result()
                    broker.quiet()
                    broker.key(76)
                    self.assertIn(b"Opened " + expected, broker.frame())
                    broker.result()
                    broker.quiet()
                    broker.send(8)
                    broker.finish()

    def test_paused_simulations(self):
        with tempfile.TemporaryDirectory() as temp:
            for name in ("flock", "fluid"):
                program = Path(temp) / name
                subprocess.run(
                    [
                        "rinzu",
                        "build",
                        ROOT / "examples/cell-ui" / name,
                        "--output",
                        program,
                    ],
                    check=True,
                )
                for disconnect in (False, True):
                    with (
                        self.subTest(name=name, disconnect=disconnect),
                        command(self, [program]) as broker,
                    ):
                        broker.open(panel=True)
                        broker.frame()
                        broker.result()
                        before = broker.frame()
                        # Pause while the previous submission still owns the slot.
                        broker.key(49, 1)
                        broker.result()
                        self.assertEqual(broker.frame(), before)
                        broker.result()
                        broker.quiet(1)
                        if disconnect:
                            broker.send(8)
                            broker.finish()
                            continue

                        broker.send(7, broker.id, 8, 0, 0, 8, 8)
                        down = broker.frame()
                        self.assertNotEqual(down, before)
                        broker.result()
                        broker.quiet()
                        broker.send(7, broker.id, 10, 0, 0, 16, 12)
                        moved = broker.frame()
                        self.assertNotEqual(moved, down)
                        broker.result()
                        broker.quiet()
                        broker.resize(30, 15)
                        self.assertEqual(broker.frame(), moved)
                        broker.result()
                        broker.send(7, broker.id, 10, 0, 0, 12, 6)
                        broker.quiet()
                        broker.key(49)
                        self.assertEqual(
                            broker.frame(), moved, "resume included time spent paused"
                        )
                        broker.result()
                        broker.frame()
                        broker.key(49, broker.id - 1)
                        broker.result()
                        broker.frame()
                        broker.result()
                        broker.quiet()
                        broker.key(53)
                        broker.finish()

    def test_legacy_mode(self):
        self.connect(False)
        self.assertEqual(self.send(2, 1, 80, 24, 1048576), 0)
        self.assertEqual(list(self.event[3:7]), [1, 80, 24, 1048576])
        self.assertEqual(self.lib.rzui_panel_flags(self.handle), 0)
        self.assertEqual(self.send(11, 2, 24, 24, 1048576, 0), -4)

    def test_no_fallback_to_full_screen(self):
        self.connect()
        self.assertEqual(self.send(2, 1, 80, 24, 1048576), -4)

    def test_cancel_preserves_the_original_press_id(self):
        self.connect()
        self.assertEqual(self.send(11, 1, 25, 16, 1048576, 1), 0)
        for frame, kind in ((44, 8), (59, 10), (44, 11)):
            self.assertEqual(self.send(7, frame, kind, 0, 0, 0, 0), 0)
            self.assertEqual(list(self.event[:2]), [3, frame])
            self.assertEqual(self.event[7], kind)
        self.assertEqual(self.send(11, 2, 1, 1, 1048576, 2), 0)

    def test_layers_require_capability_and_one_combined_budget(self):
        self.connect()
        lib = self.lib
        lib.rzui_frame_create.restype = c.c_void_p
        builder = c.c_void_p(lib.rzui_frame_create())
        self.assertTrue(builder)
        self.addCleanup(lib.rzui_frame_destroy, builder)
        rgba = (c.c_ubyte * 4)(1, 2, 3, 4)

        def submit():
            return lib.rzui_frame_submit_layers(
                self.handle,
                self.event[3],
                1,
                1,
                rgba,
                c.c_size_t(4),
                builder,
                c.byref(self.frame),
            )

        self.assertEqual(lib.rzui_frame_begin(builder, c.c_size_t(1), c.c_size_t(1)), 0)
        self.assertEqual(
            lib.rzui_frame_add(builder, 0, 0, 1, 0xFFFFFF, 0, 0, b"A", c.c_size_t(1)), 0
        )
        for i, (flags, limit) in enumerate(
            [(0, 1048576), (1, 1048576), (4, 1048576), (5, 55)], 1
        ):
            self.assertEqual(self.send(11, i, 24, 16, limit, flags), 0)
            self.assertEqual(submit(), -1)
        self.assertEqual(self.send(11, 5, 24, 16, 56, 5), 0)
        self.assertEqual(submit(), 0)
        original = bytes(rgba)
        rgba[0] = 99
        self.assertEqual(lib.rzui_frame_begin(builder, c.c_size_t(0), c.c_size_t(0)), 0)
        self.assertEqual(self.read(), (3, struct.pack("<III", 5, 1, 56)))
        self.assertEqual(self.send(4, 1), 1)
        kind, body = self.read()
        self.assertEqual(kind, 12)
        self.assertEqual(
            body,
            struct.pack("<IIII", 5, 1, 1, 1)
            + original
            + struct.pack("<IIHHHHH", 5, 1, 0, 0, 0, 0, 1)
            + struct.pack("<HHHIIBH", 0, 0, 1, 0xFFFFFF, 0, 0, 1)
            + b"A",
        )
        self.assertEqual(self.send(6, 1, 0), 0)

    def test_cell_request_survives_layer_advertisement(self):
        self.connect()
        for generation, flags in enumerate([1, 5], 1):
            self.assertEqual(self.send(11, generation, 24, 16, 1048576, flags), 0)
            self.assertEqual(self.submit(generation), 0)
            self.assertEqual(
                self.read(), (3, struct.pack("<III", generation, generation, 18))
            )
            self.assertEqual(self.send(4, generation), 1)
            self.assertEqual(
                self.read(), (5, struct.pack("<II", generation, generation) + bytes(10))
            )
            self.assertEqual(self.send(6, generation, 0), 0)

    def test_pixels_require_capability_and_copy_exactly_one_image(self):
        self.connect()
        data = (c.c_ubyte * 8)(1, 2, 3, 4, 5, 6, 7, 8)

        def submit(width, height, length):
            return self.lib.rzui_submit_pixels(
                self.handle,
                self.event[3],
                c.c_uint32(width),
                c.c_uint32(height),
                data,
                c.c_size_t(length),
                c.byref(self.frame),
            )

        self.assertEqual(self.send(11, 1, 24, 16, 1048576, 0), 0)
        self.assertEqual(submit(2, 1, 8), -1)
        self.assertEqual(self.send(11, 2, 24, 16, 1048576, 1), 0)
        for shape in [
            (2, 1, 7),
            (2, 1, 9),
            (0, 1, 0),
            (2**32 - 1, 2**32 - 1, 4),
            (512, 512, 1048576),
            (1, 8193, 32772),
        ]:
            self.assertEqual(submit(*shape), -1)
        self.assertEqual(submit(2, 1, 8), 0)
        expected = bytes(data)
        data[0] = 99
        self.assertEqual(self.read(), (3, struct.pack("<III", 2, 1, 24)))
        self.assertEqual(self.submit(2), -6)
        self.assertEqual(self.send(4, 1), 1)
        self.assertEqual(self.read(), (10, struct.pack("<IIII", 2, 1, 2, 1) + expected))
        self.assertEqual(self.send(6, 1, 0), 0)
        self.assertEqual(self.submit(2), 0)
        self.assertEqual(self.read(), (3, struct.pack("<III", 2, 2, 18)))
        self.assertEqual(self.send(6, 2, 1), 0)
        self.assertEqual(list(self.event[:3]), [2, 2, 0])

    def test_visibility_generation_and_grant(self):
        self.connect()
        self.assertEqual(self.send(11, 1, 1, 1, 1048576, 2), 0)
        self.assertEqual(self.lib.rzui_panel_flags(self.handle), 2)
        self.assertEqual(self.submit(1), -7)
        self.assertEqual(self.send(11, 2, 24, 16, 1048576, 0), 0)
        self.assertEqual(self.submit(1), -7)
        self.assertEqual(self.submit(2, (c.c_uint32 * 4)(0, 0, 8, 8)), -1)
        self.assertEqual(self.submit(2), 0)
        self.assertEqual(self.read(), (3, struct.pack("<III", 2, 1, 18)))
        self.assertEqual(self.submit(2), -6)
        self.assertEqual(self.send(4, 1), 1)
        self.assertEqual(self.read(), (5, struct.pack("<II", 2, 1) + bytes(10)))
        self.assertEqual(self.send(6, 1, 0), 0)
        self.assertEqual(list(self.event[:3]), [2, 1, 1])
        self.assertEqual(self.send(8), 2)


if __name__ == "__main__":
    unittest.main()
