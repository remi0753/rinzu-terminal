# Load with "use rinzu" in rc.elv. The editor owns prompt rendering.
if (has-env RINZU_TERMINAL_SHELL_INTEGRATION_XDG_DIR) {
  if (has-env RINZU_TERMINAL_XDG_DATA_DIRS_SET) {
    set-env XDG_DATA_DIRS $E:RINZU_TERMINAL_XDG_DATA_DIRS
    unset-env RINZU_TERMINAL_XDG_DATA_DIRS
    unset-env RINZU_TERMINAL_XDG_DATA_DIRS_SET
  } else {
    unset-env XDG_DATA_DIRS
  }
  unset-env RINZU_TERMINAL_SHELL_INTEGRATION_XDG_DIR
  set-env RINZU_TERMINAL_SHELL_INTEGRATION 1
  set-env RINZU_TERMINAL_SHELL_INTEGRATION_SHELL elvish
  set edit:before-readline = (conj $edit:before-readline { printf "\e]133;A\a" })
  set edit:after-readline = (conj $edit:after-readline {|line| printf "\e]133;C\a" })
  set edit:after-command = (conj $edit:after-command {|result|
    var code = 0
    if (not-eq $result[error] $nil) {
      set code = 1
      if (and (has-key $result[error] reason) (has-key $result[error][reason] exit-status)) {
        set code = $result[error][reason][exit-status]
      }
    }
    printf "\e]133;D;%s\a" $code
  })
}
