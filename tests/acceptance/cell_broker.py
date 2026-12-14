"""A test terminal that runs an actual client and controls each frame result."""

import array
from contextlib import contextmanager, ExitStack
import os
from pathlib import Path
import select
import socket
import struct
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
LIBRARY = ROOT / "packages/cell-ui/librzui.1.dylib"
HEADER = struct.Struct("<4sHHI")


def read_exact(fd, count):
    received = bytearray()
    while len(received) < count:
        if not select.select([fd], [], [], 5)[0]:
            raise TimeoutError("missing client packet")
        data = os.read(fd, count - len(received))
        if not data:
            raise EOFError
        received.extend(data)
    return bytes(received)


class Broker:
    def __init__(self, test, child, reader, writer):
        self.test = test
        self.child = child
        self.reader = reader
        self.writer = writer
        self.id = 0
        self.generation = 0

    def read(self):
        magic, version, kind, size = HEADER.unpack(read_exact(self.reader, HEADER.size))
        self.test.assertEqual((magic, version), (b"RZUI", 1))
        self.test.assertLessEqual(size, 1048576)
        return kind, read_exact(self.reader, size)

    @staticmethod
    def packet(kind, *words):
        body = struct.pack(f"<{len(words)}I", *words)
        return HEADER.pack(b"RZUI", 1, kind, len(body)) + body

    def send(self, kind, *words):
        packet = self.packet(kind, *words)
        self.test.assertEqual(os.write(self.writer, packet), len(packet))

    def open(self, panel=False, *, edge=1, cells=56, limit=1048576, flags=1):
        self.panel = panel
        request = (9, struct.pack("<HH", edge, cells)) if panel else (1, bytes(4))
        self.test.assertEqual(self.read(), request)
        self.resize(56, 24, limit=limit, flags=flags)

    def resize(self, columns, rows, *, limit=1048576, flags=1):
        self.generation += 1
        if self.panel:
            self.send(11, self.generation, columns, rows, limit, flags)
        else:
            self.send(2, self.generation, columns, rows, limit)

    def frame(self, *, pixels=None, dimensions=(180, 180)):
        if pixels is None:
            pixels = self.panel
        kind, offer = self.read()
        self.test.assertEqual(kind, 3)
        generation, identifier, size = struct.unpack("<III", offer)
        self.test.assertEqual((generation, identifier), (self.generation, self.id + 1))
        self.id = identifier
        self.send(4, identifier)
        kind, body = self.read()
        self.test.assertEqual(kind, 10 if pixels else 5)
        self.test.assertEqual(len(body), size)
        self.test.assertEqual(body[:8], offer[:8])
        if pixels:
            self.test.assertEqual(size, 16 + 4 * dimensions[0] * dimensions[1])
            self.test.assertEqual(struct.unpack_from("<II", body, 8), dimensions)
            return body[16:]
        return body[18:]

    def layers(self, dimensions=(180, 180)):
        kind, offer = self.read()
        self.test.assertEqual(kind, 3)
        generation, identifier, size = struct.unpack("<III", offer)
        self.test.assertEqual((generation, identifier), (self.generation, self.id + 1))
        self.id = identifier
        self.send(4, identifier)
        kind, body = self.read()
        self.test.assertEqual(kind, 12)
        self.test.assertEqual(len(body), size)
        self.test.assertEqual(body[:8], offer[:8])
        self.test.assertEqual(struct.unpack_from("<II", body, 8), dimensions)
        end = 16 + 4 * dimensions[0] * dimensions[1]
        self.test.assertEqual(body[end : end + 16], offer[:8] + bytes(8))
        n = struct.unpack_from("<H", body, end + 16)[0]
        cells = {}
        offset = end + 18
        for _ in range(n):
            row, col, width, fg, bg, style, length = struct.unpack_from(
                "<HHHIIBH", body, offset
            )
            offset += 17
            self.test.assertNotIn((row, col), cells)
            cells[(row, col)] = (
                width,
                fg,
                bg,
                style,
                body[offset : offset + length].decode(),
            )
            offset += length
        self.test.assertEqual(offset, len(body))
        return body[16:end], cells

    def result(self, rejected=False):
        self.send(6, self.id, int(rejected))

    def text_frame(self):
        runs = self.frame(pixels=False)
        text = bytearray()
        while runs:
            size = struct.unpack_from("<H", runs, 15)[0]
            self.test.assertGreaterEqual(len(runs), 17 + size)
            text.extend(runs[17 : 17 + size])
            runs = runs[17 + size :]
        return text.decode()

    def key(self, code, frame=None, *, modifiers=0, text=""):
        data = (
            struct.pack(
                "<6I", self.id if frame is None else frame, 6, code, modifiers, 0, 0
            )
            + text.encode()
        )
        packet = HEADER.pack(b"RZUI", 1, 7, len(data)) + data
        self.test.assertEqual(os.write(self.writer, packet), len(packet))

    def keys(self, *codes):
        # One pipe write keeps the entire sequence on the same visible frame.
        data = b"".join(self.packet(7, self.id, 6, code, 0, 0, 0) for code in codes)
        self.test.assertEqual(os.write(self.writer, data), len(data))

    def quiet(self, seconds=0.1):
        self.test.assertFalse(
            select.select([self.reader], [], [], seconds)[0], "unexpected Offer or EOF"
        )

    def immediate(self, pixels, intervals=180, warmup=8):
        times = []
        for i in range(warmup + intervals + 1):
            self.frame(pixels=pixels)
            stamp = time.clock_gettime_ns(time.CLOCK_UPTIME_RAW)
            self.result()
            if i >= warmup:
                times.append(stamp)
        return [(b - a) / 1e6 for a, b in zip(times, times[1:])]

    def finish(self, status=0):
        stdout, stderr = self.child.communicate(timeout=8)
        self.test.assertEqual(self.child.returncode, status, stderr)
        return stdout, stderr


@contextmanager
def command(
    test,
    args,
    *,
    env=None,
    directory=None,
    cwd=None,
    timeout=8,
    stdin=None,
    pass_fds=(),
):
    with ExitStack() as stack:
        if directory is None:
            directory = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        address = str(directory / "attach")
        listener = stack.enter_context(socket.socket(socket.AF_UNIX))
        listener.bind(address)
        stack.callback(os.unlink, address)
        listener.listen()
        listener.settimeout(timeout)
        incoming, writer = os.pipe()
        reader, outgoing = os.pipe()
        for fd in (reader, writer):
            stack.callback(os.close, fd)
        try:
            child = stack.enter_context(
                subprocess.Popen(
                    args,
                    cwd=cwd,
                    stdin=stdin,
                    pass_fds=pass_fds,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    env=dict(
                        os.environ if env is None else env, RINZU_UI_SOCKET=address
                    ),
                )
            )
            stack.callback(lambda: child.kill() if child.poll() is None else None)
            while not select.select([listener], [], [], min(timeout, 0.1))[0]:
                timeout -= 0.1
                if child.poll() is not None:
                    test.fail(f"exited before connecting: {child.communicate()!r}")
                if timeout <= 0:
                    raise TimeoutError("client did not connect")
            conn, _ = listener.accept()
            with conn:
                conn.settimeout(5)
                test.assertEqual(conn.recv(5, socket.MSG_WAITALL), b"RZUI\x01")
                rights = array.array("i", (incoming, outgoing))
                conn.sendmsg(
                    [b"\x00"], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, rights)]
                )
        finally:
            os.close(incoming)
            os.close(outgoing)
        yield Broker(test, child, reader, writer)
