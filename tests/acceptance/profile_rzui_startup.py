"""Supplemental child timings, kept separate from the two signed display runs."""

import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import time
import unittest

from analyze_rzui_startup import compiler, unique
from cell_broker import ROOT, command
from rzui_replay import words
from rzui_trials import sample_bytes, sha
from test_cell_tool import broker_directory
from test_rzui_replay import hello, orbit


def replace(text, marker, replacement):
    if text.count(marker) != 1:
        raise ValueError(f"missing or ambiguous instrumentation point {marker}")
    return text.replace(marker, replacement)


def build_probe(work):
    for name in (
        "commands/rzui",
        "packages/rzui-drawing",
        "packages/rzui-runtime",
        "packages/rzui-vm",
    ):
        shutil.copytree(
            ROOT / name,
            work / name,
            ignore=shutil.ignore_patterns("build", ".rinzu", "rinzu.lock"),
        )
    api = work / "packages/rzui-vm/src/vm.rinzu"
    api.write_text(api.read_text() + "\nexport bc.lower;\n")
    package = work / "commands/rzui/vm"
    main = package / "src/main.rinzu"
    code = replace(
        main.read_text(),
        "let input = await source(path);",
        "let entered = clock.timestamp(); let input = await source(path);",
    )
    code = replace(
        code,
        "let program = vm.compile(input);",
        """
        let loaded = clock.timestamp();
        let checked = vm.check(input);
        let parsed = clock.timestamp();
        let program = vm.lower(checked);
        let lowered = clock.timestamp();
        vm.verify(program);
        let verified = clock.timestamp();
    """,
    )
    code = replace(
        code,
        "await runtime.play(model, clock.timestamp);",
        """
        let initialized = clock.timestamp();
        await runtime.play(model, clock.timestamp);
        let note = rinzu.process.writeErrorLine(f"PROBE {entered} {loaded} {parsed} {lowered} {verified} {initialized}");
    """,
    )
    main.write_text(code)
    exe = work / "rzui-vm"
    subprocess.run(["rinzu", "build", package, "--output", exe], check=True)
    return exe


def generated(test, work, root, sample):
    cli = root / "assets/cell-ui/rzui-tools/rzui"
    source = root / "assets/rzui" / f"{sample}.rzui"
    test.assertEqual(source.read_bytes(), sample_bytes("jit", sample, "initial"))
    env = dict(
        HOME=str(work),
        TMPDIR=str(work),
        PATH="/usr/bin:/bin",
        RINZU_RZUI_TOOL=str(cli),
        RINZU_RZUI_DEVELOPMENT="1",
        RINZU_CELL_UI_TOOL=str(root / "assets/cell-ui/tool.sh"),
    )
    with command(
        test, [cli, "run", source], env=env, directory=broker_directory(test), cwd=work
    ) as peer:
        peer.open(panel=True)
        peer.frame(pixels=sample == "orbit")
        (entry,) = work.glob("rzui-*/entry")
        data = entry.read_text()
        peer.result()
        peer.key(53)
        peer.finish()
    data = "import rinzu_terminal.rzui_clock as watch; import rinzu.process;\n" + data
    data = replace(
        data,
        "async fn main() {",
        'async fn main() { try { let entered = rinzu.process.writeErrorLine(f"PROBE {watch.timestamp()}"); } catch errors {}',
    )
    if sample == "orbit":
        data = replace(
            data,
            "let rzuiState = setup(rzuiCtx);",
            """let beforeSetup = watch.timestamp();
         let rzuiState = setup(rzuiCtx);
         let note = rinzu.process.writeErrorLine(f"SETUP {beforeSetup} {watch.timestamp()}");""",
        )
    return data.encode()


def measure(test, sample, engine, scene, profile, entry):
    args = [
        "/usr/bin/sandbox-exec",
        "-D",
        f"SCENE={scene}",
        "-D",
        f"INPUT={entry}",
        "-f",
        profile,
        scene,
    ]
    env = {"RINZU_EVIDENCE_OUTPUT": "/dev/null"}
    if engine == "jit":
        env.update(
            RINZU_TOOLCHAIN_ROOT=f"{scene}.resources/stdlib",
            RINZU_COMPILE_TIMINGS="1",
            PATH="/usr/bin:/bin",
        )
        args += ["__script-host", "run", f"{scene}.resources", entry]
    else:
        args += ["run", entry]
    packet = words(40, 1, 1, 1, 1, 80, 24, 1, 1048576, 0, 0) + words(4, 0)
    start = time.clock_gettime_ns(time.CLOCK_UPTIME_RAW)
    result = subprocess.run(
        args, input=packet, cwd=entry.parent, env=env, capture_output=True, timeout=6
    )
    log = result.stderr.decode()
    test.assertEqual(result.returncode, 0, log[-1800:])
    test.assertEqual(result.stdout[:8], words(4, 0))
    expected = hello(80) if sample == "hello" else orbit((90, 90), 0)
    test.assertEqual(sha(result.stdout[48:]), sha(expected))
    # Ready (8), size (4), ticket/generation/revision/fps (16).
    seconds, nanos = struct.unpack_from("<II", result.stdout, 28)
    end = seconds * 1000000000 + nanos
    marks = list(map(int, unique(log, "PROBE ").split()))
    test.assertTrue(start <= marks[0] <= marks[-1] <= end)
    phases = {}
    if engine == "jit":
        phases.update(compiler(log))
        if sample == "orbit":
            before, after = map(int, unique(log, "SETUP ").split())
            phases["setup"] = (after - before) / 1e6
    else:
        for key, a, b in zip(
            ("read", "check", "lower", "verify", "setup"),
            marks[:-1],
            marks[1:],
            strict=True,
        ):
            phases[key] = (b - a) / 1e6
    if any(x < 0 for x in phases.values()):
        raise ValueError("nonmonotonic child stamp")
    phases["total"] = (end - start) / 1e6
    phases["unattributed"] = phases["total"] - sum(
        v for k, v in phases.items() if k != "total"
    )
    if phases["unattributed"] < 0:
        raise ValueError("overlapping phase accounting")
    return phases


def main():
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp).resolve()
        test = unittest.TestCase()
        roots = {
            k: Path(os.environ[f"RZUI_APP_{k.upper()}"]).resolve()
            / "Contents/Resources/app"
            for k in ("jit", "vm")
        }
        scenes = {
            "jit": roots["jit"] / "assets/cell-ui/rzui-tools/rinzu-script",
            "vm": build_probe(work),
        }
        print("probe", sha(scenes["vm"].read_bytes()), flush=True)
        try:
            for sample in ("hello", "orbit"):
                sources = {
                    "jit": generated(test, work, roots["jit"], sample),
                    "vm": sample_bytes("vm", sample, "initial"),
                }
                for trial in (1, 2, 3):
                    for engine in ("jit", "vm") if trial % 2 else ("vm", "jit"):
                        profile = (
                            "drawing.sb" if engine == "jit" else "rzui-tools/vm.sb"
                        )
                        entry = work / "entry"
                        entry.write_bytes(sources[engine])
                        data = measure(
                            test,
                            sample,
                            engine,
                            scenes[engine],
                            roots[engine] / "assets/cell-ui" / profile,
                            entry,
                        )
                        print(
                            "PHASES",
                            json.dumps(
                                dict(sample=sample, engine=engine, trial=trial, ms=data)
                            ),
                            flush=True,
                        )
        finally:
            test.doCleanups()


if __name__ == "__main__":
    main()
