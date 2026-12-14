"""Version 2 conformance corpus. The caret marks the original error location."""

from pathlib import Path

EXAMPLES = Path(__file__).resolve().parents[2] / "examples/rzui-vm"
HEADER = "rzui 2;\n"

VALID = {
    "grid": HEADER
    + """
state a = grid(4, 1);
on setup() { repeat 4 as i { put(a, i, nextSeed(i + 1)); } }
on draw() { repeat 4 as i { pixel(i, 0, rgb(mod(get(a, i), 256))); } }
""",
    "layers": (EXAMPLES / "layers.rzui").read_text(),
    "hello": (EXAMPLES / "hello.rzui").read_text(),
    "orbit": (EXAMPLES / "orbit.rzui").read_text(),
    "minimal": "rzui 2; on draw() {}",
    "hooks": HEADER
    + r"""
state n = 0;
state flag = false;
state label = "a\t\"b\"\n\\";
state ink = #00AAff;
fn half(x: Int) -> Float = float(x) / 2.0;
fn height(y: Int) -> Float = -half(y);
on setup() { fps(0); }
on data() {}
on resize(w, h, g) { n = w + h - g; }
on key(k, mods, chars) { label = chars; }
on pointer(k, x, y, inside, id) {
    flag = !(k == up || k == move || k == cancel) && inside;
}
on update(t) { if flag { n = n + 1; } else { n = 0; } }
on draw() {
    let p = point(half(n), height(n));
    if p[0] < p[1] { text(0, 0, label, ink); }
    repeat 2 { let d = 1 + 2 * 3; n = n + d; }
    target("a", 0, 0, 1, 1);
}
on dispose() { flag = true; }
""",
    "crlf": '// comment\r\nrzui 2;\r\non draw() { text(0, 0, "界🪷", #000000); }\r\n',
    "no-execution": HEADER + "on setup() { fps(1 / 0); } on draw() {}",
    "bounds": HEADER + "state n = 2147483647; on draw() { repeat 0 {} repeat 1024 {} }",
}
ERRORS = [
    (8, HEADER + 'on setup(){^selection("a",1);} on draw(){}'),
    (8, HEADER + 'on draw(){let accepted=^confirm("a",1);}'),
    (8, HEADER + 'on draw(){^selectByKey("a","b",1);}'),
    (7, HEADER + "state a=grid(^true,1); on draw(){}"),
    (10, HEADER + "state a=grid(2,^0); on draw(){}"),
    (10, HEADER + "state a=^grid(513,512); on draw(){}"),
    (7, HEADER + "state a=grid(2,2); on draw(){^a=a;}"),
    (7, HEADER + "on draw(){^put(1,1,1);}"),
    (7, HEADER + "on draw(){let n=^get(1,0);}"),
    (7, HEADER + "on draw(){^pixel(1,1,0);}"),
    (8, HEADER + "on setup(){^pixel(1,1,#112233);} on draw(){}"),
    (
        8,
        HEADER
        + "state a=grid(2,2); on setup(){^palette(a,a,a,a,#000000);} on draw(){}",
    ),
    (6, HEADER + "on draw(){repeat 1 as i { repeat 2 as ^i {} }}"),
    (5, HEADER + "on draw(){repeat 1 as i {} let n=^i;}"),
    (5, HEADER + "on draw(){repeat 1 as i {^i=1;}}"),
    (1, "^"),
    (1, "^fn draw(canvas: rzui.Canvas) {}"),
    (1, "^// rzui: 1\nclass State {}"),
    (2, "^// rzui: 9\nfn draw(){}"),
    (2, "rzui ^3;"),
    (3, HEADER + 'on draw(){ let a = "日本語🦊"; ^? }'),
    (3, HEADER + 'on draw(){ let a = ^"unfinished'),
    (3, HEADER + 'on draw(){ let a = ^"bad\\q"; }'),
    (3, HEADER + "state a = ^#abc;"),
    (3, HEADER + "state a = ^2147483648;"),
    (3, HEADER + "state a = ^100000000000000.1;"),
    (4, "rzui 2 ^on draw(){}"),
    (4, HEADER + "on draw(){^"),
    (4, HEADER + "state x = ^point(1.0, 2.0);"),
    (4, HEADER + "on draw() {} ^state n = 1;"),
    (5, HEADER + "on draw(){ ^unknown = 0; }"),
    (5, HEADER + 'on draw(){ let a = "日本語🦊"; ^missing(); }'),
    (5, "rzui 2;\r\non draw(){\r\n    let a = ^missing;\r\n}"),
    (5, HEADER + "on draw(){ let a = 1; ^a = 2; }"),
    (5, HEADER + "on draw(){ if true { let a = 2; } let b = ^a; }"),
    (5, HEADER + "fn a(n: Int) -> Int = ^b(n); fn b(n: Int) -> Int = n; on draw(){}"),
    (5, HEADER + "state x = 0; fn a(n: Int) -> Int = ^x; on draw(){}"),
    (6, HEADER + "state x = 0; state ^x = 1;"),
    (6, HEADER + "on draw(){ let a = 1; let ^a = 2; }"),
    (6, HEADER + "on draw(){ let ^text = 1; }"),
    (6, HEADER + "on key(k,k2,^k) {} on draw() {}"),
    (7, HEADER + "state n = 2; on draw(){ ^n = 2.0; }"),
    (7, HEADER + "fn f(x: Int) -> Float = ^x; on draw(){}"),
    (7, HEADER + "fn f(x: Int) -> Int = x; on draw(){ let y = ^f(false); }"),
    (7, HEADER + "on draw() { ^if 1 {} }"),
    (7, HEADER + "on draw() { let a = point(1.0,2.0)^[true]; }"),
    (7, HEADER + "on draw() { let a = 1 ^+ 2.0; }"),
    (7, HEADER + "on draw() { let a = ^!2; }"),
    (7, HEADER + "on draw() { let a = true ^&& 2; }"),
    (7, HEADER + "on draw() { let a = ^clear(#000000); }"),
    (7, HEADER + "on draw() { ^sin(1.0); }"),
    (8, HEADER + "^"),
    (8, HEADER + "on ^paint(){}"),
    (8, HEADER + "on draw(){} on ^draw(){}"),
    (8, HEADER + "on draw(){ ^image(1,2); }"),
    (8, HEADER + 'on draw(){ let a = ^value("x"); }'),
    (8, HEADER + 'on setup(){ ^text(0,0,"",#000000); } on draw(){}'),
    (9, HEADER + "fn f(x: Int) -> Int = ^f(x); on draw(){}"),
    (9, HEADER + "on draw(){ repeat ^n {} }"),
    (10, HEADER + "on draw(){ repeat ^1025 {} }"),
]
for hook in ("setup", "data", "resize", "pointer", "key", "update", "draw", "dispose"):
    ERRORS.append((8, HEADER + f"on ^{hook}(a,b) {{}}"))
