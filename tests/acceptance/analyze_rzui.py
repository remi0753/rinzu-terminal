"""Join Script tickets, ABI results and Metal drawables within one connection."""

import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
import csv
from pathlib import Path
from statistics import median

from analyze_cell_fps import (
    attach_drawables,
    duration,
    host_work,
    percentile95,
    playback,
    split_draws,
    trials,
)


def queue_depth(draws, hz):
    """GPU-complete images waiting just before presentation, including that image.

    Interpolate missed refreshes between actual Metal timestamps. A callback
    observed after display must never count as queued before that display.
    """
    if hz <= 0:
        return []
    shown = sorted(d["shown"] for d in draws if d.get("shown", 0) > 0)
    queued = [
        d
        for d in draws
        if "surface-done" in d and d["surface-done"] <= d.get("shown", 0)
    ]
    ready = sorted(d["surface-done"] for d in queued)
    retired = sorted(d["shown"] for d in queued)
    depth = []
    for i, at in enumerate(shown):
        cycles = max(1, round((at - shown[i - 1]) * hz / 1e9)) if i else 1
        if cycles > 2048:
            raise ValueError("excessive display gap")
        for missed in reversed(range(cycles)):
            tick = at - round(missed * 1e9 / hz)
            depth.append(
                (tick, bisect_right(ready, tick) - bisect_right(retired, tick - 1))
            )
    return depth


def input_latencies(lines, frames, first):
    presses = [int(line.split()[1]) for line in lines if line.startswith("RZUI-PRESS ")]
    keys = []
    for line in lines:
        if line.startswith("RZUI-KEY "):
            _, sent, received = line.split()
            keys.append(duration(int(sent), int(received)))
    # The marker is one target (five words and the five bytes of "press").
    marked = [i for i, data in frames.items() if data[-1] == 129648 + 25]
    if not (len(keys) == len(presses) == len(marked)):
        raise ValueError("incomplete input trace")
    panel = []
    for n, (press, i) in enumerate(zip(presses, marked)):
        if (
            i not in first
            or frames[i][2] < press
            or (n + 1 < len(presses) and first[i] >= presses[n + 1])
        ):
            raise ValueError("missing or out-of-order input presentation")
        panel.append(duration(press, first[i]))
    return panel, keys


