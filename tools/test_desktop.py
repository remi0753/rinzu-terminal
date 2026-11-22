"""Run the phase 3 desktop contract in isolated JIT and signed AOT applications.

Format and check all repository files before invoking this runner. The native
fixture injects events only into its own AppKit process; it never controls other
applications. Every staged input, report, binary and cache is removed on exit.
"""

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import tempfile
import time
import tomllib

ROOT = Path(__file__).resolve().parents[1]
IGNORE = shutil.ignore_patterns(
    ".git", ".rinzu", "modules", "build", "__pycache__", ".DS_Store"
)


@contextmanager
def workspace():
    raw = tempfile.mkdtemp(prefix="rinzu-desktop-")
    try:
        yield Path(raw)
    finally:
        shutil.rmtree(raw)
        assert not Path(raw).exists(), raw
        print("phase3 all staged inputs, binaries, caches and logs removed", flush=True)


def opened_pids(executable):
    rows = subprocess.check_output(["ps", "-axo", "pid=,command="], text=True)
    active = set()
    for row in rows.splitlines():
        fields = row.strip().split(None, 1)
        if len(fields) == 2 and (
            fields[1] == str(executable) or fields[1].startswith(str(executable) + " ")
        ):
            active.add(int(fields[0]))
    return active


def stop_opened_application(executable):
    targets = opened_pids(executable)
    for pid in targets:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    deadline = time.monotonic() + 3
    while opened_pids(executable) and time.monotonic() < deadline:
        time.sleep(0.05)
    for pid in opened_pids(executable) & targets:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    deadline = time.monotonic() + 3
    while opened_pids(executable) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not opened_pids(executable), executable


