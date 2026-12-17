# Build the Rinzu Cell UI examples

Hello, Table, Motion, Panel, Ripples, Flock, and Fluid are separate Rinzu applications. Each has its own
manifest and `main`. They use the Cell UI source SDK for drawing and link
the same public `librzui.1.dylib` as C and Python clients.

## Build the local Rinzu toolchain

Use an Apple Silicon Mac running macOS 14 or later, Xcode, and the Rust
toolchain specified by the Rinzu checkout. From the Rinzu Terminal repository
root, build the sibling Rinzu checkout containing `rinzu.unicode`, `rinzu.int`,
`rinzu.bytes.endian`, and `rinzu.option.require`. The toolchain supplies
grapheme segmentation and column widths for the terminal and the examples.

```sh
rinzu_source="$(cd ../../rinzu && pwd -P)"
(cd "$rinzu_source" && cargo build --locked --target-dir target -p rinzu-driver --bin rinzu)
export PATH="$rinzu_source/target/debug:$PATH"
```

Adjust `rinzu_source` if your checkouts have a different layout.

## Build and open Rinzu Terminal

Follow the [macOS SDK setup](../../README.md#run) for the host app.
From the Rinzu Terminal repository root, choose a new output path for the app.

```sh
mkdir -p build
./scripts/bundle-app.sh "$PWD/build/Rinzu Terminal.app"
open "$PWD/build/Rinzu Terminal.app"
```

The client library discovers the running terminal for each connection.
Run the client from a foreground job in a pane. C and Python clients can
locate the bundled library through `RINZU_CELL_UI_LIBRARY`. No socket
address needs to be passed to the application.

## Compile each application

From the repository root, run the library build once, then select the examples
to compile. This uses the same [build script](../../scripts/build-cell-ui.sh)
as the app bundle. It writes `packages/cell-ui/librzui.1.dylib` next to the
SDK manifest. You can build examples without building the entire app.

```sh
./scripts/build-cell-ui.sh
mkdir -p build/examples
rinzu build ./examples/cell-ui/ripples --output "$PWD/build/examples/ripples"
rinzu build ./examples/cell-ui/panel --output "$PWD/build/examples/panel"
rinzu build ./examples/cell-ui/hello --output "$PWD/build/examples/hello"
rinzu build ./examples/cell-ui/table --output "$PWD/build/examples/table"
rinzu build ./examples/cell-ui/motion --output "$PWD/build/examples/motion"
rinzu build ./examples/cell-ui/flock --output "$PWD/build/examples/flock"
rinzu build ./examples/cell-ui/fluid --output "$PWD/build/examples/fluid"
```

Keep each executable alongside its generated `*.source-packages` and
`*.resources` directories. Rinzu packages the linked library in
`*.source-packages`.

## Run inside a pane

Try `/bin/sh "$RINZU_CELL_UI_TOOL" example panel` in a bundled terminal
or run `./build/examples/panel` from the repository. Panel keeps the original
PTY alongside a small status view. Press Ctrl-C in the PTY to exit.
Use [`ui.launchPanelTracked`](../../packages/cell-ui/src/program.rinzu)
to track drag and release events against the targets drawn in a panel.

In a foreground shell in the bundled app, go to the Rinzu Terminal repository
root and run any of these executables.

```sh
./build/examples/hello
./build/examples/table
./build/examples/motion
```

In Hello, type a message and press Enter to add it to the log. In Table, use
the arrow keys or click a row, then press Enter to open its details. If the
selection cannot be verified, check the row named in the footer and press
Enter again to confirm it. In Motion,
move the marker with the arrow keys or click the left plot. Press Esc in any
example to return to the shell.

Ripples uses the same panel mode. Drag the wave center, then press Esc
while the panel has focus. The source uses `frame.pixels` with an RGB
callback. For a ready-made RGBA8 image, call `frame.rgba(width, height, bytes)`.

Flock and Fluid each reuse a 180 × 180 `ui.PixelBuffer`. Click in the panel
to focus it. In Flock, click or drag to move the feeding point. Up and Down
change the population by eight (8–64), Left and Right change the speed (1–4).
The turquoise and orange bars show those settings. In Fluid, drag to inject
color and move the surrounding ink. Successive strokes alternate warm and cool
pigments. Space pauses or resumes time and Esc closes the panel. While
paused, both examples redraw only on changes from input or resizing.
Resizing preserves the simulation and ends the current drag.

The [shared simulation code](simulations/src/scenes.rinzu) also drives the
[fixed-step replay](../../tests/acceptance/cell-scenes/src/main.rinzu).
The [Script replay test](../../tests/acceptance/rzui_replay.py) compares
the same 180 steps against the reference images.

The app includes a prebuilt copy of each command. Source packages live in the checkout.
The launcher verifies the archive before extraction and checks the selected
command and all runtime files against the SHA-256 manifest on every launch. An incomplete or damaged copy triggers a private, single-use
extraction. The terminal discards the shared files when its broker closes.
To save a compiled example's runtime report, set `RINZU_EVIDENCE_OUTPUT`
to a writable file path before launching it. By default only diagnostics
go to standard error.

```sh
/bin/sh "$RINZU_CELL_UI_TOOL" example hello
/bin/sh "$RINZU_CELL_UI_TOOL" example table
/bin/sh "$RINZU_CELL_UI_TOOL" example motion
/bin/sh "$RINZU_CELL_UI_TOOL" example panel
/bin/sh "$RINZU_CELL_UI_TOOL" example ripples
/bin/sh "$RINZU_CELL_UI_TOOL" example flock
/bin/sh "$RINZU_CELL_UI_TOOL" example fluid
```

[Cell UI SDK source](../../packages/cell-ui/src/cell_ui.rinzu) · [Public C API](../../packages/cell-ui/include/rzui.h) · [C](hello.c) · [Python](hello.py)
