#!/bin/sh
# Prepare the same locked dependencies for the app and display fixture.
set -eu
root=$(CDPATH= cd -P "$(dirname -- "$0")/.." && pwd)
app="$1/rinzu_terminal"
mkdir -p "$app"
cd "$root"
/usr/bin/rsync -aR --exclude=.DS_Store --exclude=.rinzu --exclude=build --exclude=rinzu.lock \
	--exclude=/packages/pty/tests --exclude=/tests/desktop-bridge/fixtures \
	rinzu.toml rinzu.modules.lock src packages/pty tests/desktop-bridge "$app/"
# Reuse an installed SDK even when the build uses a fresh compiler cache.
if [ -d modules/store ]; then
	/usr/bin/rsync -aR modules/store "$app/"
fi
(cd "$app" && rinzu modules sync) >&2
printf '%s\n' "$app"
