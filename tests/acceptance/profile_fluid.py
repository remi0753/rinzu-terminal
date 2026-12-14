"""Measure the actual fluid worker after scripts/build-rzui.sh.

Only the temporary replay entry gains clock reads. The normal manager still
parses the original example, and the replay checks all 180 RGBA frames.
"""

from statistics import median
from tempfile import TemporaryFile

from analyze_cell_fps import percentile95
from cell_broker import ROOT
from rzui_replay import replay
from test_rzui_dev import Development, TOOL


def instrument(source):
    def insert(before, text, *, after=False):
        nonlocal source
        if source.count(before) != 1:
            raise ValueError(f"expected one fluid landmark: {before}")
        source = source.replace(
            before, before + "\n" + text if after else text + "\n" + before
        )

    # Use the same native uptime clock as the worker's completion stamp.
    # No logging or extra clock reads inside any per-pixel loop.
    source = (
        "import rinzu_terminal.rzui_clock as watch; import rinzu.process;\n" + source
    )
    insert("if self.tick % 12", "let p0 = watch.timestamp();")
    insert("self.diffuse();", "let p1 = watch.timestamp();")
    insert("self.diffuse();", "let p2 = watch.timestamp();", after=True)
    insert("for spot in ink {\n            spot.value", "let p3 = watch.timestamp();")
    insert(
        "}\n\n    fn draw(self: Fluid",
        'let p4 = watch.timestamp(); let trace = rinzu.process.writeErrorLine(f"step {p1-p0} {p2-p1} {p3-p2} {p4-p3}");',
    )
    insert("state.model.draw(state.pixels);", "let d0 = watch.timestamp();")
    insert("canvas.image(state.pixels);", "let d1 = watch.timestamp();")
    insert(
        "canvas.image(state.pixels);",
        'let d2 = watch.timestamp(); let log = rinzu.process.writeErrorLine(f"draw {d1-d0} {d2-d1}");',
        after=True,
    )
    return source


def report(log):
    rows = []
    pending = None
    for line in log.splitlines():
        if line.startswith("step "):
            if pending is not None:
                raise ValueError("multiple simulation steps per frame")
            pending = list(map(int, line.split()[1:]))
        if line.startswith("draw ") and pending is not None:
            rows.append(pending + list(map(int, line.split()[1:])))
            pending = None
    if (
        len(rows) != 180
        or pending is not None
        or any(len(r) != 6 or min(r) < 0 for r in rows)
    ):
        raise ValueError(f"incomplete fluid timings: {len(rows)} frames")
    print("phase (ms)            median       p95")
    for name, values in zip(
        (
            "injection",
            "velocity diffusion",
            "dye advection",
            "dye copy",
            "color + pixels",
            "snapshot",
            "step + draw",
        ),
        zip(*(r + [sum(r)] for r in rows)),
    ):
        print(f"{name:20} {median(values)/1e6:7.3f} {percentile95(values)/1e6:9.3f}")


def main():
    test = Development()
    test.setUp()
    try:
        entry = test.directory / "measured"
        with test.script((ROOT / "examples/rzui/fluid.rzui").read_text()) as peer:
            peer.open(panel=True)
            peer.frame()
            (generated,) = test.directory.glob("rzui-*/entry")
            entry.write_text(instrument(generated.read_text()))
            peer.key(53)
            peer.result()
            peer.finish()
        with TemporaryFile(dir=test.directory) as log:
            try:
                replay(
                    test,
                    "fluid",
                    test.cli.parent / "rinzu-script",
                    TOOL.with_name("drawing.sb"),
                    entry,
                    diagnostics=log,
                )
            except Exception:
                log.seek(0)
                print(log.read().decode()[-2048:])
                raise
            log.seek(0)
            report(log.read().decode())
        test.tearDown()
    finally:
        test.doCleanups()


if __name__ == "__main__":
    main()
