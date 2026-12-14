"""Small deterministic traces for the display-latency accounting."""

import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from collections import defaultdict
from unittest.mock import patch

from analyze_cell_fps import measure, trials
from analyze_rzui import queue_depth, series, step_budget
from analyze_rzui_startup import launches
from profile_rzui_vm import read_timings


class VMProfile(unittest.TestCase):
    def test_nested_costs_and_protocol_ticket(self):
        log = (
            b"RZ-PROFILE update 20 7 0\n"
            b"RZ-PROFILE draw 30 3 10\n"
            b"RZ-PROFILE pack 12\n"
            b"RZ-PROFILE sent 1 5 8\n"
        )
        times = {1: {"request_to_ready": 65}}
        read_timings(io.BytesIO(log), times)
        self.assertEqual(times[1]["update_vm"], 13)
        self.assertEqual(times[1]["draw_vm"], 17)
        for bad in (
            log.replace(b"20 7", b"20 -7"),
            log.replace(b"30 3", b"30 23"),
            log.replace(b"pack 12", b"pack 16"),
            log.replace(b"sent 1", b"sent 2"),
            log.replace(b"update", b"draw"),
            log[: log.index(b"RZ-PROFILE sent")],
            log + log,
        ):
            with self.assertRaises(ValueError):
                read_timings(io.BytesIO(bad), {1: {"request_to_ready": 65}})


def sample(count=2, interval=16_666_667):
    data = {
        "first": (1, 100_000_001),
        "client": {
            "startup": [10_000_001, 20_000_001, 40_000_001, 50_000_001],
            "submitted": count,
            "accepted": count,
            "timings": [],
        },
        "host": {},
        "number": 1,
        "drawables": [],
    }
    for frame in range(1, count + 1):
        start = 200_000_000 + frame * interval

        def at(ms):
            return start + ms * 1_000_000

        data["client"]["timings"].append(
            [frame, start, start, at(2), at(3), at(4), at(10)]
        )
        stamps = [
            (1, "offer"),
            (2, "grant"),
            (4, "received"),
            (5, "verified"),
            (8, "surface-ready"),
            (9, "published"),
            (9, "result"),
            (10, "tick"),
            (10, "admitted"),
            (11, "draw"),
            (12, "painted"),
            (13, "texture-done"),
            (13, "surface"),
            (15, "surface-done"),
        ]
        data["host"][frame] = [(k, at(t)) for t, k in stamps]
        data["drawables"].append((at(13), at(14), at(17)))
    return data


def script_log(shown, ids=(1, 2), start=100000000, end=400000000):
    lines = [
        "script-flock",
        "CELL-EXAMPLE rzui exec_to_first_ms=10",
        f"RZUI-WINDOW {start} {end} 0",
        f"RZUI-DISPLAY {sum(t > 0 for _, t in shown)} {len(shown)} {sum(t == 0 for _, t in shown)} {sum(t < 0 for _, t in shown)} 60 180 180",
    ]
    lines.extend(f"RZUI-SHOWN {i} {t}" for i, t in shown)
    lines.append("RZUI-FRAMES")
    for frame in ids:
        when = 200000000 + frame * 16666667
        lines += [
            f"F {frame} {frame} 1 {when} {when + 1} {when + 2} 129648",
            f"A {frame} {when + 3} true",
        ]
    return "\n".join(lines + ["RZUI-END"])