for keyword in "import native file socket process thread async await while for class return".split():
    ERRORS.append((9, HEADER + f"^{keyword} x;"))
for hook, expression in (
    ("setup", '^number("s", 1, 0.0, 1.0)'),
    ("setup", "^image(1)"),
    ("setup", "^fps(true)"),
    ("data", "let a = ^value(1)"),
    ("draw", '^text(0,0,"x",0)'),
    ("draw", '^target("",1,2,3)'),
    ("draw", "^clear(false)"),
    ("draw", "^circle(1,2.0,#ffffff)"),
    ("draw", "let p = ^point(1,2)"),
    ("draw", "let f = ^float(1.5)"),
    ("draw", "let x = ^sin(1)"),
    ("draw", "let x = ^cos(false)"),
):
    ERRORS.append((7, HEADER + f"on {hook}() {{ {expression}; }}"))


def cases():
    for name, source in VALID.items():
        yield name, source.encode(), None
    for index, (code, source) in enumerate(ERRORS):
        before, after = source.split("^")
        line = before.count("\n") + 1
        col = len(before.rsplit("\n", 1)[-1]) + 1
        yield (
            f"invalid-{index}",
            (before + after).encode(),
            f"{line}:{col}: RZV{code:02d}",
        )
    yield "utf8", HEADER.encode() + b"// \xff", "2:4: RZV03"
