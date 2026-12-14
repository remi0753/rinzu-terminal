"""Join Script tickets, ABI results and Metal drawables within one connection."""

import argparse
from bisect import bisect_right
from collections import defaultdict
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


def input_latencies(lines, frames, first, planned, start, end):
    presses = []
    keys = []
    for line in lines:
        if line.startswith("RZUI-KEY "):
            _, sent, received = line.split()
            keys.append((int(sent), int(received)))
        if line.startswith("RZUI-PRESS "):
            _, press = line.split()
            presses.append(int(press))
    # The first affected response carries only the "press" target. The
    # selection extension added two words to the fixed image envelope.
    base = 129656 if planned is not None else 129648
    marked = [i for i, data in frames.items() if data[-1] == base + 25]
    if planned is not None and any(
        data[-1] not in (base, base + 25) for data in frames.values()
    ):
        raise ValueError("unexpected fixed image or press target size")
    if not (len(keys) == len(presses) == len(marked)) or (
        planned is not None and len(keys) != planned
    ):
        raise ValueError(
            f"planned {planned} input pairs, got {len(presses)} presses, {len(marked)} marked responses, {len(keys)} PTY keys"
        )
    panel = []
    previous = start
    for (sent, received), press, i in zip(keys, presses, marked):
        if (
            not (previous <= sent <= received < press <= frames[i][2])
            or i not in first
            or not press <= first[i] < end
        ):
            raise ValueError(f"missing, duplicate or out-of-order input at frame {i}")
        panel.append(duration(press, first[i]))
        previous = first[i]
    return panel, [duration(sent, received) for sent, received in keys]


def step_budget(name, fraction, elapsed):
    """Reconstruct the example's accumulator independently of the draw markers."""
    fraction += min(50000, elapsed) / 1000000 * 60
    if name == "script-fluid":
        if not elapsed or fraction < 0.25:
            return 0, fraction, 0
        # Spend one step, retaining sub-tick credit after a late frame.
        lost = max(0, int(fraction - 1))
        return 1, fraction - (1 + lost), lost
    due = 0
    if elapsed:
        due = 1 if 0.25 <= fraction < 1.75 else min(3, max(0, int(fraction + 0.5)))
    return due, fraction - due, 0


def simulation(name, lines, frames, timing, first, planned, start, end):
    # A 20-byte target envelope plus the ASCII id. The distinct lengths
    # let the step marker and the gesture marker coexist unambiguously.
    markers = {
        129656 + step + gesture: (n, gesture)
        for step, n in ((0, 1), (21, 0), (22, 2), (23, 3))
        for gesture in (0, 25, 30, 35)
    }
    if len(markers) != 16 or planned not in (0, 10):
        raise ValueError("ambiguous simulation markers or missing input plan")
    strokes = [
        tuple(map(int, line.split()[1:]))
        for line in lines
        if line.startswith("RZUI-STROKE ")
    ]
    presses = [int(line.split()[1]) for line in lines if line.startswith("RZUI-PRESS ")]
    events = []
    normalized = {}
    steps = skipped = 0
    discarded = 0.0
    changed = []
    # The pause at frame eight preserves the simulation's fractional tick.
    # Include that remainder, but never count warm-up work or lost time.
    fraction = 0.0
    for index, (warm, _) in timing.items():
        if index in frames:
            break
        _, fraction, _ = step_budget(name, fraction, warm)
    for frame, row in frames.items():
        elapsed, distinct = timing[frame]
        if (
            not 0 <= elapsed <= 4294967295
            or distinct not in (0, 1)
            or row[-1] not in markers
        ):
            raise ValueError(f"invalid simulation response at {frame}")
        n, gesture = markers[row[-1]]
        if gesture:
            events.append((gesture, frame))
        normalized[frame] = (*row[:-1], 129656 + (25 if gesture == 25 else 0))
        if distinct and frame in first:
            changed.append(frame)
        steps += n
        discarded += max(0, elapsed - 50000)
        due, fraction, lost = step_budget(name, fraction, elapsed)
        if n != due:
            raise ValueError(f"wrong {name} step count at {frame}")
        discarded += lost * 1000000 / 60
        skipped += max(0, round(elapsed * 60 / 1000000) - 1)
    if len(strokes) != planned or len(presses) != planned or len(events) != 3 * planned:
        raise ValueError("missing or extra simulation input")
    for index, (press, (drag, release)) in enumerate(
        zip(presses, strokes, strict=True), 1
    ):
        if (
            not start < press < drag < release < end
            or abs(press - start - 2_000_000_000 * index) > 250_000_000
        ):
            raise ValueError("invalid stroke schedule")
        for (actual, frame), (expected, sent) in zip(
            events[3 * index - 3 : 3 * index],
            ((25, press), (30, drag), (35, release)),
            strict=True,
        ):
            if (
                actual != expected
                or not sent <= frames[frame][2]
                or frame not in first
                or first[frame] < sent
            ):
                raise ValueError(f"missing or misdirected gesture at {frame}")
    panel, keys = input_latencies(lines, normalized, first, planned, start, end)
    return (
        dict(
            steps=steps,
            missed=skipped,
            discarded_ms=discarded / 1000,
            unchanged=len(frames) - len(changed),
        ),
        changed,
        panel,
        keys,
    )


