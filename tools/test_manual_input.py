"""Open an isolated signed application for human input and accessibility checks.

Run repository-wide formatting and format checks first. The fixture restores
its selected input source during teardown. Closing, interrupting or timing out
removes all copied inputs, bundles, caches and reports. A completion marker does
not replace the user's observations of candidate placement or spoken output.
"""

import argparse
import os
from pathlib import Path
import shutil
import signal
import subprocess
import time

import test_desktop as runner


def interactive_run(executable, work, settings):
    stdout = work / "manual.stdout"
    stderr = work / "manual.stderr"
    with stdout.open("w") as output, stderr.open("w") as errors:
        process = subprocess.Popen(
            [executable],
            cwd=work,
            env=settings,
            stdout=output,
            stderr=errors,
            start_new_session=True,
        )
        try:
            deadline = time.monotonic() + 3700
            with stdout.open() as progress:
                while process.poll() is None:
                    print(progress.read(), end="", flush=True)
                    if time.monotonic() >= deadline:
                        raise TimeoutError("manual acceptance did not finish")
                    time.sleep(0.2)
                print(progress.read(), end="", flush=True)
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
    if process.returncode != 0:
        raise RuntimeError(stderr.read_text())
    return stdout.read_text()


def interrupt(signum, frame):
    raise KeyboardInterrupt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rinzu", type=Path, required=True)
    parser.add_argument("--sdk", type=Path)
    parser.add_argument(
        "--section",
        choices=("all", "ime", "keyboard", "accessibility", "fka"),
        default="all",
    )
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, interrupt)
    with runner.workspace() as work:
        project, fixture = runner.stage(work, args.sdk)
        shutil.copyfile(
            fixture / "fixtures/manual-input.rinzu", fixture / "src/main.rinzu"
        )
        home = work / "home"
        (home / "sub").mkdir(parents=True)
        env = os.environ | {
            "HOME": str(home),
            "TMPDIR": str(work),
            "RINZU_CACHE_DIR": str(work / "cache"),
            "CLANG_MODULE_CACHE_PATH": str(work / "clang"),
            "XDG_CACHE_HOME": str(work / "xdg"),
            "RINZU_PHASE3_HOME": str(home),
            "RINZU_MANUAL_SECTION": args.section,
        }
        bundle = work / "Rinzu Manual Input.app"
        runner.run(
            [args.rinzu, "bundle", fixture, "--output", bundle],
            project,
            env,
            timeout=1200,
        )
        runner.run([args.rinzu, "bundle-verify", bundle], project, env)
        shutil.rmtree(project)
        shutil.rmtree(work / "cache")
        shutil.rmtree(work / "sdk", ignore_errors=True)
        report = work / "resources.jsonl"
        settings = env | {
            "RINZU_RESOURCE_REPORT": str(report),
            "RINZU_TERMINAL_RESOURCE_ROOT": str(work / "absent"),
        }
        settings.pop("RINZU_TOOLCHAIN_ROOT", None)
        settings.pop("RINZU_CACHE_DIR", None)
        print(
            "Follow the numbered window titles. The test allows one hour. "
            "See docs/text-input.md for the physical keys and accessibility steps.",
            flush=True,
        )
        output = interactive_run(
            bundle / "Contents/MacOS/rinzu_terminal_desktop_acceptance",
            work,
            settings,
        )
        runner.marker(output)
        runner.resources(report)
        sections = {
            "ime": ("IME-CANCEL", "IME"),
            "keyboard": ("US", "EMOJI", "HEX"),
            "accessibility": ("SHEET-RECOVERY",),
        }
        stages = (
            tuple(stage for group in sections.values() for stage in group)
            if args.section == "all"
            else sections["accessibility" if args.section == "fka" else args.section]
        )
        lines = set(output.splitlines())
        failed = [stage for stage in stages if f"PH5:{stage}-PASS" not in lines]
        if failed:
            raise RuntimeError("Manual checks failed: " + ", ".join(failed))
        print(
            "Completed PTY and resource checks. Record human observations separately."
        )


if __name__ == "__main__":
    main()
