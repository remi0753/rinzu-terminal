#!/bin/sh
# Prepare the same dependencies for JIT, the app and the display fixture.
set -eu
root=$(CDPATH= cd -P "$(dirname -- "$0")/.." && pwd)
app="$1/rinzu_terminal"
mkdir -p "$app"
cd "$root"
/usr/bin/rsync -aR --exclude=.DS_Store --exclude=.rinzu --exclude=build --exclude=rinzu.lock \
	--exclude=/packages/pty/tests --exclude=/tests/desktop-bridge/fixtures \
	rinzu.toml src packages/pty tests/desktop-bridge "$app/"

# The larger clipboard is available in the SDK source before its next release.
# Only use this exact revision. Never compile edits from another working tree.
sdk=${RINZU_MACOS_SDK:-"$root/../../rinzuModules/rinzu-macos"}
revision=f5b3f3adc832176ee7f6ef656785d269a9d24aee
if [ -d "$sdk" ] && git -C "$sdk" cat-file -e "$revision^{commit}" 2>/dev/null; then
	mkdir -p "$app/packages/macos"
	git -C "$sdk" archive --format=tar "$revision" rinzu.toml src native >"$1/macos.tar"
	/usr/bin/tar -xf "$1/macos.tar" -C "$app/packages/macos"
	/usr/bin/sed '/^"rinzu.macos" = /c\
"rinzu.macos" = { path = "packages/macos" }
' rinzu.toml >"$app/rinzu.toml"
	printf '%s\n' "$app"
	exit 0
fi

cp rinzu.modules.lock "$app/"

# Reuse an installed SDK even when the build uses a fresh compiler cache.
if [ -d modules/store ]; then
	/usr/bin/rsync -aR modules/store "$app/"
fi
(cd "$app" && rinzu modules sync) >&2
printf '%s\n' "$app"
