# Rinzu Terminal

Rinzu Terminal is a macOS terminal built with Rinzu. Each pane runs its own
interactive login shell. Use native tabs and split panes to organize sessions
across windows.

## Requirements

- Apple Silicon Mac running macOS 14 or later, with Xcode.
- A local Rinzu build with `rinzu.unicode`, `rinzu.int`, `rinzu.bytes.endian`, and `rinzu.option.require`.
  [Build the local toolchain](examples/cell-ui/README.md#build-the-local-rinzu-toolchain)

## Run

Run these commands from this repository. The first sync downloads
[rinzu.macos v0.5.4](https://github.com/remi0753/rinzu-macos/releases/tag/v0.5.4)
and checks it against `rinzu.modules.lock`. The packaged app includes the runtime.

```sh
rinzu modules sync
rinzu run .
```

When upgrading a checkout with an existing `rinzu.lock`, run `rinzu lock .`
between the two commands. Building from source still requires the local
Rinzu toolchain listed above.

## Build a macOS app with the Cell UI tools

```sh
mkdir -p build
./scripts/bundle-app.sh "build/Rinzu Terminal.app"
open "build/Rinzu Terminal.app"
```

Use a fresh output path for each bundle build. Build Rinzu with support for
`executableResources` and precompiled script functions. The script packages the local
Rinzu toolchain, the Cell UI SDK, the example and starter sources, and
`librzui.1.dylib` with its C header. Use this script to build an app that can
launch the bundled examples or run executables built from them.

The signed app contains the RZUI command, declaration parser, script host and
their runtime files in `assets/cell-ui/rzui-tools`. The terminal verifies the
files before exposing the three commands through a private session directory.
For the fastest first run, use a location where other accounts cannot replace
the app, such as a private `~/Apps` directory. A group-writable parent
directory or an access grant in a parent ACL triggers a verified copy in
your own cache.
No script input or generated code is stored in the app.

The [Cell UI SDK](packages/cell-ui), [launcher](commands/rzui/compat/tool.sh),
[starter](templates/cell-ui), and [examples](examples/cell-ui) live in separate
source directories. The build assembles them under `assets/cell-ui` in the app.
When running from source, the same launcher builds the library in a temporary
directory for `init` and `example`. Keep the local Rinzu compiler on `PATH`.

## Run a single file in a pane

The [RZUI VM](packages/rzui-vm/README.md) runs version 2 scripts in an isolated worker.
The commands below describe the current v1 comparison build. At VM4-04 we will
remove the old script engine, its build tools and launch options, including
`--trusted`. All subsequent RZUI development, tests and distribution will use
the VM. The public Cell UI C ABI remains available.

The packaged terminal puts `rzui` on the shell's `PATH`. Run a reviewed
Rinzu application with `rzui run --trusted main.rinzu`. This grants the
program your usual shell privileges. The command prepares a temporary
project with the bundled SDK and removes it on exit.

`rzui check` accepts a UTF-8 script file or standard input up to 256 KiB.
Automatic script execution stays disabled. Use the restricted worker only
with reviewed development examples. Inside the packaged app, try
[Hello](examples/rzui/hello.rzui) through a pipe and
[Orbit](examples/rzui/orbit.rzui) from a file. Press Esc to close each example.

```sh
samples="${RINZU_CELL_UI_TOOL%/*}/../rzui"
rzui check - < "$samples/hello.rzui"
cat "$samples/hello.rzui" | RINZU_RZUI_DEVELOPMENT=1 rzui run -
rzui check "$samples/orbit.rzui"
RINZU_RZUI_DEVELOPMENT=1 rzui run "$samples/orbit.rzui"
```

The same commands work with [Flock](examples/rzui/flock.rzui) and
[Fluid](examples/rzui/fluid.rzui). Click and drag to steer the flock or stir
the ink. Space pauses or resumes these two simulations.

Build the CLI with a matching Rinzu checkout whose `__script-host prepare`
produces `jit-functions.bin`. The build uses Cargo's local dependency cache
and Apple's Command Line Tools. It precompiles the event loop and common
drawing functions with the bundled host. Each run checks the current script
and compiles any remaining functions without external build tools.

```sh
export RINZU_SOURCE="$(cd "${RINZU_SOURCE:-../../rinzu}" && pwd)"
cargo build --offline --locked --release --manifest-path "$RINZU_SOURCE/Cargo.toml" --bin rinzu
export PATH="$RINZU_SOURCE/target/release:$PATH"
./scripts/build-rzui.sh
rinzu run .
```

## Write a Cell UI command

From any directory in a shell inside the packaged Rinzu Terminal, create a
project and run it.

```sh
/bin/sh "$RINZU_CELL_UI_TOOL" init ./my-pane
cd ./my-pane
/bin/sh "$RINZU_CELL_UI_TOOL" run .
```

Press Esc to return to the shell. Edit the `draw` function in `src/main.rinzu`
and run the same command to see your change. `init` copies the Cell UI SDK,
its shared library, and the source template into the new project. Rinzu
links that copy at build time. You can move the project and use any name
for its directory.
[Starter source](templates/cell-ui/src/main.rinzu)

## Use the Cell UI API from other languages

The packaged macOS app sets `RINZU_CELL_UI_LIBRARY` to `librzui.1.dylib`
and `RINZU_CELL_UI_INCLUDE` to the directory containing `rzui.h`. Use the C
ABI through your language's FFI. The Rinzu, C, and Python examples share the
frame builder in the client library. Call `rzui_frame_begin`, add runs with
`rzui_frame_add`, and offer the result with `rzui_frame_submit`. Use
`rzui_submit` to submit a run array in one call. The local RZUI byte protocol
is also available to clients.
[C header](packages/cell-ui/include/rzui.h) · [C example](examples/cell-ui/hello.c) · [Python example](examples/cell-ui/hello.py)

For a terminal started with `rinzu run .`, run `./scripts/build-cell-ui.sh` once
from the repository root before using the C API directly. The source examples
are `examples/cell-ui/hello.c` and `examples/cell-ui/hello.py`.

In a packaged app, run the bundled Python `ctypes` example in a foreground pane.

```sh
python3 "${RINZU_CELL_UI_LIBRARY%/*}/examples/hello.py"
```

You can also compile and run the bundled C example.

```sh
clang -I "$RINZU_CELL_UI_INCLUDE" \
  "${RINZU_CELL_UI_LIBRARY%/*}/examples/hello.c" "$RINZU_CELL_UI_LIBRARY" \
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
- [RZUI development tasks](docs/rzui-todo.md), [verification steps](docs/rzui-plan.md), and [results](docs/rzui-results.md)

## License

Rinzu Terminal is distributed under the MIT License. [MIT License](LICENSE)

[Unicode data license](LICENSES/Unicode-3.0.txt)
