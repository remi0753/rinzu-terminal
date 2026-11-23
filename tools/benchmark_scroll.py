"""Measure native scroll and command response through the production Pane and GPU.

Format/check all repository files before running. Two viewport sizes use four
warmups, 20 single-row events, a burst of 120 events, 20 echo/command pairs and
a bulk PTY stream. An optional Git ref replaces production packages only,
keeping the same fixture and SDK. Instrumentation is injected into disposable
copies and observes GPU completion delivery. Every temporary file is removed.
"""

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import statistics
import subprocess
import tarfile

import test_desktop as runner

ROW_FIELDS = ("spans", "shaping", "clusters", "raster")


def instrument_rows(text):
    for field in ROW_FIELDS:
        text = text.replace(
            "    prepared: Int,", f"    profile_{field}: Int,\n    prepared: Int,", 1
        ).replace(
            "                        prepared: 0,",
            f"                        profile_{field}: 0,\n                        prepared: 0,",
            1,
        )
    reset = "".join(
        f"                self.profile_{field} = 0;\n" for field in ROW_FIELDS
    )
    values = ":".join(f"{{self.profile_{field}}}" for field in ROW_FIELDS)
    anchors = {
        "                self.prepareRetained(info, previous, target, source, frame, preedit);": reset
        + "                self.prepareRetained(info, previous, target, source, frame, preedit);\n"
        + f'                rinzu.stdio.writeLine(f"ROW-STAGE:{values}");',
        "        for span in shaping.spans(row.cells, cursor, y) {": "        let profileSpans = rinzu.io.monotonicMillis();\n"
        "        let spans = shaping.spans(row.cells, cursor, y);\n"
        "        self.profile_spans = self.profile_spans + rinzu.io.monotonicMillis() - profileSpans;\n"
        "        for span in spans {",
        "                    let entry = self.resources.shapes.get(span.text, cell.attrs);": "                    let profileShape = rinzu.io.monotonicMillis();\n"
        "                    let entry = self.resources.shapes.get(span.text, cell.attrs);\n"
        "                    self.profile_shaping = self.profile_shaping + rinzu.io.monotonicMillis() - profileShape;",
        "                        for cluster in shaping.clusters(span, entry.value) {": "                        let profileClusters = rinzu.io.monotonicMillis();\n"
        "                        let clusters = shaping.clusters(span, entry.value);\n"
        "                        let profileRaster = rinzu.io.monotonicMillis();\n"
        "                        self.profile_clusters = self.profile_clusters + profileRaster - profileClusters;\n"
        "                        for cluster in clusters {",
        "                            self.paintRaster(batch, raster, cluster.cell, cursor, cursorDrawn, y, scale);\n                        }": "                            self.paintRaster(batch, raster, cluster.cell, cursor, cursorDrawn, y, scale);\n"
        "                        }\n"
        "                        self.profile_raster = self.profile_raster + rinzu.io.monotonicMillis() - profileRaster;",
    }
    for anchor, replacement in anchors.items():
        assert text.count(anchor) == 1, anchor
        text = text.replace(anchor, replacement, 1)
    return text


