# Rinzu Terminal shell integration v2.
[[ -o interactive ]] || return 0
[[ ${_RINZU_TERMINAL_LOADED-} != 1 ]] || return 0
builtin typeset -g _RINZU_TERMINAL_LOADED=1
builtin export RINZU_TERMINAL_SHELL_INTEGRATION=1
builtin export RINZU_TERMINAL_SHELL_INTEGRATION_VERSION=2
builtin export RINZU_TERMINAL_SHELL_INTEGRATION_SHELL=zsh
builtin typeset -gi _rinzu_command_active=0
function __rinzu_terminal_metadata() {
  builtin emulate -L zsh -o no_aliases
  builtin local _cwd="$PWD"
  ((${#_cwd} <= 1000)) || return 0
  [[ $_cwd != *[[:cntrl:]]* ]] || return 0
  builtin local _title="${_cwd##*/}"
  [[ -n $_title ]] || _title=/
  ((${#_title} <= 256)) || return 0
  [[ $_title != *[[:cntrl:]]* ]] || return 0
  builtin local _uri="$_cwd"
  _uri="${_uri//\%/%25}"
  _uri="${_uri// /%20}"
  _uri="${_uri//\#/%23}"
  _uri="${_uri//\?/%3F}"
  builtin local _features=",${RINZU_TERMINAL_SHELL_FEATURES-title,cwd},"
  if [[ $_features == *,cwd,* ]]; then builtin print -rn -- $'\e]7;file://localhost'"$_uri"$'\a'; fi
  if [[ $_features == *,title,* ]]; then builtin print -rn -- $'\e]2;'"$_title"$'\a'; fi
}
function __rinzu_terminal_precmd() {
  builtin local _status=$?
  if ((_rinzu_command_active)); then
    builtin print -rn -- $'\e]133;D;'"$_status"$'\a'
  fi
  __rinzu_terminal_metadata
  builtin print -rn -- $'\e]133;A\a'
  # Keep the end marker zero-width in ZLE, even after a theme replaces PS1.
  if [[ -o promptpercent ]]; then
    builtin local _end=$'%{\e]133;B\a%}'
    [[ $PROMPT == *"$_end" ]] || PROMPT+="$_end"
  else
    builtin print -rn -- $'\e]133;B\a'
  fi
  builtin typeset -gi _rinzu_command_active=0
}
function __rinzu_terminal_preexec() {
  builtin typeset -gi _rinzu_command_active=1
  builtin print -rn -- $'\e]133;C\a'
}
builtin autoload -Uz add-zsh-hook
add-zsh-hook precmd __rinzu_terminal_precmd
add-zsh-hook preexec __rinzu_terminal_preexec
add-zsh-hook chpwd __rinzu_terminal_metadata
__rinzu_terminal_metadata
