"""Small deterministic traces for the display-latency accounting."""

import contextlib
import io
import unittest
from collections import defaultdict

from analyze_cell_fps import measure, trials


def sample():
    data = {
        "first": (1, 100_000_001),
        "client": {
            "startup": [10_000_001, 20_000_001, 40_000_001, 50_000_001],
            "submitted": 2,
            "accepted": 2,
            "timings": [],
        },
        "host": {},
        "number": 1,
        "drawables": [],
    }
    for frame in (1, 2):
        start = 200_000_000 + frame * 16_666_667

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
