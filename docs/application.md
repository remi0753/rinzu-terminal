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
bold and dim text, SGR decorations and a blinking terminal cursor. Arrow keys follow the
shell application's normal/application cursor mode. Drag to select text, scroll
to browse history, and use Edit/Copy, Edit/Paste or their Command shortcuts.
Command-click an OSC 8 link to open an allowed web or mail URL. Large or risky
pastes require confirmation. Terminal-requested clipboard access requires a
separate permission for each request.

The application connects the normal macOS text system and accessibility text
queries. Kitty keyboard, modifyOtherKeys, focus and mouse reports follow the
foreground application's requested modes.
[Input behavior and verification](text-input.md) records the physical-input
results and the remaining accessibility checks.

Verified zsh, GNU bash, fish and Nushell resources provide prompt, command,
status and cwd metadata while preserving user startup files and hooks.
Apple's `/bin/bash` starts normally without automatic injection.
[Shell integration](shell-integration.md) describes fallback and terminfo.

## Font settings

The default font is Menlo-Regular at 13 points. Set `RINZU_TERMINAL_FONT` to a
complete JSON record when starting the product, for example:

```sh
RINZU_TERMINAL_FONT='{"name":"Monaco","size":18,"ligatures":false,"axes":[]}' rinzu run .
```

