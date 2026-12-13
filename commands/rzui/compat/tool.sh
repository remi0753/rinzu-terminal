#!/bin/sh
set -eu

tool_dir=$(CDPATH= cd -P "$(dirname -- "$0")" && pwd)
case $tool_dir in
*/commands/rzui/compat)
	resource_root=$(CDPATH= cd -P "$tool_dir/../../.." && pwd)
	sdk_path=packages/cell-ui
	starter="$resource_root/templates/cell-ui"
	;;
*)
	resource_root=$(CDPATH= cd -P "$tool_dir/../.." && pwd)
	sdk_path=assets/cell-ui
	starter="$tool_dir/starter"
	;;
esac
sdk_dir="$resource_root/$sdk_path"
work=

fail() {
	printf '%s\n' "$*" >&2
	exit 1
}

cleanup() {
	if [ -n "$work" ]; then
		/bin/chmod -R u+rwX "$work" || :
		/bin/rm -rf -- "$work"
	fi
}

trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

copy_sdk() {
	/bin/mkdir -p "$1"
	/bin/cp -R "$sdk_dir/rinzu.toml" "$sdk_dir/include" "$sdk_dir/src" "$1/"
	if [ "$sdk_path" = packages/cell-ui ]; then
		# Build inside this invocation's staging directory, even in a read-only checkout.
		/bin/sh "$resource_root/scripts/build-cell-ui.sh" "$1"
	else
		[ -f "$sdk_dir/librzui.1.dylib" ] || fail "The Cell UI library is missing. Run this tool from a packaged Rinzu Terminal."
		/bin/cp "$sdk_dir/librzui.1.dylib" "$1/"
	fi
}

init_project() {
	case $1 in
	/*) target=$1 ;;
	*) target="$PWD/$1" ;;
	esac
	parent=$(dirname -- "$target")
	[ -d "$parent" ] || fail "The parent directory does not exist: $parent"
	if [ -e "$target" ] || [ -L "$target" ]; then
		fail "Choose a new project directory: $target"
	fi

	work=$(/usr/bin/mktemp -d "$parent/.rinzu-cell-ui.XXXXXXXX")
	/bin/mkdir "$work/src"
	/bin/cp "$starter/rinzu.toml" "$work/"
	/bin/cp "$starter/src/main.rinzu" "$work/src/"
	copy_sdk "$work/vendor/assets/cell-ui"
	/bin/chmod -R u+rwX "$work"

	/bin/mkdir -- "$target" || fail "Could not create a new project at $target"
	/bin/mv -- "$work/rinzu.toml" "$work/src" "$work/vendor" "$target/"
	printf 'Created %s. Edit src/main.rinzu in that directory.\n' "$target"
}

scratch_space() {
	if [ -z "$work" ]; then
		work=$(/usr/bin/mktemp -d "${TMPDIR:-/tmp}/rinzu-cell-ui.XXXXXXXX")
	fi
}

run_rinzu() {
	archive="$tool_dir/toolchain.tar.gz"
	if [ -f "$archive" ]; then
		scratch_space
		/bin/mkdir "$work/toolchain"
		/usr/bin/tar -xzf "$archive" -C "$work/toolchain"
		"$work/toolchain/bin/rinzu" "$@"
	else
		command -v rinzu >/dev/null || fail "Use a packaged Rinzu Terminal app or put the local Rinzu SDK build on PATH."
		rinzu "$@"
	fi
}

session_example() {
	# Only the broker owns this private directory, and removes it at shutdown.
	case ${RINZU_UI_SOCKET-} in
	/tmp/rinzu-ui.??????/attach) broker=${RINZU_UI_SOCKET%/*} ;;
	*) return 1 ;;
	esac
	[ -S "$RINZU_UI_SOCKET" ] && [ -O "$RINZU_UI_SOCKET" ] && [ -O "$broker" ] &&
		[ ! -L "$broker" ] && [ "$(/usr/bin/stat -f %Lp "$broker")" = 700 ] || return 1
	manifest="$tool_dir/examples/$1.sha256"
	[ -f "$manifest" ] || return 1
	slot="$broker/$1"
	# mkdir elects a single writer. A concurrent invocation can always run
	# its own private copy without waiting for a reader or a stale lock.
	if /bin/mkdir -m 700 "$slot" 2>/dev/null; then
		/usr/bin/tar -xf "$packed" -C "$slot" || return 1
		[ -x "$slot/$1" ] || return 1
		: >"$slot/.ready" || return 1
	elif [ ! -L "$slot" ] && [ -f "$slot/.ready" ] && [ -x "$slot/$1" ]; then
		# Do not execute an old or damaged copy after a bundle change.
		(
			cd -P "$slot" || exit 1
			[ -z "$(/usr/bin/find . ! -type d ! -type f -print -quit)" ] &&
				/usr/bin/shasum -a 256 -cs "$manifest"
		) || return 1
	else
		return 1
	fi
	exec "$slot/$1"
}

run_example() {
	case $1 in
	hello | table | motion | panel | ripples | flock | fluid) ;;
	*) fail "Usage: cell-ui example <hello|table|motion|panel|ripples|flock|fluid>" ;;
	esac
	# A packaged scene needs only its own executable and runtime sidecars.
	packed="$tool_dir/examples/$1.tar"
	if [ -f "$packed" ]; then
		# AOT writes its evidence report to stderr unless given a destination.
		# Both the session copy and the one-shot extraction inherit this.
		export RINZU_EVIDENCE_OUTPUT="${RINZU_EVIDENCE_OUTPUT-/dev/null}"
		session_example "$1" || :
		scratch_space
		/usr/bin/tar -xf "$packed" -C "$work"
		"$work/$1"
		return
	fi
	# The source checkout can still run directly with a local compiler.
	scratch_space
	example="$work/examples/cell-ui/$1"
	/bin/mkdir -p "$work/examples/cell-ui"
	/bin/cp -R "$resource_root/examples/cell-ui/$1" "$example"
	case $1 in
	flock | fluid) /bin/cp -R "$resource_root/examples/cell-ui/simulations" "$work/examples/cell-ui/" ;;
	esac
	copy_sdk "$work/$sdk_path"
	/bin/chmod -R u+rwX "$work"
	run_rinzu run "$example" --progress=never
}

case ${1-} in
example)
	[ "$#" -eq 2 ] || fail "Usage: cell-ui example <hello|table|motion|panel|ripples|flock|fluid>"
	run_example "$2"
	;;
init)
	[ "$#" -eq 2 ] && [ -n "$2" ] || fail "Usage: cell-ui init <new-directory>"
	init_project "$2"
	;;
run)
	shift
	run_rinzu run --progress=never "$@"
	;;
*)
	fail "Usage: cell-ui {example <hello|table|motion|panel|ripples|flock|fluid>|init <new-directory>|run [project] [-- args...]}"
	;;
esac
