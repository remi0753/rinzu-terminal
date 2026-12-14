"""Summarize physical-display RZUI VM startup sessions."""

import argparse
import csv
import hashlib
from collections import defaultdict
import json
import math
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
        target = 1
        if "RZUI-DISPLAY " in section:
            target = int(unique(section, "RZUI-DISPLAY ").split()[0])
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
            elif fields[0] == "F" and int(fields[2]) == target:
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


def unique(text, prefix):
    values = [
        line[len(prefix) :] for line in text.splitlines() if line.startswith(prefix)
    ]
    if len(values) != 1:
        raise ValueError(f"missing or duplicate {prefix.strip()}")
    return values[0]


def first_frame_attempts(section):
    # The launch telemetry follows submission ID 1 even if a later Orbit
    # frame reaches the display first. Never charge its retries to a newer ID.
    surfaces = []
    retries = []
    detail = False
    for line in section.splitlines():
        if not line.startswith("CELL-LAUNCH "):
            continue
        _, phase, at = line.split()
        if phase.startswith("new-g"):
            detail = True
        if phase == "surface-done" or phase.startswith("retry-g"):
            stamp = float(at)
            if not math.isfinite(stamp) or stamp < 0:
                raise ValueError("invalid first frame mark")
            if phase == "surface-done":
                surfaces.append(stamp)
            else:
                if not surfaces or stamp < surfaces[-1] or not phase.endswith("-tag0"):
                    raise ValueError("invalid first frame retry")
                retries.append(stamp - surfaces[-1])
    if retries and not detail:
        raise ValueError("missing detailed first frame trace")
    return dict(
        detail=detail,
        frame1Surfaces=len(surfaces),
        frame1FirstRetryMs=round(retries[0], 6) if retries else None,
    )


def first_drawable(section, requested, shown):
    """Only classify drawables acquired before the first one actually shown."""
    samples = []
    for line in section.splitlines():
        if not line.startswith("CELL-DRAWABLE "):
            continue
        index, begin, acquired, stamp = map(int, line.split()[1:])
        previous = samples[-1][0] if samples else requested
        if index != len(samples) or not previous <= begin <= acquired:
            raise ValueError("missing or out-of-order Metal drawable")
        if stamp not in (-1_000_000_000, 0) and not max(acquired, shown) <= stamp:
            raise ValueError("invalid Metal presentation time")
        samples.append((acquired, stamp))
    if not samples:
        return {}  # Normal runs and traces made before drawable instrumentation.
    displayed = [i for i, (_, stamp) in enumerate(samples) if stamp == shown]
    if len(displayed) != 1:
        raise ValueError("missing or ambiguous first Metal presentation")
    index = displayed[0]
    return dict(
        firstShownIndex=index,
        priorDropped=sum(t == 0 for _, t in samples[:index]),
        priorPending=sum(t < 0 for _, t in samples[:index]),
        acquireToShownMs=duration(samples[index][0], shown),
    )


