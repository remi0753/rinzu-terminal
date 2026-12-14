"""Boundaries for the v2 worker. Inputs are deterministic, with no external files."""

import subprocess
import tempfile
import unittest
from pathlib import Path

from rzui_replay import event, words
from test_rzui_vm import WORKER


def script(draw="", *, setup="", declarations=""):
    setup = f"on setup() {{ {setup} }}" if setup else ""
    return f"rzui 2; {declarations} {setup} on draw() {{ {draw} }}"


def static_cases(delta):
    n = 262144 + delta
    yield "bytes", script().ljust(n)
    # The wrapper has 9 tokens. Empty repeats use four and locals five.
    count = 8192 + delta - 9
    locals_ = count % 4
    yield (
        "tokens",
        script(
            "repeat 0 {}" * ((count - 5 * locals_) // 4)
            + "".join(f"let a{i}=1;" for i in range(locals_))
        ),
    )
    yield "identifier", script("let " + "a" * (128 + delta) + "=1;")
    yield "literal", script('let a="' + "界" * 1365 + "x" * (1 + delta) + '";')
    yield "depth", script("let a=" + "-" * (31 + delta) + "1;")
    yield "blocks", script("if true {" * (31 + delta) + "}" * (31 + delta))
    n = 4096 + delta
    yield (
        "expressions",
        script(
            "".join("x=" + "-" * (min(32, n - i) - 1) + "0;" for i in range(0, n, 32)),
            declarations="state x=0;",
        ),
    )
    yield (
        "states",
        script(declarations="".join(f"state x{i}=0;" for i in range(128 + delta))),
    )
    yield "locals", script("".join(f"let x{i}=0;" for i in range(128 + delta)))
    yield (
        "functions",
        script(
            declarations="".join(f"fn f{i}(x:Int)->Int=x;" for i in range(64 + delta))
        ),
    )
    yield "repeat", script(f"repeat {1024 + delta} {{}}")


def runtime_cases(delta):
    n = 16 + delta
    funcs = "fn f0(x:Int)->Int=x;" + "".join(
        f"fn f{i}(x:Int)->Int=f{i - 1}(x);" for i in range(1, n)
    )
    yield "calls", script(f"let a=f{n - 1}(0);", declarations=funcs)
    # One repeat, 1024 * (repeat + 95 next + next), repeat, n next, end.
    yield "fuel", script("repeat 1024 {repeat 95 {}}" + f"repeat {669 + delta} {{}}")
    yield (
        "parameters",
        script(
            setup="".join(f'number("v{i}",0.0,0.0,1.0);' for i in range(64 + delta))
        ),
    )
    yield "fps", script(setup=f"fps({60 + delta});")
    yield "image-width", script("clear(#123456);", setup=f"image({8192 + delta},1);")
    # Four full clears (1,048,560 pixels) and 15/16/17 single-pixel circles.
    yield (
        "pixels",
        script(
            "repeat 4 {clear(#123456);}"
            + f"repeat {16 + delta} {{circle(point(0.0,0.0),0.0,#000000);}}",
            setup="image(510,514);",
        ),
    )
    yield (
        "circles",
        script(
            "repeat 4 {circle(point(0.0,0.0),8192.0,#123456);}"
            + f"repeat {16 + delta} {{circle(point(0.0,0.0),0.0,#000000);}}",
            setup="image(510,514);",
        ),
    )
    yield (
        "placements",
        script(
            'repeat 1023 {text(0,0,"12345678",#ffffff);}text(0,0,"'
            + "x" * (8 + delta)
            + '",#ffffff);'
        ),
    )
    # The viewport clips all but one column. Clipping cannot erase scan costs.
    line = 'text(79,0,"' + "x" * 4096 + '",#ffffff);'
    tail = "x" * (4095 if delta < 0 else delta)
    yield (
        "text-bytes",
        script(
            f"repeat {255 if delta < 0 else 256} {{{line}}}"
            + (f'text(79,0,"{tail}",#ffffff);' if tail else "")
        ),
    )
    # Replacing the first run visits each existing run. 1023 * 1025
    # gives the value immediately below 1024 squared.
    runs = 1023 if delta < 0 else 1024
    single = 'text(0,0,"x",#ffffff);'
    paint = "".join(
        f'text(0,{i // 80},"{"x" * min(80, runs - i)}",#ffffff);'
        for i in range(0, runs, 80)
    )
    if delta > 0:
        paint = single + single + paint.replace('text(0,0,"x', 'text(1,0,"', 1)
    yield (
        "scans",
        script(paint + f"repeat 1024 {{{single}}}" + (single if delta < 0 else "")),
    )
    yield (
        "targets",
        script("".join(f'target("id{i}",0,0,1,1);' for i in range(256 + delta))),
    )
    yield "target-bytes", script('target("' + "x" * (128 + delta) + '",0,0,1,1);')


def request(events=(), limit=1048576):
    body = words(1, 1, 1, 1, 80, 24, 1, limit, 0, len(events)) + b"".join(events)
    return words(len(body)) + body + words(4, 0)


class Limits(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.path = Path(home.name) / "boundary.rzui"

    def invoke(self, source, data=None, *, stdin=False):
        self.path.write_text(source)
        return subprocess.run(
            [WORKER, "check" if data is None else "run", "-" if stdin else self.path],
            input=source.encode() if stdin else data or b"",
            capture_output=True,
            cwd=self.path.parent,
            env={"RINZU_EVIDENCE_OUTPUT": "/dev/null"},
            timeout=5,
        )

    def test_static(self):
        for delta in (-1, 0, 1):
            for name, source in static_cases(delta):
                for stdin in (True, False):
                    with self.subTest(case=name, delta=delta, stdin=stdin):
                        result = self.invoke(source, stdin=stdin)
                        self.assertEqual(
                            result.returncode, int(delta > 0), result.stderr
                        )
                        if delta > 0:
                            self.assertIn(b"RZV10", result.stderr)
                        self.assertEqual(result.stdout, b"")
            # No builtin accepts seven or eight arguments. These still reach
            # type checking, while nine must stop before checking the call.
            result = self.invoke(
                script("clear(" + ",".join(["0"] * (8 + delta)) + ");")
            )
            self.assertIn(b"RZV10" if delta > 0 else b"RZV07", result.stderr)

    def assert_frame(self, result, accepted):
        self.assertEqual(result.returncode, int(not accepted), result.stderr)
        if accepted:
            self.assertTrue(result.stdout.startswith(words(4, 0)))
            self.assertGreater(len(result.stdout), 8)
            self.assertEqual(
                len(result.stdout), 12 + int.from_bytes(result.stdout[8:12], "little")
            )
        else:
            self.assertIn(result.stdout, (b"", words(4, 0)))
            self.assertTrue(result.stderr)

    def test_render(self):
        for delta in (-1, 0, 1):
            for name, source in runtime_cases(delta):
                with self.subTest(case=name, delta=delta):
                    result = self.invoke(source, request())
                    self.assert_frame(result, delta <= 0)
                    if delta > 0:
                        self.assertIn(b"RZV", result.stderr)
                        if name in (
                            "calls",
                            "fuel",
                            "pixels",
                            "circles",
                            "placements",
                            "scans",
                            "text-bytes",
                        ):
                            self.assertIn(b"RZV10", result.stderr)

    def test_channel(self):
        for delta in (-1, 0, 1):
            n = 1024 + delta
            key = words(6, 0, 0, 0, 0, n) + b"x" * n + words(0, 0, 0, 0, 0)
            for name, data in (
                ("events", request([event(6)] * (64 + delta))),
                ("text", request([key])),
                ("body", request(limit=1048576 + delta)),
            ):
                with self.subTest(case=name, delta=delta):
                    self.assert_frame(self.invoke(script(), data), delta <= 0)


if __name__ == "__main__":
    unittest.main()
