"""Join Script tickets, ABI results and Metal drawables within one connection."""

import argparse
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

from analyze_cell_fps import (
    attach_drawables,
    host_work,
    percentile95,
    playback,
    split_draws,
    trials,
)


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
            elif tag != "C":
                raise ValueError("unexpected record")
        if not frames:
            raise ValueError("missing submissions")

    shown = defaultdict(list)
    work = {}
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
        for frame, (updates, attempts) in records.items():
            for d in attempts:
                if "shown" in d:
                    shown[frame].append(d["shown"])
                    if d["shown"] > 0:
                        work[frame, d["shown"]] = host_work(frame, {**updates, **d})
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
    args = parser.parse_args()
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
