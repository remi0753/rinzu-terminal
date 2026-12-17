__rinzu_terminal_startup_prepare .zlogin
if [[ -r $_rinzu_user_file && ${_rinzu_user_file:A} != "${_rinzu_integration_dir:A}/.zlogin" ]]; then
  builtin source -- "$_rinzu_user_file"
fi
__rinzu_terminal_startup_next
__rinzu_terminal_startup_finish

# Keep pane customizations at top level, after the user's login files.
if [[ -o interactive && -o rcs && ${HOME-} == /* ]]; then
  builtin typeset -g _rinzu_init_file="$HOME/Library/Application Support/Rinzu Terminal/init.zsh"
  if [[ -f $_rinzu_init_file && -O $_rinzu_init_file && -r $_rinzu_init_file ]]; then
    builtin source -- "$_rinzu_init_file"
  fi
  builtin unset _rinzu_init_file
fi
