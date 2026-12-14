#!/bin/sh
set -eu

root=$(CDPATH= cd -P "$(dirname -- "$0")/.." && pwd)
out=${1:-"$root/build/vm"}
mkdir -p "$out"
out=$(CDPATH= cd -P "$out" && pwd)
work=$(/usr/bin/mktemp -d "${TMPDIR:-/tmp}/rzui-vm.XXXXXXXX")
trap '/bin/rm -rf -- "$work"' EXIT
mkdir -p "$work/commands" "$work/packages"
cp -R "$root/commands/rzui" "$work/commands/"
cp -R "$root/packages/rzui" "$root/packages/rzui-vm" "$root/packages/rzui-runtime" "$root/packages/rzui-drawing" "$root/packages/cell-ui" "$work/packages/"
cp "$work/commands/rzui/vm/engine.rinzu" "$work/commands/rzui/src/"
"$root/scripts/build-cell-ui.sh" "$work/packages/cell-ui"
rinzu build "$work/commands/rzui/vm" --output "$out/rzui-vm"
rinzu build "$work/commands/rzui" --output "$out/rzui"
