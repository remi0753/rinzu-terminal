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
new shell. The zsh login hook reads the optional [terminal startup file](user-guide.md#zsh-startup)
at top level after restoring the user's `ZDOTDIR`.
[Shell integration](../src/shell-integration/shell.rinzu)

Settings control how the terminal looks and starts. Workspace state records the
layout and pane directories so a later launch can recreate the workspace with
fresh shells. [User guide](user-guide.md)

## Inline images

The VT parser processes [Kitty](../src/vt/kitty.rinzu),
[iTerm2](../src/vt/raster.rinzu) and [Sixel](../src/vt/sixel.rinzu)
in byte order with text and terminal replies. Each screen owns a bounded
[image store](../src/vt/images.rinzu). Placements move with the grid and
history. Frames contain snapshots of visible placements that share immutable
pixel data, so scrolling cannot move an already presented frame.

The desktop supplies image decoding and optional zlib decompression through
callbacks. The [Metal renderer](../src/desktop/inline-images.rinzu) caches
textures by transfer revision and composites them around cell backgrounds
and glyphs. It can rebuild textures from RGBA pixels after a device change.
The SDK provides general image, buffer and texture operations. Terminal
protocols, storage limits and placement rules live in the application.
See [Inline images](user-guide.md#inline-images) for supported sequences.

## RZUI access for foreground applications

An application can start normally in a pane and run `rzui` commands or a
stdio `rzui mcp` server as child processes. The terminal has no per-application
configuration. The generic [`shell-env` setting](user-guide.md#settings)
passes user-selected variables to new shells. The [agent guide](../README.md#how-an-agent-learns-rzui)
describes both interfaces.

The stdio server advertises a short workflow and the same topics as the
CLI. The `guide` topic reads the installed
[panel skill](../commands/rzui/skills/rzui-panel/SKILL.md). Discovery and
reference lookups do not open a panel.

Shared servers are unsupported. Parentage can identify the client that
started a server even when another pane sent the request. Do not rely on a
successful query to distinguish those two clients.

- **Rinzu Terminal** provides the CLI and registers its two local sockets.
  The [workspace](../src/workspace/workspace.rinzu) identifies the
  pane from the OS credentials of the connected process. A read-only query
  never reserves the pane. The first `show` or `ask` starts the manager.
- **RZUI** validates requests, runs drawings or JSON components in an isolated worker
  and tracks the display ID, revision and events. The CLI and MCP share the
  [same control operations](../packages/rzui/src/operations.rinzu).
- **The application** supplies instructions or tools to the model, launches
  the executable and handles any approval required by its sandbox. The user
  can decline. A successful query does not grant permission to connect to the
  drawing socket or to run scripts.

The query advertises local drawing support (bit 32) to a direct foreground
job or an application owner. A direct job uses synchronous `run`. Persistent
drawings also require an application owner (bit 16).
The owner chooses the worker mode independently of
the client. Both inspection and execution parse the drawing source, reject
notification functions and verify the bytecode. The manager also rejects VM
notification packets and suppresses frame metadata, including dynamic targets.
The VM can receive typed data and focused panel input. Only the manager's
independent JSON controls can confirm a user selection. Pinned development
fixtures use a separate path and do not enable generated scripts.

The [PTY bridge](../packages/pty/native/cell_ui.c) follows same-user parent
links from the socket peer to the foreground process group leader in a live
pane. This allows tools with a separate process group, session or PTY. A
login shell, orphaned tool or unrelated daemon cannot establish this link.
The [manager](../packages/rzui/native/owner.c) checks the process start time,
session, controlling terminal and foreground group again during use. Losing
the foreground or exiting ends the application's display.

### Discovering a terminal

Each terminal registers separate query and drawing sockets under an
owner-only directory at `/tmp/rinzu-ui-<uid>`. The names include the PID
and process start time. The CLI, stdio MCP server and C SDK use the same
[discovery code](../packages/pty/native/discovery.c) for each connection.
They ignore inherited socket addresses. The lookup walks the caller's
same-user parent chain to the nearest registration. Missing or damaged
listeners there fail closed. Before sending a request the client checks
the socket owner, peer UID and PID and the peer's process start time.
These checks bind the peer to a registration. They do not authenticate an
arbitrary program as a signed copy of the terminal.

Without a registered ancestor the client checks a bounded number of entries
for a live query listener. It closes the probe without sending any data.
A live listener gives `denied`. No pane is reserved and no UI payload is
forwarded. An unrelated server cannot identify the originating client.
Run the tool under that foreground client to use its pane. Sandbox access
is independent of this check. There is no interactive pane approval flow.

Normal shutdown removes both private directories. One helper watches a
private channel for the terminal's lifetime. After abrupt termination it
checks the original socket identities before removing the sockets and empty
directories. Old registrations do not match a new process start time.

Explicit `rzui agent` and `rzui delegate` sessions keep their own control
channel and limits. Only the separate `--keep` mode passes a display to
successive foreground jobs in the same pane.
