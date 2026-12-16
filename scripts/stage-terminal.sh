#!/bin/sh
# Mirror the relative path dependencies for both the app and display fixture.
set -eu
root=$(CDPATH= cd -P "$(dirname -- "$0")/.." && pwd)
app="$1/rinzuApp/rinzu_terminal"
sdk="$1/rinzuModules/rinzu-macos"
mkdir -p "$app" "$sdk"
cd "$root"
/usr/bin/rsync -aR --exclude=.DS_Store --exclude=.rinzu --exclude=build --exclude=rinzu.lock \
	--exclude=/packages/pty/tests --exclude=/tests/desktop-bridge/fixtures \
	rinzu.toml rinzu.modules.lock src packages/pty tests/desktop-bridge "$app/"
cd ../../rinzuModules/rinzu-macos
/usr/bin/rsync -aR --exclude=.DS_Store rinzu.toml src native "$sdk/"
printf '%s\n' "$app"
