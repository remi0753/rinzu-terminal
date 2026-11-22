# Rinzu Terminal shell integration v2. User files retain top-level scope.
[[ ${_RINZU_TERMINAL_BOOTSTRAP-} != 1 ]] || return 0
builtin typeset -g _RINZU_TERMINAL_BOOTSTRAP=1
builtin typeset -g _rinzu_integration_dir="${RINZU_TERMINAL_ZSH_DIR-}"
builtin typeset -g _rinzu_zdotdir_set="${RINZU_TERMINAL_ZDOTDIR_SET-0}"
builtin typeset -g _rinzu_zdotdir="${RINZU_TERMINAL_ZDOTDIR-}"
builtin unset RINZU_TERMINAL_ZSH_DIR RINZU_TERMINAL_ZDOTDIR_SET RINZU_TERMINAL_ZDOTDIR
function __rinzu_terminal_restore_zdotdir() {
  if [[ $_rinzu_zdotdir_set == 1 ]]; then
    builtin export ZDOTDIR="$_rinzu_zdotdir"
  else
    builtin unset ZDOTDIR
  fi
}
function __rinzu_terminal_startup_prepare() {
  __rinzu_terminal_restore_zdotdir
  builtin typeset -g _rinzu_user_file="${ZDOTDIR-$HOME}/$1"
}
function __rinzu_terminal_startup_next() {
  builtin unset _rinzu_user_file
  _rinzu_zdotdir_set=0
  _rinzu_zdotdir="${ZDOTDIR-}"
  if [[ ${ZDOTDIR+x} == x ]]; then _rinzu_zdotdir_set=1; fi
  if [[ -o rcs ]]; then builtin export ZDOTDIR="$_rinzu_integration_dir"; fi
}
function __rinzu_terminal_startup_finish() {
  __rinzu_terminal_restore_zdotdir
  if [[ -o interactive ]]; then builtin source -- "$_rinzu_integration_dir/rinzu-terminal.zsh"; fi
  builtin unset _rinzu_integration_dir _rinzu_zdotdir _rinzu_zdotdir_set _rinzu_user_file
  builtin unfunction __rinzu_terminal_restore_zdotdir __rinzu_terminal_startup_prepare __rinzu_terminal_startup_next __rinzu_terminal_startup_finish
}
__rinzu_terminal_startup_prepare .zshenv
if [[ -r $_rinzu_user_file && ${_rinzu_user_file:A} != "${_rinzu_integration_dir:A}/.zshenv" ]]; then
  builtin source -- "$_rinzu_user_file"
fi
__rinzu_terminal_startup_next
if [[ ! -o rcs || ! -o interactive ]]; then __rinzu_terminal_startup_finish; fi
