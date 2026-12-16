"""Supplemental child timings, kept separate from signed display runs."""

import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import time
import unittest

from analyze_rzui_startup import unique
from cell_broker import ROOT
from rzui_replay import words
from rzui_trials import sample_bytes, sha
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
        "let entered = rinzu.io.uptimeNanos(); let input = await source(path);",
    )
    code = replace(
        code,
        "let program = vm.compile(input);",
        """
        let loaded = rinzu.io.uptimeNanos();
        let checked = vm.check(input);
        let parsed = rinzu.io.uptimeNanos();
        let program = vm.lower(checked);
        let lowered = rinzu.io.uptimeNanos();
        vm.verify(program);
        let verified = rinzu.io.uptimeNanos();
    """,
    )
    code = replace(
        code,
        "await play(vm.open(vm.Machine.create(program)));",
        """
        let model = vm.open(vm.Machine.create(program));
        let initialized = rinzu.io.uptimeNanos();
        await play(model);
        let note = rinzu.process.writeErrorLine(f"PROBE {entered} {loaded} {parsed} {lowered} {verified} {initialized}");
    """,
    )
    main.write_text(code)
    exe = work / "rzui-vm"
    subprocess.run(["rinzu", "build", package, "--output", exe], check=True)
    return exe


def measure(test, sample, scene, profile, entry):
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
        app = Path(os.environ["RZUI_APP_VM"]).resolve(strict=True)
        profile = app / "Contents/Resources/app/assets/cell-ui/rzui-tools/vm.sb"
        scene = build_probe(work)
        print("probe", sha(scene.read_bytes()), flush=True)
        for sample in ("hello", "orbit"):
            entry = work / "entry"
            entry.write_bytes(sample_bytes(sample, "initial"))
            for trial in (1, 2, 3):
                data = measure(test, sample, scene, profile, entry)
                print(
                    "PHASES",
                    json.dumps(dict(sample=sample, engine="vm", trial=trial, ms=data)),
                    flush=True,
                )


if __name__ == "__main__":
    main()
