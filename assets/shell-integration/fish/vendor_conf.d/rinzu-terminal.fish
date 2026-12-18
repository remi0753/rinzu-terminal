# Rinzu Terminal fish integration v2.

function __rinzu_terminal_restore_xdg_data_dirs
    if not set -q RINZU_TERMINAL_SHELL_INTEGRATION_XDG_DIR
        return
    end
    set --local root "$RINZU_TERMINAL_SHELL_INTEGRATION_XDG_DIR"
    set --local previous /usr/local/share:/usr/share
    if set -q RINZU_TERMINAL_XDG_DATA_DIRS_SET; and test "$RINZU_TERMINAL_XDG_DATA_DIRS_SET" = 1
        set previous "$RINZU_TERMINAL_XDG_DATA_DIRS"
    end
    if test "$XDG_DATA_DIRS" = "$root:$previous"
        if set -q RINZU_TERMINAL_XDG_DATA_DIRS_SET; and test "$RINZU_TERMINAL_XDG_DATA_DIRS_SET" = 1
            set --global --export XDG_DATA_DIRS "$previous"
        else
            set --erase XDG_DATA_DIRS
        end
    else
        # Earlier vendor configuration may intentionally change the value.
        set --local prefix "$root:"
        set --local length (string length -- "$prefix")
        if test (string sub --length $length -- "$XDG_DATA_DIRS") = "$prefix"
            set --global --export XDG_DATA_DIRS (string sub --start (math $length + 1) -- "$XDG_DATA_DIRS")
        end
    end
    set --erase RINZU_TERMINAL_XDG_DATA_DIRS_SET RINZU_TERMINAL_XDG_DATA_DIRS RINZU_TERMINAL_SHELL_INTEGRATION_XDG_DIR
end

__rinzu_terminal_restore_xdg_data_dirs
functions --erase __rinzu_terminal_restore_xdg_data_dirs

status --is-interactive; or return 0
if not set -q __rinzu_terminal_shell_integration_loaded
    set --global __rinzu_terminal_shell_integration_loaded 1
    set --global --export RINZU_TERMINAL_SHELL_INTEGRATION 1
    set --global --export RINZU_TERMINAL_SHELL_INTEGRATION_VERSION 2
    set --global --export RINZU_TERMINAL_SHELL_INTEGRATION_SHELL fish

    set --global __rinzu_terminal_command_active 0

    function __rinzu_terminal_report_metadata
        set --local cwd "$PWD"
        if test (string length -- "$cwd") -gt 1000
            return
        end
        if string match --quiet --regex '[[:cntrl:]]' -- "$cwd"
            return
        end

        set --local title (string replace --regex '^.*/' '' -- "$cwd")
        if test -z "$title"
            set title /
        end
        if test (string length -- "$title") -gt 256
            return
        end
        if string match --quiet --regex '[[:cntrl:]]' -- "$title"
            return
        end

        set --local uri (string replace --all '%' '%25' -- "$cwd")
        set uri (string replace --all ' ' '%20' -- "$uri")
        set uri (string replace --all '#' '%23' -- "$uri")
        set uri (string replace --all '?' '%3F' -- "$uri")
        set --local features title cwd
        if set -q RINZU_TERMINAL_SHELL_FEATURES
            set features (string split , -- "$RINZU_TERMINAL_SHELL_FEATURES")
        end
        if contains cwd $features
            printf '\e]7;file://localhost%s\a' "$uri"
        end
        if contains title $features
            printf '\e]2;%s\a' "$title"
        end
    end

    function __rinzu_terminal_preexec --on-event fish_preexec
        set --global __rinzu_terminal_command_active 1
        printf '\e]133;C\a'
    end

    function __rinzu_terminal_postexec --on-event fish_postexec
        printf '\e]133;D;%s\a' $status
        set --global __rinzu_terminal_command_active 0
    end

    function __rinzu_terminal_prompt --on-event fish_prompt
        if test "$__rinzu_terminal_command_active" = 1
            printf '\e]133;D\a'
            set --global __rinzu_terminal_command_active 0
        end
        __rinzu_terminal_report_metadata
        # The user's prompt is available after config.fish has run.
        if not functions -q __rinzu_original_prompt
            functions -c fish_prompt __rinzu_original_prompt
            function fish_prompt
                __rinzu_original_prompt
                printf '\e]133;B\a'
            end
        end
        printf '\e]133;A\a'
    end

    function __rinzu_terminal_pwd --on-variable PWD
        __rinzu_terminal_report_metadata
    end

    __rinzu_terminal_report_metadata
end