class ScriptTrace(unittest.TestCase):
    times = [(1, 233666667), (2, 250333334)]

    def test_unique_presentations_and_abi_spacing(self):
        log = script_log(self.times + [(2, 270000000)])
        first = series(log)
        self.assertEqual(first["repeated"], 1)
        self.assertEqual(first["displayed"], 2)
        self.assertAlmostEqual(first["fps"], 60, places=4)
        abi = defaultdict(list)
        with contextlib.redirect_stdout(io.StringIO()):
            measure(sample(), abi)
        self.assertEqual(first["intervals"], abi["Display spacing"])
        # A second connection starts both counters from one again.
        self.assertEqual(series(script_log(self.times))["repeated"], 0)

    def test_boundaries_and_pending(self):
        for stamp in (0, -1, 400000000, 420000000):
            result = series(script_log([self.times[0], (2, stamp)]))
            self.assertEqual((result["displayed"], result["missing"]), (1, 1))
            self.assertEqual(result["late"], int(stamp >= 400000000))
        result = series(script_log(self.times, start=230000000))
        self.assertEqual((result["edges"], result["displayed"]), (1, 1))
        self.assertEqual(series(script_log(self.times[:1]))["missing"], 1)

    def test_gap_unknown_id_and_clock_reversal(self):
        result = series(script_log([(1, 233666667), (3, 270000000)], ids=(1, 3)))
        self.assertGreater(result["gaps"], 0)
        self.assertEqual(series(script_log([(3, 270000000)]))["unmatched"], 1)
        with self.assertRaises(ValueError):
            series(script_log([(1, 250000000), (2, 245000000)]))
        with self.assertRaises(ValueError):
            series(script_log([(1, 20), (2, 245000000)]))

    def fixed_trace(self, count, end, interval=16_666_667):
        data = sample(count + 8, interval)
        lines = [
            "script-field",
            "CELL-EXAMPLE rzui exec_to_first_ms=10",
            f"RZUI-WINDOW 345000000 {end} {count}",
            f"RZUI-DISPLAY {count} {count} 0 0 60 900 1120",
        ]
        for frame, marks in data["host"].items():
            if frame <= 8:
                continue
            lines.extend(f"CELL-HOST {frame} {name} {t}" for name, t in marks)
            draw, acquired, shown = data["drawables"][frame - 1]
            lines.append(f"CELL-DRAWABLE {draw} {acquired} {shown}")
        lines.append("RZUI-FRAMES")
        for frame, when, _, _, sent, _, ack in data["client"]["timings"]:
            lines.extend(
                [
                    f"F {frame} {frame} 1 {when} {when + 1} {sent} 129656",
                    f"A {frame} {ack} true",
                ]
            )
        lines.append("RZUI-END")
        return "\n".join(lines), shown

    def test_fixed_trace_requires_both_acceptance_and_display(self):
        trace, shown = self.fixed_trace(60, 1500000000)
        self.assertTrue(series(trace)["passed"])
        self.assertFalse(
            series(trace.replace("true\nRZUI-END", "false\nRZUI-END"))["passed"]
        )
        late = series(trace.replace("1500000000", str(shown)))
        self.assertEqual((late["displayed"], late["missing"], late["late"]), (59, 1, 1))
        self.assertFalse(late["passed"])
        self.assertFalse(series(trace.replace(" 60 900", " 30 900"))["passed"])

    def test_submit_start_and_host_offer_can_precede_return(self):
        trace, _ = self.fixed_trace(60, 1500000000)
        trace = trace.replace("\nA 9 ", "\nS 9 350500000\nA 9 ")
        result = series(trace)
        self.assertTrue(result["passed"])
        self.assertEqual(len(result["phases"]["submit_call"]), 1)
        self.assertLess(result["phases"]["submit_return_to_offer"][0], 0)
        for stamp in ("0", "355000000", "350500000\nS 9 350500000"):
            with self.assertRaisesRegex(ValueError, "submit start"):
                series(trace.replace("S 9 350500000", "S 9 " + stamp))

    def test_queue_counts_missed_cycles_and_late_gpu_callbacks(self):
        draws = [
            {"surface-done": 1, "shown": 100000000},
            {"surface-done": 2, "shown": 133333333},
            {"surface-done": 150000001, "shown": 150000000},
            {"surface-done": 155000000, "shown": 166666667},
        ]
        self.assertEqual([n for _, n in queue_depth(draws, 60)], [2, 1, 1, 0, 1])

    def test_input_must_reach_the_marked_image_and_pty(self):
        trace, _ = self.fixed_trace(60, 1500000000)
        trace = trace.replace("129656", "129648").replace(
            "RZUI-FRAMES",
            "RZUI-PRESS 350000000\nRZUI-KEY 346000000 347000000\nRZUI-FRAMES",
        )
        with self.assertRaises(ValueError):
            series(trace)
        trace = trace.replace("129648\nA 9 ", "129673\nA 9 ")
        r = series(trace)
        self.assertEqual(r["keys"], [1])
        self.assertAlmostEqual(r["panel"][0], 17.000003)
        self.assertEqual(r["phases"]["surface-done_to_shown"], [2] * 60)
        self.assertEqual(r["phases"]["submit_return_to_offer"], [-2] * 60)
        with self.assertRaises(ValueError):
            series(trace.replace("RZUI-PRESS 350000000", "RZUI-PRESS 360000000"))

    def test_simulation_excludes_unchanged_images_and_bad_markers(self):
        trace, _ = self.fixed_trace(1800, 30_745_000_000)
        trace = (
            trace.replace("script-field", "script-fluid")
            .replace("RZUI-FRAMES", "RZUI-INPUTS 0\nRZUI-FRAMES")
            .replace("129656\n", "129656 16667 1\n")
        )
        self.assertTrue(series(trace, realtime=True)["passed"])
        with self.assertRaises(ValueError):
            series(trace, True)
        stalled = trace.replace("16667 1\n", "16667 0\n", 50)
        result = series(stalled, realtime=True)
        self.assertFalse(result["passed"])
        self.assertEqual(result["displayed"], 1758)
        self.assertEqual(result["simulation"]["unchanged"], 42)
        with self.assertRaises(ValueError):
            series(trace.replace("129656", "129680"), realtime=True)
        with self.assertRaises(ValueError):
            series(trace.replace("129656", "129681"), realtime=True)
        flock = trace.replace("script-fluid", "script-flock")
        self.assertTrue(series(flock, realtime=True)["passed"])
        with self.assertRaisesRegex(ValueError, "step count"):
            series(flock.replace("129656 16667", "129677 16667"), realtime=True)

    def test_bounded_steps_keep_the_fraction_across_small_timing_errors(self):
        count, residual, lost = step_budget("script-flock", 0, 16000)
        self.assertEqual((count, lost), (1, 0))
        self.assertAlmostEqual(residual, -0.04)
        self.assertEqual(step_budget("script-flock", residual, 0), (0, residual, 0))
        self.assertEqual(step_budget("script-flock", 0, 100000), (3, 0, 0))
        self.assertEqual(step_budget("script-fluid", 0, 100000), (1, 0, 2))
        self.assertEqual(step_budget("script-flock", -0.6, 10000), (0, 0, 0))
        self.assertEqual(step_budget("script-flock", 0.5, 25000), (2, 0, 0))

    def test_fluid_discards_only_complete_excess_steps(self):
        def step(credit, us):
            return step_budget("script-fluid", credit, us)

        self.assertEqual(step(0.25, 25000), (1, 0.75, 0))
        self.assertEqual(step(0.75, 0), (0, 0.75, 0))
        self.assertEqual(step(0.50, 25000), (1, 0, 1))
        self.assertEqual(step(0.75, 50000), (1, 0.75, 2))
        count, credit, lost = step(0, 30000)
        self.assertEqual((count, lost), (1, 0))
        self.assertAlmostEqual(credit, 0.8)
        count, credit, lost = step(credit, 6000)
        self.assertEqual((count, lost), (1, 0))
        self.assertAlmostEqual(credit, 0.16)
        self.assertEqual(step(credit, 1000), (0, credit + 0.06, 0))

    def test_drain_does_not_extend_the_30_second_window(self):
        trace, shown = self.fixed_trace(1800, 30_745_000_000, 16_700_000)
        result = series(trace)
        self.assertTrue(result["passed"])
        self.assertEqual((result["displayed"], result["drained"]), (1797, 3))
        self.assertEqual(len(result["intervals"]), 1796)
        lost = series(trace.replace("30745000000", str(shown)))
        self.assertFalse(lost["passed"])
        self.assertEqual((lost["missing"], lost["late"]), (1, 1))