def series(section):
    # One RZUI-SCENE is one connection. IDs restart between connections,
    # but increase even on a viewport change within the same connection.
    name = section.splitlines()[0]
    lines = section.split("RZUI-END", 1)[0].splitlines()

    def fields(label):
        rows = [line.split()[1:] for line in lines if line.startswith(label + " ")]
        if len(rows) != 1:
            raise ValueError(f"expected one {label} in {name}")
        return rows[0]

    start, end, count = map(int, fields("RZUI-WINDOW"))
    presented, total, drops, pending, hz, width, height = map(
        int, fields("RZUI-DISPLAY")
    )
    if (
        not 0 < start < end
        or min(presented, drops, pending) < 0
        or total != presented + drops + pending
        or total > 2048
    ):
        raise ValueError("inconsistent display window or counters")
    startup = float(fields("CELL-EXAMPLE")[-1].split("=")[-1])
    frames = {}
    acks = {}
    gaps = last_ticket = last_id = generation = last_sent = 0
    if name.startswith(("script-", "local-")):
        if "RZUI-FRAMES\n" not in section or "\nRZUI-END" not in section:
            raise ValueError("incomplete frame log")
        raw = section.split("RZUI-FRAMES\n", 1)[1].split("\nRZUI-END", 1)[0]
        for line in raw.splitlines():
            if not line:
                continue
            tag, *row = line.split()
            if tag == "F":
                ticket, frame, gen, done, arrived, sent, size = map(int, row)
                if (
                    ticket <= last_ticket
                    or frame <= last_id
                    or gen < generation
                    or gen < 1
                    or not 0 < done <= arrived <= sent
                    or sent <= last_sent
                ):
                    raise ValueError(
                        f"inconsistent ticket or clock for {name} frame {frame}"
                    )
                gaps += frame - last_id - 1 + ticket - last_ticket - 1
                frames[frame] = (ticket, gen, done, arrived, sent, size)
                last_ticket, last_id, generation, last_sent = ticket, frame, gen, sent
            elif tag == "A":
                frame, at = map(int, row[:2])
                if (
                    frame in acks
                    or frame not in frames
                    or at < frames[frame][4]
                    or row[2] not in ("true", "false")
                ):
                    raise ValueError("bad ABI result")
                acks[frame] = (at, row[2] == "true")
            elif tag not in ("B", "C"):
                raise ValueError("unexpected record")
        if not frames:
            raise ValueError("missing submissions")

    shown = defaultdict(list)
    work = {}
    phases = defaultdict(list)
    depth = []
    if count:
        if count not in (60, 1800) or name != "script-field":
            raise ValueError("unexpected fixed workload")
        (trace,) = trials(["CELL-TRIAL 1", *lines])
        records = {
            frame: split_draws(events) for frame, events in trace["host"].items()
        }
        draws = [d for _, attempts in records.values() for d in attempts]
        unmatched = attach_drawables(draws, trace["drawables"]) + abs(
            total - len(trace["drawables"])
        )
        depth = queue_depth(draws, hz)
        for frame, (updates, attempts) in records.items():
            for d in attempts:
                if "shown" in d:
                    shown[frame].append(d["shown"])
                    if d["shown"] > 0:
                        points = {**updates, **d}
                        work[frame, d["shown"]] = host_work(frame, points)
                        # F records the return from ui.submit. The host can
                        # see the offer before the client returns from it.
                        if frame in frames and "offer" in points:
                            phases["submit_return_to_offer"].append(
                                (points["offer"] - frames[frame][4]) / 1e6
                            )
                        for a, b in (
                            ("offer", "grant"),
                            ("grant", "received"),
                            ("received", "published"),
                            ("published", "draw"),
                            ("draw", "drawable"),
                            ("drawable", "acquired"),
                            ("acquired", "surface-done"),
                            ("surface-done", "shown"),
                        ):
                            if a not in points or b not in points:
                                raise ValueError(
                                    f"incomplete {a} to {b} for frame {frame}"
                                )
                            # Completion handlers can run after presentedTime.
                            phases[f"{a}_to_{b}"].append((points[b] - points[a]) / 1e6)
    else:
        for line in lines:
            if line.startswith("RZUI-SHOWN "):
                _, frame, ns = line.split()
                shown[int(frame)].append(int(ns))
        unmatched = abs(total - sum(map(len, shown.values())))
    positives = [t for items in shown.values() for t in items if t > 0]
    # A pending callback may publish its timestamp between the counter
    # snapshot and reading individual drawables. Keep the original cutoff.
    if not positives or not presented <= len(positives) <= presented + pending:
        raise ValueError("missing or inconsistent positive presentation timestamps")
    inside = {frame: data for frame, data in frames.items() if start <= data[4] < end}
    accepted = {
        frame
        for frame in inside
        if frame in acks and acks[frame][0] < end and acks[frame][1]
    }
    awaiting = sum(frame not in acks or acks[frame][0] >= end for frame in inside)
    first = {}
    repeats = late = edges = 0
    for frame, stamps in shown.items():
        valid = sorted(t for t in stamps if t > 0)
        if not valid:
            continue
        if frames and frame not in frames:
            unmatched += 1
            continue
        if frames and valid[0] < frames[frame][4]:
            raise ValueError("display precedes ABI submission")
        late += sum(t >= end for t in valid)
        if valid[0] < start or (frames and frame not in inside):
            edges += 1
            continue
        if valid[0] >= end:
            continue
        first[frame] = valid[0]
        repeats += sum(t < end for t in valid) - 1
        if frames and frame not in accepted:
            unmatched += 1
    ids = sorted(first)
    timestamps = [first[i] for i in ids]
    played, intervals, full_fps = playback(timestamps, count)
    host = [work[i, first[i]] for i in ids] if count else []
    panel, keys = input_latencies(lines, inside, first) if count else ([], [])
    latencies = [(first[i] - inside[i][2]) / 1e6 for i in ids[:played] if i in inside]
    missing = len(accepted - set(first))
    fps = len(intervals) * 1000 / sum(intervals) if intervals else 0
    host95 = percentile95(host) if host else None
    passed = (
        count in (60, 1800)
        and len(inside) == len(accepted) == len(ids) == count
        and not (
            gaps
            or drops
            or pending
            or repeats
            or unmatched
            or awaiting
            or edges
            or late
        )
        and hz == 60
        and fps >= 59
        and host95 is not None
        and host95 <= 12
        and (
            count != 1800
            or (
                end - timestamps[0] >= 30_000_000_000
                and played >= 59 * 30
                and full_fps >= 59
            )
        )
    )
    return dict(
        name=name,
        startup=startup,
        count=count,
        submitted=len(inside),
        accepted=len(accepted),
        displayed=played,
        drained=len(ids) - played,
        full_fps=full_fps,
        missing=missing,
        repeated=repeats,
        unmatched=unmatched,
        gaps=gaps,
        dropped=drops,
        pending=pending,
        awaiting=awaiting,
        late=late,
        edges=edges,
        fps=fps,
        intervals=intervals,
        host95=host95,
        host=host,
        phases=phases,
        depth=depth,
        panel=panel,
        keys=keys,
        latencies=latencies,
        passed=passed,
        resolution=f"{width}x{height}@{hz}",
        window=(start, end),
        pipe=[(arrival - done) / 1e6 for _, _, done, arrival, _, _ in inside.values()],
        submit=[
            (sent - arrival) / 1e6 for _, _, _, arrival, sent, _ in inside.values()
        ],
        sizes=[data[-1] for data in inside.values()],
    )


