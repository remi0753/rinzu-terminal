# Phase 3 desktop acceptance

Use Apple Silicon macOS, an unlocked desktop, Metal, Xcode and Rinzu 0.4.0.
Run all repository formatters and their checks before running tests, as
required by AGENTS.md. The runner stages inputs and owns all temporary
applications, logs, reports, compiler caches and synthetic shell homes.
It removes them and verifies removal on success and failure.
Each isolated unit case checks and compiles its package again. With the local
debug toolchain, a desktop case takes about two minutes. Each case has a
five-minute compilation-inclusive limit; the package limit includes that budget
per declared case plus preparation time, with a minimum of one hour. Ordinary
process invocations allow twenty minutes including checking/compilation. UI
conditions keep the fixture’s individual bounded deadlines.

```sh
rinzu modules sync
python3 -B tools/check_macos_sdk.py --require-installed
python3 -B tools/test_desktop.py --rinzu /path/to/toolchain/bin/rinzu
```

The product, desktop SDK and fixture have separate portable module locks.
For archive dependencies, the runner restores installed sources offline and
requires matching SDK pins. A manifest-declared local dependency is copied into
the isolated workspace; `--sdk` explicitly selects a qualification candidate.
The current user-held local SDK and nine-file inventory are recorded in
[text input validation](text-input.md).

To verify an SDK candidate before publishing it:

```sh
python3 tools/test_desktop.py --rinzu /path/to/toolchain/bin/rinzu \
  --sdk /path/to/rinzu-macos
```

The fixture uses the same `Pane`, input queue and renderer as the product.
Its test-only native package sends NSEvents to its own AppKit window and
focused surface. It never controls another application. That package is
not a dependency of the product and is not shipped in its app bundle.

The acceptance checks:

- ASCII, Return, Backspace, forward Delete, arrows and repeat delivery
  through the native event stream and PTY.
- Multiple real zsh commands, retained environment and cwd, UTF-8 input and
  display, wide Japanese cells, and SGR foreground color.
- Presented Metal frames, window/grid/PTY resize, and application-mode
  cursor-key bytes read back by the shell.
- The product's Rinzu packed quad stream and frame job, including drawable
  mismatch retries and GPU settlement before close/quit/cancellation cleanup.
  Focused GPU tests compare RGBA/BGRA, R8/color, clipping and alpha with the
  previous SDK batch; they also check owned byte snapshots,
  leased-buffer rejection and the full 65,536-quad capacity.
- Sub-cell window resize, atomic synchronized output and release of a
  stalled synchronized update. [Rendering work](rendering.md) records
  these phase 4 additions and their focused tests.
- Narrow box, block, Braille and Powerline cells with preserved canonical
  text and SGR color, plus an adjacent private-use scalar that retains the
  CoreText fallback path. The full 434-scalar image corpus is checked by
  `tools/test_cell_render.py` in JIT and relocated AOT at 1x/2x. That runner
  also compares multilingual run/cluster shaping, all four font styles,
  visible ink per corpus row, and warm shape/raster reuse.
- The focused image corpus uses Monaco's unavailable real styles to check
  Rinzu synthetic bold/italic at 1x/2x, CPU/Metal coverage and baseline placement,
  native color fallback, separate raster identities and warm reuse. Product
  desktop scenarios continue to use the configured default font.
- Live font changes retain the surface, shell state and input route while updating
  grid and PTY geometry. Overlapping requests choose the latest configuration;
  invalid geometry preserves the active pane, and explicit reload restores its
  content. The focused corpus also checks real variable axes in every style,
  failed acquisition/geometry rollback and GPU-lease rejection at 1x/2x.
- Typed search ranges from real PTY output project normal and selected matches.
  Selection-only changes request a frame, clear removes marks, regressed
  publication generations fail, and new output hides stale ranges. The focused
  1x/2x corpus checks every blank highlight pixel, unchanged canonical cells,
  shape/raster/texture reuse, leased-frame ownership and synchronized publication.
