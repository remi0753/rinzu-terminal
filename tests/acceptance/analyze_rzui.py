"""Join the display probe and the renderer's monotonic, per-ticket timestamps."""

from math import ceil
from pathlib import Path
from statistics import median
import sys


def measure(section):
    name = section.splitlines()[0]
    lines = section.splitlines()
    startup = float(
        next(line for line in lines if line.startswith("CELL-EXAMPLE ")).split("=")[-1]
    )
    shown = {}
    for line in lines:
        if line.startswith("RZUI-SHOWN "):
            _, frame, ns = line.split()
            # The snapshot can include drawables still waiting for Metal.
            # Only a positive presentation time is evidence of display.
            if int(ns) > 0:
                shown.setdefault(int(frame), int(ns))
    _, count, _, dropped = next(
        line for line in lines if line.startswith("RZUI-DISPLAY ")
    ).split()
    print(f"{name:14} {startup:9.1f} {int(count)/30:6.2f} {dropped:>6}", end="")
    if "RZUI-FRAMES\n" not in section:
        print()
        return
    raw = section.split("RZUI-FRAMES\n", 1)[1].split("RZUI-END", 1)[0]
    transfers = []
    submissions = []
    totals = []
    copied = []
    last_ticket = last_frame = 0
    for line in raw.splitlines():
        ticket, frame, done, arrived, sent, size = map(int, line.split())
        if ticket <= last_ticket or frame <= last_frame:
            raise ValueError(f"non-monotonic ticket or frame for {name}")
        last_ticket, last_frame = ticket, frame
        if frame not in shown:
            continue
        if not (0 < done <= arrived <= sent <= shown[frame]):
            raise ValueError(f"invalid clock order for {name} frame {frame}")
        transfers.append((arrived - done) / 1e6)
        submissions.append((sent - arrived) / 1e6)
        totals.append((shown[frame] - done) / 1e6)
        copied.append(size)
    if len(totals) < int(count) * 0.95:
        raise ValueError(f"incomplete trace for {name}")
    print(
        f" {len(totals):5} {median(transfers):8.3f} {median(submissions):8.3f} {median(totals):8.3f} {sorted(totals)[ceil(len(totals)*.95)-1]:8.3f} {median(copied):9.0f}"
    )


if __name__ == "__main__":
    print(
        "scene           launch_ms    fps  drops pairs  pipe_ms offer_ms  view_ms  p95_ms  bytes/ipc"
    )
    scenes = Path(sys.argv[1]).read_text().split("RZUI-SCENE ")[1:]
    expected = [
        "flock",
        "local-flock",
        "script-flock",
        "fluid",
        "local-fluid",
        "script-fluid",
    ]
    if sys.argv[2:] == ["--scripts-only"]:
        expected = ["script-flock", "script-fluid"]
    names = [section.splitlines()[0] for section in scenes]
    if not names or names != expected * (len(names) // len(expected)):
        raise ValueError(f"each trial must contain these scenes in order: {expected}")
    for scene in scenes:
        measure(scene)
