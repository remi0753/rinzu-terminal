"""VM1 reference inputs. Only the original scripts and the public wire format
are needed to reproduce the oracle. No VM code is used to build expectations.
"""

from hashlib import sha256
import math
import os
import select
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

from cell_broker import ROOT, command, read_exact
from rzui_replay import event, words
from test_cell_tool import broker_directory
from test_rzui import ASSETS

SOURCES = {
    "hello": "912e20fb79b5236f2bb87b4d5d8bb26e348adb9a158c0d26d87dc8ea91dd1d52",
    "orbit": "af62409681ed3b6052ee9e5826495f182b09369f847c85cc0280a74e639ba5cf",
}
FRAMES = {
    "hello": "9fb2d7eb291dbeace075f73714d32ce92913803d02b9fe9aef7b1b0c4c4b14e2",
    "orbit": "6990523e6870ad4fb50cca509c5d2b7055b95f026200dca00c2d1f3033bd3d61",
}
TICK = 16667
# generation, viewport, elapsed us, events, expected centre and phase in ticks
ORBIT = (
    (1, 180, 0, [], (90, 90), 0),
    (1, 180, TICK, [], (90, 90), 1),
    (1, 180, TICK, [event(8, 48, 64)], (48, 64), 2),
    (1, 180, TICK, [event(9, 48, 64)], (48, 64), 3),
    (1, 180, TICK, [event(8, 180, 64)], (48, 64), 4),
    (2, 90, TICK, [], (48, 64), 4),
    (2, 90, TICK, [], (48, 64), 5),
)


def hello(columns):
    column = 1
    runs = []
    for char in "Hello, 世界":
        width = 2 if char in "世界" else 1
        if column + width > columns:
            break
        data = char.encode()
        runs.append(words(1, column, width, 0x75DBCE, 0x101722, 0, len(data)) + data)
        column += width
    return words(0, len(runs)) + b"".join(runs)


def orbit(center, ticks):
    phase = ticks * TICK / 1_000_000
    x = center[0] + 32 * math.cos(phase)
    y = center[1] + 32 * math.sin(phase)
    rgba = bytearray(bytes.fromhex("101722ff") * (180 * 180))
    for row in range(180):
        for col in range(180):
            if (col - x) ** 2 + (row - y) ** 2 <= 25:
                i = 4 * (row * 180 + col)
                rgba[i : i + 4] = bytes.fromhex("75dbceff")
    return words(1, 180, 180, len(rgba)) + rgba


