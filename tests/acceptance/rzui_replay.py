"""Replay the cell-scenes reference inputs through a restricted RZUI worker."""

from hashlib import sha256
import struct
import subprocess

from cell_broker import read_exact

REFERENCE = {
    "flock": "9a70ea2f7e450561749ccf787948df9dfc340be7768a0fee38170d04f8474728",
    "fluid": "cc76ce3150e0d37e7d6b3eefad8456f57772c3e3158211358ef2bac790bd3472",
    # Computed with the full-grid version before restricting dye advection.
    "fluid-edges": "aae535c5105d669f9c73848aef5c7ac9db7cfc88a6eaf554443fb49e75a7adbd",
}


def words(*args):
    return struct.pack(f"<{len(args)}I", *args)


def event(kind, x=0, y=0, key=0):
    return words(kind, key, 0, x, y, 0, 0, 0, 0, 0, 0)


def events(step):
    phase = step % 75
    if step in (6, 81):
        return [event(8, 4, 8)]
    if 7 <= phase <= 31 and step < 110:
        return [event(10, phase - 2, 3 + phase // 2)]
    if phase == 32:
        return [event(9, 29, 18)]
    keys = {36: 126, 45: 124, 110: 125, 120: 123}
    if step in keys:
        return [event(6, key=keys[step])]
    return []


def edge_events(step):
    # A one-to-one viewport exercises the outermost texels and odd starts.
    points = [(0, 0), (179, 0), (179, 179), (0, 179), (1, 77), (93, 178)]
    x, y = points[step // 20]
    phase = step % 20
    if phase == 0:
        return [event(8, x, y)]
    if phase <= 5:
        return [event(9 if phase == 5 else 10, 179 - x, 179 - y)]
    return []


def replay(test, name, scene, profile, source, *, diagnostics=subprocess.PIPE):
    path = scene.resolve()
    root = f"{path}.resources"
    entry = source.resolve()
    args = [
        "/usr/bin/sandbox-exec",
        "-D",
        f"SCENE={path}",
        "-D",
        f"INPUT={entry}",
        "-f",
        profile,
        path,
        "__script-host",
        "run",
        root,
        entry,
    ]
    env = {
        "RINZU_EVIDENCE_OUTPUT": "/dev/null",
        "RINZU_TOOLCHAIN_ROOT": f"{root}/stdlib",
    }
    with subprocess.Popen(
        args,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=diagnostics,
        env=env,
    ) as worker:
        ticket = 0
        generation = 1
        digest = sha256()
        edges = name == "fluid-edges"
        side = 180 if edges else 36

        def render(elapsed, inputs=(), rate=60):
            nonlocal ticket
            ticket += 1
            packet = words(
                1, ticket, generation, 1, side, side, 1, 1048576, elapsed, len(inputs)
            ) + b"".join(inputs)
            worker.stdin.write(words(len(packet)) + packet)
            worker.stdin.flush()
            fd = worker.stdout.fileno()
            (size,) = struct.unpack("<I", read_exact(fd, 4))
            test.assertEqual(size, 52 + 129600)
            body = read_exact(fd, size)
            test.assertEqual(body[:16], words(ticket, generation, 1, rate))
            test.assertEqual(body[24:52], words(0, 0, 0, 1, 180, 180, 129600))
            worker.stdin.write(words(12, 2, ticket, 1))
            return body[52:]

        try:
            test.assertEqual(read_exact(worker.stdout.fileno(), 8), words(4, 0))
            if not edges:
                render(0)
            for i in range(120 if edges else 180):
                frame = render(16667, edge_events(i) if edges else events(i))
                digest.update(frame)
                if not edges and i == 31:
                    space = [event(6, key=49)]
                    test.assertEqual(render(0, space, 0), frame)
                    generation += 1
                    test.assertEqual(render(500000, rate=0), frame)
                    test.assertEqual(render(0, [event(10, 4, 4)], 0), frame)
                    test.assertEqual(render(0, space), frame)
            output, err = worker.communicate(words(4, 0), timeout=3)
            test.assertEqual((worker.returncode, output), (0, b""), err)
            test.assertEqual(digest.hexdigest(), REFERENCE[name])
            print(name, digest.hexdigest(), flush=True)
        finally:
            if worker.poll() is None:
                worker.kill()
