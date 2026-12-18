# Rinzu Terminal

Rinzu Terminal is a macOS terminal built with Rinzu. Each pane runs its own
interactive login shell. Use native tabs and split panes to organize sessions
across windows.

## Requirements

- Apple Silicon Mac running macOS 14 or later, with Xcode.
- [Rinzu v0.7.0 for macOS arm64](https://github.com/remi0753/rinzu/releases/tag/v0.7.0).
  Extract the complete toolchain and add its `bin` directory to `PATH`.
- [rinzu.macos v0.5.6](https://github.com/remi0753/rinzu-macos/releases/tag/v0.5.6).
  Make downloads the precompiled SDK on first use and verifies it against
  [rinzu.modules.lock](rinzu.modules.lock).

## Run

Run `make` from the repository root to start the terminal in JIT mode with
the RZUI tools ready. Make looks for `rinzu` on `PATH`, then in the sibling
checkout's `../../rinzu/target/release` and `../../rinzu/target/debug`.

```sh
make
```

`make` and `make run` build the Cell UI library, CLI and VM, prepare the SDK
and launch the terminal. Subsequent launches reuse up-to-date tools. The
packaged app includes the runtime.

- `make tools` builds `packages/cell-ui/librzui.1.dylib`, `build/commands/rzui`,
  `build/commands/rzui-vm` and their support files without opening a window.
- `make clean` removes that library, `build/commands/` and the temporary
  build files in `build/rzui-tmp/`. It preserves app bundles and examples.
  Make keeps the compiler cache in `build/rzui-tmp/cache/` unless you set
  `RINZU_CACHE_DIR` yourself.

To run a command with the staged SDK after building the tools, pass its
arguments to the launcher. All arguments after `-e` belong to the command.

```sh
sh scripts/run-terminal.sh --working-directory . -e /bin/zsh -f
```

To use the Rinzu CLI directly, sync the SDK once after cloning or updating
the dependency. Direct `rinzu run` and `rinzu test` commands use the release
declared in [rinzu.toml](rinzu.toml).

```sh
rinzu modules sync
rinzu run .
```

When upgrading a checkout with an existing `rinzu.lock`, run `rinzu lock .`
before starting the terminal. Run `make clean` once to
rebuild the CLI, VM and client library with the new toolchain.

### Develop with a local macOS SDK

Run `make local` to use the working tree at `../../rinzuModules/rinzu-macos`,
including uncommitted edits. Quit the app and run `make` to return to the
pinned release. Each launch uses a temporary project, so switching leaves
`rinzu.toml` and `rinzu.modules.lock` unchanged and needs no `make clean`.

For a different checkout, set `RINZU_MACOS_SDK` for one command. The Make
launcher, app bundle and display fixture resolve relative paths from the
repository root.

```sh
RINZU_MACOS_SDK=/path/to/rinzu-macos make
RINZU_MACOS_SDK=/path/to/rinzu-macos ./scripts/bundle-app.sh build/Local.app
```

If you exported the variable in your shell, run `unset RINZU_MACOS_SDK`
before using the release again.

## Build a macOS app with the Cell UI tools

```sh
mkdir -p build
./scripts/bundle-app.sh "build/Rinzu Terminal.app"
open "build/Rinzu Terminal.app"
```

Use a fresh output path for each bundle. The app contains the precompiled
CLI and VM in `assets/cell-ui/rzui-tools`, their runtime files and sandbox
policy, the offline API reference, five editable v2 scripts, seven prebuilt Cell UI examples and
`librzui.1.dylib` with its public header.

The terminal checks the app signature and verifies the tool manifest before
exposing `rzui` and `rzui-vm` through a private session directory.
For the fastest first run, use a location where other accounts cannot replace
the app, such as a private `~/Apps` directory. A group-writable parent
directory or an access grant in a parent ACL triggers a verified copy in
your own cache.
No script input or generated code is stored in the app.

The [Cell UI SDK](packages/cell-ui), [launcher](commands/rzui/compat/tool.sh)
and [example sources](examples/cell-ui) are available in the checkout.
For development, build each example explicitly under `build/examples`.

## Run a single file in a pane

The [RZUI VM](packages/rzui-vm/README.md) runs version 2 scripts in an isolated worker.
The packaged terminal puts `rzui` on the shell's `PATH`. Start scripts with
`rzui 2;`. For older files, follow the [migration instructions](packages/rzui-vm/README.md#診断と移行).
The CLI rejects `--trusted` and the launcher rejects `tool.sh run`.
Build ordinary Rinzu projects separately in your development environment.

Run `rzui capabilities --json` to check whether the foreground pane can open
a panel. The [query](packages/rzui/src/capabilities.rinzu) leaves
existing panels and input routing unchanged. Check `available` before using
`session.busy`. The application checks access again when opening a panel.

For a table or interactive controls, save one `ui` object from the
[examples](commands/rzui/spec/examples.json) as `view.json`. Run
`rzui check --ui view.json` and `rzui run --ui view.json`. Both commands
accept `-` for standard input. The worker accepts data only in this mode.

`rzui check` accepts a UTF-8 script file or standard input up to 256 KiB.
When `script.run` is true, use `rzui run` to draw directly from the shell.
Inside the packaged app, try
[Hello](examples/rzui-vm/hello.rzui) through a pipe and
[Orbit](examples/rzui-vm/orbit.rzui) from a file. Press Esc to close each example.

```sh
samples="${RINZU_CELL_UI_TOOL%/*}/../rzui"
rzui check - < "$samples/hello.rzui"
cat "$samples/hello.rzui" | rzui run -
rzui check "$samples/orbit.rzui"
rzui run "$samples/orbit.rzui"
```

The same commands work with [Flock](examples/rzui-vm/flock.rzui) and
[Fluid](examples/rzui-vm/fluid.rzui). Click and drag to steer the flock or stir
the ink. Space pauses or resumes these two simulations. In
[Layers](examples/rzui-vm/layers.rzui), select an orbit and adjust its speed
using the slider. This example requires a panel with layer support.

For a source checkout, [start the terminal with Make](#run). The shell in
each pane picks up `rzui` from `build/commands/` at startup.

## Keep a panel open while using the original shell

When `rzui capabilities --json` reports `session.keep` and the slot is free,
run `rzui show --keep --ui view.json`. The command prints a provisional
`starting` response with an ID and returns control to the same shell. Use
that ID for subsequent commands from a foreground job in the same pane.

On the first valid frame the window grows to the right, keeping the shell
grid and existing splits in place. Leave room for 56 columns plus padding.
In full screen or without enough space, the command returns `unavailable`.
A competing reservation in the same tab returns `busy`. Closing an
automatically expanded panel restores the original frame unless you moved
or resized the window.

```sh
rzui status --keep ID
rzui update --keep ID --if-revision 1 --data - < changes.json
rzui close --keep ID
```

Wait for `active` and use the current revision for changes. Check the reason
on `failed`. A second panel returns `busy`. Click the panel to give it focus
and press Esc to dismiss it, or click the shell to resume typing there.
The terminal accepts component data in this mode. MCP and delegated
operations keep their existing lifetime and scope.

## Keep a panel open during a conversation

### How an agent learns RZUI

Configure an MCP client to run `rzui mcp` over stdio. Start the agent
directly from a shell in Rinzu Terminal. The agent launches
the server, which advertises nine tools and a short workflow. The model can
discover the panel without a tool name in the prompt. Try asking it to
list failing tests and let you choose which one to fix. Tool calls may
require approval.

The terminal puts `rzui` on the shell's `PATH`. A client with only shell
access can use the [panel skill](commands/rzui/skills/rzui-panel/SKILL.md)
or read `rzui --help` once it knows about the command. The terminal does
not edit client profiles, shell startup files or project instructions.
**Shared background servers are unsupported.** A shared process can belong
to a different pane even when its query succeeds.

### Example setup for Codex CLI

Keep your usual Codex settings, login and history. Leave `CODEX_HOME` unchanged.
Copy [the zsh example](examples/codex/init.zsh) to
[`~/Library/Application Support/Rinzu Terminal/init.zsh`](docs/user-guide.md#zsh-startup).
If the file already exists, replace the old example or merge the function
into your setup. The example skips existing `codex` aliases and functions.
You can leave `~/.zshrc`, `~/.codex/config.toml` and project files untouched.

Open a new Rinzu Terminal zsh pane and run [Codex in the foreground](https://developers.openai.com/codex/cli/reference/)
from any directory. The example recognizes `--no-daemon` anywhere before
the `--` separator. For example, both commands enable the panel.

```sh
codex --no-daemon
codex -m gpt-6.2-sol --no-daemon
```

Check `/mcp` for `rzui`. The function passes the executable supplied by the
terminal as a [one-off configuration override](https://developers.openai.com/codex/config-advanced/#one-off-overrides-from-the-cli).
The [tool timeout](https://developers.openai.com/codex/mcp/) allows up to
120 seconds to answer a question. Other terminals and launches without
`--no-daemon` keep their usual MCP configuration. To bypass the function
for a single launch, run `command codex --no-daemon`.

RZUI marks capabilities, descriptions, status and event queries with the
[MCP read-only hint](https://modelcontextprotocol.io/specification/2025-11-25/schema#toolannotations).
The client controls approvals. Validation starts a restricted worker, so it
stays outside that group.

### Panel operations

| Goal                   | MCP tool                                         | CLI equivalent                       |
| ---------------------- | ------------------------------------------------ | ------------------------------------ |
| Check the current pane | `ui_capabilities`                                | `rzui capabilities --json`           |
| Learn the workflow     | `ui_describe` with topic `guide`                 | `rzui describe guide --json`         |
| Find a view to adapt   | `ui_describe` with `examples` or `components`    | `rzui describe examples --json`      |
| Validate a view        | `ui_check` with `ui`                             | `rzui check --ui - --json`           |
| Get one answer         | `ui_ask` with `ui`                               | `rzui ask --ui -`                    |
| Keep a view open       | `ui_show`, then `ui_status` with the returned ID | `rzui show --ui -`, `rzui status ID` |

The [guide](commands/rzui/skills/rzui-panel/SKILL.md), examples and schemas
work offline. Look for `available` and `session.application` to be true and
`session.busy` to be false before opening a new application panel. Check
for `active` after `starting`. For one choice, accept only an `itemId` with
`status` set to `confirmed` and `source` set to `user`.

The terminal verifies that each request comes from a descendant of the
pane's foreground application. Shell tools and stdio servers may run in
their own process groups or sessions. On the first display request, the
terminal starts a panel manager. It releases the panel when the application
exits or loses the foreground. Use `rzui close ID` to dismiss it earlier.

The application decides how to tell its model about RZUI and how to allow
local socket access in its sandbox. Give tools access to the current
`rzui` executable through `PATH` or an absolute path. The CLI, MCP server
and Cell UI library discover the terminal when they connect. The terminal
no longer exports `RINZU_CELL_UI_QUERY` or `RINZU_UI_SOCKET`. Old values
are ignored. Restart the terminal and use matching client binaries when
upgrading. Query and drawing use separate sockets and may need separate
permissions.

If the terminal cannot associate the request with a foreground application,
`capabilities` reports `denied`. A socket permission alone cannot identify
the pane. The terminal does not select a pane based on focus or recency.

| Discovery result            | Next step                                                                                             |
| --------------------------- | ----------------------------------------------------------------------------------------------------- |
| `permission-denied`         | Use the application's normal approval flow for this operation.                                        |
| `stale-socket`              | The socket refused the connection. Start a fresh foreground session in the current pane.              |
| `no-query` or `unreachable` | Check that the current client and terminal are installed and the terminal is running.                 |
| `denied`                    | Run the tool from the foreground application in this pane. An unrelated daemon cannot claim the pane. |
| `session.busy`              | Leave the current panel in place.                                                                     |
| `script.run: false`         | Use a [JSON component](commands/rzui/spec/components.json) with `--ui`.                               |

Use `ui_update` or `rzui update ID --if-revision N --data -` to apply JSON
changes and `ui_events` or `rzui events ID --after 0` to read selections.
Close your panel with `ui_close` or `rzui close ID`. A one-time question
closes after an answer, cancellation or timeout.

### Interactive drawings

When `session.application` and `script.run` are true, agents can write RZUI 2 directly. See the
[interactive example](commands/rzui/spec/examples.json) and the `script`,
`canvas` and `events` topics. Validate source with `ui_check` and send the
same string to `ui_show` as `script`. The CLI equivalents are
`rzui check - --json` and `rzui show --script -`. The terminal enforces
the same drawing limits on both paths, including when a client skips the check.

Use a positive `fps` and advance the animation by `dt` in `on update`.
Animations have no cumulative CPU time limit. The manager slows expensive
drawings by waiting before the next frame. A hidden panel waits for its
viewport to return. Click the panel to focus it and press Esc or Ctrl-C to
close it. Closing the pane or losing the foreground application also ends
the drawing.

The drawing handles keys, clicks and animation locally. Only the manager reports lifecycle and
revision information. A drawing cannot send notifications or return the
contents of its panel. To ask for a decision, close the drawing and use a
separate `ui_ask` with fixed choices. Keep confidential input out of drawings.
A script can still change what it displays, when it stops and how long it runs.

Generated drawings require a foreground application manager. A retained
shell panel, an explicit grant and a delegated session do not enable them.

### Explicit grants

`rzui agent -- PROGRAM ARGS...` remains available for explicit ownership
within one foreground job. An expired or missing explicit grant never
falls back to the application's panel.

To give a program a restricted set of operations and a deadline, launch it
from the foreground with explicit operations and a lifetime. For example,
`rzui delegate --allow show,status,events,close --ttl-ms 60000 -- PROGRAM`
allows those four operations for up to one minute. The panel closes when
the grant expires. The conversation can continue in text.

## Write a Cell UI command

Create a new directory in a pane of the packaged terminal.

```sh
/bin/sh "$RINZU_CELL_UI_TOOL" init ./my-pane
rzui check ./my-pane/main.rzui
rzui run ./my-pane/main.rzui
```

Press Esc to return to the shell. Edit `on draw()` in
[main.rzui](examples/rzui-vm/hello.rzui) and check it again.
Existing directories and links are left untouched.

## Use the Cell UI API from other languages

The packaged macOS app sets `RINZU_CELL_UI_LIBRARY` to `librzui.1.dylib`
and `RINZU_CELL_UI_INCLUDE` to the directory containing `rzui.h`. Use the C
ABI through your language's FFI. The Rinzu, C, and Python examples share the
frame builder in the client library. Call `rzui_frame_begin`, add runs with
`rzui_frame_add`, and offer the result with `rzui_frame_submit`. Use
`rzui_submit` to submit a run array in one call. The local RZUI byte protocol
is also available to clients.
[C header](packages/cell-ui/include/rzui.h) · [C example](examples/cell-ui/hello.c) · [Python example](examples/cell-ui/hello.py)

`make` builds the library for direct C API access. To build only the library,
run `./scripts/build-cell-ui.sh` from the repository root. The source examples
are `examples/cell-ui/hello.c` and `examples/cell-ui/hello.py`.

From the checkout, run the Python `ctypes` example in a foreground pane.

```sh
python3 "examples/cell-ui/hello.py"
```

You can also compile and run the C example.

```sh
clang -I "$RINZU_CELL_UI_INCLUDE" \
  "examples/cell-ui/hello.c" "$RINZU_CELL_UI_LIBRARY" \
  -Xlinker -rpath -Xlinker "${RINZU_CELL_UI_LIBRARY%/*}" -o hello-cell-ui
./hello-cell-ui
```

Press Esc to return to the shell in both examples.

## Run the Rinzu cell UI examples

In a foreground shell inside Rinzu Terminal, run one of the bundled examples.

```sh
/bin/sh "$RINZU_CELL_UI_TOOL" example hello
/bin/sh "$RINZU_CELL_UI_TOOL" example table
/bin/sh "$RINZU_CELL_UI_TOOL" example motion
/bin/sh "$RINZU_CELL_UI_TOOL" example panel
/bin/sh "$RINZU_CELL_UI_TOOL" example ripples
/bin/sh "$RINZU_CELL_UI_TOOL" example flock
/bin/sh "$RINZU_CELL_UI_TOOL" example fluid
```

Each example is a separate Rinzu package with its own executable entry point.
[Compile and run each example independently](examples/cell-ui/README.md)

Hello appends submitted messages to a scrolling log. Table lets you select a
row with the arrow keys or a click and open it with Enter. Motion shows
bouncing shapes and two waves with an accepted-frame rate and interval chart.
Use the arrow keys or click the left plot to move the marker. Press Esc to exit.

[Panel](examples/cell-ui/panel/src/main.rinzu) and [Ripples](examples/cell-ui/ripples/src/main.rinzu)
keep the original PTY visible. Drag inside Ripples to move the wave center.
Press Ctrl-C in the original PTY or click the panel and press Esc to close it.

Click or drag in [Flock](examples/cell-ui/simulations/src/flock.rinzu) to
attract the fish. Up and Down change their number, Left and Right their speed.
Drag in [Fluid](examples/cell-ui/simulations/src/fluid.rinzu) to stir the ink.
Each stroke switches colors. In either panel, Space toggles the simulation
and Esc returns to the shell.

The packaged app runs prebuilt examples. Launching the same example again
in a session reuses a verified copy until the terminal closes.

Hello, Table, and Motion reimplement the cell layouts and core interactions from the
TUI SDK examples. [Hello](https://github.com/vercel-labs/tui/blob/main/examples/hello.ts),
[Table](https://github.com/vercel-labs/tui/blob/main/examples/table.ts),
[Motion](https://github.com/vercel-labs/tui/blob/main/examples/motion.ts)

## Documentation

- Windows, tabs, panes, and settings. [User guide](docs/user-guide.md)
- Shell sessions and rendering. [Architecture](docs/architecture.md)
- [Build and run the Cell UI examples](examples/cell-ui/README.md)
- [Run the single-file RZUI scripts](#run-a-single-file-in-a-pane)
- [RZUI language reference](packages/rzui-vm/README.md) and [panel controls](commands/rzui/skills/rzui-panel/SKILL.md)

## License

Rinzu Terminal is distributed under the MIT License. [MIT License](LICENSE)

[Unicode data license](LICENSES/Unicode-3.0.txt)
