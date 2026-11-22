# Shell integration v2

Startup policy, cwd validation, resource verification and terminfo installation
are implemented in `rinzu_terminal.shell_integration`. The package uses the
existing owned PTY transport for fixed OS utilities. No shell or terminal
policy is added to the macOS SDK.

New sessions default to a validated HOME. Inherited cwd comes only from an OS
process snapshot, must be an absolute searchable directory, and falls back to
HOME then `/`. OSC 7 remains display metadata and cannot choose a launch path.

The application verifies all nine bundled resources against compiled byte
lengths and SHA-256 hashes before injection. A missing or changed resource
disables injection and uses the system `xterm-256color` database. Changes to
resources require formatting first, then `tools/shell_resources.py`, then
formatting and `tools/shell_resources.py --check`.

| Shell                 | Startup behavior                                                                                                              |
| --------------------- | ----------------------------------------------------------------------------------------------------------------------------- |
| zsh                   | Chain the user's four startup files once at top level, restore ZDOTDIR and the bootstrap history default, then install hooks. |
| GNU bash              | Restore ENV, leave POSIX bootstrap mode, preserve startup files and prompt hooks; use PS0 for command start.                  |
| fish                  | Load vendor configuration, restore XDG_DATA_DIRS including unset/empty state, preserve user hooks.                            |
| Nushell               | Load the module after user configuration and append hooks. Paths use JSON string quoting.                                     |
| Apple `/bin/bash` 3.2 | Start normally without automatic integration, matching the reference fallback.                                                |

Hooks emit OSC 133 prompt/command/status markers, OSC 7 cwd and bounded title
metadata. Metadata excludes terminal control characters. User hook ordering and
command exit status are preserved. Bootstrap environment variables are removed.
Fish falls back to normal startup when a resource path contains `:`.

The audited terminfo source pins the ncurses 6.6 base and overlays implemented
capabilities. It advertises truecolor, bracketed paste and F13–F20, and removes
unsupported printing and clipboard capabilities. Rinzu invokes `tic` in a
private directory, validates the compiled file, installs it atomically under
`~/Library/Caches/Rinzu Terminal/terminfo-v1`, and removes compilation inputs.
TERM remains `xterm-256color`; the local TERMINFO path is not forwarded to SSH.

After formatting and format checks, run:

```sh
python3 -B tools/test_shell.py --rinzu /path/to/rinzu --sdk /path/to/rinzu-macos \
  --bash /path/to/gnu-bash --fish /path/to/fish --nushell /path/to/nu
python3 -B tools/shell_resources.py --check
```

The isolated real-shell suite passed with zsh, GNU bash 5.3, fish 4.9.3 and
Nushell 0.117.0. It checks startup files and hooks, all four OSC 133 markers,
status 7, cwd inheritance and invalid fallback, spaces/apostrophes in paths,
top-level zsh `typeset`/PATH, default/custom history, immutable resources,
Fish unset/empty XDG state, Apple bash fallback, `infocmp` required/forbidden
capabilities and changed-resource rejection. Utilities finish with zero PTY
resources. Each run removes copied inputs, caches, databases and reports.
