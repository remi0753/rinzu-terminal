"""Shared, fixed input and installation identities for the two startup engines."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ("hello", "orbit")
ENGINES = {"jit": "rzui", "vm": "rzui-vm"}
CONDITIONS = ("initial", "shared", "same", "reopen", "again", "modified", "checked")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def identity(path):
    info = path.stat()
    return f"{info.st_dev}-{info.st_ino}"


def sample_bytes(engine, sample, condition):
    if sample not in SAMPLES or engine not in ENGINES or condition not in CONDITIONS:
        raise ValueError("unknown RZUI trial")
    data = (ROOT / "examples" / ENGINES[engine] / f"{sample}.rzui").read_bytes()
    if condition == "modified":
        before, after = (
            (b"Hello", b"Hallo") if sample == "hello" else (b"75dbce", b"f27935")
        )
        if data.count(before) != 1:
            raise ValueError("unexpected example layout")
        data = data.replace(before, after)
    return data


def prepare(directory, cli, app_root, engine, sample, condition, number):
    """Called by the foreground launcher before exec, outside the measured interval."""
    sdk = app_root / "assets/cell-ui"
    bundled = sdk / "rzui-tools/rzui"
    path = directory.parent / f"{sample}.rzui"
    original = sample_bytes(engine, sample, "initial")
    data = sample_bytes(engine, sample, condition)
    if (app_root / "assets/rzui" / path.name).read_bytes() != original:
        raise ValueError("wrong packaged input")
    if condition in ("again", "modified"):
        if path.read_bytes() != original:
            raise ValueError("expected the previous example in this pane")
    if condition != "again":
        path.write_bytes(data)
    actual = cli.resolve(strict=True)
    home = Path(os.environ["HOME"]).resolve(strict=True)
    if actual.samefile(bundled):
        install = "direct"
    elif actual.is_relative_to(home / "Library/Caches"):
        install = "cache"
    else:
        install = "private"
    facts = dict(
        trial=int(number),
        sample=sample,
        engine=engine,
        condition=condition,
        source=sha(path.read_bytes()),
        path=identity(path),
        home=identity(home),
        app=identity(app_root.parents[2]),
        bundled=identity(bundled),
        cli=identity(actual),
        install=install,
    )
    (directory / "identity").write_text(json.dumps(facts, separators=(",", ":")))
    if condition == "checked":
        started = time.clock_gettime_ns(time.CLOCK_UPTIME_RAW)
        subprocess.run([cli, "check", path], check=True, timeout=12)
        (directory / "check").write_text(str(started))
    return str(path)