- Selected search outlines share each row image/quad with SGR decoration. The
  1x/2x corpus verifies opaque white/black edges on dark/light backgrounds, whole
  wide/multiline geometry, clipping without new edges, warm cache reuse and GPU
  leases. An independent Float oracle checks the integer contrast decision for
  all 16,777,216 RGB byte colors. The real PTY fixture checks the selected interval
  and presents outline changes without additional output.
- Selection snapshots from real PTY output normalize backward endpoints and a
  CJK continuation cell while composing beneath search. Selection changes request
  a frame without output, clear removes coverage, old publications are rejected
  and new output invalidates stale coordinates. The 1x/2x corpus checks exact
  blank selection/overlap colors, warm resource reuse, leased packed-frame
  ownership, DEC 2026 hold/release and restoration of original pixels.
- Preedit publishes wide/combining/emoji text without terminal output, changes
  only the marked selection/caret, rejects surrogate-interior/stale publications,
  clears and becomes inactive after PTY output. The image corpus checks exact
  selected-space/underline/caret pixels, search-outline occlusion, CoreText
  ownership, GPU leases, warm reuse and synchronized publication at 1x/2x.
- All five SGR underline styles, independent underline color, strike and
  overline with wide Japanese text from the real shell. The image corpus
  compares decoration-only CPU/Metal rows at 1x/2x in JIT and relocated AOT,
  including faint/conceal and warm reuse. Unit coverage separately verifies
  decoration-only blink deadlines, pause/resume and retirement.
- Cursor/text blink, visual-bell expiry without further output, hidden/occluded output
  with zero frames and presentation timers, visible-phase resume without bell
  replay, and a steady idle observation window with no requested frames.
- Retained images retire with hidden/occluded frame pins, resume within the
  64 MiB pair budget and serve unchanged exposures without repaint. The focused
  1x/2x corpus compares partial painting with independent full repaint through
  row edits, cursor/overlay changes, synchronization, bell, retry and cleanup.
- Ctrl-C during output, close and quit during continuous output, startup
  cancellation, rejected late input, and zero PTY/native/GPU resources.
- The same title asset in JIT and a moved, signed AOT bundle after the
  source and compiler cache are removed. The AOT bundle is also launched
  through `open` with a synthetic HOME and an invalid development asset
  path to verify bundled resource resolution.
- The signed product bundle excludes the native test injector. After the
  source and cache are removed, it starts its login shell with a synthetic
  HOME and exits cleanly on SIGTERM with zero final runtime resources.

The canonical scenario markers and final runtime resource reports must
match between JIT, direct AOT and `open` AOT. Runtime-dependent timings and
frame counts are not compared as terminal output. This is automated
desktop acceptance; it does not qualify IME, VoiceOver, pointer selection
or the phase 4 performance and rendering gates.

## Phase 3 baseline: 2026-11-19 (`9db84b4`)

Environment: Apple Silicon arm64, macOS 26.6.2 (25G83), Xcode 27.2 (27B52),
and a toolchain bundle exported from the local Rinzu 0.4.0 debug build.
All repository formatters and format checks passed before the tests.

