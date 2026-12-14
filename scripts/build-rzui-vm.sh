#!/bin/sh
set -eu

root=$(CDPATH= cd -P "$(dirname -- "$0")/.." && pwd)
out=${1:-"$root/build/commands"}
mkdir -p "$out"
out=$(CDPATH= cd -P "$out" && pwd)
work=$(/usr/bin/mktemp -d "${TMPDIR:-/tmp}/rzui-vm.XXXXXXXX")
trap '/bin/rm -rf -- "$work"' EXIT
mkdir -p "$work/commands" "$work/packages"
cp -R "$root/commands/rzui" "$work/commands/"
cp -R "$root/packages/rzui" "$root/packages/rzui-vm" "$root/packages/rzui-runtime" "$root/packages/rzui-drawing" "$root/packages/cell-ui" "$work/packages/"
cp "$work/commands/rzui/compat/vm.sb" "$out/"
mkdir -p "$out/spec" "$out/skills/rzui-panel"
cp "$work/commands/rzui/skills/rzui-panel/SKILL.md" "$out/skills/rzui-panel/"
for topic in script canvas components events control.schema examples diagnostics; do
	cp "$work/commands/rzui/spec/$topic.json" "$out/spec/"
done
"$root/scripts/build-cell-ui.sh" "$work/packages/cell-ui"
rinzu build "$work/commands/rzui/vm" --output "$out/rzui-vm"
rinzu build "$work/commands/rzui" --output "$out/rzui"