def instrument(project):
    source = project / "packages/desktop/src/packed-canvas.rinzu"
    text = source.read_text()
    text = (
        text.replace(
            "    frames: Int,",
            "    profilePreparedRow: Int,\n    profilePresentedRow: Int,\n"
            "    profilePreparedRevision: Int,\n    profilePresentedRevision: Int,\n    frames: Int,",
            1,
        )
        .replace(
            "                            frames: 0,",
            "                            profilePreparedRow: -1,\n"
            "                            profilePresentedRow: -1,\n"
            "                            profilePreparedRevision: -1,\n"
            "                            profilePresentedRevision: -1,\n"
            "                            frames: 0,",
            1,
        )
        .replace(
            "                self.frames = self.frames + 1;",
            "                self.profilePresentedRow = self.profilePreparedRow;\n"
            "                self.profilePresentedRevision = self.profilePreparedRevision;\n"
            "                self.frames = self.frames + 1;",
            1,
        )
    )
    assert text.count("profilePresentedRow") == 3
    source.write_text(text)
    source = project / "packages/desktop/src/renderer.rinzu"
    text = source.read_text().replace(
        "                return self.drawRetained(info, batch, previous, target);",
        "                switch self.state.frame() {\n"
        "                    case Option.Some(profileFrame): {\n"
        "                        output.profilePreparedRow = profileFrame.firstRow;\n"
        "                        output.profilePreparedRevision = profileFrame.revision;\n"
        "                    }\n"
        "                    case Option.None: {}\n"
        "                }\n"
        "                return self.drawRetained(info, batch, previous, target);",
        1,
    )
    assert "profilePreparedRow" in text
    text = text.replace(
        "                self.prepareRetained(info, previous, target, source, frame, preedit);\n"
        "                return self.encodeRetained(info, batch, previous, target, frame, preedit);",
        "                let profileStart = rinzu.io.monotonicMillis();\n"
        "                let profilePrepared = self.prepared;\n"
        "                let profileReused = self.reused;\n"
        "                let profileShaped = self.resources.shapes.shaped;\n"
        "                let profileRasterized = self.resources.cache.rasterized;\n"
        "                self.prepareRetained(info, previous, target, source, frame, preedit);\n"
        "                let profileEncode = rinzu.io.monotonicMillis();\n"
        "                let changed = self.encodeRetained(info, batch, previous, target, frame, preedit);\n"
        "                let profileEnd = rinzu.io.monotonicMillis();\n"
        '                rinzu.stdio.writeLine(f"PAINT-STAGE:{profileEncode - profileStart}:'
        "{profileEnd - profileEncode}:{self.prepared - profilePrepared}:"
        '{self.reused - profileReused}:{batch.count}");\n'
        '                rinzu.stdio.writeLine(f"PAINT-WINDOW:{profileStart}:{profileEnd}:'
        '{self.resources.shapes.shaped - profileShaped}:{self.resources.cache.rasterized - profileRasterized}");\n'
        "                return changed;",
        1,
    )
    assert "PAINT-STAGE:" in text
    source.write_text(instrument_rows(text))
    source = project / "packages/desktop/src/desktop.rinzu"
    text = source.read_text()
    if "import rinzu.stdio;" not in text:
        text = "import rinzu.stdio;\n" + text
    start = text.index(
        "    private fn publishHistory("
        if "    private fn publishHistory(" in text
        else "    fn scrollHistory("
    )
    end = text.index("    private fn publishPointerSelection", start)
    body = text[start:end]
    body = body.replace(
        "        self.latest = self.terminal.frame();",
        "        let profileStart = rinzu.io.monotonicMillis();\n"
        "        self.latest = self.terminal.frame();\n"
        "        let profileSnapshot = rinzu.io.monotonicMillis();",
        1,
    )
    body = body.replace(
        "        self.publishNativeInput();",
        "        let profileReveal = rinzu.io.monotonicMillis();\n"
        "        self.publishNativeInput();\n"
        '        rinzu.stdio.writeLine(f"SCROLL-STAGE:{profileSnapshot - profileStart}:'
        '{profileReveal - profileSnapshot}:{rinzu.io.monotonicMillis() - profileReveal}");',
        1,
    )
    assert "SCROLL-STAGE:" in body
    text = text[:start] + body + text[end:]
    key_fields = {
        "profileKeySequence": -1,
        "profileKeyDelivered": 0,
        "profileKeyAdmitted": 0,
        "profileKeySettled": 0,
    }
    text = text.replace(
        "    private latest: terminal.Frame,",
        "    private latest: terminal.Frame,\n    profileOutputBytes: Int,"
        + "".join(f"\n    {field}: Int," for field in key_fields),
        1,
    ).replace(
        "                    latest: initialFrame,",
        "                    latest: initialFrame,\n                    profileOutputBytes: 0,"
        + "".join(
            f"\n                    {field}: {value},"
            for field, value in key_fields.items()
        ),
        1,
    )
    for before, added in (
        (
            "    private fn receiveNativeInput(self: Pane, event: macos.UiEvent) throws(Error) {",
            "        if self.profileKeySequence == 0 && self.profileKeyDelivered == 0\n"
            "            && (event.flags == 1 || event.flags == 4) {\n"
            "            self.profileKeyDelivered = rinzu.io.monotonicMillis();\n"
            "        }",
        ),
        (
            "            switch self.terminal.submit(data) {\n"
            "                case pty.Admission.Accepted(sequence): {",
            "                    if self.profileKeySequence == 0 && rinzu.bytes.length(data) == 1\n"
            "                        && util.byte(data, 0) == 120 {\n"
            "                        self.profileKeySequence = sequence;\n"
            "                        self.profileKeyAdmitted = rinzu.io.monotonicMillis();\n"
            "                    }",
        ),
        (
            "                    case pty.Event.WriteSettled(receipt): {",
            "                        if receipt.sequence == self.profileKeySequence {\n"
            "                            self.profileKeySettled = rinzu.io.monotonicMillis();\n"
            "                        }",
        ),
    ):
        assert text.count(before) == 1, before
        text = text.replace(before, before + "\n" + added, 1)
    text = text.replace(
        "                    case pty.Event.Output(chunk): {",
        "                    case pty.Event.Output(chunk): {\n"
        "                        self.profileOutputBytes = self.profileOutputBytes + rinzu.bytes.length(chunk.data);\n"
        "                        let profileStart = rinzu.io.monotonicMillis();",
        1,
    )
    output = text.index("                    case pty.Event.Output(chunk): {")
    end = text.index("                    case pty.Event.ReadEof(", output)
    body = text[output:end]
    refresh = "                            pendingPaint = self.updateFrame(publish, pendingPaint);"
    if refresh not in body:
        refresh = "                            self.render();"
    body = body.replace(
        refresh,
        refresh
        + "\n                            let profileRender = rinzu.io.monotonicMillis();",
        1,
    ).replace(
        "                            self.drainNativeInput();",
        "                            self.drainNativeInput();\n"
        "                            let profileDone = rinzu.io.monotonicMillis();\n"
        '                            rinzu.stdio.writeLine(f"PTY-CALLBACK:{profileRender - profileStart}:'
        '{profileDone - profileRender}:{profileStart}:{profileDone}");',
        1,
    )
    assert "let profileRender =" in body and "PTY-CALLBACK:" in body
    source.write_text(text[:output] + body + text[end:])
    source = project / "packages/terminal-session/src/session.rinzu"
    text = "import rinzu.io;\nimport rinzu.stdio;\n" + source.read_text()
    text = text.replace(
        "                    self.core.feed(chunk.data);",
        "                    let profileStart = rinzu.io.monotonicMillis();\n"
        "                    self.core.feed(chunk.data);\n"
        '                    rinzu.stdio.writeLine(f"VT-FEED:{rinzu.bytes.length(chunk.data)}:'
        '{rinzu.io.monotonicMillis() - profileStart}:{profileStart}");',
        1,
    )
    assert "VT-FEED:" in text
    source.write_text(text)
    source = project / "packages/desktop/src/native-input.rinzu"
    text = source.read_text()
    text = "import rinzu.io;\nimport rinzu.stdio;\n" + text
    compact = "        var compact = Option<document.GridDocument>.None();"
    original = (
        "        let projected = document.bounded(frame, plan, composition, selection);"
    )
    before, after, publish = (
        (
            compact,
            "        let deviceGrid =",
            "        let snapshot: macos.InputSnapshot = {",
        )
        if compact in text
        else (
            original,
            original + "\n",
            "        let published = self.view.publishInput(",
        )
    )
    assert before in text and after in text and publish in text
    text = text.replace(
        before,
        "        let profileStart = rinzu.io.monotonicMillis();\n" + before,
        1,
    )
    if before == original:
        text = text.replace(
            after,
            after + "        let profileDocument = rinzu.io.monotonicMillis();\n",
            1,
        )
    else:
        text = text.replace(
            after,
            "        let profileDocument = rinzu.io.monotonicMillis();\n" + after,
            1,
        )
    text = text.replace(
        publish,
        "        let profileSpans = rinzu.io.monotonicMillis();\n" + publish,
        1,
    )
    text = text.replace(
        "        self.revision = next;",
        '        rinzu.stdio.writeLine(f"SCROLL-INPUT:{profileDocument - profileStart}:'
        '{profileSpans - profileDocument}:{rinzu.io.monotonicMillis() - profileSpans}");\n'
        "        self.revision = next;",
        1,
    )
    assert "SCROLL-INPUT:" in text
    source.write_text(text)