def report(result):
    r = result

    def stats(data):
        return (
            f"{median(data):.3f}/{percentile95(data):.3f}/{max(data):.3f}"
            if data
            else "-"
        )

    print(
        f"{r['name']} {r['resolution']} window={r['window']} launch_ms={r['startup']:.1f} "
        f"submitted={r['submitted']} accepted={r['accepted']} displayed={r['displayed']} drained={r['drained']} "
        f"missing={r['missing']} repeated={r['repeated']} unmatched={r['unmatched']} gaps={r['gaps']} "
        f"dropped={r['dropped']} pending={r['pending']} awaiting={r['awaiting']} late={r['late']} edges={r['edges']} "
        f"fps={r['fps']:.2f} full_fps={r['full_fps']:.2f} spacing_ms={stats(r['intervals'])} host_p95_ms={r['host95']} "
        f"view_ms={stats(r['latencies'])} pipe_ms={stats(r['pipe'])} submit_ms={stats(r['submit'])} "
        f"bytes={median(r['sizes']) if r['sizes'] else '-'}"
    )
    if r["count"]:
        print(
            f"host_ms={stats(r['host'])} panel_ms={stats(r['panel'])} pty_ms={stats(r['keys'])} "
            f"waiting={stats([n for _, n in r['depth']])} "
            + " ".join(
                f"{key}_ms={stats(values)}" for key, values in r["phases"].items()
            )
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", type=Path, nargs="+")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--scripts-only", action="store_true")
    group.add_argument("--fixed", action="store_true")
    parser.add_argument(
        "--require-target",
        action="store_true",
        help="require three complete trials per fixed duration",
    )
    parser.add_argument(
        "--queue-csv",
        type=Path,
        help="save the GPU-complete count at each refresh of fixed playback",
    )
    args = parser.parse_args()
    if args.queue_csv and not (args.fixed or args.require_target):
        parser.error("--queue-csv needs fixed playback")
    expected = [
        "flock",
        "local-flock",
        "script-flock",
        "fluid",
        "local-fluid",
        "script-fluid",
    ]
    if args.scripts_only:
        expected = ["script-flock", "script-fluid"]
    elif args.fixed or args.require_target:
        expected = ["script-field"]
    results = []
    for path in args.logs:
        sections = path.read_text().split("RZUI-SCENE ")[1:]
        names = [s.splitlines()[0] for s in sections]
        if not names or names != expected * (len(names) // len(expected)):
            parser.error(f"expected these scenes in each trial: {expected}")
        for section in sections:
            result = series(section)
            results.append(result)
            report(result)
    if args.queue_csv:
        with args.queue_csv.open("x", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(["window_start_ns", "refresh_ns", "waiting"])
            for result in results:
                writer.writerows(
                    (result["window"][0], tick, count)
                    for tick, count in result["depth"]
                )
    if args.require_target:
        # A second copy of a log is not another trial.
        counts = Counter(r["count"] for r in results)
        starts = {r["window"][0] for r in results}
        if (
            min(counts.values()) < 3
            or len(starts) != len(results)
            or not all(r["passed"] for r in results)
        ):
            parser.error("incomplete fixed trace or display target missed")


if __name__ == "__main__":
    main()
