# Rinzu Terminal shell integration v2.
case "$-" in *i*) ;; *) return 0 ;; esac
if [[ ${RINZU_TERMINAL_BASH_INJECT-} == 1 ]]; then
	builtin unset ENV RINZU_TERMINAL_BASH_INJECT
	if [[ ${RINZU_TERMINAL_BASH_ENV_SET-} == 1 ]]; then
		builtin export ENV="${RINZU_TERMINAL_BASH_ENV-}"
	fi
	builtin unset RINZU_TERMINAL_BASH_ENV_SET RINZU_TERMINAL_BASH_ENV
	builtin set +o posix
	builtin shopt -u inherit_errexit 2>/dev/null || true
	if builtin shopt -q login_shell; then
		[[ ! -r /etc/profile ]] || builtin source /etc/profile
		for _rinzu_profile in "$HOME/.bash_profile" "$HOME/.bash_login" "$HOME/.profile"; do
			if [[ -r $_rinzu_profile ]]; then
				builtin source "$_rinzu_profile"
				break
			fi
		done
	else
		[[ ! -r $HOME/.bashrc ]] || builtin source "$HOME/.bashrc"
	fi
	builtin unset _rinzu_profile
fi
[[ ${_RINZU_TERMINAL_LOADED-} != 1 ]] || return 0
_RINZU_TERMINAL_LOADED=1
builtin export RINZU_TERMINAL_SHELL_INTEGRATION=1
builtin export RINZU_TERMINAL_SHELL_INTEGRATION_VERSION=2
builtin export RINZU_TERMINAL_SHELL_INTEGRATION_SHELL=bash
__rinzu_terminal_metadata() {
	local _cwd="${PWD-}"
	[[ ${#_cwd} -le 1000 && $_cwd != *[[:cntrl:]]* ]] || return 0
	local _title="${_cwd##*/}"
	[[ -n $_title ]] || _title=/
	[[ ${#_title} -le 256 && $_title != *[[:cntrl:]]* ]] || return 0
	local _uri="$_cwd"
	_uri="${_uri//\%/%25}"
	_uri="${_uri// /%20}"
	_uri="${_uri//\#/%23}"
	_uri="${_uri//\?/%3F}"
	local _features=",${RINZU_TERMINAL_SHELL_FEATURES-title,cwd},"
	if [[ $_features == *,cwd,* ]]; then builtin printf '\e]7;file://localhost%s\a' "$_uri"; fi
	if [[ $_features == *,title,* ]]; then builtin printf '\e]2;%s\a' "$_title"; fi
}
__rinzu_terminal_boundary() {
	builtin printf '\e]133;A\a'
	local marker=$'\\[\e]133;B\a\\]'
	[[ $PS1 == *"$marker" ]] || PS1+="$marker"
}
__rinzu_terminal_prompt() {
	builtin printf '\e]133;D;%s\a' "${__rinzu_terminal_exit_status:-0}"
	__rinzu_terminal_metadata
	__rinzu_terminal_boundary
}
if ((BASH_VERSINFO[0] > 4 || (BASH_VERSINFO[0] == 4 && BASH_VERSINFO[1] >= 4))); then
	PS0=$'\e]133;C\a'"${PS0-}"
	__rinzu_terminal_capture_status() {
		__rinzu_terminal_exit_status=$?
		return "$__rinzu_terminal_exit_status"
	}
	case "$(builtin declare -p PROMPT_COMMAND 2>/dev/null)" in
	'declare -a '*) PROMPT_COMMAND=(__rinzu_terminal_capture_status "${PROMPT_COMMAND[@]}" __rinzu_terminal_prompt) ;;
	*) PROMPT_COMMAND="__rinzu_terminal_capture_status${PROMPT_COMMAND:+;${PROMPT_COMMAND%;}};__rinzu_terminal_prompt" ;;
	esac
else
	# Apple Bash 3.2 has no PS0. Wrap the existing prompt and chain its DEBUG trap.
	_rinzu_prompt="${PROMPT_COMMAND-}"
	_rinzu_debug="$(builtin trap -p DEBUG)"
	_rinzu_debug="${_rinzu_debug#trap -- }"
	_rinzu_debug="${_rinzu_debug% DEBUG}"
	if [[ -n $_rinzu_debug ]]; then builtin eval "_rinzu_debug=$_rinzu_debug"; fi
	_rinzu_inside=1
	_rinzu_ready=0
	_rinzu_active=0
	__rinzu_terminal_debug() {
		if [[ -n $_rinzu_debug ]]; then builtin eval -- "$_rinzu_debug"; fi
		[[ $_rinzu_ready == 1 && $_rinzu_inside == 0 ]] || return 0
		case "$BASH_COMMAND" in __rinzu_terminal_* | _rinzu_*) return 0 ;; esac
		if [[ $_rinzu_active == 0 ]]; then
			builtin printf '\e]133;C\a'
			_rinzu_active=1
		fi
	}
	__rinzu_terminal_status() { return "$1"; }
	__rinzu_terminal_prompt_dispatch() {
		local _status=$?
		_rinzu_inside=1
		if [[ -n $_rinzu_prompt ]]; then
			__rinzu_terminal_status "$_status"
			builtin eval -- "$_rinzu_prompt"
		fi
		if [[ $_rinzu_active == 1 ]]; then builtin printf '\e]133;D;%s\a' "$_status"; fi
		__rinzu_terminal_metadata
		__rinzu_terminal_boundary
		_rinzu_active=0
		_rinzu_ready=1
		_rinzu_inside=0
	}
	PROMPT_COMMAND=__rinzu_terminal_prompt_dispatch
	builtin trap 'if [[ ${_rinzu_debug_running-0} == 0 ]]; then _rinzu_debug_running=1; __rinzu_terminal_debug; _rinzu_debug_running=0; fi' DEBUG
	_rinzu_inside=0
fi
__rinzu_terminal_metadata