The published dependency is
[rinzu-macos v0.1.1](https://github.com/remi0753/rinzu-macos/releases/tag/v0.1.1),
tagged at `60caec1`. Its archive SHA-256 is
`d4a1a835cb7eef51ff9fd070e1a6a6ba4e0df584f43759a6232e2aa4cbc9d8b9`.
The SDK adds owned raw UTF-8 key text and repeat state in `a149d9f`.
Terminal key encoding, queues, PTY ownership and rendering stay in this
repository.

Before pushing and publishing that SDK version, the local SDK, GUI,
sheets, interrupt and distribution integration suites passed, including
ASan/UBSan, GPU, cancellation, callback and relocated AOT coverage. The
distribution suite consumed the exact candidate archive. All nine desktop
scenarios below also passed against the local candidate before publication.
One SDK `native-frames` case skipped its presentation check while occluded;
the multi-window SDK frame case passed. Desktop acceptance requires actual
completed frames and skipped no scenario.

After publication, the command above restored all three module locks
offline without `--sdk`. Each lock selected the same published archive and
source inventory. Product and fixture checks passed, along with all six
unit tests: three VT frame tests, keyboard mapping, bounded FIFO, and
1x/2x offscreen GPU rendering and cleanup.

| Scenario             | JIT  | Moved signed AOT | `open` AOT |
| -------------------- | ---- | ---------------- | ---------- |
| Close during output  | Pass | Pass             | Pass       |
| Quit during output   | Pass | Pass             | Pass       |
| Startup cancellation | Pass | Pass             | Pass       |

The close and quit cases each confirmed retained shell state, native key
editing and repeat, Japanese UTF-8 with wide red cells, a 31 by 97 grid and
PTY resize, application-mode Up (`1b4f41`), and Ctrl-C followed by another
command. Canonical markers matched across all three execution paths.
Final PTY, native and runtime resource counts were zero.

The separate product bundle passed signature/inventory verification,
contained no test injector, resolved its bundled title after source/cache
removal, started its login shell, and exited on SIGTERM with zero final
runtime resources. The runner removed and verified removal of every staged
input, application, cache and log after each attempt.

## Font catalog and shaping verification (2026-11-21)

Before publishing SDK v0.1.5, all nine real-window scenarios passed against the
local SDK with the Rinzu font catalog/run/cluster renderer. Canonical output/state
matched between JIT, relocated signed AOT and `open` AOT; the measured resize
was 32×99, and PTY/native/runtime resources were zero. The independent product
bundle passed signature/inventory, test-code exclusion, shell-startup and SIGTERM
checks. The unlocked SDK suite passed 71 cases without skips, including frame
presentation and canvas geometry retry.

At that checkpoint, the product, desktop SDK and both acceptance fixtures pinned
the same public v0.1.5 archive and source inventory. Public verification passed all nine scenarios and the separate product bundle
using the commands above without `--sdk`. `tools/test_cell_render.py` also passed
the seven text categories/four styles and 434 masks in JIT and source/cache-removed
relocated AOT at 1x/2x. Readbacks and warm frames were byte-identical, with no extra
shaping/rasterization and zero final resources. [Font shaping evidence](rendering.md#font-shaping-validation-2026-11-20)
records the ownership, bounds and remaining phase 4 gates.

## Input and scrolling checkpoint (2026-11-22)

Local SDK `f4af4b7` remains unpublished at the user's request. After the Rinzu
scrolling optimization (`dfd17c5`), all nine close/quit/startup-cancel routes
passed in JIT, source/cache-removed relocated signed AOT and LaunchServices.
Native text/AX callbacks, editing, 32×99 resize, selection/search/preedit,
fonts/device recovery, synchronized output, presentation pause/resume, SS3 Up
and Ctrl-C matched. All PTY/native/runtime resources were zero. The separate
source-free product passed shell startup, SIGTERM teardown, test-code exclusion
and post-startup resource-inventory/signature verification.

The native Ctrl-C fixture now identifies physical C (keycode 8), and a raw
ISIG-disabled PTY read verifies `03` before the flood-interruption test. Its
previous keycode 0 identifies A and was inconsistent with its control text.
Prompt failures include cursor, generation, input-binding and queue diagnostics.
The runner separates JIT and AOT acceptance from preparation so already
qualified unchanged inputs/results can continue without repeating successful
checks. Product and fixture builds use independent workspaces when prepared
concurrently; window executions remain sequential.

The extended permission/keyboard/mouse/paste fixture passed both JIT and
relocated signed AOT. The independent GPU corpus and 64 scroll states also
passed JIT/AOT pixel comparison. [Scrolling measurements](scroll-performance.md)
record timing and remaining CPU cost. These synthetic tests do not replace the
pending physical-layout, normal IME, VoiceOver or Full Keyboard Access checks.
