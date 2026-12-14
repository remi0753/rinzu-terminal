#!/bin/sh
set -eu

project_root=$(CDPATH= cd -P "$(dirname -- "$0")/.." && pwd)
engine=${RINZU_RZUI_BUILD_ENGINE:-jit}
case "$engine" in
jit) samples=rzui ;;
vm) samples=rzui-vm ;;
*)
	printf 'Unknown RZUI build engine: %s\n' "$engine" >&2; exit 1
	;;
esac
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
/bin/mkdir -p "$sdk/examples"
(
	cd "$project_root"
	/usr/bin/rsync -a --relative --exclude='.DS_Store' --exclude=.rinzu --exclude=build --exclude=rinzu.lock \
		--exclude=/packages/pty/tests --exclude=/tests/desktop-bridge/fixtures \
		--exclude=/examples/cell-ui/hello.c --exclude=/examples/cell-ui/hello.py \
		rinzu.toml rinzu.modules.lock macos-app.json assets/title.txt assets/shell-integration assets/terminfo \
		src examples/cell-ui packages/pty tests/desktop-bridge "$project/"

	# Keep the installed layout stable. Only public SDK files belong here.
	/usr/bin/rsync -a --exclude='.DS_Store' packages/cell-ui/rinzu.toml packages/cell-ui/include packages/cell-ui/src \
		commands/rzui/compat/tool.sh "$sdk/"
	if [ "$engine" = vm ]; then
		/bin/cp commands/rzui/compat/vm.sb "$sdk/"
	else
		/bin/cp commands/rzui/compat/parse.sb commands/rzui/compat/drawing.sb "$sdk/"
	fi
	/bin/mkdir "$project/assets/rzui-drawing"
	/usr/bin/rsync -a --exclude='.DS_Store' packages/rzui-drawing/rinzu.toml packages/rzui-drawing/src "$project/assets/rzui-drawing/"
	/bin/mkdir "$project/assets/rzui-runtime"
	/usr/bin/rsync -a --exclude='.DS_Store' packages/rzui-runtime/rinzu.toml packages/rzui-runtime/src "$project/assets/rzui-runtime/"
	/bin/mkdir "$sdk/starter"
	/usr/bin/rsync -a --exclude='.DS_Store' templates/cell-ui/rinzu.toml templates/cell-ui/src "$sdk/starter/"
	/bin/cp -R "examples/$samples" "$project/assets/rzui"
	/bin/cp examples/cell-ui/hello.c examples/cell-ui/hello.py "$sdk/examples/"
	/bin/sh scripts/build-cell-ui.sh "$sdk"
)

cd "$project"
# All example packages, including simulations, must resolve within Resources/app.
for manifest in examples/cell-ui/*/rinzu.toml; do
	/usr/bin/sed -i '' 's|"\.\./\.\./\.\./packages/cell-ui"|"../../../assets/cell-ui"|g' "$manifest"
	/usr/bin/grep -Fq '"../../../assets/cell-ui"' "$manifest" || {
		printf 'Missing bundled Cell UI dependency in %s\n' "$manifest" >&2
		exit 1
	}
done
# Reuse a locally synced, locked SDK when building offline.
if [ -d "$project_root/modules/store" ]; then
	/bin/cp -R "$project_root/modules" .
fi
"$rinzu_bin" modules sync --offline 2>/dev/null || "$rinzu_bin" modules sync
"$rinzu_bin" toolchain-bundle --output "$scratch/toolchain" --precompile-sdk rinzu.io --precompile-sdk rinzu.process
# Archive the toolchain so its executable permissions survive resource packing.
COPYFILE_DISABLE=1 /usr/bin/tar -czf "$project/assets/cell-ui/toolchain.tar.gz" -C "$scratch/toolchain" .
(
	cd "$scratch/toolchain"
	/usr/bin/find . -type f -exec /usr/bin/shasum -a 256 {} +
) >"$sdk/toolchain.sha256"

# Keep the signed hosts and their adjacent runtime files at stable paths.
# Declare the selected executables in the staging project's receipt.
# Examples and the trusted toolchain still use their own private archives.
commands="$scratch/commands"
/bin/mkdir "$commands"
if [ "$engine" = vm ]; then
	"$project_root/scripts/build-rzui-vm.sh" "$commands"
	hosts='["assets/cell-ui/rzui-tools/rzui","assets/cell-ui/rzui-tools/rzui-vm"]'
else
	"$project_root/scripts/build-rzui.sh" "$commands"
	hosts='["assets/cell-ui/rzui-tools/rzui","assets/cell-ui/rzui-tools/rinzu-script","assets/cell-ui/rzui-tools/rinzu-declarations"]'
fi
(
	cd "$commands"
	set -- rzui rzui.resources rzui.source-packages
	if [ "$engine" = vm ]; then
		set -- "$@" rzui-vm rzui-vm.resources rzui-vm.source-packages
	else
		set -- "$@" rinzu-declarations rinzu-script rinzu-script.resources
	fi
	/usr/bin/find "$@" -type f -exec /usr/bin/shasum -a 256 {} +
	/bin/mkdir "$sdk/rzui-tools"
	/bin/mv "$@" "$sdk/rzui-tools/"
) >"$sdk/rzui.sha256"
/usr/bin/plutil -insert executableResources -json "$hosts" macos-app.json
/usr/bin/plutil -convert json macos-app.json
for scene in hello table motion panel ripples flock fluid; do
	"$rinzu_bin" build "./examples/cell-ui/$scene" --output "$commands/$scene"
	COPYFILE_DISABLE=1 /usr/bin/tar -cf "$scratch/$scene.tar" -C "$commands" \
		"$scene" "$scene.resources" "$scene.source-packages"
	# Seal the expected files in the app, outside the per-session copy.
	(
		cd "$commands"
		/usr/bin/find "$scene" "$scene.resources" "$scene.source-packages" -type f \
			-exec /usr/bin/shasum -a 256 {} +
	) >"$scratch/$scene.sha256"
done
/bin/mv "$scratch"/*.tar "$scratch"/*.sha256 assets/cell-ui/examples/

"$rinzu_bin" bundle . --output "$output"
"$rinzu_bin" bundle-verify "$output"
