# Rinzu Terminal application guide

## Using the window

Rinzu Terminal opens an interactive login shell in your home directory.
It uses the shell named by SHELL and falls back to /bin/zsh. Type directly
in the terminal and press Return. Backspace, navigation keys, Tab, Escape
and Ctrl-C go through the same PTY input queue. Commands share the shell's
current directory, environment, and job state until you run exit or close
the window. Command shortcuts stay with AppKit.

The output uses a fixed cell grid drawn with CoreText text textures and
Metal. It displays Unicode graphemes, foreground and background colors,
bold and dim text, and a steady terminal cursor. Arrow keys follow the
shell application's normal/application cursor mode. Pointer selection,
history navigation, cursor blinking, IME and extended keyboard protocols
are later work.

## Build and package

Use Apple Silicon macOS with Xcode and the published Rinzu v0.4.0
toolchain. The portable module lock pins the external rinzu.macos v0.1.1
SDK.

```sh
rinzu modules sync
rinzu check .
rinzu bundle . --output "build/Rinzu Terminal.app"
open "build/Rinzu Terminal.app"
```

## Application structure

- **Application entry** lives in [src/main.rinzu](../src/main.rinzu).
  The entry runs the shared [desktop package](../packages/desktop), which
  owns the one-window/one-pane lifecycle and routes native events. Only
  content-view resize events change terminal dimensions.
- **Initial renderer** lives in [renderer.rinzu](../packages/desktop/src/renderer.rinzu).
  The renderer and canvas share one Metal device. Textures are rasterized
  at the current backing scale, and released after GPU completion. The
  scope stops and joins drawing before fonts are released. Output and
  resize invalidate the canvas; its frame clock pauses while idle or hidden.
  The initial 8 by 16 point grid is capped at 128 rows and 255 columns.
- **Keyboard input** lives in [input.rinzu](../packages/desktop/src/input.rinzu).
  Legacy key encoding is terminal code. The macOS SDK supplies owned raw
  text, native key codes, modifiers and repeat state. Up to 256 unaccepted
  frames and 64 KiB wait in FIFO order when the PTY applies backpressure.
  Closing stops admission and clears this queue before the PTY and drawing
  jobs settle.
- **Session** lives in [packages/terminal-session](../packages/terminal-session).
  It reads one persistent PTY, applies output to the grid before returning
  read credit, and queues responses alongside user input. Window resize
  updates PTY geometry and reflows the grid.
- **Terminal core** lives in [packages/vt](../packages/vt). Rinzu code
  implements streaming UTF-8, the VT state table, Unicode 17.0 grapheme
  widths, styled cells, primary and alternate screens, scrollback, and
  protocol replies. Copy, search and screen snapshots use the same grid.
  `Terminal.frame` and `Session.frame` return immutable presentation data
  with resolved RGB colors, viewport rows, whole wide cells and a cursor.
  A retained frame survives output, scroll, resize and session closure.
- **PTY** lives in [packages/pty](../packages/pty). Its native boundary
  opens the macOS PTY, sets up the controlling shell, drives nonblocking
  I/O, applies resize and signals, and reaps the child.

The application ships its parser and Unicode tables as Rinzu data.
[Unicode data license](unicode-license.txt)

The title resource is resolved through the bundle in AOT. For JIT, run
from the repository directory or set `RINZU_TERMINAL_RESOURCE_ROOT` to its
absolute path. [Desktop acceptance](desktop-acceptance.md) describes the
isolated JIT/AOT and `open` checks.
