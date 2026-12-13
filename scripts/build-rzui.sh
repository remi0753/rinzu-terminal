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
cargo build --offline --manifest-path "$work/Cargo.toml" --target-dir "$work/target"
cp "$work/target/debug/rinzu-declarations" "$out/"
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
cp -R "$root/commands/rzui/scene/rinzu.toml" "$root/commands/rzui/scene/src" "$package/"
for sdk in rzui-runtime rzui-drawing; do
	mkdir "$package/$sdk"
	cp -R "$root/packages/$sdk/rinzu.toml" "$root/packages/$sdk/src" "$package/$sdk/"
done
rinzu __script-host prepare "$host.resources"
cp "$(command -v rinzu)" "$host"
/usr/bin/strip -x "$host"
/usr/bin/codesign -s - -f "$host"
/bin/rm -rf -- "$out/rinzu-script.resources"
mv "$host" "$host.resources" "$out/"
