#!/bin/sh
set -eu

root=$(CDPATH= cd -P "$(dirname -- "$0")/.." && pwd)
out=${1:-"$root/build/commands"}
mkdir -p "$out"
out=$(CDPATH= cd -P "$out" && pwd)
work=$(/usr/bin/mktemp -d "${TMPDIR:-/tmp}/rzui-vm.XXXXXXXX")
trap '/bin/rm -rf -- "$work"' EXIT
(
	cd "$root"
	/usr/bin/rsync -aR --exclude=.rinzu --exclude=build --exclude=rinzu.lock --exclude=librzui.1.dylib \
		commands/rzui packages/rzui packages/rzui-vm packages/rzui-runtime packages/rzui-drawing packages/cell-ui "$work/"
)
# Make builds the public client first. Standalone and bundle builds still
# compile their own copy in the staged SDK.
if [ "$#" -ge 2 ]; then
	cp "$2" "$work/packages/cell-ui/librzui.1.dylib"
else
	"$root/scripts/build-cell-ui.sh" "$work/packages/cell-ui"
fi

# Building over an existing runtime can leave obsolete SDK libraries behind.
# Compile both tools first and install only their executables and runtime trees.
mkdir "$work/bin"
rinzu build "$work/commands/rzui/vm" --output "$work/bin/rzui-vm"
rinzu build "$work/commands/rzui" --output "$work/bin/rzui"
for tool in rzui-vm rzui; do
	for dir in "$tool.resources" "$tool.source-packages"; do
		if [ -e "$out/$dir" ] || [ -L "$out/$dir" ]; then
			mv "$out/$dir" "$work/"
		fi
		mv "$work/bin/$dir" "$out/"
	done
	mv "$work/bin/$tool" "$out/"
done
cp "$work/commands/rzui/compat/vm.sb" "$out/"
mkdir -p "$out/spec" "$out/skills/rzui-panel"
cp "$work/commands/rzui/skills/rzui-panel/SKILL.md" "$out/skills/rzui-panel/"
for topic in script canvas components events control.schema examples diagnostics; do
	cp "$work/commands/rzui/spec/$topic.json" "$out/spec/"
done
printf 'Installed rzui and rzui-vm in %s\n' "$out"