def series(section, require_target=False, *, realtime=False):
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
    if realtime and (count != 1800 or name not in ("script-flock", "script-fluid")):
        raise ValueError("unexpected real-time workload")
    timing = {}
    planned = None
    if require_target or any(line.startswith("RZUI-INPUTS ") for line in lines):
        (planned,) = map(int, fields("RZUI-INPUTS"))
        if planned not in (0, 10) or (planned and count != 1800) or not count:
            raise ValueError(f"invalid planned inputs {planned} for {count} frames")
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
    before = {}
    gaps = last_ticket = last_id = generation = last_sent = 0
    if name.startswith("script-"):
        if "RZUI-FRAMES\n" not in section or "\nRZUI-END" not in section:
            raise ValueError("incomplete frame log")
        raw = section.split("RZUI-FRAMES\n", 1)[1].split("\nRZUI-END", 1)[0]
        for line in raw.splitlines():
            if not line:
                continue
            tag, *row = line.split()
            if tag == "F":
                ticket, frame, gen, done, arrived, sent, size = map(
                    int, row[:7] if realtime else row
                )
                if realtime:
                    elapsed, distinct = map(int, row[7:])
                    timing[frame] = (elapsed, distinct)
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
            elif tag == "S":
                frame, at = map(int, row)
                if (
                    frame in before
                    or frame not in frames
                    or not frames[frame][3] <= at <= frames[frame][4]
                ):
                    raise ValueError(f"bad submit start for frame {frame}")
                before[frame] = at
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
        if count not in (60, 1800) or (not realtime and name != "script-field"):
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
                            if frame in before:
                                phases["receive_to_submit"].append(
                                    (before[frame] - frames[frame][3]) / 1e6
                                )
                                phases["submit_call"].append(
                                    (frames[frame][4] - before[frame]) / 1e6
                                )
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
    if count:
        for frame in inside:
            if frame not in records or len(records[frame][1]) != 1:
                unmatched += 1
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
        if frames and valid[0] < before.get(frame, frames[frame][4]):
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
    details = {}
    measured = ids
    if realtime:
        details, changed, panel, keys = simulation(
            name, lines, inside, timing, first, planned, start, end
        )
        # Anchor the window at the first actual presentation, even if
        # resuming the scene produced the same pixels as the last warm-up.
        measured = [i for i in changed if first[i] < timestamps[0] + 30_000_000_000]
        played = len(measured)
        _, intervals, _ = playback([first[i] for i in measured], 0)
        _, _, full_fps = playback([first[i] for i in changed], 0)
    elif count:
        panel, keys = input_latencies(lines, inside, first, planned, start, end)
    else:
        panel, keys = [], []
    latencies = [
        (first[i] - inside[i][2]) / 1e6 for i in measured[:played] if i in inside
    ]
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
        and (realtime or host95 <= 12)
        and (
            count != 1800
            or (
                end - timestamps[0] >= 30_000_000_000
                and played >= 59 * 30
                and (realtime or full_fps >= 59)
            )
        )
    )
    return dict(
        name=name,
        startup=startup,
        count=count,
        planned=planned,
        submitted=len(inside),
        accepted=len(accepted),
        displayed=played,
        drained=sum(t >= timestamps[0] + 30_000_000_000 for t in timestamps)
        if realtime
        else len(ids) - played,
        simulation=details,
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
    if r["simulation"]:
        print(" ".join(f"{k}={v}" for k, v in r["simulation"].items()))
    if r["count"]:
        print(
            f"inputs={len(r['panel'])}/{r['planned']} host_ms={stats(r['host'])} panel_ms={stats(r['panel'])} pty_ms={stats(r['keys'])} "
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
    group.add_argument(
        "--realtime",
        choices=("flock", "fluid"),
        help="check three real-time trials, excluding unchanged images",
    )
    parser.add_argument(
        "--require-target",
        action="store_true",
        help="require at least three distinct RZUI-WINDOW starts per fixed duration and RZUI-INPUTS plan (0, or 10 pairs over 30 seconds)",
    )
    parser.add_argument(
        "--queue-csv",
        type=Path,
        help="save the GPU-complete count at each refresh of fixed playback",
    )
    args = parser.parse_args()
    if args.realtime and args.require_target:
        parser.error("--require-target is only for fixed images")
    enforce = args.require_target or bool(args.realtime)
    if args.queue_csv and not (args.fixed or args.require_target):
        parser.error("--queue-csv needs fixed playback")
    expected = [
        "flock",
        "script-flock",
        "fluid",
        "script-fluid",
    ]
    if args.scripts_only:
        expected = ["script-flock", "script-fluid"]
    elif args.realtime:
        expected = ["script-" + args.realtime]
    elif args.fixed or args.require_target:
        expected = ["script-field"]
    results = []
    groups = defaultdict(list)
    starts = set()
    for path in args.logs:
        sections = path.read_text().split("RZUI-SCENE ")[1:]
        names = [s.splitlines()[0] for s in sections]
        if not names or names != expected * (len(names) // len(expected)):
            parser.error(f"expected these scenes in each trial: {expected}")
        for index, section in enumerate(sections, 1):
            trial = f"{path} trial {index}"
            try:
                result = series(section, enforce, realtime=bool(args.realtime))
            except (ValueError, IndexError, KeyError) as error:
                parser.error(f"{trial}: {error}")
            results.append(result)
            report(result)
            if enforce:
                start = result["window"][0]
                if start in starts:
                    parser.error(f"{trial}: duplicate RZUI-WINDOW start {start}")
                starts.add(start)
                groups[result["name"], result["count"], result["planned"]].append(trial)
    if args.queue_csv:
        with args.queue_csv.open("x", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(["window_start_ns", "refresh_ns", "waiting"])
            for result in results:
                writer.writerows(
                    (result["window"][0], tick, count)
                    for tick, count in result["depth"]
                )
    if enforce:
        if args.realtime and {r["planned"] for r in results} != {0, 10}:
            parser.error("real-time verification requires both input plans (0 and 10)")
        for (name, count, planned), trials_seen in groups.items():
            if len(trials_seen) < 3:
                parser.error(
                    f"{name}, frames={count}, inputs={planned}: need at least 3 independent trials, got {trials_seen}"
                )
        failed = [r["window"][0] for r in results if not r["passed"]]
        if failed:
            parser.error(
                f"incomplete trace or display target missed for trial starts {failed}"
            )


if __name__ == "__main__":
    main()