def numeric_lines(output, prefix):
    return [
        list(map(int, line[len(prefix) :].split(":")))
        for line in output.splitlines()
        if line.startswith(prefix)
    ]


def describe(label, values):
    values = sorted(values)
    rank = (95 * len(values) + 99) // 100
    print(
        f"{label}: n={len(values)} median={statistics.median(values)} "
        f"p95={values[rank - 1]} max={values[-1]}"
    )


def stages(output, prefixes):
    for prefix, fields in prefixes:
        rows = numeric_lines(output, prefix)
        assert rows, (prefix, output)
        for field, values in zip(fields, zip(*rows, strict=True), strict=True):
            if field is not None:
                describe(f"{prefix} {field}", values)


def longest_overlap(windows, start, end):
    return max(
        (max(0, min(end, finish) - max(start, begin)) for begin, finish in windows),
        default=0,
    )


def describe_allocations(report):
    final = json.loads(report.read_text().splitlines()[-1])
    categories = {row["id"]: row for row in final["categories"]}
    print(
        "launch managed allocation [bytes, objects, peak bytes]:",
        [
            categories["managed"]["allocated"],
            categories["managed_objects"]["allocated"],
            categories["managed"]["peak"],
        ],
    )


def summarize(output):
    assert "BULK:END" in output and "SCROLL:resources=0" in output, output
    rows = [
        line.split(":")
        for line in output.splitlines()
        if line.startswith("SCROLL:SAMPLE:")
    ]
    singles = [list(map(int, row[4:])) for row in rows if row[2] == "single"]
    burst = [list(map(int, row[4:])) for row in rows if row[2] == "burst"]
    assert len(singles) == 20 and len(burst) == 1, rows
    for row in rows:
        assert int(row[-2]) - int(row[-1]) == int(row[3]), row
    print(
        next(line for line in output.splitlines() if line.startswith("SCROLL:BEGIN:"))
    )
    fields = ("model ms", "GPU completion ms", "last CPU paint ms", "last GPU wait ms")
    for column, label in enumerate(fields):
        describe(f"single-row {label}", [row[column] for row in singles])
    print("burst 120 [model,total,last paint,GPU,frames,from,to]:", burst[0])
    measured = output.split("SCROLL:BEGIN:", 1)[1].split("SCROLL:END", 1)[0]
    projection = ("SCROLL-INPUT:", ("document ms", "geometry ms", "SDK publish ms"))
    paint = (
        "PAINT-STAGE:",
        ("prepare rows ms", "pack quads ms", "new rows", "reused rows", "quads"),
    )
    stages(
        measured,
        (("SCROLL-STAGE:", ("snapshot ms", "reveal ms", "input ms")), projection),
    )
    scroll_frames = numeric_lines(measured, paint[0])
    assert scroll_frames, measured
    stages(measured.rsplit("SCROLL:BURST", 1)[0], (paint,))
    print(
        "burst final [prepare ms, pack ms, new rows, reused rows, quads]:",
        scroll_frames[-1],
    )
    print(
        "burst row work " + "/".join(ROW_FIELDS) + " ms:",
        numeric_lines(measured, "ROW-STAGE:")[-1],
    )
    print(
        "burst final [new shapes, new rasters]:",
        numeric_lines(measured, "PAINT-WINDOW:")[-1][2:],
    )
    command = output.split("COMMAND:BEGIN", 1)[1].split("COMMAND:END", 1)[0]
    for name in ("KEY", "COMMAND"):
        prefix = f"{name}:SAMPLE:single:"
        assert len(numeric_lines(command, prefix)) == 20, command
        stages(command, ((prefix, fields),))
    phase = output.split("BULK:BEGIN", 1)[1].split("BULK:END", 1)[0]
    bulk = numeric_lines(phase, "BULK:SAMPLE:")
    assert len(bulk) == 1 and bulk[0][0] >= 65536, phase
    print("bulk [bytes, key-to-PTY-write ms, command-to-GPU-completion ms]:", bulk[0])
    key = numeric_lines(phase, "BULK:KEY:")
    assert len(key) == 1 and min(key[0]) >= 0 and sum(key[0]) == bulk[0][1], phase
    print(
        "bulk key [injection-to-ingress, admission, settlement, observation ms]:",
        key[0],
    )
    [(injected, returned, delivered, observed)] = numeric_lines(phase, "BULK:INGRESS:")
    assert returned >= injected and delivered - injected == key[0][0], phase
    assert observed - injected == bulk[0][1], phase
    windows = numeric_lines(phase, "PAINT-WINDOW:")
    feeds = numeric_lines(phase, "VT-FEED:")
    callbacks = numeric_lines(phase, "PTY-CALLBACK:")
    paint_overlap = longest_overlap((row[:2] for row in windows), injected, delivered)
    pty_overlap = longest_overlap(
        [(start, start + elapsed) for _, elapsed, start in feeds]
        + [row[2:] for row in callbacks],
        injected,
        delivered,
    )
    print(
        "bulk ingress [injection call, after return, longest paint overlap, longest PTY overlap ms]:",
        [returned - injected, max(0, delivered - returned), paint_overlap, pty_overlap],
    )
    print(
        "bulk summed work [feed, snapshot/render update, requests/input, SDK publish, prepare rows, pack quads] ms:",
        [
            sum(row[index] for row in numeric_lines(phase, prefix))
            for prefix, index in (
                ("VT-FEED:", 1),
                ("PTY-CALLBACK:", 0),
                ("PTY-CALLBACK:", 1),
                ("SCROLL-INPUT:", 2),
                ("PAINT-STAGE:", 0),
                ("PAINT-STAGE:", 1),
            )
        ],
    )
    stages(
        phase,
        (
            ("VT-FEED:", ("bytes", "parse ms", None)),
            (
                "PTY-CALLBACK:",
                ("snapshot/render update ms", "requests/input ms", None, None),
            ),
            projection,
            paint,
        ),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rinzu", type=Path, required=True)
    parser.add_argument("--sdk", type=Path)
    parser.add_argument(
        "--ref", help="Git ref for production packages; fixture stays current"
    )
    parser.add_argument(
        "--repetitions", type=int, default=1, help="fresh app launches per viewport"
    )
    parser.add_argument("--key-after-bytes", type=int, default=4096)
    args = parser.parse_args()
    if args.repetitions < 1:
        parser.error("--repetitions must be positive")
    if not 1 <= args.key_after_bytes <= 65536:
        parser.error("--key-after-bytes must be between 1 and 65536")
    with runner.workspace() as work:
        project, fixture = runner.stage(work, args.sdk or runner.installed_sdk())
        if args.ref:
            archive = subprocess.check_output(
                ["git", "archive", args.ref, "packages"], cwd=runner.ROOT
            )
            shutil.rmtree(project / "packages")
            with tarfile.open(fileobj=io.BytesIO(archive)) as bundle:
                bundle.extractall(project, filter="data")
            for manifest in project.joinpath("packages").rglob("rinzu.toml"):
                text = manifest.read_text()
                text = re.sub(
                    r'^"rinzu\.macos"\s*=.*$',
                    '"rinzu.macos" = { path = "'
                    + os.path.relpath(work / "sdk", manifest.parent)
                    + '" }',
                    text,
                    flags=re.MULTILINE,
                )
                manifest.write_text(text)
            for lock in project.joinpath("packages").rglob("rinzu.modules.lock"):
                lock.unlink()
        shutil.copyfile(
            runner.ROOT / "tests/desktop/fixtures/scroll.rinzu",
            fixture / "src/main.rinzu",
        )
        for name in (
            "vt/src/frame.rinzu",
            "vt/src/parser.rinzu",
            "vt/src/screen.rinzu",
            "pty/native/pty.c",
            "pty/src/pty.rinzu",
            "terminal-session/src/session.rinzu",
            "desktop/src/desktop.rinzu",
            "desktop/src/native-input.rinzu",
            "desktop/src/geometry.rinzu",
            "desktop/src/packed.rinzu",
            "desktop/src/packed-canvas.rinzu",
            "desktop/src/text-document.rinzu",
            "desktop/src/renderer.rinzu",
            "desktop/src/shaping.rinzu",
        ):
            source = project / "packages" / name
            print(name, hashlib.sha256(source.read_bytes()).hexdigest(), flush=True)
        for path in ("src/input.rinzu", "native/src/macos.m"):
            print(
                "SDK",
                path,
                hashlib.sha256((work / "sdk" / path).read_bytes()).hexdigest(),
                flush=True,
            )
        instrument(project)
        home = work / "home"
        home.mkdir()
        env = os.environ | {
            "HOME": str(home),
            "TMPDIR": str(work),
            "RINZU_PHASE3_HOME": str(home),
            "RINZU_CACHE_DIR": str(work / "cache"),
            "CLANG_MODULE_CACHE_PATH": str(work / "clang"),
            "XDG_CACHE_HOME": str(work / "xdg"),
        }
        bundle = work / "Rinzu Scroll Performance.app"
        runner.run(
            [args.rinzu, "bundle", fixture, "--output", bundle],
            project,
            env,
            timeout=2400,
        )
        runner.run([args.rinzu, "bundle-verify", bundle], project, env)
        shutil.rmtree(project)
        shutil.rmtree(work / "cache")
        env.pop("RINZU_TOOLCHAIN_ROOT", None)
        env.pop("RINZU_CACHE_DIR", None)
        for width, height in ((720, 468), (1280, 800)):
            report = work / f"resources-{width}.jsonl"
            settings = env | {
                "RINZU_SCROLL_WIDTH": str(width),
                "RINZU_SCROLL_HEIGHT": str(height),
                "RINZU_SCROLL_KEY_AFTER_BYTES": str(args.key_after_bytes),
                "RINZU_RESOURCE_REPORT": str(report),
            }
            for repetition in range(1, args.repetitions + 1):
                print(
                    f"{width}x{height} run {repetition}/{args.repetitions}", flush=True
                )
                output, _ = runner.run(
                    [bundle / "Contents/MacOS/rinzu_terminal_desktop_acceptance"],
                    work,
                    settings,
                    timeout=300,
                )
                runner.resources(report)
                describe_allocations(report)
                summarize(output)


if __name__ == "__main__":
    main()
