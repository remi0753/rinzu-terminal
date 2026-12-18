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

# Use released APIs by default and only stage known, immutable SDK revisions.
# The earlier clipboard-only revision still works without zlib support.
sdk=${RINZU_MACOS_SDK:-"$root/../../rinzuModules/rinzu-macos"}
pasteboard=6d76c27a5a4620d274c66a6f301fe2aad2c836b9
compression=6eb918480ce2c5c09495d5568513e28f96bdbec5
clipboard=f5b3f3adc832176ee7f6ef656785d269a9d24aee
for revision in "$pasteboard" "$compression" "$clipboard"; do
	if [ ! -d "$sdk" ] || ! git -C "$sdk" cat-file -e "$revision^{commit}" 2>/dev/null; then
		continue
	fi
	if [ "$revision" = "$pasteboard" ]; then
		cp scripts/pasteboard.rinzu "$app/src/desktop/pasteboard.rinzu"
	fi
	if [ "$revision" = "$compression" ] || [ "$revision" = "$pasteboard" ]; then
		cp scripts/compression.rinzu "$app/src/desktop/compression.rinzu"
	fi
	mkdir -p "$app/packages/macos"
	git -C "$sdk" archive --format=tar "$revision" rinzu.toml src native >"$1/macos.tar"
	/usr/bin/tar -xf "$1/macos.tar" -C "$app/packages/macos"
	/usr/bin/sed '/^"rinzu.macos" = /c\
"rinzu.macos" = { path = "packages/macos" }
' rinzu.toml >"$app/rinzu.toml"
	printf '%s\n' "$app"
	exit 0
done

cp rinzu.modules.lock "$app/"

# Reuse an installed SDK even when the build uses a fresh compiler cache.
if [ -d modules/store ]; then
	/usr/bin/rsync -aR modules/store "$app/"
fi
(cd "$app" && rinzu modules sync) >&2
printf '%s\n' "$app"