def replay(test, args, env, name):
    with subprocess.Popen(
        args,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as child:
        digest = sha256()
        ticket = 0
        fd = child.stdout.fileno()

        def frame(generation, cols, rows, elapsed, inputs, fps, expected):
            nonlocal ticket
            ticket += 1
            packet = words(
                1, ticket, generation, 1, cols, rows, 1, 1048576, elapsed, len(inputs)
            )
            packet += b"".join(inputs)
            child.stdin.write(words(len(packet)) + packet)
            child.stdin.flush()
            (size,) = struct.unpack("<I", read_exact(fd, 4))
            test.assertEqual(size, 36 + len(expected))
            body = read_exact(fd, size)
            test.assertEqual(body[:16], words(ticket, generation, 1, fps))
            # Skip only the completion timestamp. Both examples have no targets or selection.
            test.assertEqual(body[24:36], words(0, 0, 0))
            test.assertTrue(
                body[36:] == expected,
                f"{name} frame {ticket}: {sha256(body[36:]).hexdigest()}",
            )
            digest.update(body[24:])
            child.stdin.write(words(12, 2, ticket, 1))

        try:
            test.assertEqual(read_exact(fd, 8), words(4, 0))
            if name == "hello":
                for gen, cols, rows in [(1, 80, 24), (2, 10, 2), (3, 80, 24)]:
                    frame(gen, cols, rows, 0, [], 0, hello(cols))
            else:
                for gen, side, dt, inputs, center, ticks in ORBIT:
                    frame(gen, side, side, dt, inputs, 60, orbit(center, ticks))
            output, err = child.communicate(words(4, 0), timeout=5)
            test.assertEqual((child.returncode, output), (0, b""), err)
            test.assertEqual(digest.hexdigest(), FRAMES[name])
            print(name, ticket, digest.hexdigest(), flush=True)
            return digest.digest()
        finally:
            if child.poll() is None:
                child.kill()


class Reference(unittest.TestCase):
    def test_direct(self):
        sdk = ASSETS / "cell-ui"
        tools = sdk / "rzui-tools"
        cli = tools / "rzui"
        scene = (tools / "rinzu-script").resolve()
        for name, digest in SOURCES.items():
            path = ASSETS / "rzui" / f"{name}.rzui"
            self.assertEqual(sha256(path.read_bytes()).hexdigest(), digest)
            self.assertEqual(
                path.read_bytes(), (ROOT / "examples/rzui" / path.name).read_bytes()
            )
            results = []
            for attempt in range(2):
                with (
                    self.subTest(name=name, attempt=attempt),
                    tempfile.TemporaryDirectory() as home,
                ):
                    entry = Path(home).resolve() / "replay"
                    env = dict(
                        HOME=home,
                        TMPDIR=home,
                        PATH="/usr/bin:/bin",
                        RINZU_RZUI_DEVELOPMENT="1",
                        RINZU_RZUI_TOOL=str(cli),
                        RINZU_CELL_UI_TOOL=str(sdk / "tool.sh"),
                    )
                    master, slave = os.openpty()
                    self.addCleanup(os.close, master)
                    self.addCleanup(os.close, slave)
                    with command(
                        self,
                        [
                            "/bin/sh",
                            "-c",
                            '"$1" run "$2" && echo ready && read -r value && echo "pty-$value"',
                            "replay",
                            cli,
                            path,
                        ],
                        stdin=slave,
                        cwd=home,
                        env=env,
                        directory=broker_directory(self),
                    ) as peer:
                        self.assertEqual(peer.read(), (9, struct.pack("<HH", 1, 56)))
                        peer.panel = True
                        peer.resize(80, 24)
                        first = peer.frame(pixels=name == "orbit")
                        (generated,) = Path(home).glob("rzui-*/entry")
                        entry.write_bytes(generated.read_bytes())
                        peer.result()
                        if name == "hello":
                            peer.quiet()
                            peer.resize(10, 2)
                            self.assertEqual(peer.text_frame(), "Hello, 世")
                            peer.result()
                            peer.quiet()
                            peer.resize(80, 24)
                            self.assertEqual(first, peer.frame(pixels=False))
                            peer.result()
                            peer.quiet()
                        peer.key(53)
                        stdout = peer.child.stdout.fileno()
                        self.assertEqual(read_exact(stdout, 6), b"ready\n")
                        self.assertFalse(select.select([stdout], [], [], 0)[0])
                        os.write(master, b"marker\n")
                        self.assertEqual(peer.finish(), (b"pty-marker\n", b""))
                    self.assertFalse(list(Path(home).glob("rzui-*")))
                    args = [
                        "/usr/bin/sandbox-exec",
                        "-D",
                        f"SCENE={scene}",
                        "-D",
                        f"INPUT={entry}",
                        "-f",
                        sdk / "drawing.sb",
                        scene,
                        "__script-host",
                        "run",
                        f"{scene}.resources",
                        entry,
                    ]
                    results.append(
                        replay(
                            self,
                            args,
                            dict(
                                RINZU_EVIDENCE_OUTPUT="/dev/null",
                                RINZU_TOOLCHAIN_ROOT=f"{scene}.resources/stdlib",
                            ),
                            name,
                        )
                    )
            self.assertEqual(len(results), 2)
            self.assertEqual(results[0], results[1])


if __name__ == "__main__":
    unittest.main()
