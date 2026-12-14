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
    yield "grid-axis", script(declarations=f"state a=grid(1,{8192 + delta});")
    yield (
        "grid-total",
        script(declarations=f"state a=grid(511,512); state b=grid({512 + delta},1);"),
    )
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
    # Each ramp charges one write per element. Charge the final few
    # accesses individually so that the allocation size stays fixed.
    yield (
        "grid-work",
        script(
            "repeat 8 {ramp(a,1,0,0,1);}repeat 7 {ramp(b,0,1,0,1);}"
            + f"repeat {512 + delta} {{let v=get(a,0);}}",
            declarations="state a=grid(511,512); state b=grid(512,1);",
        ),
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
            # Invalid arities up to eight for clear still reach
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
                            "grid-work",
                            "pixels",
                            "circles",
                            "placements",
                            "scans",
                            "text-bytes",
                        ):
                            self.assertIn(b"RZV10", result.stderr)

    def test_grid_arithmetic(self):
        source = """rzui 2;
state xs=grid(3,1); state ys=grid(3,1); state d=grid(3,3);
state weights=grid(3,1); state src=grid(3,3); state dst=grid(3,3);
state bias=grid(3,3); state u=grid(1,1); state v=grid(1,1);
on setup(){
  image(12,1);
  repeat 3 as i {put(xs,i,i*2);}
  distances(d,xs,ys,3);
}
on draw(){
  clear(#ff0000);
  repeat 3 as i { repeat 2 as j {pixel(i*2+j,0,rgb(get(d,i*3+j)));} }
  rowCounts(weights,d,1,5); pixel(6,0,rgb(get(weights,1)));
  rowDeltas(weights,d,xs,1,5,10,1,1); pixel(7,0,rgb(get(weights,0)));
  ramp(src,1,3,0,1); ramp(bias,0,0,1,1);
  stencil(dst,src,bias,2,5); pixel(8,0,rgb(get(dst,4)));
  ramp(src,2,6,0,1); put(u,0,8);
  warp(dst,src,u,v,16,256); swap(dst,src);
  pixel(9,0,rgb(get(src,4)));
  pixel(10,0,rgb(mod(nextSeed(1),256)));
  pixel(11,0,rgb(clamp(min(9,max(5,integer(6.9))),3,7)));
  pixel(12,0,#ffffff);
}
"""
        result = self.invoke(source, request())
        self.assert_frame(result, True)
        self.assertEqual(
            result.stdout[64:],
            b"".join(
                bytes([0, 0, x, 255]) for x in (0, 4, 4, 0, 16, 4, 2, 4, 5, 7, 143, 6)
            ),
        )

    def test_stamp_reuses_only_unmodified_rows(self):
        for rows in (1, 64, 65):
            with self.subTest(rows=rows):
                source = script(
                    """
                    clear(#000000);
                    stamp(a,0,0,0,0,#000001);
                    stamp(a,1,0,0,0,#000002);
                    put(a,INDEX,3);
                    stamp(a,2,0,0,0,#000000);
                    swap(b,a);
                    stamp(a,3,0,0,0,#000000);
                    """.replace("INDEX", str(7 * rows - 1)),
                    declarations=f"state a=grid(7,{rows}); state b=grid(7,{rows});",
                    setup=f"""
                    image(4,1);
                    repeat {rows} as i {{
                        put(a,7*i+3,1); put(a,7*i+5,1); put(a,7*i+6,-1);
                        put(b,7*i+3,1); put(b,7*i+5,1); put(b,7*i+6,4);
                    }}
                    """,
                )
                result = self.invoke(source, request())
                self.assert_frame(result, True)
                self.assertEqual(
                    result.stdout[64:],
                    b"".join(bytes([0, 0, x, 255]) for x in (1, 2, 3, 4)),
                )

    def test_grid_brush_and_palette(self):
        source = """rzui 2;
state a=grid(3,1); state b=grid(3,1);
state x=grid(4,1); state y=grid(4,1);
on setup(){
  image(3,1);
  splat(a,point(1.0,0.0),2,3);
  impulse(b,point(1.0,0.0),point(1.0,0.0),2,2,1,4,3);
  ramp(x,65536,0,0,1); ramp(y,256,0,0,1);
}
on draw(){
  palette(a,b,x,y,#000007);
}
"""
        result = self.invoke(source, request())
        self.assert_frame(result, True)
        self.assertEqual(
            result.stdout[64:], bytes([2, 0, 7, 255, 3, 2, 7, 255, 2, 2, 7, 255])
        )

    def test_vector_prefix(self):
        source = """rzui 2;
state a=grid(4,1);state b=grid(4,1);state c=grid(4,1);
on setup(){image(12,1);}
on draw(){
  ramp(a,3,0,-4,1);ramp(b,0,0,3,1);ramp(c,0,0,7,1);
  combine(c,a,b,-2,3,-3,2,3);
  quotient(c,c,b,-1,3);
  peak(a,a,c,2,3);
  reflect(a,b,1,3,3);
  bound(c,c,0,2,3);
  combine(a,b,b,1,1,0,1,0);
  repeat 4 as i {
    pixel(i,0,rgb(get(a,i)));
    pixel(i+4,0,rgb(4+get(b,i)));
    pixel(i+8,0,rgb(get(c,i)));
  }
}"""
        result = self.invoke(source, request())
        self.assert_frame(result, True)
        self.assertEqual(
            result.stdout[64:],
            b"".join(
                bytes([0, 0, x, 255]) for x in (3, 2, 2, 5, 1, 7, 7, 7, 2, 2, 0, 7)
            ),
        )

    def test_packed_overlays(self):
        for n in (1, 3, 4):
            declarations = f"state a=grid({n},1);state b=grid(1,1);"
            overlay = script(
                "clear(#000000); palette(a,a,b,b,#121314);pixel(0,0,#080706);",
                setup=f"image({n},1);",
                declarations=declarations,
            )
            result = self.invoke(overlay, request())
            self.assert_frame(result, True)
            self.assertEqual(
                result.stdout[64:],
                bytes([8, 7, 6, 255]) + bytes([18, 19, 20, 255]) * (n - 1),
            )
            snapshot = script(
                "put(b,0,0);roll(a,0);",
                setup=f"image({n},1);put(b,0,66051);freeze(a,b);",
                declarations=declarations,
            )
            result = self.invoke(snapshot, request())
            self.assert_frame(result, True)
            self.assertEqual(result.stdout[64:], bytes([1, 2, 3, 255]) * n)

    def test_invalid_grids_do_not_publish(self):
        declarations = "state a=grid(2,1);state b=grid(1,1);state c=grid(2,1);"
        for code in [
            "combine(a,a,c,1,1,0,1,3);",
            "combine(a,a,c,1,1,0,0,1);",
            "put(a,0,2147483647);combine(a,a,a,2,-2,0,1,1);",
            "quotient(a,a,c,0,2);",
            "peak(a,a,b,1,2);",
            "bound(a,c,2,1,1);",
            "reflect(a,a,1,2,1);",
            "reflect(a,c,1,2,-1);",
            "put(c,0,-2147483647-1);reflect(a,c,1,2,2);",
            "roll(a,0);",
            "stamp(a,0,0,1,1,#ff0000);",
            "put(a,-1,0);",
            "put(a,1,-1); palette(a,c,b,b,#ffffff);",
            "put(b,0,2147483647);palette(a,c,b,b,#ffffff);",
            "put(b,0,2147483647); rowDeltas(b,b,b,0,2,0,0,0);",
            "let x=get(a,2);",
            "swap(a,b);",
            "distances(b,a,c,2);",
            "rowCounts(a,b,0,2);",
            "rowDeltas(b,b,a,0,1,1,1,1);",
            "impulse(a,point(0.0,0.0),point(0.0,0.0),1,1,0,1,1);",
            "stencil(a,a,c,1,1);",
            "warp(c,a,b,b,0,0);",
            "warp(c,a,a,b,1,1);",
            "ramp(a,1,0,2147483647,1);",
            "put(a,0,1);palette(a,c,b,b,#000000);",
            "splat(a,point(1.5,0.0),1,1);",
            "let x=mod(1,0);",
            "let x=integer(-6.9); if x == -6 { put(a, 2, 1); }",
            "let x=integer(3000000000.0);",
            "let x=nextSeed(0);",
            "let x=rgb(16777216);",
            "let x=clamp(1,2,1);",
        ]:
            with self.subTest(code=code):
                source = script(
                    "clear(#ffffff);" + code,
                    setup="image(2,1);",
                    declarations=declarations,
                )
                result = self.invoke(source, request())
                self.assert_frame(result, False)
                self.assertIn(b"RZV11", result.stderr)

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
