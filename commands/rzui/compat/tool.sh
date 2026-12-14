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

copy_drawing() {
	/bin/mkdir -p "$1/rzui-drawing"
	/bin/cp -R "$sdk_dir/../rzui-drawing/rinzu.toml" "$sdk_dir/../rzui-drawing/src" "$1/rzui-drawing/"
}

copy_sdk() {
	copy_drawing "${1%/*}"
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

session_directory() {
	case ${RINZU_UI_SOCKET-} in
	/tmp/rinzu-ui.??????/attach) broker=${RINZU_UI_SOCKET%/*} ;;
	*) return 1 ;;
	esac
	[ -S "$RINZU_UI_SOCKET" ] && [ -O "$RINZU_UI_SOCKET" ] && [ -O "$broker" ] &&
		[ ! -L "$broker" ] && [ "$(/usr/bin/stat -f %Lp "$broker")" = 700 ]
}

verified_tree() (
	[ -d "$1" ] && [ ! -L "$1" ] && [ -O "$1" ] && [ -f "$2" ] || exit 1
	cd -P "$1" || exit 1
	special=$(/usr/bin/find . ! -type d ! -type f -print -quit) || exit 1
	[ -z "$special" ] && [ "$(/usr/bin/find . -type f | /usr/bin/wc -l)" -eq "$(/usr/bin/wc -l <"$2")" ] || exit 1
	if [ "$2" = "$tool_dir/rzui.sha256" ] && [ -x /usr/bin/openssl ]; then
		# Batch the system SHA-256 implementation on the shell startup path.
		# Compare the complete sorted (digest, relative path) pairs. Never
		# open filenames supplied by the manifest or execute staged tools.
		export LC_ALL=C
		hashes=$(/usr/bin/find . -type f -exec /usr/bin/openssl dgst -sha256 -r {} +) || exit 1
		actual=$(printf '%s\n' "$hashes" | /usr/bin/sed 's/ \*\.\//  /' | /usr/bin/sort) || exit 1
		expected=$(/usr/bin/sort "$2") || exit 1
		[ -n "$expected" ] && [ "$actual" = "$expected" ]
	else
		/usr/bin/shasum -a 256 -cs "$2"
	fi
)

# Called once by the workspace, before publishing the command on PATH.
install_rzui() {
	RINZU_UI_SOCKET=$1
	session_directory || fail "Invalid RZUI session directory"
	slot="$broker/bin"
	/bin/mkdir -m 700 "$slot"
	/usr/bin/tar -xf "$tool_dir/rzui.tar" -C "$slot"
	[ -x "$slot/rzui" ] && [ -x "$slot/rinzu-script" ] && [ -x "$slot/rinzu-declarations" ] &&
		verified_tree "$slot" "$tool_dir/rzui.sha256" || fail "Invalid bundled rzui"
}

# Each invocation gets a fresh project. Verify the toolchain independently
# of compiled programs, even on a hit in the application cache.
stage_rzui() {
	project=$1
	[ "$project" -ef . ] && [ ! -L "$project" ] && [ -O . ] && [ "$(/usr/bin/stat -f %Lp .)" = 700 ] ||
		fail "Expected a private build directory"
	/bin/mkdir src
	copy_sdk "$project/cell-ui"
	if [ "$sdk_path" = packages/cell-ui ]; then
		binary=$(command -v rinzu) || fail "Put the local Rinzu build on PATH"
		printf '%s' "$binary" >compiler
		printf local >mode
		return
	fi
	archive="$tool_dir/toolchain.tar.gz"
	seal="$tool_dir/toolchain.sha256"
	slot="$project/toolchain"
	mode=private
	if session_directory && [ "${RINZU_RZUI_FRESH-}" != 1 ]; then
		shared="$broker/toolchain"
		if /bin/mkdir -m 700 "$shared" 2>/dev/null; then
			slot=$shared
			mode=first
		elif [ -f "$broker/toolchain.ready" ] && [ -x "$shared/bin/rinzu" ] &&
			verified_tree "$shared" "$seal" 2>/dev/null; then
			slot=$shared
			mode=verified
		fi
	fi
	if [ "$mode" != verified ]; then
		if [ "$mode" = private ]; then /bin/mkdir -m 700 "$slot"; fi
		/usr/bin/tar -xzf "$archive" -C "$slot"
		[ -x "$slot/bin/rinzu" ] && verified_tree "$slot" "$seal" || fail "Invalid bundled toolchain"
		if [ "$mode" = first ]; then : >"$broker/toolchain.ready"; fi
	fi
	slot=$(cd -P "$slot" && pwd)
	printf '%s' "$slot/bin/rinzu" >compiler
	printf '%s' "$mode" >mode
}

# Publish only the three relocatable outputs. Do not reuse an unsealed
# directory, a local compiler build, a different profile, or a partial write.
cache_rzui() {
	[ -O . ] && [ "$(/usr/bin/stat -f %Lp .)" = 700 ] || exit 1
	if [ "$sdk_path" = packages/cell-ui ] || [ "${RINZU_RZUI_FRESH-}" = 1 ] || ! session_directory; then
		return 0
	fi
	# Include the complete staged source graph, selected ABI and build policy.
	# All inputs have fixed names relative to the project.
	if [ "$1" = lookup ]; then
		(
			export LC_ALL=C
			printf '%s\n' "$2" "$(/usr/bin/uname -m)"
			/bin/cat "$tool_dir/toolchain.sha256" "$tool_dir/rzui.sha256"
			/usr/bin/find src rinzu.toml cell-ui rzui-drawing -type f -print | /usr/bin/sort | /usr/bin/xargs /usr/bin/shasum -a 256
		) >inputs
		/usr/bin/shasum -a 256 inputs | /usr/bin/cut -c1-64 >key
	fi
	key=$(/bin/cat key)
	case $key in *[!a-f0-9]* | '') exit 1 ;; esac
	slot="$broker/$2-$key"
	if [ "$1" = lookup ]; then
		if [ -f "$slot.sha256" ] && [ ! -L "$slot.sha256" ] && [ -x "$slot/scene" ] &&
			verified_tree "$slot" "$slot.sha256" 2>/dev/null; then
			printf '%s' "$(cd -P "$slot" && pwd)/scene" >cached
		fi
		return 0
	fi
	[ "$(/usr/bin/find "$broker" -name '*.sha256' | /usr/bin/wc -l)" -lt 16 ] || return 0
	/bin/mkdir -m 700 "$slot" 2>/dev/null || return 0
	/bin/cp -R scene scene.resources scene.source-packages "$slot/"
	(
		cd "$slot"
		/usr/bin/find . -type f -exec /usr/bin/shasum -a 256 {} +
	) >"$slot.partial"
	/bin/mv "$slot.partial" "$slot.sha256"
}

session_example() {
	# Only the broker owns this private directory, and removes it at shutdown.
	session_directory || return 1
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
cache-rzui)
	[ "$#" -eq 3 ] && [ "$3" = trusted-v1 ] || exit 1
	cache_rzui "$2" "$3"
	;;
install-rzui)
	[ "$#" -eq 2 ] || exit 1
	install_rzui "$2"
	;;
stage-rzui)
	[ "$#" -eq 3 ] && [ "$3" = trusted ] || exit 1
	stage_rzui "$2"
	;;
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
