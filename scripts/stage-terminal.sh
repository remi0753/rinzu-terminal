#!/bin/sh
# Prepare the same dependencies for JIT, the app and the display fixture.
set -eu
root=$(CDPATH= cd -P "$(dirname -- "$0")/.." && pwd)
app="$1/rinzu_terminal"
mkdir -p "$app"
cd "$root"

/usr/bin/rsync -aR --exclude=.DS_Store --exclude=.rinzu --exclude=build --exclude=rinzu.lock \
	--exclude=/packages/pty/tests --exclude=/tests/desktop-bridge/fixtures \
	src packages/pty tests/desktop-bridge "$app/"

sdk=${RINZU_MACOS_SDK:-}
if [ -z "$sdk" ]; then
	cp rinzu.toml rinzu.modules.lock "$app/"
	# Reuse installed archives even when Make uses a separate compiler cache.
	if [ -d modules/store ]; then
		/usr/bin/rsync -aR modules/store "$app/"
	fi
	(cd "$app" && rinzu modules sync) >&2
else
	# Keep the local path and uncommitted SDK changes in the temporary project.
	if [ ! -f "$sdk/rinzu.toml" ] || [ ! -d "$sdk/src" ] || [ ! -d "$sdk/native" ]; then
		printf 'Local rinzu.macos SDK not found at %s (from %s)\n' "$sdk" "$root" >&2
		exit 1
	fi
	mkdir -p "$app/packages/macos"
	/usr/bin/rsync -a --exclude=.DS_Store --exclude=.rinzu --exclude=build --exclude=rinzu.lock \
		"$sdk/rinzu.toml" "$sdk/src" "$sdk/native" "$app/packages/macos/"
	/usr/bin/sed '/^"rinzu\.macos" *=/c\
"rinzu.macos" = { path = "packages/macos" }
' rinzu.toml >"$app/rinzu.toml"
fi
printf '%s\n' "$app"
