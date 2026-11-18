# Rinzu Terminal application guide

## Using the window

Rinzu Terminal opens an interactive login shell in your home directory.
It uses the shell named by SHELL and falls back to /bin/zsh. Enter a
command in the field below the display and press Return. The Interrupt
button sends Ctrl-C through the PTY. Commands share the shell's current
directory, environment, and job state until you run exit or close the window.

The output uses a fixed cell grid drawn with CoreText text textures and
Metal. It displays Unicode graphemes, foreground and background colors,
bold and dim text, and a steady terminal cursor. The command field supports
ordinary line-oriented commands. Pointer selection, history navigation,
cursor blinking and per-key input for full-screen programs are later work.

## Build and package

Use Apple Silicon macOS with Xcode and the published Rinzu v0.4.0
toolchain. The portable module lock pins the external rinzu.macos v0.1.0
SDK.

```sh
rinzu modules sync
rinzu check .
rinzu bundle . --output "build/Rinzu Terminal.app"
open "build/Rinzu Terminal.app"
```

## Application structure

- **Window and controls** live in [src/main.rinzu](../src/main.rinzu).
  The AppKit SDK supplies the window, text controls and event dispatch.
- **Initial renderer** lives in [src/renderer.rinzu](../src/renderer.rinzu).
  The renderer and canvas share one Metal device. Textures are rasterized
  at the current backing scale, and released after GPU completion. The
  scope stops and joins drawing before fonts are released. Output and
  resize invalidate the canvas; its frame clock pauses while idle or hidden.
  The initial 8 by 16 point grid is capped at 128 rows and 255 columns.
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
