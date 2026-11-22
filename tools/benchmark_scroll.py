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
import os
from pathlib import Path
import re
import shutil
import statistics
import subprocess
import tarfile

import test_desktop as runner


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
    source.write_text(text)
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
    text = text.replace(
        "    private latest: terminal.Frame,",
        "    private latest: terminal.Frame,\n    profileOutputBytes: Int,",
        1,
    ).replace(
        "                    latest: initialFrame,",
        "                    latest: initialFrame,\n                    profileOutputBytes: 0,",
        1,
    )
    text = text.replace(
        "                    case pty.Event.Output(chunk): {",
        "                    case pty.Event.Output(chunk): {\n"
        "                        self.profileOutputBytes = self.profileOutputBytes + rinzu.bytes.length(chunk.data);\n"
        "                        let profileStart = rinzu.io.monotonicMillis();",
        1,
    )
    output = text.index("                    case pty.Event.Output(chunk): {")
    end = text.index("                    case pty.Event.ReadEof(", output)
    body = (
        text[output:end]
        .replace(
            "                            self.render();",
            "                            self.render();\n"
            "                            let profileRender = rinzu.io.monotonicMillis();",
            1,
        )
        .replace(
            "                            self.drainNativeInput();",
            "                            self.drainNativeInput();\n"
            '                            rinzu.stdio.writeLine(f"PTY-CALLBACK:{profileRender - profileStart}:'
            '{rinzu.io.monotonicMillis() - profileRender}");',
            1,
        )
    )
    assert "PTY-CALLBACK:" in body
    source.write_text(text[:output] + body + text[end:])
    source = project / "packages/terminal-session/src/session.rinzu"
    text = "import rinzu.io;\nimport rinzu.stdio;\n" + source.read_text()
    text = text.replace(
        "                    self.core.feed(chunk.data);",
        "                    let profileStart = rinzu.io.monotonicMillis();\n"
        "                    self.core.feed(chunk.data);\n"
        '                    rinzu.stdio.writeLine(f"VT-FEED:{rinzu.bytes.length(chunk.data)}:'
        '{rinzu.io.monotonicMillis() - profileStart}");',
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
            describe(f"{prefix} {field}", values)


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
    stages(
        measured,
        (("SCROLL-STAGE:", ("snapshot ms", "reveal ms", "input ms")), projection),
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
    stages(
        phase,
        (
            ("VT-FEED:", ("bytes", "parse ms")),
            ("PTY-CALLBACK:", ("snapshot/render update ms", "requests/input ms")),
            projection,
        ),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rinzu", type=Path, required=True)
    parser.add_argument("--sdk", type=Path)
    parser.add_argument(
        "--ref", help="Git ref for production packages; fixture stays current"
    )
    args = parser.parse_args()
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
            "terminal-session/src/session.rinzu",
            "desktop/src/desktop.rinzu",
            "desktop/src/native-input.rinzu",
            "desktop/src/geometry.rinzu",
            "desktop/src/packed-canvas.rinzu",
            "desktop/src/text-document.rinzu",
            "desktop/src/renderer.rinzu",
        ):
            source = project / "packages" / name
            print(name, hashlib.sha256(source.read_bytes()).hexdigest(), flush=True)
        print(
            "SDK input SHA-256:",
            hashlib.sha256((work / "sdk/src/input.rinzu").read_bytes()).hexdigest(),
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
                "RINZU_RESOURCE_REPORT": str(report),
            }
            output, _ = runner.run(
                [bundle / "Contents/MacOS/rinzu_terminal_desktop_acceptance"],
                work,
                settings,
                timeout=300,
            )
            runner.resources(report)
            summarize(output)


if __name__ == "__main__":
    main()