def comparison_session(text):
    """Validate the experimenter's plan against the launcher, manager and drawable."""
    from rzui_trials import sample_bytes, sha

    plan = json.loads(unique(text, "RZUI-PLAN "))
    host = plan.get("host")
    if host not in ("external", "test", "embedded"):
        raise ValueError("invalid display host")
    launch = int(unique(text, "RZUI-PROCESS "))
    session = int(unique(text, "RZUI-SESSION ").split()[0])
    if not 0 < launch <= session:
        raise ValueError("inconsistent process and workspace clocks")
    manifest = plan.get("manifest", "")
    if len(manifest) != 64 or any(ch not in "0123456789abcdef" for ch in manifest):
        raise ValueError("invalid VM manifest digest")
    sections = text.split("RZUI-SCENE ")[1:]
    names = (
        ["initial", "again", "modified"]
        if plan["condition"] == "initial"
        else [plan["condition"]]
    )
    if [s.splitlines()[0] for s in sections] != names:
        raise ValueError("missing, duplicate or misordered launches")
    rows = []
    for section, (name, _, times) in zip(sections, launches(text), strict=True):
        info = json.loads(unique(section, "RZUI-IDENTITY "))
        for field in ("trial", "sample", "engine", "home", "app", "bundled"):
            if not plan.get(field) or info.get(field) != plan[field]:
                raise ValueError(f"unexpected {field}")
        if (
            plan["engine"] != "vm"
            or unique(section, "worker ") != "vm"
            or info["condition"] != name
        ):
            raise ValueError("engine or condition mismatch")
        expected = sha(sample_bytes(plan["sample"], name))
        if expected != info["source"]:
            raise ValueError("input mismatch")
        if not info["cli"] or not info["path"]:
            raise ValueError("missing file number")
        direct = name != "shared"
        if (info["cli"] == info["bundled"]) != direct or info["install"] != (
            "direct" if direct else "cache"
        ):
            raise ValueError("installation mismatch")
        if rows and info["path"] != rows[0]["path"]:
            raise ValueError("the source path changed between launches")
        clean = section.replace("RZUI-TIMING ", "").replace("RZUI-STARTUP ", "")
        for label in (
            "exec ",
            "start ",
            "input ",
            "prepared ",
            "built ",
            "B ",
            "F 1 1 ",
        ):
            unique(clean, label)
        requested, shown = map(int, unique(section, "CELL-FIRST ").split())
        frame, presented = map(int, unique(section, "RZUI-DISPLAY ").split())
        # Orbit can publish several frames before Metal presents its first
        # drawable. Preserve the earlier submissions and match the shown ID.
        frames = [line.split() for line in clean.splitlines() if line.startswith("F ")]
        if frame < 1 or frame > len(frames) or presented != shown:
            raise ValueError("unmatched first displayed frame")
        last = int(unique(clean, "B "))
        for i, fields in enumerate(frames, 1):
            if len(fields) != 8 or list(map(int, fields[1:4])) != [i, i, 1]:
                raise ValueError("missing, duplicate or stale submission")
            done, arrived, submit = map(int, fields[4:7])
            if not last <= done <= arrived <= submit:
                raise ValueError("out of order submission")
            last = submit
        first_done = int(frames[0][4])
        times["B-first-done"] = duration(int(unique(clean, "B ")), first_done)
        times["first-done-displayed-done"] = duration(
            first_done, int(frames[frame - 1][4])
        )
        if name == "checked":
            unique(section, "RZUI-CHECK ")
        times["request-shown"] = duration(requested, shown)
        if not rows:
            times["process-session"] = duration(launch, session)
            times["process-shown"] = duration(launch, shown)
        rows.append(
            dict(
                info,
                host=host,
                manifest=plan["manifest"],
                shown=shown,
                frame=frame,
                superseded=frame - 1,
                ms=times,
                **first_frame_attempts(section),
                **first_drawable(section, requested, shown),
            )
        )
    return rows


def compare(logs, *, conditions, samples, trials):
    """Check every VM session and every requested trial ID."""
    if trials < 3 or not samples or not conditions:
        raise ValueError("at least three trials are required")
    expected = {
        ("vm", sample, condition, i)
        for sample in samples
        for condition in conditions
        for i in range(1, trials + 1)
    }
    actual = {}
    seen = set()
    fresh_apps = set()
    fresh_homes = set()
    stable = {}
    hosts = set()
    for text in logs:
        rows = comparison_session(text)
        first = rows[0]
        hosts.update((row["host"], row["detail"], row["manifest"]) for row in rows)
        if len(hosts) > 1:
            raise ValueError("mixed runtime manifests, display hosts or trace settings")
        engine, sample, condition, i = (
            first[x] for x in ("engine", "sample", "condition", "trial")
        )
        key = engine, sample, condition, i
        if key not in expected or key in actual:
            raise ValueError(f"unexpected or duplicate session {key}")
        for row in rows:
            if row["shown"] in seen:
                raise ValueError("duplicate displayed frame")
            seen.add(row["shown"])
        app = first["app"], first["bundled"]
        if condition in ("initial", "checked", "shared"):
            if any(part in fresh_apps for part in app):
                raise ValueError("fresh bundle was reused")
            fresh_apps.update(app)
        else:
            group = engine, sample, condition
            if stable.setdefault(group, app) != app:
                raise ValueError("bundle changed between sessions")
        if condition != "reopen":
            if first["home"] in fresh_homes:
                raise ValueError("fresh home was reused")
            fresh_homes.add(first["home"])
        elif (
            stable.setdefault((engine, sample, "home"), first["home"]) != first["home"]
        ):
            raise ValueError("reopened session changed home")
        actual[key] = rows
    if set(actual) != expected:
        raise ValueError(f"incomplete trial matrix: {len(actual)}/{len(expected)}")
    groups = defaultdict(list)
    for key, rows in sorted(actual.items()):
        for row in rows:
            groups[(row["engine"], row["sample"], row["condition"])].append(row)
    return groups


