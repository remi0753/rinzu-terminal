__rinzu_terminal_startup_prepare .zlogin
if [[ -r $_rinzu_user_file && ${_rinzu_user_file:A} != "${_rinzu_integration_dir:A}/.zlogin" ]]; then
  builtin source -- "$_rinzu_user_file"
fi
__rinzu_terminal_startup_next
__rinzu_terminal_startup_finish
