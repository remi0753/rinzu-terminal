__rinzu_terminal_startup_prepare .zprofile
if [[ -r $_rinzu_user_file && ${_rinzu_user_file:A} != "${_rinzu_integration_dir:A}/.zprofile" ]]; then
  builtin source -- "$_rinzu_user_file"
fi
__rinzu_terminal_startup_next
if [[ ! -o rcs ]]; then __rinzu_terminal_startup_finish; fi
