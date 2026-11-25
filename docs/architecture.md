# Architecture

Rinzu Terminal is a Rinzu application that uses `rinzu.macos` for AppKit windows,
CoreText shaping, and Metal rendering. A native PTY bridge owns the macOS
pseudo-terminal and shell process for each pane.

1. The workspace creates windows and native tabs, lays out split panes, and
   launches a shell for each pane. [Workspace](../src/workspace/workspace.rinzu)
2. The terminal session reads the shell's PTY output and sends encoded input,
   terminal replies, and resize notifications back to the shell.
   [Terminal session](../src/terminal-session/session.rinzu)
3. The VT engine parses text and control sequences into a cell grid, scrollback,
   and terminal modes. [VT engine](../src/vt/vt.rinzu)
4. The desktop layer turns the cell grid into a Metal frame and handles native
   keyboard, pointer, and text input. [Desktop](../src/desktop/desktop.rinzu)

Shell integration uses bundled startup hooks to report prompt boundaries and
command status. The app validates the working directory before using it for a
new shell. [Shell integration](../src/shell-integration/shell.rinzu)

Settings control how the terminal looks and starts. Workspace state records the
layout and pane directories so a later launch can recreate the workspace with
fresh shells. [User guide](user-guide.md)
