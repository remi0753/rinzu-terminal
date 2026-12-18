#!/bin/sh
set -eu
root=$(CDPATH= cd -P "$(dirname -- "$0")/.." && pwd)
scratch=$(/usr/bin/mktemp -d "${TMPDIR:-/tmp}/rinzu-run.XXXXXXXX")
trap '/bin/rm -rf -- "$scratch"' EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
project=$(/bin/sh "$root/scripts/stage-terminal.sh" "$scratch")
RINZU_TERMINAL_RESOURCE_ROOT="${RINZU_TERMINAL_RESOURCE_ROOT:-$root}" rinzu run "$project" -- "$@"
