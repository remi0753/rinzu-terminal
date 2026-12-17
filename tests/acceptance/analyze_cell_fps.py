#!/usr/bin/env python3
"""Summarize the trace emitted by the physical-display cell UI test."""

import argparse
from collections import defaultdict
import json
import math
import statistics

# All endpoints are nanoseconds on the same host's uptime clock.
SECTIONS = (
    ("ABI submit call incl. binding", "abi_enter", "abi_return"),
    ("ABI submit to host offer", "abi_enter", "offer"),
    ("ABI submit to acceptance", "abi_enter", "client_ack"),
    ("Offer transport", "client_offer", "offer"),
    ("Host grant pacing", "offer", "grant"),
    ("Grant transport", "grant", "client_grant"),
    ("Frame transport", "submitted", "received"),
    ("Validation and worker dispatch", "received", "verified"),
    ("Wait for the prior frame", "verified", "surface-ready"),
    ("Publish after prior frame", "surface-ready", "published"),
    ("Result transport", "result", "client_ack"),
    ("Publish to clock tick", "published", "tick"),
    ("Clock to renderer admission", "tick", "admitted"),
    ("Publish to draw", "published", "draw"),
    ("CPU preparation", "draw", "painted"),
    ("Retained texture encode and completion", "painted", "texture-done"),
    ("Drawable acquire", "drawable", "acquired"),
    ("Surface encode and completion", "acquired", "surface-done"),
    ("GPU completion to display", "surface-done", "shown"),
    ("Frame send to display", "submitted", "shown"),
    ("Ready frame to display", "ready", "shown"),
)

HOST_WORK = (
    ("received", "verified"),
    ("surface-ready", "published"),
    ("draw", "texture-done"),
    ("surface", "surface-done"),
)
DIRECT_WORK = (*HOST_WORK[:2], ("draw", "direct-ready"), HOST_WORK[-1])


def duration(start, end):
    if not 0 < start <= end:
        raise ValueError(f"invalid uptime interval {start} -> {end}")
    return (end - start) / 1e6


def percentile95(values):
    return sorted(values)[math.ceil(len(values) * 0.95) - 1]


def trials(log):
    trial = None
    for line in log:
        if line.startswith("CELL-TRIAL "):
            if trial is not None:
                yield trial
            trial = {
                "number": line.split()[-1],
                "host": defaultdict(list),
                "drawables": [],
            }
        elif trial is None:
            continue
        elif line.startswith("CELL-FIRST "):
            if "first" in trial:
                raise ValueError(f"trial {trial['number']}: duplicate CELL-FIRST")
            trial["first"] = tuple(map(int, line.split()[1:]))
        elif line.startswith("CELL-CLIENT "):
            trial["client"] = json.loads(line.removeprefix("CELL-CLIENT "))
        elif line.startswith("CELL-HOST "):
            _, frame, phase, time = line.split()
            trial["host"][int(frame)].append((phase, int(time)))
        elif line.startswith("CELL-MARKS "):
            _, base, *marks = line.split()
            timestamp = int(base)
            if not marks or len(marks) % 3:
                raise ValueError("incomplete host timestamps")
            for i in range(0, len(marks), 3):
                frame, phase, delta = marks[i : i + 3]
                timestamp += int(delta)
                trial["host"][int(frame)].append((phase, timestamp))
        elif line.startswith("CELL-DRAWABLE "):
            trial["drawables"].append(tuple(map(int, line.split()[1:])))
    if trial is not None:
        yield trial


def split_draws(events):
    updates = {}
    draws = []
    samples = updates
    for phase, time in events:
        if phase == "tick":
            samples = {}
            draws.append(samples)
        samples[phase] = time
    return updates, draws


def attach_drawables(stamps, drawables):
    matched = set()
    for index, (begin, acquired, shown) in enumerate(drawables):
        for draw in stamps:
            if (
                "surface" in draw
                and "drawable" not in draw
                and draw["surface"] <= begin <= draw.get("surface-done", 0)
            ):
                draw.update(drawable=begin, acquired=acquired, shown=shown)
                matched.add(index)
                break
    return len(drawables) - len(matched)


