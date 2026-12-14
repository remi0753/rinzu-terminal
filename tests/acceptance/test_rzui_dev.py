"""Run after scripts/build-rzui.sh in a development checkout."""

import json
import os
import runpy
import signal
from statistics import median
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

from cell_broker import ROOT, command
from build_rzui_probe import build_local
from test_cell_tool import broker_directory

CLI = ROOT / "build/commands/rzui"
TOOL = ROOT / "commands/rzui/compat/tool.sh"


class ScriptInput:
    """Run the same input contract with the local and installed managers."""

    def test_input_interrupt(self):
        for verb in ("check", "run"):
            with self.subTest(verb=verb), subprocess.Popen(
                [self.cli, verb, "-"],
                env=dict(self.env, RINZU_RZUI_DEVELOPMENT="1"),
                cwd=self.cwd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            ) as child:
                try:
                    child.stdin.write(b"fn draw(")
                    child.stdin.flush()
                    deadline = time.monotonic() + 10
                    scratch = Path(self.env["TMPDIR"])
                    while (
                        not list(scratch.glob("rzui-*"))
                        and child.poll() is None
                        and time.monotonic() < deadline
                    ):
                        time.sleep(0.005)
                    self.assertIsNone(child.poll())
                    self.assertTrue(list(scratch.glob("rzui-*")))
                    time.sleep(0.05)
                    child.send_signal(signal.SIGINT)
                    # communicate() would close the writer and mask a stuck read.
                    self.assertNotEqual(child.wait(timeout=5), 0)
                    self.assertFalse(child.stdin.closed)
                    self.assertIn(b"interrupt", child.stderr.read().lower())
                    self.assertFalse(list(scratch.glob("rzui-*")))
                    self.assertFalse((self.broker / "attach").exists())
                finally:
                    if child.poll() is None:
                        child.stdin.close()
                        try:
                            child.wait(timeout=2)
                        except subprocess.TimeoutExpired:
                            child.kill()

    def test_script_input(self):
        self.env["RINZU_RZUI_DEVELOPMENT"] = "1"
        master, slave = os.openpty()
        try:
            for verb in ("check", "run"):
                result = self.invoke(verb, "-", stdin=slave)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(f"cat scene.rzui | rzui {verb} -".encode(), result.stderr)
                self.assertIn(f"rzui {verb} scene.rzui".encode(), result.stderr)
                self.assertIn(f"rzui {verb} - <<'RZUI'".encode(), result.stderr)
        finally:
            os.close(master)
            os.close(slave)
        path = Path(self.env["TMPDIR"]) / "stdin.rzui"
        for nl in (b"\n", b"\r\n"):
            marker = b"// rzui: 1" + nl
            source = marker + b'fn draw(c:rzui.Canvas){c.text(0,0,"x",0); }' + nl
            for use_pipe in (True, False):

                def check(data, verb="check"):
                    if use_pipe:
                        return self.invoke(verb, "-", input=data)
                    path.write_bytes(data)
                    return self.invoke(verb, path)

                result = check(source)
                self.assertEqual(result.returncode, 0, result.stderr)
                for verb in ("check", "run"):
                    for data, expected in (
                        (b"// rzui: 99" + nl, b"RZUI05"),
                        (
                            marker
                            + b"fn draw(c:rzui.Canvas){"
                            + nl
                            + b"    missing();"
                            + nl
                            + b"}",
                            b":3:5:",
                        ),
                        (
                            marker
                            + b"fn draw(c:rzui.Canvas){"
                            + nl
                            + b"    let = ;"
                            + nl
                            + b"}",
                            b":3:9:",
                        ),
                    ):
                        result = check(data, verb)
                        self.assertNotEqual(result.returncode, 0)
                        self.assertIn(expected, result.stderr)
                path.write_bytes(source)
                reader, writer = os.pipe()
                try:
                    os.write(writer, source)
                    os.close(writer)
                    with command(
                        self,
                        [self.cli, "run", "-" if use_pipe else path],
                        directory=self.broker,
                        env=self.env,
                        cwd=self.cwd,
                        stdin=reader,
                        timeout=20,
                    ) as peer:
                        peer.open(panel=True)
                        self.assertEqual(peer.text_frame(), "x")
                        peer.result()
                        peer.key(53)
                        peer.finish()
                finally:
                    os.close(reader)
                prefix = source + "//界".encode()
                limit = prefix + b"a" * (262144 - len(prefix))
                result = check(limit)
                self.assertEqual(result.returncode, 0, result.stderr)
                result = check(limit + b"b")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(b"256 KiB", result.stderr)


