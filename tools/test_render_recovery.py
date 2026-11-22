"""Inject completion errors after real Metal completion in isolated test SDKs.

Run all repository formatters/checks first. Only the copied native test provider
is changed. Product SDK sources and release archives remain unchanged. Every
copied source, build, cache, bundle, resource report and log is removed on exit.
"""

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess

import test_desktop as runner


def inject(sdk):
    source = sdk / "native/src/macos.m"
    text = source.read_text()
    needle = "carrier->result = completed.status == MTLCommandBufferStatusCompleted ? 0 : RZ_GPU;"
    assert text.count(needle) == 1
    helper = """
static _Atomic unsigned rz_test_gpu_completions;
static _Bool rz_test_gpu_error(void) {
  const char *setting = getenv("RINZU_RENDER_GPU_FAILURES");
  if (!setting) return 0;
  unsigned failures = (unsigned)strtoul(setting, NULL, 10);
  if (!failures || failures > 3) return 0;
  return atomic_fetch_add_explicit(&rz_test_gpu_completions, 1, memory_order_relaxed) < failures;
}
"""
    assert text.count("enum {\n  RZ_OWNER") == 1
    text = text.replace("enum {\n  RZ_OWNER", helper + "\nenum {\n  RZ_OWNER", 1)
    text = text.replace(
        needle,
        needle + "\n          if (rz_test_gpu_error()) carrier->result = RZ_GPU;",
        1,
    )
    source.write_text(text)
    print(
        "test completion-provider SHA-256: "
        + hashlib.sha256(source.read_bytes()).hexdigest(),
        flush=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rinzu", type=Path, required=True)
    parser.add_argument(
        "--sdk",
        type=Path,
        help="override the installed public SDK with a local candidate",
    )
    args = parser.parse_args()
    cli = args.rinzu.resolve(strict=True)
    keeper = subprocess.Popen(["/usr/bin/caffeinate", "-di"])
    try:
        with runner.workspace() as work:
            project, _ = runner.stage(work, args.sdk or runner.installed_sdk())
            inject(work / "sdk")
            home = work / "home"
            home.mkdir()
            env = os.environ | {
                "HOME": str(home),
                "TMPDIR": str(work),
                "RINZU_CACHE_DIR": str(work / "cache"),
                "CLANG_MODULE_CACHE_PATH": str(work / "clang"),
            }
            fixture = project / "tests/render-recovery"
            for mode in ("jit", "aot"):
                if mode == "aot":
                    binary = work / "recovery"
                    runner.run(
                        [cli, "build", fixture, "--output", binary],
                        work,
                        env,
                        timeout=900,
                    )
                    artifacts = [
                        p for p in work.iterdir() if p.name.startswith("recovery")
                    ]
                    shutil.rmtree(project)
                    shutil.rmtree(work / "sdk")
                    shutil.rmtree(work / "cache", ignore_errors=True)
                    moved = work / "moved"
                    moved.mkdir()
                    for path in artifacts:
                        path.rename(moved / path.name)
                for failures in (1, 3):
                    report = work / f"{mode}-{failures}.jsonl"
                    settings = env | {
                        "RINZU_RENDER_GPU_FAILURES": str(failures),
                        "RINZU_RESOURCE_REPORT": str(report),
                    }
                    if mode == "jit":
                        command = [
                            cli,
                            "run",
                            fixture,
                            "--resource-report",
                            report,
                            "--resource-interval-ms",
                            "0",
                        ]
                    else:
                        settings.pop("RINZU_CACHE_DIR", None)
                        settings.pop("RINZU_TOOLCHAIN_ROOT", None)
                        command = [moved / "recovery"]
                    stdout, stderr = runner.run(command, work, settings, timeout=900)
                    assert (
                        f"RENDER-RECOVERY:{failures}:physical:bounded:content:timers=0"
                        in stdout
                    ), (stdout, stderr)
                    assert "RENDER-RECOVERY:resources=0" in stdout
                    runner.resources(report)
                    print(
                        f"PASS: {mode} {failures} real-completion errors, bounded pause, explicit resume, exact recovered pixels, zero resources",
                        flush=True,
                    )
    finally:
        keeper.terminate()
        keeper.wait(timeout=10)


if __name__ == "__main__":
    main()
