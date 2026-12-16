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

## RZUI access for foreground applications

An application can start normally in a pane and run `rzui` commands or a
stdio `rzui mcp` server as child processes. The terminal has no per-application
configuration. The [first-use example](../README.md#keep-a-panel-open-during-a-conversation)
works with either kind of client.

- **Rinzu Terminal** publishes the CLI and the query and drawing socket
  addresses. The [workspace](../src/workspace/workspace.rinzu) identifies the
  pane from the OS credentials of the connected process. A read-only query
  never reserves the pane. The first `show` or `ask` starts the manager.
- **RZUI** validates requests, renders JSON components in an isolated worker
  and tracks the display ID, revision and events. The CLI and MCP share the
  [same control operations](../packages/rzui/src/operations.rinzu).
- **The application** supplies instructions or tools to the model, preserves
  the environment for those tools and handles any approval required by its
  sandbox. The user can decline. A successful query does not grant permission
  to connect to the drawing socket or to run scripts.

The [PTY bridge](../packages/pty/native/cell_ui.c) follows same-user parent
links from the socket peer to the foreground process group leader in a live
pane. This allows tools with a separate process group, session or PTY. A
login shell, orphaned tool or unrelated daemon cannot establish this link.
The [manager](../packages/rzui/native/owner.c) checks the process start time,
session, controlling terminal and foreground group again during use. Losing
the foreground or exiting ends the application's display.

Each terminal instance creates fresh socket addresses. Normal shutdown
removes both private directories. One helper waits on a private channel for
the terminal's lifetime. If the terminal dies abruptly, the helper checks
the original socket identities before removing the sockets and any empty
directories. It never searches for other sessions. The CLI reports
`stale-socket` when a listener refuses the connection and `unreachable`
when the path is missing.

A shared server may outlive a terminal and keep its old environment. Even
with a current address, its worker cannot identify which foreground client
requested the operation. An application using a shared server can route
the request back to its foreground client and run the CLI or a dedicated
stdio MCP process there. The terminal never rewrites another process's
environment or redirects a failed connection to a different pane.

Explicit `rzui agent` and `rzui delegate` sessions keep their own control
channel and limits. Only the separate `--keep` mode passes a display to
successive foreground jobs in the same pane.
