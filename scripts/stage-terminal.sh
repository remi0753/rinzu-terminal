#!/bin/sh
# Prepare the same dependencies for JIT, the app and the display fixture.
set -eu
root=$(CDPATH= cd -P "$(dirname -- "$0")/.." && pwd)
app="$1/rinzu_terminal"
cd "$root"

# Resolve the local dependency before moving the project to the scratch tree.
sdk_path=$(/usr/bin/sed -n 's/^"rinzu\.macos" *= *{ *path *= *"\([^"]*\)" *}$/\1/p' rinzu.toml)
if [ -z "$sdk_path" ]; then
	printf 'Expected a local path for rinzu.macos in %s/rinzu.toml\n' "$root" >&2
	exit 1
fi
sdk=${RINZU_MACOS_SDK:-"$sdk_path"}
if [ ! -f "$sdk/rinzu.toml" ] || [ ! -d "$sdk/src" ] || [ ! -d "$sdk/native" ]; then
	printf 'Local rinzu.macos SDK not found at %s (from %s)\n' "$sdk" "$root" >&2
	exit 1
fi

mkdir -p "$app/packages/macos"
/usr/bin/rsync -aR --exclude=.DS_Store --exclude=.rinzu --exclude=build --exclude=rinzu.lock \
	--exclude=/packages/pty/tests --exclude=/tests/desktop-bridge/fixtures \
	src packages/pty tests/desktop-bridge "$app/"
/usr/bin/rsync -a --exclude=.DS_Store --exclude=.rinzu --exclude=build --exclude=rinzu.lock \
	"$sdk/rinzu.toml" "$sdk/src" "$sdk/native" "$app/packages/macos/"
/usr/bin/sed '/^"rinzu\.macos" *=/c\
"rinzu.macos" = { path = "packages/macos" }
' rinzu.toml >"$app/rinzu.toml"
printf '%s\n' "$app"
