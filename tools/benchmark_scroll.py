"""Measure owned native wheel input through the production Pane and real GPU.

Format/check all repository files before running. Two viewport sizes use four
warmups, 20 single-row events and a burst of 120 events. An optional Git ref
replaces production packages only, keeping the same fixture and SDK. Timing
instrumentation is injected only into disposable copies. It measures GPU
completion delivery, not optical presentation. Every temporary file is removed.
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
            "    profilePreparedRow: Int,\n    profilePresentedRow: Int,\n    frames: Int,",
            1,
        )
        .replace(
            "                            frames: 0,",
            "                            profilePreparedRow: -1,\n"
            "                            profilePresentedRow: -1,\n"
            "                            frames: 0,",
            1,
        )
        .replace(
            "                self.frames = self.frames + 1;",
            "                self.profilePresentedRow = self.profilePreparedRow;\n"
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
        "                    case Option.Some(profileFrame): { output.profilePreparedRow = profileFrame.firstRow; }\n"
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
    source.write_text(text[:start] + body + text[end:])
    source = project / "packages/desktop/src/native-input.rinzu"
    text = source.read_text()
    text = "import rinzu.io;\nimport rinzu.stdio;\n" + text
    text = text.replace(
        "        let projected = document.bounded(",
        "        let profileStart = rinzu.io.monotonicMillis();\n"
        "        let projected = document.bounded(",
        1,
    )
    document = (
        "        let projected = document.bounded(frame, plan, composition, selection);"
    )
    assert document in text
    text = text.replace(
        document,
        document + "\n        let profileDocument = rinzu.io.monotonicMillis();",
        1,
    )
    text = text.replace(
        "        let published = self.view.publishInput(",
        "        let profileSpans = rinzu.io.monotonicMillis();\n"
        "        let published = self.view.publishInput(",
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


def summarize(output):
    assert "SCROLL:END" in output and "SCROLL:resources=0" in output, output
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
    for label, column in (
        ("model", 0),
        ("GPU completion", 1),
        ("last CPU paint", 2),
        ("last GPU wait", 3),
    ):
        values = sorted(row[column] for row in singles)
        print(
            f"single-row {label} ms: median={statistics.median(values)} p95={values[18]} max={values[-1]}"
        )
    print("burst 120 [model,total,last paint,GPU,frames,from,to]:", burst[0])
    measured = output.split("SCROLL:BEGIN:", 1)[1].split("SCROLL:END", 1)[0]
    for prefix in ("SCROLL-STAGE:", "SCROLL-INPUT:"):
        stages = [
            list(map(int, line[len(prefix) :].split(":")))
            for line in measured.splitlines()
            if line.startswith(prefix)
        ]
        assert stages, prefix
        print(
            prefix,
            "count",
            len(stages),
            "median ms",
            [statistics.median(column) for column in zip(*stages, strict=True)],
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
            timeout=1200,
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
