#!/bin/sh
# Compile the same display fixture once for all fresh app and HOME pairs.
set -eu
root=$(CDPATH= cd -P "$(dirname -- "$0")/.." && pwd)
output=${1:-"$root/build/rzui-display"}
if [ "$#" -gt 2 ]; then
	printf 'Usage: build-rzui-display.sh [output [source.app]]\n' >&2
	exit 1
fi
if [ "$#" -eq 2 ]; then
	case $output in
	*.app) ;;
	*)
		printf 'Use a new .app for the display fixture\n' >&2
		exit 1
		;;
	esac
	if [ -e "$output" ] || [ -L "$output" ]; then
		printf 'Output must not exist\n' >&2
		exit 1
	fi
	rinzu bundle-verify "$2"
fi
mkdir -p "$(dirname -- "$output")"
scratch=$(/usr/bin/mktemp -d "${TMPDIR:-/tmp}/rzui-display.XXXXXXXX")
trap '/bin/rm -rf -- "$scratch"' EXIT
work=$(/bin/sh "$root/scripts/stage-terminal.sh" "$scratch")
(
	cd "$root"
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
if [ "$#" -eq 2 ]; then
	# Build the same display fixture as the main executable. Reuse all
	# previously signed assets so neither CLI nor worker has to be rebuilt.
	source_app="$2/Contents/Resources/app"
	/usr/bin/rsync -a "$source_app/" "$work/"
	printf 'displayFps 1\n' >"$work/assets/rzui-display-test.txt"
	MACOSX_DEPLOYMENT_TARGET=$(/usr/bin/plutil -extract minimumSystemVersion raw -o - "$work/macos-app.json")
	export MACOSX_DEPLOYMENT_TARGET
	rinzu bundle "$work" --output "$output"
	rinzu bundle-verify "$output"
	/usr/bin/cmp "$source_app/assets/cell-ui/rzui.sha256" "$output/Contents/Resources/app/assets/cell-ui/rzui.sha256"
else
	rinzu build "$work" --output "$output"
fi