def run(command, cwd, env, timeout=1200):
    process = subprocess.Popen(
        list(map(str, command)),
        cwd=cwd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except BaseException:
        os.killpg(process.pid, signal.SIGTERM)
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
        raise
    if process.returncode:
        raise RuntimeError(f"{command}: exit {process.returncode}\n{stdout}\n{stderr}")
    return stdout, stderr


def marker(stdout):
    rows = [line for line in stdout.splitlines() if line.startswith("PHASE3:")]
    assert len(rows) == 1 and rows[0].endswith(";resources=0"), stdout
    return rows[0]


def resources(path):
    records = [json.loads(line) for line in path.read_text().splitlines()]
    categories = {row["id"]: row for row in records[-1]["categories"]}
    for name in (
        "managed",
        "task",
        "future",
        "pending_operation",
        "transport",
        "native_calls",
        "callback_scoped",
        "callback_in_flight",
        "foreign_queue",
    ):
        assert categories[name]["live"] == 0, (name, categories[name])


def product_smoke(bundle, work, env):
    for path in bundle.rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            for forbidden in (
                b"rinzu_terminal.desktop_test",
                b"rinzu_terminal_test_key",
                b"rinzu_terminal_cell_mask_create",
                b"rinzu_terminal_cell_mask_destroy",
            ):
                assert forbidden not in data, (path, forbidden)
    home = Path(env["HOME"])
    ready = home / "product-ready"
    (home / ".zshenv").write_text('printf ready > "$HOME/product-ready"\n')
    report = work / "product.jsonl"
    settings = env | {
        "SHELL": "/bin/zsh",
        "ZDOTDIR": str(home),
        "RINZU_RESOURCE_REPORT": str(report),
        "RINZU_TERMINAL_RESOURCE_ROOT": str(work / "absent-development-assets"),
        "RINZU_TERMINAL_FONT": json.dumps(
            {"name": "Monaco", "size": 18, "ligatures": False, "axes": []}
        ),
    }
    settings.pop("RINZU_TOOLCHAIN_ROOT", None)
    settings.pop("RINZU_CACHE_DIR", None)
    executable = bundle / "Contents/MacOS/rinzu_terminal"
    process = subprocess.Popen(
        [executable],
        cwd=work,
        env=settings,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        deadline = time.monotonic() + 30
        while not ready.exists() and process.poll() is None:
            assert time.monotonic() < deadline, "product shell did not become ready"
            time.sleep(0.05)
        if not ready.exists():
            stdout, stderr = process.communicate()
            raise RuntimeError(
                f"product exited before shell startup\n{stdout}\n{stderr}"
            )
        process.send_signal(signal.SIGTERM)
        stdout, stderr = process.communicate(timeout=15)
        assert process.returncode == 0, (process.returncode, stdout, stderr)
        resources(report)
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
    print(
        "phase3 product bundle excludes test code; shell startup and signal teardown passed",
        flush=True,
    )
    print("phase4 configured product font startup passed", flush=True)


def installed_sdk():
    lock = json.loads((ROOT / "rinzu.modules.lock").read_text())
    pin = next(
        item["source"] for item in lock["packages"] if item["name"] == "rinzu.macos"
    )
    if "path" in pin:
        source = (ROOT / pin["path"]).resolve()
        if not (source / "rinzu.toml").is_file():
            raise ValueError(
                "check out the qualified local SDK described in docs/text-input.md"
            )
        return source
    pin = pin["archive"]
    source = ROOT / "modules/store/sha256" / pin["sha256"] / "package"
    if not (source / "rinzu.toml").is_file():
        raise ValueError(
            "run rinzu modules sync before testing the installed public SDK"
        )
    return source


def stage(work, sdk):
    if sdk is None:
        dependency = tomllib.loads((ROOT / "rinzu.toml").read_text())["dependencies"][
            "rinzu.macos"
        ]
        if "path" in dependency:
            sdk = (ROOT / dependency["path"]).resolve()
    project = work / "project"
    project.mkdir()
    for folder in ("packages", "src", "tests", "assets"):
        shutil.copytree(ROOT / folder, project / folder, ignore=IGNORE)
    for name in ("rinzu.toml", "macos-app.json"):
        shutil.copy2(ROOT / name, project / name)
    if sdk:
        staged_sdk = work / "sdk"
        shutil.copytree(sdk, staged_sdk, ignore=IGNORE)
        for manifest in project.rglob("rinzu.toml"):
            text = manifest.read_text()
            text = re.sub(
                r'^"rinzu\.macos"\s*=.*$',
                '"rinzu.macos" = { path = "'
                + os.path.relpath(staged_sdk, manifest.parent)
                + '" }',
                text,
                flags=re.MULTILINE,
            )
            manifest.write_text(text)
        for lock in project.rglob("rinzu.modules.lock"):
            lock.unlink()
    else:
        shutil.copy2(ROOT / "rinzu.modules.lock", project)
        if (ROOT / "modules").exists():
            shutil.copytree(ROOT / "modules", project / "modules", ignore=IGNORE)
            consumers = [
                lock.parent
                for lock in project.rglob("rinzu.modules.lock")
                if "modules" not in lock.relative_to(project).parts
            ]
            for consumer in consumers:
                if consumer != project:
                    shutil.copytree(
                        project / "modules", consumer / "modules", ignore=IGNORE
                    )
    fixture = project / "tests/desktop"
    shutil.copytree(project / "assets", fixture / "assets", dirs_exist_ok=True)
    return project, fixture


def jit_acceptance(cli, work, project, fixture, env, mode="all"):
    modes = ("close", "quit", "cancel") if mode == "all" else (mode,)
    expected = {}
    for mode in modes:
        report = work / f"jit-{mode}.jsonl"
        settings = env | {"RINZU_PHASE3_MODE": mode}
        stdout, stderr = run(
            [
                cli,
                "run",
                fixture,
                "--resource-report",
                report,
                "--resource-interval-ms",
                "0",
            ],
            project,
            settings,
        )
        expected[mode] = marker(stdout)
        resources(report)
        print("phase3 JIT " + expected[mode], flush=True)
    return expected


def aot_acceptance(cli, work, project, fixture, env, product, expected, no_open=False):
    modes = tuple(expected)
    bundle = work / "Rinzu Terminal Acceptance.app"
    run([cli, "bundle", fixture, "--output", bundle], project, env)
    run([cli, "bundle-verify", bundle], project, env)
    # The signed bundle must resolve assets without its source or cache.
    shutil.rmtree(project)
    shutil.rmtree(work / "sdk", ignore_errors=True)
    shutil.rmtree(work / "cache", ignore_errors=True)
    relocated = work / "moved" / bundle.name
    relocated.parent.mkdir()
    bundle.rename(relocated)
    product = product.rename(relocated.parent / product.name)
    executable = relocated / "Contents/MacOS/rinzu_terminal_desktop_acceptance"
    for mode in modes:
        report = work / f"aot-{mode}.jsonl"
        settings = env | {
            "RINZU_PHASE3_MODE": mode,
            "RINZU_RESOURCE_REPORT": str(report),
            "RINZU_TERMINAL_RESOURCE_ROOT": str(work / "absent-development-assets"),
        }
        settings.pop("RINZU_TOOLCHAIN_ROOT", None)
        settings.pop("RINZU_CACHE_DIR", None)
        stdout, stderr = run([executable], work, settings)
        assert marker(stdout) == expected[mode], (stdout, expected[mode])
        resources(report)
        print("phase3 moved AOT " + expected[mode], flush=True)
        if no_open:
            continue
        out = work / f"open-{mode}.stdout"
        err = work / f"open-{mode}.stderr"
        opened_report = work / f"open-{mode}.jsonl"
        command = ["/usr/bin/open", "-n", "-W", "--stdout", out, "--stderr", err]
        for key in (
            "HOME",
            "TMPDIR",
            "RINZU_PHASE3_HOME",
            "RINZU_PHASE3_MODE",
            "RINZU_TERMINAL_RESOURCE_ROOT",
        ):
            command += ["--env", key + "=" + settings[key]]
        command += [
            "--env",
            "RINZU_RESOURCE_REPORT=" + str(opened_report),
            relocated,
        ]
        try:
            run(command, work, settings, timeout=120)
        except BaseException:
            stop_opened_application(executable)
            raise
        output = out.read_text()
        assert marker(output) == expected[mode], (output, err.read_text())
        resources(opened_report)
        print("phase3 open AOT " + expected[mode], flush=True)
    product_smoke(product, work, env)
    run([cli, "bundle-verify", product], work, env)
    print(
        "phase5 product resource inventory and signature unchanged after startup",
        flush=True,
    )
    print("phase3 JIT/AOT desktop states, output and teardown match", flush=True)


def acceptance(cli, work, project, fixture, env, product, mode="all", no_open=False):
    expected = jit_acceptance(cli, work, project, fixture, env, mode)
    aot_acceptance(cli, work, project, fixture, env, product, expected, no_open)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rinzu", type=Path, required=True)
    parser.add_argument(
        "--sdk", type=Path, help="verify an unpublished local SDK candidate"
    )
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--unit-only", action="store_true")
    parser.add_argument("--skip-unit", action="store_true")
    parser.add_argument(
        "--mode", choices=("all", "close", "quit", "cancel"), default="all"
    )
    parser.add_argument(
        "--no-open", action="store_true", help="omit LaunchServices acceptance"
    )
    args = parser.parse_args()
    cli = args.rinzu.resolve(strict=True)
    with workspace() as work:
        project, fixture = stage(work, args.sdk)
        home = work / "home"
        (home / "sub").mkdir(parents=True)
        env = os.environ | {
            "HOME": str(home),
            "TMPDIR": str(work),
            "XDG_CACHE_HOME": str(work / "xdg-cache"),
            "RINZU_CACHE_DIR": str(work / "cache"),
            "CLANG_MODULE_CACHE_PATH": str(work / "clang-cache"),
            "PYTHONPYCACHEPREFIX": str(work / "pycache"),
            "RINZU_PHASE3_HOME": str(home),
            "RINZU_TERMINAL_RESOURCE_ROOT": str(project),
        }
        if not args.sdk:
            for package in (project, fixture, project / "packages/desktop"):
                run([cli, "modules", "sync", "--offline"], package, env)
                lock = json.loads((package / "rinzu.modules.lock").read_text())
                sdk_pin = next(
                    item["source"]
                    for item in lock["packages"]
                    if item["name"] == "rinzu.macos"
                )
                if "path" in sdk_pin:
                    sdk_pin = {"path": str((package / sdk_pin["path"]).resolve())}
                if package == project:
                    product_pin = sdk_pin
                else:
                    assert sdk_pin == product_pin, (package, sdk_pin, product_pin)
        for package in (project, fixture):
            run([cli, "check", package], project, env)
        print("phase3 product and desktop fixture checks passed", flush=True)
        if args.check_only:
            return
        if not args.skip_unit:
            for package in (
                project / "packages/cell-mask",
                project / "packages/vt",
                project / "packages/desktop",
            ):
                cases = sum(
                    len(re.findall(r"(?m)^(?:async )?fn test_", source.read_text()))
                    for source in (package / "src").glob("*.rinzu")
                )
                stdout, stderr = run(
                    [cli, "test", package, "--unit", "--timeout-ms", "300000"],
                    project,
                    env,
                    # Each isolated case checks and compiles the desktop package.
                    timeout=max(3600, 600 + 300 * cases),
                )
                print(stdout, end="", flush=True)
            if args.unit_only:
                return
        product = work / "Rinzu Terminal.app"
        run([cli, "bundle", project, "--output", product], project, env)
        run([cli, "bundle-verify", product], project, env)
        print("phase3 signed product bundle verified", flush=True)
        acceptance(cli, work, project, fixture, env, product, args.mode, args.no_open)


if __name__ == "__main__":
    main()
