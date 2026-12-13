"""Generate the two ABI replay inputs and check deterministic output."""

from hashlib import sha256
from math import ceil
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
import os
import subprocess

EXAMPLES = Path(__file__).resolve().parents[2] / "build" / "examples"
SCENES = ("flock", "fluid")
FRAME_BYTES = 180 * 180 * 4


def generate(directory):
    result = subprocess.run(
        [EXAMPLES / "cell-scenes"],
        env={**os.environ, "RINZU_UI_REPLAY_DIR": str(directory), "RINZU_UI_LIVE": ""},
        stdout=subprocess.PIPE,
        text=True,
        check=True,
    )
    groups = {"gradient": [], "flock": [], "fluid": []}
    for line in result.stdout.splitlines():
        if line.startswith("PIXEL "):
            _, index, direct, callback, shade, pack = line.split()
            name = "gradient"
            row = [int(direct), int(callback), int(shade), int(pack)]
            row.append(sum(row[2:]))
        elif line.startswith("SCENE "):
            _, name, index, update, paint, pack = line.split()
            row = [int(update), int(paint), int(pack)]
            row.append(sum(row))
        else:
            continue
        if int(index) != len(groups[name]) or min(row) < 0:
            raise ValueError(f"Invalid scene timing {line}")
        groups[name].append(row)
    for name, rows in groups.items():
        if len(rows) != (60 if name == "gradient" else 180):
            raise ValueError(f"Incomplete run for {name}")
    return groups


def compare(name, second):
    path = EXAMPLES / f"{name}.rgba"
    unique = set()
    digest = sha256()
    with path.open("rb") as a, (second / path.name).open("rb") as b:
        for index in range(180):
            frame = a.read(FRAME_BYTES)
            if len(frame) != FRAME_BYTES or frame != b.read(FRAME_BYTES):
                raise ValueError(f"{name} differs or is truncated at frame {index}")
            digest.update(frame)
            unique.add(sha256(frame).digest())
        if a.read(1) or b.read(1) or len(unique) != 180:
            raise ValueError(f"Unexpected frame count or repeated image in {name}")
    print(name, digest.hexdigest())


def main():
    with TemporaryDirectory() as directory:
        first = generate(EXAMPLES)
        second = generate(Path(directory))
        for name in SCENES:
            compare(name, Path(directory))
    print("Scene and stage             n   median ms   p95 ms")
    for name, rows in first.items():
        stages = (
            ("rgba", "pixels", "shade", "snapshot", "shade+snapshot")
            if name == "gradient"
            else ("update", "paint", "snapshot", "total")
        )
        for stage, times in zip(stages, zip(*(rows + second[name]))):
            values = sorted(t / 1e6 for t in times)
            p95 = values[ceil(0.95 * len(values)) - 1]
            print(
                f"{name:9} {stage:14} {len(values):4} {median(values):10.4f} {p95:8.4f}"
            )


if __name__ == "__main__":
    main()
