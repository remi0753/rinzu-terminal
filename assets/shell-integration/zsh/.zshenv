# Rinzu Terminal shell integration v2. User files see their original ZDOTDIR.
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
function __rinzu_terminal_startup_source() {
  __rinzu_terminal_restore_zdotdir
  builtin local _rinzu_user_file="${ZDOTDIR-$HOME}/$1"
  if [[ -r $_rinzu_user_file && $_rinzu_user_file != "$_rinzu_integration_dir/$1" ]]; then
    builtin source -- "$_rinzu_user_file"
  fi
  _rinzu_zdotdir_set=0
  _rinzu_zdotdir="${ZDOTDIR-}"
  if [[ ${ZDOTDIR+x} == x ]]; then _rinzu_zdotdir_set=1; fi
  if [[ -o rcs ]]; then builtin export ZDOTDIR="$_rinzu_integration_dir"; fi
}
function __rinzu_terminal_startup_finish() {
  __rinzu_terminal_restore_zdotdir
  if [[ -o interactive ]]; then builtin source -- "$_rinzu_integration_dir/rinzu-terminal.zsh"; fi
  builtin unset _rinzu_integration_dir _rinzu_zdotdir _rinzu_zdotdir_set
  builtin unfunction __rinzu_terminal_restore_zdotdir __rinzu_terminal_startup_source __rinzu_terminal_startup_finish
}
__rinzu_terminal_startup_source .zshenv
if [[ ! -o rcs || ! -o interactive ]]; then __rinzu_terminal_startup_finish; fi
