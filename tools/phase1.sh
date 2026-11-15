#!/bin/sh
set -eu

project=$(CDPATH='' cd "$(dirname "$0")/.." && pwd)
rinzu=$(command -v "${1:-rinzu}")
test "$("$rinzu" --version)" = "rinzu 0.4.0"
test "$(uname -s)" = Darwin
work=$(mktemp -d "${TMPDIR:-/tmp}/rinzu-phase1.XXXXXXXX")
trap 'rm -rf -- "$work" && test ! -e "$work"' EXIT
export RINZU_CACHE_DIR="$work/cache"
export TMPDIR="$work"

native="$project/packages/pty/native"
fixture="$project/packages/pty/tests/pty_test.c"
resources=$("$rinzu" doctor | sed -n 's/^toolchain resources: //p')
test -f "$resources/include/rinzu/native_completion.h"
"$rinzu" fmt "$project/packages/pty/src" "$project/probes/pty/src" --check
xcrun clang-format --dry-run --Werror "$native"/*.c "$native"/*.h "$fixture"
xcrun clang -Wall -Wextra -Werror -I "$resources/include" \
  "$fixture" "$native/pty_spawn.c" -o "$work/pty-test"

mkdir -p "$work/project/packages" "$work/project/probes" "$work/home/sub"
cp -R "$project/packages/pty" "$work/project/packages/"
cp -R "$project/probes/pty" "$work/project/probes/"
python3 - "$rinzu" "$work" <<'PY'
from pathlib import Path
import subprocess
import sys

rinzu, working_directory = sys.argv[1:]
work = Path(working_directory).resolve()
probe = work / "project/probes/pty"
home = work / "home"
subprocess.run([work / "pty-test"], check=True, timeout=30)
subprocess.run([rinzu, "check", probe], check=True, timeout=90)

def run_probe(command):
    result = subprocess.run(command, capture_output=True, text=True, timeout=90)
    if result.returncode:
        print(result.stdout, end="")
        print(result.stderr, end="", file=sys.stderr)
        result.check_returncode()
    return [line for line in result.stdout.splitlines() if line.startswith("phase1 ")]


jit = run_probe([rinzu, "run", probe, "--", home])
executable = work / "pty-aot"
subprocess.run([rinzu, "build", probe, "--output", executable], check=True, timeout=120)
aot = run_probe([executable, home])
if len(jit) != 4 or jit != aot:
    raise SystemExit(f"PTY JIT/AOT acceptance results differ: {jit!r} / {aot!r}")
print("\n".join(jit))
print("phase1 JIT/AOT acceptance results match")
PY