class TargetCLI(unittest.TestCase):
    @staticmethod
    def abi(count, trial):
        data = sample(count)
        client = data["client"]
        client.update(workload="abi", abi=True)
        client["timings"] = [
            [frame, ready, begin, end, ack]
            for frame, ready, begin, _, _, end, ack in client["timings"]
        ]
        lines = [
            f"CELL-TRIAL {trial}",
            f"CELL-FIRST {trial} 100000001",
            "CELL-CLIENT " + json.dumps(client),
        ]
        for frame, marks in data["host"].items():
            lines.extend(f"CELL-HOST {frame} {name} {t}" for name, t in marks)
        lines.extend(f"CELL-DRAWABLE {a} {b} {c}" for a, b, c in data["drawables"])
        return "\n".join(lines) + "\n"

    @staticmethod
    def script(count, trial, planned=0, actual=0):
        trace, _ = ScriptTrace().fixed_trace(count, 31_000_000_000)
        trace = trace.replace(
            "RZUI-WINDOW 345000000", f"RZUI-WINDOW {345000000 + trial}"
        )
        records = [f"RZUI-INPUTS {planned}"]
        for i in range(actual):
            frame = 19 + i * 120
            t = 200000000 + frame * 16666667
            records += [f"RZUI-KEY {t - 5} {t - 4}", f"RZUI-PRESS {t - 3}"]
            trace = trace.replace(f"129656\nA {frame} ", f"129681\nA {frame} ")
        return (
            "RZUI-SCENE "
            + trace.replace("RZUI-FRAMES", "\n".join(records + ["RZUI-FRAMES"]))
            + "\n"
        )

    def cli(self, script, logs, ok):
        tool = "analyze_rzui.py" if script else "analyze_cell_fps.py"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "trial.log"
            path.write_text("".join(logs))
            result = subprocess.run(
                [
                    sys.executable,
                    Path(__file__).with_name(tool),
                    "--require-target",
                    path,
                ],
                capture_output=True,
                text=True,
            )
        if ok:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn("trial", result.stderr.lower())
        return result.stderr

    def test_trials_per_duration_and_workload(self):
        for script, emit in ((False, self.abi), (True, self.script)):
            for count in (60, 1800):
                logs = [emit(count, i) for i in (1, 2, 3)]
                for n in (1, 2, 3):
                    with self.subTest(script=script, count=count, n=n):
                        self.cli(script, logs[:n], n == 3)
                duplicate = logs[0].replace("CELL-TRIAL 1", "CELL-TRIAL 3")
                self.assertIn(
                    "duplicate", self.cli(script, logs[:2] + [duplicate], False)
                )
            mixed = [emit(60, 1), emit(60, 2), emit(1800, 3)]
            self.cli(script, mixed, False)
        self.cli(
            False,
            [
                self.abi(60, 1),
                self.abi(60, 2),
                self.abi(60, 3).replace('"workload": "abi"', '"workload": "flock"'),
            ],
            False,
        )

    def test_input_plan(self):
        good = [self.script(1800, i, 10, 10) for i in (1, 2, 3)]
        self.cli(True, good, True)
        for n in (0, 1, 9, 11):
            with self.subTest(actual=n):
                bad = [self.script(1800, i, 10, n) for i in (1, 2, 3)]
                self.assertIn("planned 10", self.cli(True, bad, False))
                self.cli(True, good[:2] + bad[-1:], False)
        self.cli(True, good[:2] + [self.script(1800, 3)], False)
        self.cli(True, [self.script(60, 1, 10)], False)
        self.cli(True, [self.script(1800, 1, 0, 10)], False)
        base = good[2]
        for label in ("RZUI-INPUTS", "RZUI-PRESS", "RZUI-KEY"):
            line = next(s for s in base.splitlines() if s.startswith(label))
            for replacement in ("", line + "\n" + line):
                self.cli(True, [base.replace(line, replacement), *good[:2]], False)
        for bad in (
            base.replace("129681", "129656", 1),
            base.replace("129656\nA 20 ", "129681\nA 20 "),
            base.replace("129681\nA 139 ", "129656\nA 139 ").replace(
                "129656\nA 20 ", "129681\nA 20 "
            ),
            base.replace("RZUI-INPUTS 10", "RZUI-INPUTS 1"),
        ):
            self.cli(True, [bad, *good[:2]], False)


