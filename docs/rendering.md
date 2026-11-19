# Terminal rendering work

Phase 4 is in progress. The first implementation replaces per-frame text
rasterization with bounded reuse, centralizes grid geometry, and controls
when output becomes a presented frame. It uses the pinned macOS SDK v0.1.2.
Terminal grid, cache and synchronized-output policy live in this repository.

## Grid geometry

`geometry.rinzu` owns logical cell width, line height, baseline and inset.
The renderer obtains the initial grid from CoreText's `M` layout. The
window uses that same grid to calculate its row and column counts.

Each logical edge is rounded independently at the current backing scale,
with half pixels rounded away from zero. Backgrounds, cursor geometry and
glyph origins use device pixels. A wide cell spans the sum of its two
neighboring cell widths, including fractional grids and scales. Glyph
placement uses the measured baseline and raster bounds.

The current SDK reports rounded layout widths. The geometry object can
represent fractional metrics, but precise face advances, font axes and
run/cluster shaping still need the later generic text APIs. The current
Menlo layout is also the initial compatibility grid for PTY launch; the
measured grid is applied when the session starts.

## Glyph ownership and bounds

Each renderer owns one font set and device. Its persistent LRU cache is
limited to 512 entries and 8 MiB of RGBA rasters. Raster identity includes
text and bold style within that owner and scale generation. Foreground
color is applied at drawing time, so changing it reuses the same mask.
Native color glyphs use a white tint to preserve their RGB values.

A frame pins every cache entry it uses. Cache pressure can evict entries
from older frames; it cannot retire a texture referenced by the batch
currently being built. If all candidates are pinned, a frame-local map
deduplicates overflow rasters. That map is bounded to 32,768 entries and
64 MiB. Each individual raster is bounded to 4 MiB before texture
allocation. Exceeding a bound reports a rendering error.

The canvas settles physical GPU work before the next drawing callback.
The next frame retires overflow rasters and releases pins. A scale change
also retires the persistent cache and increments its generation. Window
shutdown joins drawing and timeout jobs before releasing rasters and
fonts. Replacing a device or font set requires a new renderer owner.

## Presentation

The immutable VT frame exposes DEC 2026 state. Presentation admission
compares generation, dimensions, background, cursor and visible row
identity/offset/revision. An unchanged frame, including SGR-only output,
does not invalidate the canvas. Changed output still rebuilds the complete
quad batch; this is not partial GPU damage rendering.

While synchronized output is active, admission retains the latest complete
frame. Reset publishes it atomically. The first held update starts a
one-second deadline; later output cannot postpone it. After timeout,
updates publish normally until synchronization resets. The timeout is
checked on Main, so it is not a real-time scheduling guarantee.

A scope-owned job checks the deadline only while a hold exists and stops
with the pane. Physical window resizing explicitly invalidates the canvas,
even when no terminal cell count changes. Idle output requires no polling
job. Cursor/text blinking and bell overlays are still pending.

## Drawable resize admission

A queued canvas frame can retain its old dimensions while AppKit supplies
a drawable with the new dimensions. SDK v0.1.2 adds the generic
`Command.beginRenderMatching` operation, used by `Batch2D` for surface
rendering. It checks the acquired drawable's pixel extent before command
recording or resource pinning. A mismatch returns the existing retryable
no-drawable status; the canvas recognizes that native status and requests
another frame. A stale batch therefore cannot record a scissor rectangle
against a smaller drawable. The SDK contains no terminal policy.

## Verification

Run all repository formatters and checks before the isolated desktop runner:

```sh
rinzu modules sync
python3 tools/test_desktop.py --rinzu /path/to/toolchain/bin/rinzu
```

Focused unit contracts cover fractional edge adjacency and wide cells,
cache pressure/pins, warm reuse, scale retirement, color emoji, allocation
rejection and cleanup, unchanged/palette/cursor admission, and synchronized
release/timeout. The real-GPU renderer test requires byte-identical warm
readback and no extra rasterization, plus new rasters at 2x.

The desktop fixture also checks a physical resize that preserves the grid,
withheld frames during a synchronized command, atomic release and timeout
without another output event. The same cases run in JIT, moved signed AOT
and `open` AOT. Close and quit occur during continuous synchronized output,
alongside the existing input and shutdown contracts.

### Local evidence: 2026-11-19

The local Rinzu 0.4.0 debug toolchain on arm64 macOS 26.6.2 with Xcode 27.2
passed repository-wide formatting/checks, product and fixture checking,
three VT unit tests and six desktop unit tests. After adding emoji to the
GPU scene, the renderer test passed again: the second 1x frame was byte
identical with no extra rasterization, 2x started a new generation, and a
red cell foreground preserved the emoji's native color. GPU/cache cleanup
assertions passed.

With the local SDK candidate, all nine desktop scenarios passed on the
unlocked desktop: close, quit and startup cancellation in JIT, moved signed
AOT and `open` AOT. Presented frames, sub-cell resize, synchronized release
and timeout passed; canonical output matched across all three paths.
Final PTY, native and runtime resource counts were zero. The separate
product bundle passed signature/inventory verification, excluded the test
injector, started its login shell after source/cache removal and exited
cleanly on SIGTERM.

Before pushing or publishing the SDK, all 65 SDK integration cases passed
without skips, including required GPU presentation, ASan/UBSan and the new
stale-drawable JIT/AOT regression. The seven existing canvas modes also
passed in JIT and AOT (14 runs). The API comparison reported zero breaking
changes. Distribution tests consumed the exact candidate archive and
passed registration, offline restore, all eight sample checks, JIT,
relocated signed AOT and archive-tampering rejection.

[SDK v0.1.2](https://github.com/remi0753/rinzu-macos/releases/tag/v0.1.2)
is tagged at `02ecc4e`. Its tested archive SHA-256 is
`0fd35c870ec71402d3a612242f46b2bcc340771634f7c525869be20f44757522`.
The product, desktop package and fixture locks select that same published
archive and source inventory. After publication, all nine desktop scenarios
passed again using those locks without a local SDK override. Both bundles
passed signature/inventory verification. JIT, relocated AOT and `open` AOT
produced identical canonical markers, including synchronized release and
timeout; final PTY/native/runtime resource counts were zero. The relocated
product's shell startup and signal teardown also passed. Every isolated
input, application, cache and log was removed and removal was verified.

## Remaining phase 4 work

The generic SDK still needs the font catalog, run/glyph/cluster metrics,
instance draws, single-channel uploads and sRGB targets/surfaces. Product
work includes font fallback/axes and shaping boundaries, the synthetic
434-scalar rasterizer, alpha/color atlases and packed instances, partial
damage and overlays, automatic device/font recovery, blink/bell scheduling,
and multi-pane fairness. P3 and linear-light CPU/GPU goldens and GPU failure
recovery remain unqualified. The 60/120 Hz refresh and jitter measurements
and final performance gates have not been measured by these tests.