class Development(ScriptInput, unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.cli = CLI
        self.cwd = self.directory
        self.broker = broker_directory(self)
        self.env = dict(
            os.environ,
            TMPDIR=temp.name,
            RINZU_CELL_UI_TOOL=str(TOOL),
            RINZU_RZUI_TOOL=str(CLI),
            RINZU_RZUI_DEVELOPMENT="1",
        )

    def tearDown(self):
        self.assertEqual(list(self.directory.glob("rzui-*")), [])

    def invoke(self, *args, **options):
        return subprocess.run(
            [CLI, *args],
            env=self.env,
            cwd=self.directory,
            capture_output=True,
            timeout=120,
            **options,
        )

    def script(self, source):
        path = self.directory / "probe.rzui"
        path.write_text(source)
        return command(
            self,
            [CLI, "run", path],
            env=self.env,
            directory=self.broker,
            cwd=self.directory,
            timeout=30,
        )

    def test_pointer_capture(self):
        source = """class State { log:String, layout:Int }
fn setup(ctx:rzui.Context) -> State { return State(log:"-",layout:0); }
fn onKey(s:State, e:rzui.Key) { s.layout=e.key; }
fn onPointer(s:State, e:rzui.Pointer) {
    if e.kind==rzui.cancel { s.log=f"{s.log}C"; }
    if e.kind==rzui.down { s.log=f"{s.log}D{e.target}"; }
    if e.kind==rzui.move { s.log=f"{s.log}M{e.target}"; }
    if e.kind==rzui.up { s.log=f"{s.log}U{e.target}"; }
}
fn draw(s:State,c:rzui.Canvas) {
    c.text(0,0,s.log,0xffffff);
    if s.layout==2 { c.target("A",4,0,4,1); c.target("B",0,0,4,1); }
    else if s.layout==0 { c.target("A",0,0,4,1); }
}
"""
        with self.script(source) as peer:
            peer.open(panel=True)

            def expect(log):
                self.assertEqual(peer.text_frame(), log)
                peer.result()

            def pointer(kind, col, log):
                peer.send(7, peer.id, kind, 0, 0, col, 0)
                expect(log)

            def layout(key, log):
                peer.key(key)
                expect(log)

            expect("-")
            log = "-"
            for sequence in (
                "drag",
                "immediate",
                "restored",
                "cancel",
                "outside",
                "resize",
            ):
                with self.subTest(sequence=sequence):
                    log += "DA"
                    pointer(8, 0, log)
                    if sequence in ("drag", "immediate", "restored"):
                        layout(1, log)
                    if sequence == "drag":
                        pointer(10, 1, log + "C")
                    if sequence in ("drag", "restored"):
                        layout(0, log + ("C" if sequence == "drag" else ""))
                    if sequence == "cancel":
                        pointer(11, 0, log + "C")
                    if sequence == "resize":
                        peer.resize(48, 12)
                        expect(log + "C")
                    log += "C"
                    pointer(9, 70 if sequence == "outside" else 0, log)
                    if sequence == "immediate":
                        layout(0, log)
            pointer(8, 0, log + "DA")
            layout(2, log + "DA")
            pointer(10, 0, log + "DAMA")
            pointer(9, 4, log + "DAMAUA")
            layout(1, log + "DAMAUA")
            pointer(8, 0, log + "DAMAUAD")
            pointer(10, 3, log + "DAMAUADM")
            pointer(9, 3, log + "DAMAUADMU")
            peer.key(53)
            peer.finish()

    def test_resize_in_flight(self):
        source = """class State { log:String, count:Int }
fn setup(ctx:rzui.Context) -> State { return State(log:"",count:0); }
fn onResize(s:State, v:rzui.Viewport) { s.log=f"{s.log}R"; }
fn onPointer(s:State, e:rzui.Pointer) {
    if e.kind==rzui.cancel {s.log=f"{s.log}C";}
    else {s.log=f"{s.log}P";}
}
fn onKey(s:State, e:rzui.Key) {
    if e.key==14 { s.count=s.count+1; }
    else if e.key==13 && e.modifiers==131072 && e.text=="界" { s.log=f"{s.log}B"; }
    else if e.key==12 { s.log=f"{s.log}A"; }
    else { s.log=f"{s.log}?"; }
}
fn draw(s:State,c:rzui.Canvas) { c.text(0,0,f"{s.log}{s.count}",0xffffff); }
"""
        for mode in (
            "resize",
            "control",
            "twice",
            "accepted",
            "hidden",
            "burst",
            "overflow",
            "capture",
            "escape",
        ):
            with self.subTest(mode=mode), self.script(source) as peer:
                peer.open(panel=True)
                self.assertEqual(peer.text_frame(), "R0")
                peer.result()
                log = "R"
                if mode == "capture":
                    peer.send(7, peer.id, 8, 0, 0, 0, 0)
                    log += "P"
                    self.assertEqual(peer.text_frame(), "RP0")
                    peer.result()
                visible = peer.id
                peer.key(12)
                log += "A"
                self.assertEqual(peer.text_frame(), log + "0")
                peer.key(13, frame=visible, modifiers=131072, text="界")
                if mode == "overflow":
                    peer.keys(*([14] * 256))
                    _, err = peer.finish(1)
                    self.assertIn(b"excessive pending script input", err)
                    continue
                if mode == "burst":
                    peer.keys(*([14] * 70))
                if mode != "control":
                    peer.send(7, visible, 10, 0, 0, 5, 4)
                    if mode == "hidden":
                        peer.generation += 1
                        peer.send(11, peer.generation, 1, 1, 1048576, 3)
                    else:
                        peer.resize(32, 12)
                    if mode == "twice":
                        peer.resize(34, 11)
                    log += "CR" if mode == "capture" else "R"
                if mode == "escape":
                    peer.key(53)
                    peer.finish()
                    continue
                peer.quiet()
                peer.result(rejected=mode not in ("control", "accepted"))
                if mode == "hidden":
                    peer.quiet(1)
                    peer.resize(32, 12)
                log += "B"
                self.assertEqual(
                    peer.text_frame(), log + ("63" if mode == "burst" else "0")
                )
                peer.result()
                if mode == "burst":
                    self.assertEqual(peer.text_frame(), log + "70")
                    peer.result()
                if mode == "accepted":
                    peer.resize(32, 10)
                    self.assertEqual(peer.text_frame(), log + "R0")
                    peer.result()
                peer.quiet()
                peer.key(53)
                peer.finish()

    def test_selection_in_flight(self):
        # Even an unverified Enter is delivered once to free drawing (raw).
        source = """class State { id:String, rev:Int, mode:Int, raw:Int, log:String }
fn setup(ctx:rzui.Context) -> State {
    return State(id:"A",rev:7,mode:0,raw:0,log:"-");
}
fn onResize(s:State, v:rzui.Viewport) {
    if v.columns<=32 { s.id="B"; }
}
fn onPointer(s:State,e:rzui.Pointer) {}
fn update(s:State,dt:Float) {}
fn onKey(s:State, e:rzui.Key) {
    if e.key==36 || e.key==76 {
        s.raw=s.raw+1;
        if e.confirm(s.id,s.rev) { s.log=f"{s.log}{s.id}"; }
        else { s.log=f"{s.log}?"; }
        if e.confirm(s.id,s.rev) { s.log="duplicate"; }
    }
    if e.key==125 {
        e.selectByKey(s.id,"B",s.rev);
        s.id="B";
    }
    if e.key==13 { s.mode=1; s.rev=8; }
    if e.key==14 { s.mode=2; s.id="B"; }
    if e.key==15 { s.mode=1; }
}
fn draw(s:State,c:rzui.Canvas) {
    if s.mode==1 { c.target("B",0,0,1,1); c.target("A",1,0,1,1); }
    else {
        if s.mode==0 { c.target("A",0,0,1,1); }
        c.target("B",1,0,1,1);
    }
    c.selection(s.id,s.rev);
    c.text(0,0,f"{s.id}:{s.log}:{s.raw}",0xffffff);
}
"""
        for local in (False, True):
            binary = self.directory / "local-selection"
            if local:
                build_local(source, binary)
            for mode, key, change, expected in (
                ("resize", 36, 12, "B:-?"),
                ("twice", 76, 12, "B:-?"),
                ("unchanged", 36, 12, "A:-A"),
                ("reorder", 76, 15, "A:-A"),
                ("revision", 36, 13, "A:-?"),
                ("removed", 36, 14, "B:-?"),
                ("arrow", 36, 125, "B:-B"),
                ("unknown", 76, 12, "A:-?"),
                ("batch", 36, 12, "B:-B"),
            ):
                launch = (
                    command(
                        self,
                        [binary],
                        directory=self.broker,
                        env=self.env,
                        cwd=self.directory,
                    )
                    if local
                    else self.script(source)
                )
                with self.subTest(local=local, mode=mode), launch as peer:
                    peer.open(panel=True)
                    self.assertEqual(peer.text_frame(), "A:-:0")
                    peer.result()
                    peer.key(change)
                    self.assertEqual(
                        peer.text_frame(),
                        expected[0] + ":-:0" if change in (14, 125) else "A:-:0",
                    )
                    if mode == "batch":
                        peer.key(125, frame=1)
                    peer.key(key, frame=2 if mode == "unknown" else 1)
                    resize = mode in ("resize", "twice")
                    if resize:
                        peer.resize(32, 12)
                        if mode == "twice":
                            peer.resize(31, 10)
                    peer.result(rejected=resize)
                    self.assertEqual(peer.text_frame(), expected + ":1")
                    peer.result()
                    peer.key(key, frame=1)
                    self.assertEqual(peer.text_frame(), expected + "?:2")
                    peer.result()
                    if expected.endswith("?"):
                        peer.key(key)
                        self.assertEqual(
                            peer.text_frame(), expected + "?" + expected[0] + ":3"
                        )
                        peer.result()
                    peer.key(53)
                    peer.finish()

    def test_frame_limits(self):
        template = """class State { value:Int }
fn setup(ctx:rzui.Context) -> State { MODE return State(value:1); }
fn onResize(s:State, v:rzui.Viewport) {}
fn onPointer(s:State,e:rzui.Pointer) {}
fn onKey(s:State,e:rzui.Key) {}
fn update(s:State,dt:Float) {}
fn draw(s:State,c:rzui.Canvas) { PAINT }
"""

        def failure(peer, expected):
            _, err = peer.finish(1)
            self.assertEqual(os.read(peer.reader, 1), b"")
            self.assertNotIn(b"draw executed", err)
            self.assertIn(expected, err)

        for mode, paint, size in (
            ("ctx.image(180,180);", 'panic("draw executed");', 129616),
            ("ctx.image(34,30);", "c.clear(0x102030);", 4096),
            ("", 'c.text(0,0,"A",0);', 36),
            ("", 'c.text(0,0,"界",0);', 38),
        ):
            source = template.replace("MODE", mode).replace("PAINT", paint)
            for local in (False, True):
                binary = self.directory / f"local-{size}"
                if local:
                    build_local(source, binary)

                def launch():
                    if local:
                        return command(
                            self,
                            [binary],
                            directory=self.broker,
                            env=self.env,
                            cwd=self.directory,
                        )
                    return self.script(source)

                limits = [4096] if size == 129616 else [size - 1, size, size + 1]
                for limit in limits:
                    with self.subTest(
                        size=size, limit=limit, local=local
                    ), launch() as peer:
                        peer.open(panel=True, limit=limit)
                        if size > limit:
                            failure(
                                peer, f"requires {size} bytes, limit {limit}".encode()
                            )
                            continue
                        if mode:
                            peer.frame(dimensions=(34, 30))
                        else:
                            self.assertEqual(
                                peer.text_frame(), "A" if size == 36 else "界"
                            )
                        peer.result()
                        if limit == size:
                            peer.resize(40, 10, limit=size - 1)
                            failure(
                                peer, f"requires {size} bytes, limit {size-1}".encode()
                            )
                        else:
                            peer.key(53)
                            peer.finish()
                if size == 129616:
                    with launch() as peer:
                        peer.open(panel=True, flags=0)
                        failure(peer, b"unsupported script viewport")

    def test_missing_policy(self):
        # No parser profile is available in this empty directory.
        self.env["RINZU_CELL_UI_TOOL"] = str(self.directory / "tool.sh")
        original = (ROOT / "examples/rzui/hello.rzui").read_bytes()
        for verb in ("check", "run"):
            result = self.invoke(verb, "-", input=original)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"parse.sb", result.stderr)
        caps = self.invoke("capabilities", "--json")
        self.assertFalse(json.loads(caps.stdout)["script"]["run"])
        self.assertNotEqual(
            self.invoke(
                "show", "--script", "-", "--trusted", input=original
            ).returncode,
            0,
        )

    def test_fixed_images(self):
        image = runpy.run_path(str(ROOT / "examples/ui-support"))["image_frame"]
        source = (
            (Path(__file__).parent / "field.rzui")
            .read_text()
            .replace("let samples = 60;", "let samples = 180;")
        )
        with self.script(source) as peer:
            peer.open(panel=True)
            for i in range(1, 189):
                if i == 9:
                    peer.quiet(1)
                    peer.send(7, peer.id, 8, 0, 0, 0, 0)
                self.assertEqual(peer.frame(), image([1], i)[16:])
                peer.result()
            peer.quiet(1)
            peer.key(53)
            peer.finish()

    def test_press_sequence(self):
        image = runpy.run_path(str(ROOT / "examples/ui-support"))["image_frame"]
        source = (Path(__file__).parent / "field.rzui").read_text()
        with self.script(source) as peer:
            peer.open(panel=True)
            for i in range(1, 26):
                if i == 9:
                    peer.send(7, 8, 10, 0, 0, 0, 0)
                # A press advances the phase for every subsequent frame.
                expected = i + 90 if 19 <= i <= 22 else i
                self.assertEqual(peer.frame(), image([1], expected)[16:])
                if i in (18, 22):
                    peer.send(7, i - 1, 8, 0, 0, 0, 0)
                peer.result()
            peer.key(53)
            peer.finish()

    def test_cadence(self):
        text = """class State { n:Int }
fn setup(ctx:rzui.Context) -> State { ctx.fps(60); return State(n:0); }
fn draw(s:State,c:rzui.Canvas) { c.text(0,0,"A",0xffffff); }
"""
        image = """class State { n:Int, a:ByteArray, b:ByteArray }
fn setup(ctx:rzui.Context) -> State {
    ctx.image(180,180); ctx.fps(60);
    let pixels=rzui.PixelBuffer.create(180,180);
    pixels.clear(0x4488cc);
    let a=pixels.snapshot();
    pixels.clear(0xcc8844);
    return State(n:0,a:a,b:pixels.snapshot());
}
fn draw(s:State,c:rzui.Canvas) {
    if s.n%2==0 { c.rgba(180,180,s.a); }
    else { c.rgba(180,180,s.b); }
    s.n=s.n+1;
}
"""
        for name, source in (
            ("text", text),
            ("image", image.replace("s.n=s.n+1;", "")),
            ("pair", image),
        ):
            for trial in range(1, 4):
                with self.subTest(name=name, trial=trial), self.script(source) as peer:
                    peer.open(panel=True)
                    spans = peer.immediate(name != "text")
                    peer.key(53)
                    peer.finish()
                    print(
                        f"CADENCE {name} {trial} fps={180000/sum(spans):.2f} median_ms={median(spans):.3f} p95_ms={sorted(spans)[170]:.3f}",
                        flush=True,
                    )

    def test_static_and_targets(self):
        path = self.directory / "静止 例.rzui"
        path.write_text(
            """class State { value:String }
fn setup(ctx:rzui.Context) -> State {return State(value:"idle");}
fn onPointer(s:State, event:rzui.Pointer) {
    if event.kind==rzui.down {s.value=event.target;}
}
fn draw(s:State,canvas:rzui.Canvas) {
    canvas.text(0,0,s.value,0xffffff);
    canvas.target("A",0,0,4,2);
    canvas.target("B",1,0,3,2);
}
"""
        )
        with command(
            self,
            [CLI, "run", path],
            env=self.env,
            directory=self.broker,
            cwd=self.directory,
            timeout=120,
        ) as peer:
            peer.open(panel=True)
            peer.frame(pixels=False)
            peer.result()
            peer.quiet()
            peer.send(7, peer.id, 8, 0, 0, 2, 0)
            self.assertTrue(peer.frame(pixels=False).endswith(b"B"))
            peer.result()
            peer.key(53)
            peer.finish()

    def test_unresponsive(self):
        path = self.directory / "waiting.rzui"
        path.write_text("fn draw(canvas:rzui.Canvas) {while true {}}")
        with command(
            self,
            [CLI, "run", path],
            env=self.env,
            directory=self.broker,
            cwd=self.directory,
            timeout=120,
        ) as peer:
            peer.open(panel=True)
            peer.quiet(0.2)
            start = time.monotonic()
            peer.key(53, frame=0)
            peer.finish()
            self.assertLess(time.monotonic() - start, 1.5)


if __name__ == "__main__":
    unittest.main()
