"""Summarize physical-display RZUI startup sessions or child compiler traces."""

import argparse
from collections import defaultdict
import json
from pathlib import Path
from statistics import median

from analyze_cell_fps import duration, percentile95


def launches(text):
    sessions = [line for line in text.splitlines() if line.startswith("RZUI-SESSION ")]
    if len(sessions) != 1:
        raise ValueError("expected one workspace per file")
    _, start, ready, key = sessions[0].split()
    start, ready, key = map(int, (start, ready, key))
    records = text.split("RZUI-SCENE ")[1:]
    if not records:
        raise ValueError("no startup trials")
    previous = key
    seen = set()
    for index, section in enumerate(records):
        name, *lines = section.splitlines()
        marks = {}
        for line in lines:
            fields = (
                line.removeprefix("RZUI-TIMING ").removeprefix("RZUI-STARTUP ").split()
            )
            if not fields:
                continue
            label = fields[0]
            if label == "CELL-FIRST":
                marks["request"], marks["shown"] = map(int, fields[1:])
            elif label in (
                "start",
                "input",
                "prepared",
                "built",
                "exec",
                "B",
                "RZUI-CHECK",
            ):
                marks[label] = int(fields[1])
            elif fields[:3] == ["F", "1", "1"]:
                marks["done"], marks["arrived"], marks["submit"] = map(int, fields[4:7])
        order = [
            "request",
            "exec",
            "start",
            "input",
            "prepared",
            "built",
            "done",
            "arrived",
            "submit",
            "shown",
        ]
        if "B" in marks:
            order.insert(6, "B")
        if name == "checked":
            order.insert(1, "RZUI-CHECK")
        if not all(k in marks for k in order) or marks["request"] < previous:
            raise ValueError(f"incomplete or overlapping {name} launch")
        row = {
            f"{a}-{b}": duration(marks[a], marks[b]) for a, b in zip(order, order[1:])
        }
        row["exec-shown"] = duration(marks["exec"], marks["shown"])
        if name == "checked":
            row["check-shown"] = duration(marks["RZUI-CHECK"], marks["shown"])
        if index == 0:
            row["session-ready"] = duration(start, ready)
            row["ready-key"] = duration(ready, key)
            row["key-request"] = duration(key, marks["request"])
            row["session-key"] = duration(start, key)
            row["session-shown"] = duration(start, marks["shown"])
        previous = marks["shown"]
        yield name, name in seen, row
        seen.add(name)


def compiler(text):
    # Only count direct children of the driver, except for native_dlopen.
    # Its containing native_startup and jit.execute both include the load.
    spans = [
        json.loads(line.split("=", 1)[1])
        for line in text.splitlines()
        if line.startswith("RINZU_COMPILE_TIMING=")
    ]
    (root,) = [s for s in spans if s["phase"] == "driver.command"]
    execute = {
        s["id"]
        for s in spans
        if s["parent"] == root["id"] and s["phase"] == "jit.execute"
    }
    row = defaultdict(float)
    for s in spans:
        if s["parent"] == root["id"] or (
            s["parent"] in execute and s["phase"] == "jit.execute.native_dlopen"
        ):
            row[s["phase"]] += s["elapsed_ns"] / 1e6
    return {
        key: row[key]
        for key in (
            "frontend.package",
            "jit.managed.precompiled",
            "jit.managed.analysis",
            "jit.managed.lower",
            "jit.runtime.dlopen",
            "jit.execute.native_dlopen",
            "jit.managed.publish",
        )
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", type=Path, nargs="+")
    parser.add_argument(
        "--compiler",
        action="store_true",
        help="read RINZU_COMPILE_TIMINGS=1 stderr from one script host per file",
    )
    args = parser.parse_args()
    groups = defaultdict(lambda: defaultdict(list))
    for path in args.logs:
        text = path.read_text()
        if args.compiler:
            for phase, value in compiler(text).items():
                groups["worker"][phase].append(value)
        else:
            for name, repeated, row in launches(text):
                for phase, value in row.items():
                    if "session-shown" in row:
                        groups["session"][phase].append(value)
                    if not phase.startswith("session-") and phase not in (
                        "ready-key",
                        "key-request",
                    ):
                        label = f"{name} {'repeat' if repeated else 'first'}"
                        groups[label][phase].append(value)
    for label, phases in groups.items():
        print(label, "ms (n, first, median, p95)")
        for phase, values in phases.items():
            print(
                f"  {phase:18} {len(values):3} {values[0]:9.2f} {median(values):9.2f} {percentile95(values):9.2f}"
            )


if __name__ == "__main__":
    main()
