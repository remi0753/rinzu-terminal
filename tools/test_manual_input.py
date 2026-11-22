"""Open one isolated signed application for human Japanese IME and AX checks.

Run repository-wide formatting and format checks first. The fixture restores
its selected input source during teardown. Closing, interrupting or timing out
removes all copied inputs, bundles, caches and reports. A completion marker does
not replace the user's observations of candidate placement or spoken output.
"""

import argparse
import os
from pathlib import Path
import shutil

import test_desktop as runner


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rinzu", type=Path, required=True)
    parser.add_argument("--sdk", type=Path)
    args = parser.parse_args()
    with runner.workspace() as work:
        project, fixture = runner.stage(work, args.sdk)
        home = work / "home"
        (home / "sub").mkdir(parents=True)
        env = os.environ | {
            "HOME": str(home),
            "TMPDIR": str(work),
            "RINZU_CACHE_DIR": str(work / "cache"),
            "CLANG_MODULE_CACHE_PATH": str(work / "clang"),
            "XDG_CACHE_HOME": str(work / "xdg"),
            "RINZU_PHASE3_HOME": str(home),
            "RINZU_PHASE3_MODE": "close",
            "RINZU_PHASE5_REAL_IME": "manual",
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
        report = work / "resources.jsonl"
        settings = env | {
            "RINZU_RESOURCE_REPORT": str(report),
            "RINZU_TERMINAL_RESOURCE_ROOT": str(work / "absent"),
        }
        settings.pop("RINZU_TOOLCHAIN_ROOT", None)
        settings.pop("RINZU_CACHE_DIR", None)
        print(
            "Follow the window title: type ka and Escape; wait for the title to "
            "change; type nihon, Space and Return. Inspect candidate placement. "
            "Then check VoiceOver and Full Keyboard Access, turn VoiceOver off, "
            "press Control-U, type done and Return. The IME checks allow 30 "
            "minutes in total; accessibility checks allow another 30 minutes.",
            flush=True,
        )
        output, errors = runner.run(
            [bundle / "Contents/MacOS/rinzu_terminal_desktop_acceptance"],
            work,
            settings,
            timeout=3700,
        )
        print(output, errors, flush=True)
        runner.marker(output)
        runner.resources(report)
        assert "PH5:IME-CANCEL-PASS" in output and "PH5:IME-PASS:" in output
        print("Completed manual fixture; record human observations separately.")


if __name__ == "__main__":
    main()