`name` is a PostScript face name. Each optional entry in `axes` has a numeric
CoreText axis `identifier` and finite `value` within the selected font's published
range. Unsupported axes are rejected. [Rendering](rendering.md#font-configuration-and-replacement)
describes bounds, style fallback and the Rinzu `Pane.configureFont` / `reloadFont`
APIs for live changes. OS font changes now trigger automatic catalog/atlas
rebuilding. Missing fonts use a fallback while preserving the requested setting
for later restoration. A settings editor remains future work.

## Display preferences and recovery

System contrast, differentiation without color and reduced motion affect only
presentation. Stored terminal colors and text are unchanged. Font, display,
wake and device notifications use the same owned environment route. Repeated GPU
failures pause automatic work after three attempts; explicit recovery or a real
visibility/focus resume can restart it. [Rendering lifecycle](rendering-lifecycle.md)
describes the shared frame queue, ownership and diagnostics.

## Search rendering API

The Rinzu `Pane.search(query, selectedIndex)` API displays ordinary and selected
matches from the live terminal. Use `-1` for no selected result, then
`selectSearchMatch(index)` to choose one, or `clearSearch()` to remove marks.
Results contain ranges only and become inactive when their source content
changes. [Search projection](rendering.md#search-result-projection-and-fills)
describes publication and viewport bounds. A history-search panel and its
keybindings are later work.

## Build and package

Use Apple Silicon macOS with Xcode and a Rinzu 0.4.0 toolchain that includes
`rinzu.bytes.packInt64LE`. The manifests select the qualified local
rinzu.macos SDK revision listed in `tests/macos-sdk.json`.

```sh
rinzu modules sync
python3 -B tools/check_macos_sdk.py
rinzu bundle . --output "build/Rinzu Terminal.app"
open "build/Rinzu Terminal.app"
```

`rinzu bundle` checks the program and signs the app. Use a fresh output path
for each build. To reopen the same build, launch its bundle directly.
Set `RINZU_COMPILE_TIMINGS=1` to report compiler phase timings on stderr.

Rinzu source commit `bfe2b2aa` shares validated frontend results across
`rinzu check`, `run`, `build`, and `bundle`. When the generated C translation
unit and its compiler inputs match, AOT builds reuse its object file. Each
bundle still verifies current inputs, links, and signs the new app.

On an Apple M1, the previous toolchain built the signed product in 499.4 s
with an empty cache. The updated toolchain took 500.3 s when it had to check
the frontend and compile the generated C. Rebuilding the same sources to
fresh output paths took 28.3 s and 27.4 s. Both rebuilds reused the checked
frontend and runtime object and passed bundle verification.

After editing one string in the application entry, `rinzu check` took 77.2 s
and reused the frontend results for 13 dependencies. The signed product also
passed relocation, shell startup, signal shutdown, and resource checks.

### Cold-build comparison

Rinzu `fb91ad02` runs Error contract checks and Future responsibility analysis
concurrently after Error inference converges. Before the change, those two
passes took 196.4 s in total across the desktop SDK and the linked application.
Their combined elapsed time fell to 161.6 s.

Each of the following measurements used the same application sources,
rinzu.macos SDK, Xcode, and Apple M1. Each run started with empty Rinzu and
Clang caches. The total includes linking and signing the application.

| Phase                 | Before (`bfe2b2aa`) | After (`fb91ad02`) |
| --------------------- | ------------------: | -----------------: |
| Frontend              |             269.5 s |            231.6 s |
| Clang for generated C |             111.2 s |            109.3 s |
| Signed product bundle |             421.4 s |            382.1 s |

The initial build was 39.3 s faster in this comparison. The compiler's
232 targeted tests included a regression for diagnostic priority and source
ranges when both analyses report errors. A rebuild took 27.3 s with both the
frontend and generated C object restored from cache.
The cold bundles had matching AOT function and native-call metadata. The
relocated product passed shell startup, signal shutdown, signature, and
resource checks.

## Application structure

Application behavior and rendering geometry are implemented in Rinzu so that
this project can measure the language's current capabilities. Native code is
reserved for necessary OS/FFI operations exposed through general-purpose SDK
APIs. Cell-mask selection and rasterization are Rinzu application code.

- **Application entry** lives in [src/main.rinzu](../src/main.rinzu).
  The entry runs the shared [desktop package](../packages/desktop), which
  owns the one-window/one-pane lifecycle and routes native events. Only
  content-view resize events change terminal dimensions.
- **Initial renderer** lives in [renderer.rinzu](../packages/desktop/src/renderer.rinzu).
  The renderer and canvas share one Metal device. Textures are rasterized
  at the current backing scale and cached across completed frames. The
  scope stops and joins drawing before fonts are released. Output and
  resize invalidate the canvas; its display-paced frame clock pauses while idle
  or hidden. Bounded device recovery rebuilds resources after physical settlement,
  preserving the surface and terminal content.
  A shared grid uses CoreText layout metrics and rounds each device-pixel
  edge independently. It is capped at 128 rows and 255 columns.
- **Glyph storage** lives in [glyph-cache.rinzu](../packages/desktop/src/glyph-cache.rinzu).
  The persistent cache holds at most 512 entries and 8 MiB of shared atlas
  pages. Current-frame entries are pinned against eviction. Overflow uses
  at most 64 MiB of frame-local atlas pages, retired after GPU completion.
  [Atlas placement](../packages/desktop/src/atlas.rinzu) separates mask and
  color pages, clears gutters and reuses retired slots. Coverage uses R8
  storage; canonical native color uses straight RGBA8 sRGB. A scale change starts
  a new generation, and color glyphs retain their native colors.
- **Partial painting** retains prepared rows and a pair of opaque frame images.
  Local edits rebuild affected rows and repaint their old/new ink bounds while
  preserving neighboring overhang. The image pair is limited to 64 MiB and
  released when hidden; larger surfaces use direct full repaint. Unchanged
  exposures reuse the image. [Rendering](rendering.md#retained-partial-painting)
  describes bounds, physical publication and retry behavior.
- **Cell geometry** lives in [packages/cell-mask](../packages/cell-mask).
  A reviewed 434-scalar Box/Block/Braille/Powerline set uses exact device-cell
  alpha geometry. Wide cells, multi-scalar graphemes and other text keep
  CoreText fallback. The same atlas and GPU lifetime apply to both paths.
- **Presentation admission** lives in [presentation.rinzu](../packages/desktop/src/presentation.rinzu).
  Row identity/revision, palette generation and cursor state determine
  whether output needs a new frame. DEC 2026 holds the latest complete
  snapshot until reset or a one-second timeout. Only an active hold needs
  the scope-owned timeout job. A physical resize still requests a frame
  when its row and column counts remain unchanged.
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

`Pane.select(startRow, startColumn, endRow, endColumn)` publishes an inclusive
selection in document coordinates, including history. Backwards and wide-cell
endpoints share the copy operation's normalization. `clearSelection` removes the
fill; `publishSelection` accepts a generation and an owned `SelectionSnapshot`
from the same terminal. Selection changes request a frame independently of PTY
output and compose beneath search highlights. The current API is the rendering
foundation for phase 5 pointer, auto-scroll and clipboard integration.

`Pane.preedit(text, selectionLocation, selectionLength)` publishes rendering-only
marked text using UTF-16 selection offsets. `clearPreedit` removes it, and
`publishPreedit` accepts an owned snapshot with a monotonic publication generation.
`preeditCaret(scale)` returns the active caret's device-pixel rectangle in the
terminal view. Old cursor/content/viewport generations retire the composition.
The buffer never changes terminal cells or sends PTY input; native IME
commit/cancel and candidate screen-coordinate conversion remain phase 5 work.

The phase 5 [text input controller](text-input.md) now exposes `Pane.inputBinding`,
`routeInput`, `deliverInput` and `setInputEnabled`. It owns raw/menu/text-system
routing, preedit/commit/cancel, duplicate and stale rejection, permission epochs
and bounded FIFO admission in Rinzu. OS IME/AX callback integration remains a
separate checkpoint; the public SDK stays at v0.2.0.

The title resource is resolved through the bundle in AOT. For JIT, run
from the repository directory or set `RINZU_TERMINAL_RESOURCE_ROOT` to its
absolute path. [Desktop acceptance](desktop-acceptance.md) describes the
isolated JIT/AOT and `open` checks.

[Rendering work](rendering.md) records the phase 4 implementation and remaining
CoreText, atlas, color, recovery and performance gates.