def summarize(groups):
    for label, rows in sorted(groups.items()):
        print(
            *label,
            "displayed IDs",
            *(r["frame"] for r in rows),
            "earlier submissions",
            sum(r["superseded"] for r in rows),
        )
        for phase in rows[0]["ms"]:
            values = [r["ms"][phase] for r in rows]
            print(
                *label,
                phase,
                "ms",
                len(values),
                *(
                    round(x, 3)
                    for x in (median(values), percentile95(values), max(values))
                ),
                "trials",
                *(round(x, 3) for x in values),
            )


def report_csv(groups, stream):
    """One row per physical launch. Leave inapplicable intervals empty."""
    records = []
    columns = {}
    for label, rows in sorted(groups.items()):
        for row in rows:
            record = {k: v for k, v in row.items() if k != "ms"}
            times = row["ms"]
            covered = sum(
                times[k]
                for k in (
                    "exec-start",
                    "start-input",
                    "input-prepared",
                    "prepared-built",
                    "built-B",
                    "B-first-done",
                    "first-done-displayed-done",
                    "done-arrived",
                    "arrived-submit",
                    "submit-shown",
                )
            )
            if abs(covered - times["exec-shown"]) > 0.000001:
                raise ValueError(f"incomplete phase accounting for {label}")
            record.update(
                {f"{k}_ms": f"{v:.6f}" for k, v in times.items() if k != "B-done"}
            )
            records.append(record)
            columns.update(dict.fromkeys(record))
    writer = csv.DictWriter(stream, fieldnames=list(columns), lineterminator="\n")
    writer.writeheader()
    writer.writerows(sorted(records, key=lambda r: r["shown"]))


# The VM4-03 records were sealed before retiring the original implementation.
REFERENCE_SHA256 = "88cb7b5f8c7df699009d668b566f5891e6a5df80b8706dd26d03b60758582716"


def release_gate(groups, reference):
    """Compare exec to actual presentation against the signed fixture baseline."""
    from rzui_trials import CONDITIONS, SAMPLES

    data = reference.read_bytes()
    if hashlib.sha256(data).hexdigest() != REFERENCE_SHA256:
        raise ValueError("unexpected reference measurements")
    previous = defaultdict(list)
    for row in csv.DictReader(data.decode().splitlines()):
        previous[row["sample"], row["condition"]].append(float(row["exec-shown_ms"]))
    required = {("vm", s, c) for s in SAMPLES for c in CONDITIONS}
    if set(groups) != required:
        raise ValueError("incomplete release matrix")
    failures = []
    for (_, sample, condition), rows in sorted(groups.items()):
        if len(rows) < 20 or any(r["host"] != "embedded" or r["detail"] for r in rows):
            raise ValueError(
                "need at least 20 trials per condition in the signed fixture without detailed tracing"
            )
        a = previous[sample, condition]
        if len(a) != 20:
            raise ValueError("incomplete reference measurements")
        b = [r["ms"]["exec-shown"] for r in rows]
        print(
            "exec-shown ms",
            sample,
            condition,
            "reference and VM (median, p95, max)",
            *(
                round(t, 3)
                for values in (a, b)
                for t in (median(values), percentile95(values), max(values))
            ),
        )
        if condition == "initial" and (
            median(b) > 150
            or median(b) >= median(a)
            or percentile95(b) >= percentile95(a)
        ):
            failures.append(sample)
    if failures:
        raise ValueError("startup requirement failed for " + ", ".join(failures))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", type=Path, nargs="+")
    parser.add_argument("--compare", action="store_true")
    parser.add_argument(
        "--reference",
        type=Path,
        help="enforce the VM4 release gate against the sealed VM4-03 CSV",
    )
    parser.add_argument(
        "--csv", type=Path, help="save validated per-trial comparison data"
    )
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--samples", default="hello,orbit")
    parser.add_argument("--conditions", default="initial,shared,same,reopen,checked")
    args = parser.parse_args()
    if args.compare or args.reference:
        groups = compare(
            (path.read_text() for path in args.logs),
            conditions=args.conditions.split(","),
            samples=args.samples.split(","),
            trials=args.trials,
        )
        if args.csv:
            with args.csv.open("x", newline="") as stream:
                report_csv(groups, stream)
        summarize(groups)
        if args.reference:
            release_gate(groups, args.reference)
        return
    groups = defaultdict(lambda: defaultdict(list))
    for path in args.logs:
        text = path.read_text()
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
