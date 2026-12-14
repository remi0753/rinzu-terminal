#!/bin/sh
set -eu

root=$(CDPATH= cd -P "$(dirname -- "$0")/.." && pwd)
source_root=${RINZU_SOURCE:-"$root/../../rinzu"}
source_root=$(CDPATH= cd -P "$source_root" && pwd)
out=${1:-"$root/build/commands"}
mkdir -p "$out"
out=$(CDPATH= cd -P "$out" && pwd)
# The editor protocol does not expose the declaration tree. Link the parser
# from the same local checkout as the compiler, only on the build machine.
work=$(/usr/bin/mktemp -d "${TMPDIR:-/tmp}/rinzu-syntax.XXXXXXXX")
trap '/bin/rm -rf -- "$work"' EXIT
cp -R "$root/commands/rzui/syntax/src" "$root/commands/rzui/syntax/Cargo.toml" "$source_root/Cargo.lock" "$work/"
ln -s "$source_root" "$work/rinzu"
cargo build --offline --release --manifest-path "$work/Cargo.toml" --target-dir "$work/target"
cp "$work/target/release/rinzu-declarations" "$out/"
/usr/bin/strip -x "$out/rinzu-declarations"
/usr/bin/codesign -s - -f "$out/rinzu-declarations"
mkdir -p "$work/commands" "$work/packages"
cp -R "$root/commands/rzui" "$work/commands/"
cp -R "$root/packages/rzui" "$root/packages/rzui-runtime" "$root/packages/rzui-drawing" "$root/packages/cell-ui" "$work/packages/"
/bin/sh "$root/scripts/build-cell-ui.sh" "$work/packages/cell-ui"
rinzu build "$work/commands/rzui" --output "$out/rzui"

# Publish a read-only script host. Only this build step needs the native
# compiler, including for the clock and the standard I/O bindings.
host="$work/rinzu-script"
package="$host.resources/jit-entry.resources"
mkdir -p "$package"
scene="$root/commands/rzui/scene"
cp -R "$scene/rinzu.toml" "$scene/src" "$scene/clock" "$package/"
# Check the pure drawing and scene modules once, in the entry's module
# graph. Only the native clock needs a separate SDK. Keep the same sources
# and wire format as the manager, including full Unicode text handling.
cp "$root/packages/rzui-drawing/src/"*.rinzu "$package/src/"
for module in scene protocol channel; do
	sed 's/^import rinzu_terminal\.rzui_drawing as draw;$/import "drawing.rinzu" as draw;/' \
		"$root/packages/rzui-runtime/src/$module.rinzu" >"$package/src/$module.rinzu"
done
cp "$(command -v rinzu)" "$host"
/usr/bin/strip -x "$host"
/usr/bin/codesign -s - -f "$host"
# Prepare with the exact executable that will load the compiled functions.
"$host" __script-host prepare "$host.resources"
test -s "$host.resources/jit-functions.bin" || {
	echo 'Rebuild Rinzu with support for precompiled script functions.' >&2
	exit 1
}
/bin/rm -rf -- "$out/rinzu-script.resources"
mv "$host" "$host.resources" "$out/"