def host_work(frame, points):
    work_intervals = DIRECT_WORK if "direct-ready" in points else HOST_WORK
    if not all(name in points for pair in work_intervals for name in pair):
        raise ValueError(f"incomplete host trace for {frame}")
    if any(
        points[b] > points[c]
        for (_, b), (c, _) in zip(work_intervals, work_intervals[1:])
    ):
        raise ValueError(f"overlapping host work for {frame}")
    return sum(duration(points[a], points[b]) for a, b in work_intervals)


def playback(times, count):
    if any(a >= b for a, b in zip(times, times[1:])):
        raise ValueError("non-increasing presentation times")
    # Both probes hold the last image for pending Metal callbacks. Check
    # completeness across the whole capture, but never add that tail to
    # the number of distinct IDs displayed during the first 30 seconds.
    played = len(times)
    if count == 1800 and times:
        played = sum(t < times[0] + 30_000_000_000 for t in times)
    intervals = [(b - a) / 1e6 for a, b in zip(times, times[1:played])]
    full_fps = (len(times) - 1) * 1e9 / (times[-1] - times[0]) if len(times) > 1 else 0
    return played, intervals, full_fps


def measure(trial, aggregate):
    client = trial["client"]
    timings = client["timings"]
    if (
        len(timings) != client["submitted"]
        or client["accepted"] != len(timings)
        or len(timings) < 2
    ):
        raise ValueError("incomplete frame counts")
    requested, first = trial["first"]
    launched, connecting, connected, ready = client["startup"]
    if not 0 < requested <= launched <= connecting <= connected <= ready <= first:
        raise ValueError("invalid startup trace")
    for name, start, end in (
        ("Shell submission to first display", requested, first),
        ("Exec to first display", launched, first),
        ("Exec to attach attempt", launched, connecting),
        ("Attach to first viewport", connecting, connected),
        ("First frame preparation", connected, ready),
        ("First ready frame to display", ready, first),
    ):
        aggregate[name].append(duration(start, end))
    host = trial["host"]
    records = {frame: split_draws(events) for frame, events in host.items()}
    draws = [draw for _, attempts in records.values() for draw in attempts]
    unmatched = attach_drawables(draws, trial["drawables"])
    shown_times = []
    skipped = []
    drawn_but_not_shown = []
    previous = {}
    seen = set()
    repeated = 0
    work = []
    for frame, scheduled, *stages in timings:
        # Grants and the body write happen inside the dylib. Only report the
        # public call boundary and event receipt for this client.
        if client.get("abi"):
            ready, returned, ack = stages
            endpoints = {"abi_enter": ready, "abi_return": returned}
        else:
            ready, granted, sent, flushed, ack = stages
            endpoints = {
                "client_offer": ready,
                "client_grant": granted,
                "submitted": sent,
            }
        if (
            frame in seen
            or scheduled <= 0
            or any(a > b for a, b in zip([scheduled, *stages], stages))
        ):
            raise ValueError("invalid frame sequence or timestamp")
        seen.add(frame)
        updates, attempts = records.get(frame, ({}, []))
        shown = [candidate for candidate in attempts if candidate.get("shown", 0) > 0]
        if shown:
            repeated += len(shown) - 1
            draw = min(shown, key=lambda entry: entry["shown"])
            shown_times.append(draw["shown"])
        elif attempts:
            draw = attempts[0]
            drawn_but_not_shown.append(frame)
        else:
            draw = {}
            skipped.append(frame)
        points = {
            **updates,
            **draw,
            "scheduled": scheduled,
            **endpoints,
            "ready": ready,
            "client_ack": ack,
        }
        if shown:
            total = host_work(frame, points)
            work.append(total)
            aggregate["Host work per frame"].append(total)
        if "offer" in points and not 0 <= points["offer"] - ready < 2_000_000_000:
            raise ValueError(
                "Host and client timestamps must use the same uptime clock"
            )
        for name, start, finish in SECTIONS:
            if points.get(start, 0) > 0 and points.get(finish, 0) > 0:
                # Display time can precede delivery of the GPU callback.
                if (
                    name == "GPU completion to display"
                    and points[finish] < points[start]
                ):
                    continue
                aggregate[name].append(duration(points[start], points[finish]))
        for phase in ("grant", "submitted", "abi_enter", "client_ack", "published"):
            if phase in points and phase in previous:
                aggregate[phase + " spacing"].append(
                    (points[phase] - previous[phase]) / 1e6
                )
        previous = points

    times = shown_times
    played, intervals, full_fps = playback(times, len(timings))
    aggregate["Display spacing"].extend(intervals)
    fps = 0
    if intervals:
        fps = len(intervals) * 1000 / sum(intervals)
        detail = f", {fps:.2f} fps, longest interval {max(intervals):.2f} ms"
    else:
        detail = ""
    print(
        f"Trial {trial['number']}: {len(times)}/{len(timings)} distinct frames displayed{detail}"
    )
    if len(timings) == 1800:
        print(
            f"  Distinct in 30 s: {played}, drain: {len(times) - played}, full fps: {full_fps:.2f}"
        )
    if skipped or drawn_but_not_shown or unmatched or repeated:
        print(
            f"  Before drawing: {skipped}, drawn without a presentation: {drawn_but_not_shown}, unmatched drawables: {unmatched}, repeated: {repeated}"
        )
    return (
        len(times) == len(timings)
        and (len(timings) != 1800 or (played >= 59 * 30 and full_fps >= 59))
        and not unmatched
        and not repeated
        and fps >= 59
        and percentile95(work) <= 12
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--require-target",
        action="store_true",
        help="require at least three distinct CELL-FIRST starts for each workload and length (60 or 1800 frames), 59+ fps and host P95 <= 12 ms",
    )
    parser.add_argument("trace", type=argparse.FileType("r"))
    args = parser.parse_args()
    try:
        observed = list(trials(args.trace))
    except ValueError as error:
        parser.error(str(error))
    if not observed or any(
        "client" not in trial
        or "first" not in trial
        or "timings" not in trial["client"]
        for trial in observed
    ):
        parser.error(
            "incomplete trace; run the display test with RINZU_TERMINAL_CELL_TRACE=1"
        )
    groups = defaultdict(list)
    starts = set()
    for trial in observed:
        client = trial["client"]
        if args.require_target:
            if len(trial["first"]) != 2 or trial["first"][0] in starts:
                parser.error(
                    f"trial {trial['number']}: invalid or duplicate CELL-FIRST start {trial['first']}"
                )
            starts.add(trial["first"][0])
        workload = client.get("workload", "dashboard")
        groups[workload, client.get("abi", False), client["submitted"]].append(trial)
    passed = True
    for (name, abi, count), group in groups.items():
        print(
            f"Workload {name}, abi={abi}, frames={count}, {group[0]['client'].get('frame_bytes', '?')} body bytes"
        )
        aggregate = defaultdict(list)
        try:
            passed &= summarize(group, aggregate, args.require_target)
        except ValueError as error:
            parser.error(f"{name}, frames={count}: {error}")
    if args.require_target and not passed:
        parser.error("display target missed")


def summarize(observed, aggregate, require_target=False):
    passes = []
    for trial in observed:
        try:
            passed = measure(trial, aggregate)
        except (KeyError, ValueError) as error:
            raise ValueError(f"trial {trial['number']}: {error}") from error
        if require_target and not passed:
            print(f"Trial {trial['number']} missed the display target")
        passes.append(passed)
    print(f"{'Section':43} {'Samples':>7} {'Median ms':>10} {'P95 ms':>10}")
    for section, values in aggregate.items():
        p95 = percentile95(values)
        print(
            f"{section:43} {len(values):7} {statistics.median(values):10.3f} {p95:10.3f}"
        )
    counts = {t["client"]["submitted"] for t in observed}
    starts = {t["first"][0] for t in observed}
    if require_target and (
        counts not in ({60}, {1800}) or len(starts) < 3 or len(starts) != len(observed)
    ):
        numbers = [t["number"] for t in observed]
        raise ValueError(
            f"trials {numbers}: need at least 3 independent trials of 60 or 1800 frames, got {len(starts)}"
        )
    return (
        all(passes)
        and counts in ({60}, {1800})
        and len(starts) >= 3
        and len(starts) == len(observed)
    )


if __name__ == "__main__":
    main()
