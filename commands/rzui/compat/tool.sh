#!/bin/sh
set -eu

PATH=/usr/bin:/bin
export PATH
umask 077
tool_dir=$(CDPATH= cd -P "$(dirname -- "$0")" && pwd)
case $tool_dir in
*/commands/rzui/compat)
	checkout=$(CDPATH= cd -P "$tool_dir/../../.." && pwd)
	hello="$checkout/examples/rzui-vm/hello.rzui"
	;;
*)
	checkout=
	hello="$tool_dir/../rzui/hello.rzui"
	;;
esac
work=
uid=$(/usr/bin/id -u)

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

verify_app() {
	case $tool_dir in
	*/Contents/Resources/app/assets/cell-ui)
		/usr/bin/codesign --verify --strict "${tool_dir%/Contents/Resources/app/assets/cell-ui}" || fail "Invalid application signature"
		;;
	esac
}

init_project() {
	case $1 in
	/*) target=$1 ;;
	*) target="$PWD/$1" ;;
	esac
	[ -f "$hello" ] && [ ! -L "$hello" ] || fail "Missing v2 Hello example"
	/bin/mkdir -m 700 -- "$target" || fail "Choose a new project directory: $target"
	/bin/cp "$hello" "$target/main.rzui"
	printf 'Created %s/main.rzui. Check it with rzui check.\n' "$target"
}

session_directory() {
	broker=$1
	case $broker in
	/tmp/rinzu-ui.??????)
		case ${broker#/tmp/rinzu-ui.} in *[!a-zA-Z0-9]*) return 1 ;; esac
		;;
	/tmp/rinzu-ui-"$uid"/*.*.*.a)
		base=/tmp/rinzu-ui-"$uid"
		key=${broker#"$base/"}
		case ${key%.a} in *[!0-9.]* | .* | *. | *..*) return 1 ;; esac
		[ -d "$base" ] && [ ! -L "$base" ] && [ -O "$base" ] &&
			[ "$(/usr/bin/stat -f %Lp "$base")" = 700 ] || return 1
		;;
	*) return 1 ;;
	esac
	[ -d "$broker" ] && [ -O "$broker" ] &&
		[ ! -L "$broker" ] && [ "$(/usr/bin/stat -f %Lp "$broker")" = 700 ]
}

# The hashes must describe every regular file exactly once. Never open paths
# from the manifest. Verify permissions and aliases on both originals and copies.
unmodified() (
	special=$(/usr/bin/find "$@" \( -acl -o \( ! -type d ! -type f \) -o \( -type f -links +1 \) \
		-o \( ! -user root ! -user "$uid" \) -o -perm -020 -o -perm -002 -o -perm -4000 -o -perm -2000 \) -print -quit) || exit 1
	[ -z "$special" ]
)

verified_tree() (
	[ -d "$1" ] && [ ! -L "$1" ] && [ -f "$seal" ] && [ ! -L "$seal" ] || exit 1
	cd -P "$1" || exit 1
	unmodified . "$seal" || exit 1
	export LC_ALL=C
	count=$(/usr/bin/find . -type f | /usr/bin/wc -l) || exit 1
	[ "$count" -eq "$(/usr/bin/wc -l <"$seal")" ] || exit 1
	hashes=$(/usr/bin/find . -type f -exec /usr/bin/openssl dgst -sha256 -r {} +) || exit 1
	actual=$(printf '%s\n' "$hashes" | /usr/bin/sed 's/ \*\.\//  /' | /usr/bin/sort) || exit 1
	expected=$(printf '%s\n' "$manifest" | /usr/bin/sort) || exit 1
	[ -n "$expected" ] && [ "$actual" = "$expected" ]
)

verified_rzui() (
	cd -P "$1" || exit 1
	for name in rzui rzui-vm; do
		[ -f "$name" ] && [ -x "$name" ] || exit 1
	done
	[ -f vm.sb ] || exit 1
	for name in * .[!.]* ..?*; do
		[ -e "$name" ] || continue
		case "$name" in
		rzui | rzui-vm | vm.sb | spec | skills | rzui.resources | rzui-vm.resources | rzui.source-packages | rzui-vm.source-packages) ;;
		*) exit 1 ;;
		esac
	done
	verified_tree "$1"
)

# A direct link must stay inside a path controlled by the user or root.
# A root-owned sticky directory (e.g. /private/tmp) protects its children.
safe_parents() (
	path=$1
	set --
	while [ "$path" != / ]; do
		set -- "$@" "$path"
		path=${path%/*}
		[ -n "$path" ] || path=/
	done
	unsafe=$(/usr/bin/find "$@" -maxdepth 0 \( ! -type d -o \( ! -user root ! -user "$uid" \) \
		-o \( \( -perm -020 -o -perm -002 \) ! \( -user root -perm -1000 \) \) \) -print -quit) || exit 1
	[ -z "$unsafe" ] || exit 1
	# A macOS home normally denies deletion. Permit deny-only ACLs, but
	# never rely on mode bits alone when an ACL can grant extra access.
	acl=$(LC_ALL=C /usr/bin/find "$@" -maxdepth 0 -acl -exec /bin/ls -dlenq {} +) || exit 1
	case $acl in *" allow "*) exit 1 ;; esac
)

# A shared installation can be renamed by another account. Reuse a
# verified owner-only copy there, without touching other app versions.
cached_rzui() (
	umask 077
	case ${HOME-} in
	/ | '') exit 1 ;;
	/*) ;;
	*) exit 1 ;;
	esac
	[ -x /usr/bin/openssl ] && [ ! -L "$HOME" ] || exit 1
	cd -P "$HOME" || exit 1
	[ "$PWD" != / ] && [ -O . ] || exit 1
	for part in Library Caches dev.rinzu.terminal.rzui-v2; do
		if [ ! -d "$part" ]; then /bin/mkdir -p -m 700 "$part" || exit 1; fi
		[ ! -L "$part" ] && [ -O "$part" ] || exit 1
		cd -P "$part" || exit 1
	done
	safe_parents "$PWD" || exit 1
	[ "$(/usr/bin/stat -f %Lp .)" = 700 ] || exit 1
	sum=$(printf '%s\n' "$manifest" | /usr/bin/openssl dgst -sha256 -r) || exit 1
	key=${sum%% *}
	case $key in *[!a-f0-9]* | '') exit 1 ;; esac
	[ "${#key}" = 64 ] || exit 1
	if [ ! -d "$key" ]; then
		# Do not evict a version still in use by another terminal.
		set -- *
		[ "$#" -lt 4 ] || exit 1
		/bin/mkdir -m 700 "$key" || exit 1
		work="$PWD/$key"
		trap cleanup EXIT
		/bin/cp -R "$fixed" "$key/staging" || exit 1
		/bin/chmod 700 "$key/staging" || exit 1
		verified_rzui "$PWD/$key/staging" || exit 1
		/bin/mv "$key/staging" "$key/tools" || exit 1
		work=
	else
		# Never use an in-progress or damaged tree, or repair it in place.
		[ ! -L "$key" ] && [ -O "$key" ] && [ "$(/usr/bin/stat -f %Lp "$key")" = 700 ] || exit 1
		[ -d "$key/tools" ] && [ ! -L "$key/tools" ] || exit 1
		unsafe=$(/usr/bin/find "$key" \( ! -user "$uid" -o -acl \) -print -quit) || exit 1
		[ -z "$unsafe" ] && verified_rzui "$PWD/$key/tools" || exit 1
	fi
	printf '%s' "$PWD/$key/tools"
)

# Install only the signed CLI, VM and their runtime and reference files.
install_rzui() {
	[ "${1##*/}" = attach ] && session_directory "${1%/*}" &&
		[ ! -L "$1" ] && [ -S "$1" ] && [ -O "$1" ] || fail "Invalid RZUI session directory"
	fixed="$tool_dir/rzui-tools"
	# Pin the same manifest for the original tree, cache key and any copy.
	seal="$tool_dir/rzui.sha256"
	[ -f "$seal" ] && [ ! -L "$seal" ] || fail "Invalid bundled manifest"
	manifest=$(/bin/cat "$seal")
	verified_rzui "$fixed" || fail "Invalid bundled rzui"
	slot="$broker/bin"
	/bin/mkdir -m 700 "$slot"
	if [ "${2-}" = --reuse ]; then
		if safe_parents "$tool_dir"; then
			tools=$fixed
		else
			tools=$(cached_rzui 2>/dev/null) || tools=
		fi
		if [ -n "$tools" ]; then
			# Only the commands are on PATH. Sidecars stay beside the real hosts.
			for name in rzui rzui-vm; do
				/bin/ln -s "$tools/$name" "$slot/" || fail "Cannot link RZUI tool"
			done
			return
		fi
	fi
	# Verify a private copy for standalone calls and unusable caches.
	/bin/cp -R "$fixed/" "$slot/"
	/bin/chmod 700 "$slot"
	verified_rzui "$slot" || fail "Invalid private rzui"
}

extract_example() {
	# Check a private snapshot of the archive before passing it to tar.
	/bin/cp "$packed" "$work/example.tar" || return 1
	sum=$(/usr/bin/openssl dgst -sha256 -r "$work/example.tar") || return 1
	[ "${sum%% *}" = "$archive_hash" ] || return 1
	/usr/bin/tar -xf "$work/example.tar" -C "$1" || return 1
	[ -x "$1/$2" ] && verified_tree "$1"
}

run_example() {
	case $1 in
	hello | table | motion | panel | ripples | flock | fluid) ;;
	*) fail "Unknown Cell UI example: $1" ;;
	esac
	export RINZU_EVIDENCE_OUTPUT="${RINZU_EVIDENCE_OUTPUT-/dev/null}"
	if [ -n "$checkout" ]; then
		binary="$checkout/build/examples/$1"
		[ -x "$binary" ] || fail "Build the example first: rinzu build examples/cell-ui/$1 --output build/examples/$1"
		exec "$binary"
	fi
	verify_app
	packed="$tool_dir/examples/$1.tar"
	seal="$tool_dir/examples/$1.sha256"
	for file in "$packed" "$packed.sha256" "$seal"; do
		[ -f "$file" ] && [ ! -L "$file" ] || fail "Missing example resource: $file"
	done
	[ ! -L "$tool_dir/examples" ] && unmodified "$tool_dir/examples" || fail "Invalid example resources"
	manifest=$(/bin/cat "$seal")
	archive_hash=$(/bin/cat "$packed.sha256")
	work=$(/usr/bin/mktemp -d "${TMPDIR:-/tmp}/rinzu-cell-ui.XXXXXXXX")
	# Cache verified examples beside an installed CLI. This hint is never
	# used for a connection.
	cli=${RINZU_RZUI_TOOL-}
	if [ "${cli%/bin/rzui}" != "$cli" ] && session_directory "${cli%/bin/rzui}"; then
		slot="$broker/$1"
		if /bin/mkdir -m 700 "$slot" 2>/dev/null; then
			extract_example "$slot" "$1" || fail "Invalid bundled example"
			: >"$broker/$1.ready"
		elif [ -f "$broker/$1.ready" ] && [ -x "$slot/$1" ] && verified_tree "$slot"; then
			:
		else
			# Do not modify a concurrent writer's or a corrupted cache.
			slot=
		fi
		if [ -n "$slot" ]; then
			cleanup
			work=
			exec "$slot/$1"
		fi
	fi
	/bin/mkdir "$work/run"
	extract_example "$work/run" "$1" || fail "Invalid bundled example"
	"$work/run/$1"
}

case ${1-} in
install-rzui)
	[ "$#" -eq 2 ] || { [ "$#" -eq 3 ] && [ "$3" = --reuse ]; } || exit 1
	verify_app
	install_rzui "$2" "${3-}"
	;;
example)
	[ "$#" -eq 2 ] || fail "Usage: cell-ui example <hello|table|motion|panel|ripples|flock|fluid>"
	run_example "$2"
	;;
init)
	[ "$#" -eq 2 ] && [ -n "$2" ] || fail "Usage: cell-ui init <new-directory>"
	verify_app
	init_project "$2"
	;;
run)
	fail "tool.sh run removed: use a separate Rinzu development environment or migrate to rzui 2;"
	;;
*)
	fail "Usage: cell-ui {example <hello|table|motion|panel|ripples|flock|fluid>|init <new-directory>}"
	;;
esac
