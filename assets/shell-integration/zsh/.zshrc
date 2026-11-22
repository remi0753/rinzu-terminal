__rinzu_terminal_startup_prepare .zshrc
# macOS /etc/zshrc chooses this default while ZDOTDIR selects our shim.
# Repair only that bootstrap default; the user's .zshrc can override it normally.
if [[ ${HISTFILE-} == "$_rinzu_integration_dir/.zsh_history" ]]; then
  HISTFILE="${ZDOTDIR:-$HOME}/.zsh_history"
fi
if [[ -r $_rinzu_user_file && ${_rinzu_user_file:A} != "${_rinzu_integration_dir:A}/.zshrc" ]]; then
  builtin source -- "$_rinzu_user_file"
fi
__rinzu_terminal_startup_next
if [[ ! -o login || ! -o rcs ]]; then __rinzu_terminal_startup_finish; fi
