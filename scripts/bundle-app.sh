#!/bin/sh
set -eu

project_root=$(CDPATH= cd -P "$(dirname -- "$0")/.." && pwd)
if [ "$#" -ne 1 ]; then
	printf '%s\n' 'Usage: bundle-app.sh <output.app>' >&2
	exit 1
fi
case $1 in
/*) output=$1 ;;
*) output="$PWD/$1" ;;
esac
if [ -e "$output" ] || [ -L "$output" ]; then
	printf 'Choose a new app bundle path: %s\n' "$output" >&2
	exit 1
fi

rinzu_bin=$(command -v rinzu) || {
	printf '%s\n' 'Put the local Rinzu build with rinzu.unicode on PATH.' >&2
	exit 1
}
case $rinzu_bin in
/*) ;;
*) rinzu_bin="$PWD/$rinzu_bin" ;;
esac

scratch=$(/usr/bin/mktemp -d "${TMPDIR:-/tmp}/rinzu-bundle.XXXXXXXX")
trap '/bin/rm -rf -- "$scratch"' EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
project="$scratch/rinzu_terminal"
sdk="$project/assets/cell-ui"
/bin/mkdir -p "$sdk/examples" "$sdk/include" "$sdk/rzui-tools" "$project/assets/rzui"
(
	cd "$project_root"
	/usr/bin/rsync -a --relative --exclude='.DS_Store' --exclude=.rinzu --exclude=build --exclude=rinzu.lock \
		--exclude=/packages/pty/tests --exclude=/tests/desktop-bridge/fixtures \
		rinzu.toml rinzu.modules.lock macos-app.json assets/title.txt assets/shell-integration assets/terminfo \
		src packages/pty tests/desktop-bridge "$project/"
	# Build the native clients in the checkout layout, outside the resource tree.
	/usr/bin/rsync -aR --exclude=.rinzu --exclude=build --exclude=rinzu.lock \
		examples/cell-ui packages/cell-ui packages/rzui-drawing "$project/"
	/bin/cp commands/rzui/compat/tool.sh "$sdk/"
	/bin/cp packages/cell-ui/include/rzui.h "$sdk/include/"
	/bin/cp examples/rzui-vm/*.rzui "$project/assets/rzui/"
	/bin/sh scripts/build-cell-ui.sh "$project/packages/cell-ui"
	/bin/cp "$project/packages/cell-ui/librzui.1.dylib" "$sdk/"
)

cd "$project"
# Reuse a locally synced, locked SDK when building offline.
if [ -d "$project_root/modules/store" ]; then
	/bin/cp -R "$project_root/modules" .
fi
"$rinzu_bin" modules sync --offline 2>/dev/null || "$rinzu_bin" modules sync
commands="$scratch/commands"
"$project_root/scripts/build-rzui-vm.sh" "$commands"
(
	cd "$commands"
	set -- rzui rzui.resources rzui.source-packages rzui-vm rzui-vm.resources rzui-vm.source-packages vm.sb spec skills
	/bin/mv "$@" "$sdk/rzui-tools/"
	cd "$sdk/rzui-tools"
	/usr/bin/find "$@" -type f -exec /usr/bin/shasum -a 256 {} +
) >"$sdk/rzui.sha256"

for scene in hello table motion panel ripples flock fluid; do
	"$rinzu_bin" build "./examples/cell-ui/$scene" --output "$commands/$scene"
	COPYFILE_DISABLE=1 /usr/bin/tar -cf "$scratch/$scene.tar" -C "$commands" \
		"$scene" "$scene.resources" "$scene.source-packages"
	# Seal the expected files in the app, outside the per-session copy.
	(
		cd "$commands"
		/usr/bin/find "$scene" "$scene.resources" "$scene.source-packages" -type f \
			-exec /usr/bin/shasum -a 256 {} +
	) >"$sdk/examples/$scene.sha256"
	/usr/bin/openssl dgst -sha256 -r "$scratch/$scene.tar" | /usr/bin/cut -d ' ' -f1 >"$sdk/examples/$scene.tar.sha256"
	/bin/mv "$scratch/$scene.tar" "$sdk/examples/"
done

"$rinzu_bin" bundle . --output "$output"
"$rinzu_bin" bundle-verify "$output"