class StartupTrace(unittest.TestCase):
    def test_embedded_runner_is_bound_to_the_selected_fixture(self):
        from compare_rzui import display_runner

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict("os.environ", RINZU_RZUI_DISPLAY_RUNNER="/external"),
        ):
            app = Path(tmp) / "test.app"
            marker = app / "Contents/Resources/app/assets/rzui-display-test.txt"
            marker.parent.mkdir(parents=True)
            marker.write_text("unknown\n")
            with self.assertRaises(ValueError):
                display_runner(app, embedded=True)
            marker.write_text("displayFps 1\n")
            self.assertEqual(
                display_runner(app, embedded=True),
                (str(app / "Contents/MacOS/rinzu_terminal"), "embedded"),
            )
            self.assertEqual(
                display_runner(app, embedded=False), ("/external", "external")
            )

    def test_release_gate(self):
        from analyze_rzui_startup import release_gate
        from rzui_trials import CONDITIONS, SAMPLES, sha

        data = b"sample,condition,exec-shown_ms\n" + b"".join(
            f"{s},{c},410\n".encode()
            for s in SAMPLES
            for c in CONDITIONS
            for _ in range(20)
        )
        groups = {
            ("vm", s, c): [
                dict(ms={"exec-shown": 150}, host="embedded", detail=False)
                for _ in range(20)
            ]
            for s in SAMPLES
            for c in CONDITIONS
        }
        with (
            tempfile.TemporaryDirectory() as directory,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            reference = Path(directory) / "sealed.csv"
            reference.write_bytes(data)
            with self.assertRaisesRegex(ValueError, "reference"):
                release_gate(groups, reference)
            with patch("analyze_rzui_startup.REFERENCE_SHA256", sha(data)):
                release_gate(groups, reference)
                key = ("vm", "orbit", "initial")
                rows = groups[key]
                for r in rows[:2]:
                    r["ms"]["exec-shown"] = 410
                with self.assertRaisesRegex(ValueError, "orbit"):
                    release_gate(groups, reference)
                for r in rows:
                    r["ms"]["exec-shown"] = 151
                with self.assertRaisesRegex(ValueError, "orbit"):
                    release_gate(groups, reference)
                rows.pop()
                with self.assertRaisesRegex(ValueError, "20 trials"):
                    release_gate(groups, reference)
                del groups[key]
                with self.assertRaisesRegex(ValueError, "incomplete"):
                    release_gate(groups, reference)

    def test_vm_startup_matrix(self):
        from rzui_trials import sample_bytes, sha
        from analyze_rzui_startup import compare, report_csv

        def log(i):
            key = f"vm-{i}"
            info = dict(
                engine="vm",
                trial=i,
                sample="hello",
                condition="checked",
                bundled="cli" + key,
                app="app" + key,
                home="home" + key,
            )
            record = dict(
                info,
                cli=info["bundled"],
                path="file" + key,
                install="direct",
                source=sha(sample_bytes("hello", "checked")),
            )
            shown = 1000 * i
            return f"""RZUI-PLAN {json.dumps(dict(info, host="test", manifest="a" * 64))}
RZUI-PROCESS 1
RZUI-SESSION 3 6 8
RZUI-SCENE checked
CELL-FIRST 10 {shown}
RZUI-IDENTITY {json.dumps(record)}
RZUI-DISPLAY 1 {shown}
RZUI-TIMING start 55
input 60
prepared 70
built 80
worker vm
exec 50
RZUI-CHECK 20
RZUI-STARTUP B 82
F 1 1 1 85 90 95 301
"""

        logs = [log(i) for i in (1, 2, 3)]

        def collect(values, n=3):
            return compare(values, samples=["hello"], conditions=["checked"], trials=n)

        result = collect(logs)
        self.assertEqual(len(result["vm", "hello", "checked"]), 3)
        embedded = [
            text.replace('"host": "test"', '"host": "embedded"') for text in logs
        ]
        first = collect(embedded)["vm", "hello", "checked"][0]
        self.assertEqual(first["ms"]["process-session"], 2 / 1e6)
        self.assertEqual(first["ms"]["process-shown"], 999 / 1e6)
        trace = (
            "CELL-LAUNCH new-g1-tag0 0.00004\n"
            "CELL-LAUNCH surface-done 0.0001\n"
            "CELL-LAUNCH retry-g1-tag0 0.0003\n"
            "CELL-LAUNCH surface-done 0.0004\n"
        )
        detailed = [text + trace for text in embedded]
        first = collect(detailed)["vm", "hello", "checked"][0]
        self.assertEqual(first["frame1Surfaces"], 2)
        self.assertEqual(first["frame1FirstRetryMs"], 0.0002)
        draws = (
            "CELL-DRAWABLE 0 100 125 0\n"
            "CELL-DRAWABLE 1 150 175 -1000000000\n"
            "CELL-DRAWABLE 2 200 225 1000\n"
            "CELL-DRAWABLE 3 250 275 -1000000000\n"
        )
        observed = collect([detailed[0] + draws, *detailed[1:]])[
            "vm", "hello", "checked"
        ][0]
        self.assertEqual(observed["firstShownIndex"], 2)
        self.assertEqual(observed["priorDropped"], 1)
        self.assertEqual(observed["priorPending"], 1)
        self.assertEqual(observed["acquireToShownMs"], 775 / 1e6)
        for bad in (
            draws.replace("1 150", "0 150"),
            draws.replace("1 150", "1 124"),
            draws.replace("-1000000000", "-2"),
            draws.replace("225 1000", "225 0"),
            draws.replace("125 0", "125 999"),
            draws.replace("125 0", "125 1000"),
        ):
            with self.assertRaises(ValueError):
                collect([detailed[0] + bad, *detailed[1:]])
        for bad in (
            detailed[0],
            detailed[0].replace("retry-g1-tag0", "retry-g1-tag1"),
            detailed[0].replace("0.0003", "0.00001"),
            detailed[0].replace("0.0003", "nan"),
            logs[0],
            embedded[0].replace("a" * 64, "b" * 64),
            embedded[0].replace("a" * 64, "bad"),
            embedded[0].replace("embedded", "external"),
            embedded[0].replace("RZUI-PROCESS 1", ""),
            embedded[0].replace("RZUI-PROCESS 1", "RZUI-PROCESS 9"),
        ):
            with self.assertRaises(ValueError):
                collect([bad, *embedded[1:]])
        table = io.StringIO()
        report_csv(result, table)
        self.assertEqual(len(table.getvalue().splitlines()), 4)
        self.assertIn("exec-shown_ms", table.getvalue().splitlines()[0])
        later = (
            logs[0].replace("RZUI-DISPLAY 1", "RZUI-DISPLAY 2")
            + "F 2 2 1 96 97 98 301\n"
        )
        row = collect([later, *logs[1:]])["vm", "hello", "checked"][0]
        self.assertEqual((row["frame"], row["superseded"]), (2, 1))
        self.assertEqual(row["ms"]["submit-shown"], (1000 - 98) / 1e6)
        for bad in (logs[:-1], logs + [logs[0]], [logs[0], *logs[:-1]]):
            with self.assertRaises(ValueError):
                collect(bad)
        with self.assertRaises(ValueError):
            collect(logs[:4], 2)
        for old, new in [
            ("worker vm", "worker invalid"),
            ("input 60", ""),
            ("input 60", "input 75"),
            ("built 80", "built 80\\nbuilt 80"),
            ("RZUI-DISPLAY 1", "RZUI-DISPLAY 2"),
            ("RZUI-DISPLAY 1 1000", "RZUI-DISPLAY 1 900"),
            ("direct", "cache"),
            ('"source": "', '"source": "broken'),
            ("exec 50", "exec 70"),
            ("clivm-1", "clivm-2"),
            ("homevm-1", "homevm-2"),
            ('"trial": 1', '"trial": 2'),
            ("F 1 1", "F 2 1"),
        ]:
            with self.subTest(old=old, new=new), self.assertRaises(ValueError):
                collect([logs[0].replace(old, new), *logs[1:]])

    def test_first_session_check_and_repeated_exec(self):
        record = """RZUI-SCENE checked
CELL-FIRST 10 100
RZUI-TIMING start 55
input 56
prepared 70
built 80
exec 50
RZUI-CHECK 20
RZUI-STARTUP B 82
F 1 1 1 85 90 95 301
"""
        start = "RZUI-SESSION 1 6 8\n"
        repeat = """RZUI-SCENE checked
CELL-FIRST 110 200
RZUI-TIMING start 155
input 156
prepared 170
built 180
exec 150
RZUI-CHECK 120
RZUI-STARTUP F 1 1 1 185 190 195 301
"""
        (first,) = launches(start + record)
        self.assertFalse(first[1])
        self.assertEqual(first[2]["session-shown"], 99 / 1e6)
        self.assertEqual(first[2]["ready-key"], 2 / 1e6)
        self.assertEqual(first[2]["key-request"], 2 / 1e6)
        self.assertEqual(first[2]["check-shown"], 80 / 1e6)
        self.assertEqual(first[2]["exec-shown"], 50 / 1e6)
        _, second = launches(start + record + repeat)
        self.assertTrue(second[1])
        self.assertNotIn("session-shown", second[2])
        self.assertNotIn("key-request", second[2])
        self.assertEqual(second[2]["built-done"], 5 / 1e6)
        for bad in (
            record.replace("built 80", ""),
            record.replace("B 82", "B 99"),
            record + record,
        ):
            with self.assertRaises(ValueError):
                list(launches(start + bad))


class Trace(unittest.TestCase):
    def record(self, data):
        self.results = defaultdict(list)
        with contextlib.redirect_stdout(io.StringIO()):
            return measure(data, self.results)

    def test_long_trace_preserves_interleaved_and_backdated_events(self):
        lines = [
            "CELL-TRIAL 1",
            "CELL-MARKS 100 1 draw 0 2 offer 60 1 tick -70",
            "CELL-MARKS 180 2 grant 0",
        ]
        (trial,) = trials(lines)
        self.assertEqual(trial["host"][1], [("draw", 100), ("tick", 90)])
        self.assertEqual(trial["host"][2], [("offer", 160), ("grant", 180)])
        with self.assertRaises(ValueError):
            list(trials(lines + ["CELL-MARKS 190 2 result"]))

    def test_first_display_and_nonoverlapping_work(self):
        self.assertTrue(self.record(sample()))
        self.assertEqual(self.results["Exec to first display"], [90.0])
        self.assertEqual(self.results["Host work per frame"], [6.0, 6.0])
        self.assertEqual(self.results["Ready frame to display"], [17.0, 17.0])

    def test_abi_call_includes_copy_and_does_not_invent_grant_times(self):
        data = sample()
        client = data["client"]
        client["abi"] = True
        client["timings"] = [
            [frame, deadline, begin, end, ack]
            for frame, deadline, begin, _, _, end, ack in client["timings"]
        ]
        self.assertTrue(self.record(data))
        self.assertEqual(self.results["ABI submit call incl. binding"], [4.0, 4.0])
        self.assertEqual(self.results["Ready frame to display"], [17.0, 17.0])
        self.assertNotIn("Grant transport", self.results)
        self.assertNotIn("Frame transport", self.results)
        client["timings"][0][3] = 1
        with self.assertRaises(ValueError):
            self.record(data)

    def test_missing_display_is_not_a_successful_ack(self):
        data = sample()
        data["drawables"].pop()
        self.assertFalse(self.record(data))

    def test_direct_frames_do_not_include_a_retained_pass(self):
        data = sample()
        for events in data["host"].values():
            i = next(i for i, (name, _) in enumerate(events) if name == "texture-done")
            events[i] = ("direct-ready", events[i - 1][1])
        self.assertTrue(self.record(data))
        self.assertEqual(self.results["Host work per frame"], [5.0, 5.0])
        self.assertNotIn("Retained texture encode and completion", self.results)

    def test_overlapping_stages_and_invalid_send_time(self):
        data = sample()
        data["host"][1][4] = ("surface-ready", data["host"][1][2][1])
        with self.assertRaises(ValueError):
            self.record(data)
        data = sample()
        data["client"]["timings"][0][5] = 1
        with self.assertRaises(ValueError):
            self.record(data)

    def test_invalid_timestamps_and_incomplete_trace(self):
        data = sample()
        data["first"] = (50, 10)
        with self.assertRaises(ValueError):
            self.record(data)
        data = sample()
        data["host"][1].pop(2)
        with self.assertRaises(ValueError):
            self.record(data)


if __name__ == "__main__":
    unittest.main()
