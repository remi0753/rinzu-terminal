#!/bin/sh
set -eu

root=$(CDPATH= cd -P "$(dirname -- "$0")/.." && pwd)
sdk="$root/packages/cell-ui"
pty="$root/packages/pty/native"
out=${1:-"$sdk"}

# The SDK manifest resolves the client next to rinzu.toml. A staged SDK can
# be built without putting a binary in the source tree.
/usr/bin/xcrun --sdk macosx clang -arch arm64 -mmacosx-version-min=14.0 \
	-std=c11 -D_DARWIN_C_SOURCE -O2 -Wall -Wextra -Werror -fvisibility=hidden -dynamiclib \
	-install_name @rpath/librzui.1.dylib -current_version 1.4.0 -compatibility_version 1.0.0 \
	-I"$sdk/include" -I"$pty" "$sdk/native/rzui.c" "$pty/cell_ui_socket.c" "$pty/discovery.c" -o "$out/librzui.1.dylib"
