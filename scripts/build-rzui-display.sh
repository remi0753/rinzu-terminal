#!/bin/sh
# Compile the same display fixture once for all fresh app and HOME pairs.
set -eu
root=$(CDPATH= cd -P "$(dirname -- "$0")/.." && pwd)
output=${1:-"$root/build/rzui-display"}
mkdir -p "$(dirname -- "$output")"
work=$(/usr/bin/mktemp -d "${TMPDIR:-/tmp}/rzui-display.XXXXXXXX")
trap '/bin/rm -rf -- "$work"' EXIT
(
	cd "$root"
	/usr/bin/rsync -aR --exclude=.rinzu --exclude=build --exclude=rinzu.lock \
		rinzu.modules.lock modules src packages/pty tests/desktop-bridge "$work/"
	# Application entry points have to reside under src. Keep the exact
	# displayFps body and propagate failures through the process status.
	/usr/bin/sed '/^\[package\]/a\
entry = "src/benchmark.rinzu"
' rinzu.toml >"$work/rinzu.toml"
	/usr/bin/sed -e 's|"../support.rinzu"|"support.rinzu"|' -e 's|"../../src/|"|g' \
		-e '/^import rinzu.testing;$/d' -e '/^async fn main()/,$d' \
		tests/acceptance/cell-ui-fps.test.rinzu >"$work/src/benchmark.rinzu"
	cat >>"$work/src/benchmark.rinzu" <<'RINZU'
async fn main() nothrow {
    try {
        await displayFps();
    }
    catch [problem: Error, ...rest] {
        let failed = rinzu.process.setExitStatus(1);
        try {
            let diagnostic = rinzu.process.writeErrorLine(problem.message);
        }
        catch errors {}
    }
}
RINZU
	/usr/bin/sed 's|"../src/|"|g' tests/support.rinzu >"$work/src/support.rinzu"
)
rinzu build "$work" --output "$output"
