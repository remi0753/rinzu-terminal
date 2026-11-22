# Terminal rendering work

Phase 4 is in progress. Rendering uses shared glyph atlases, bounded raster
reuse, common grid geometry and synchronized presentation. It uses the
macOS SDK's generic buffer, pipeline, texture, clock and text APIs. Terminal grid, atlas/cache placement and
synchronized-output, cursor/text blink, visual-bell and SGR-decoration policy live in this repository.

## Grid geometry

`geometry.rinzu` owns logical cell width, line height, baseline and inset.
The renderer obtains the initial grid from CoreText's unrounded shaped `M` advance and face ascent/descent/leading. The
window uses that same grid to calculate its row and column counts.

Each logical edge is rounded independently at the current backing scale,
with half pixels rounded away from zero. Backgrounds, cursor geometry and
glyph origins use device pixels. A wide cell spans the sum of its two
neighboring cell widths, including fractional grids and scales. Glyph
placement uses the measured baseline and raster bounds.

The measured grid can be fractional. The standard grid is used for initial PTY
launch and the same measured grid is applied when the pane starts.

## Font catalog and run/cluster shaping

`shaping.rinzu` owns font selection, four regular/bold/italic/bold-italic
slots, bounded shape caching and terminal source mapping. The default chooses
Menlo-Regular from the SDK catalog; an unavailable requested face falls back to
Menlo-Regular, then the lexically first regular monospaced descriptor. `Renderer.configured` accepts
an explicit face, point size and optional-ligature policy. Actual fallback face,
font matrix and active axis values are supplied by CoreText and included in raster
identity. Explicit variation values use the SDK's existing generic derivation API.
Configuration UI and automatic OS font-change observation belong to later work.

Style slots prefer real traits in the configured family. When CoreText cannot
derive a requested style, the slot reuses the best available real subset, with
bold preferred over italic for the combined slot. Aliased slots share a handle;
a separate acquisition list closes each owned font once. Acquisition and adoption
are cancellation-masked. Unavailable-trait errors are handled, while closing,
ownership and other native failures propagate.

For each atomic cluster, actual run traits determine the missing style bits.
`font-style.rinzu` synthesizes white coverage in Rinzu: bold is horizontal maximum
coverage extending one logical pixel to the right (`ceil(scale)`, at most four
device pixels); italic translates each row by a 1/5 baseline-relative slant.
Pixel-center shifts round signed ties away from zero. Bounds include both
ascender and descender overhang, and the integer left offset is added after the
original CoreText bearing is rounded. Source text, cluster membership, advances,
grid widths and vertical placement stay canonical.

Only traits absent from every selected run are added to a mixed-face cluster;
this preserves real styles within the atomic cluster. Color-font clusters and
intrinsic RGBA pixels preserve their original image. Synthetic coverage has
its own raster-key namespace and shares the existing atlas byte limits, LRU,
frame pins, overflow retirement and scale generation. Each dimension is capped
at 4,096 pixels and transformed coverage at 4 MiB. Layouts and source textures
retire after upload, including failed synthesis. These policies use published
SDK v0.1.5 with no SDK, native shim or Metal shader changes.

A row is segmented at attributes, resolved colors, underline state, gaps,
synthetic cells and visible block-cursor cells. Cursor boundaries stay stable
while it blinks. Leading/trailing blank cells are omitted; internal empty VT
cells become source spaces. Rinzu maps the resulting UTF-16 ranges back to the
original VT columns, including wide and multi-scalar graphemes. Native clusters
that cross cell boundaries coalesce those cells; combining/fallback glyphs within
a cell share one fragment. Each fragment therefore needs at most one glyph quad
per original cell. Logical VT order and widths remain canonical, including RTL;
this change does not implement paragraph bidi reordering.

The shape LRU retains at most 256 native lines and 2 MiB of logical UTF-8/record
charges. Oversized entries use temporary caller-owned leases. Eviction and close
retire layouts before fonts. Raster identity uses actual face/size/traits/axes,
font/run matrices, glyph IDs and positions relative to the first selected glyph.
Floating-point keys use JSON round-trip precision. Identical glyph forms can be
reused across different surrounding strings, while contextual forms and ligatures
retain distinct identities. Scale changes retire rasters and preserve shapes.

The SDK only enumerates CoreText descriptors, resolves traits/axes, shapes an
unwrapped line and exposes owned run/glyph/UTF-16 metadata. Its generic fragment
API retains the original shaping and rasterizes complete clusters. Segmentation,
cell geometry, font choice, cache admission and paint policy remain Rinzu code.

## Font configuration and replacement

`font-configuration.rinzu` defines the product's `FontConfiguration`: PostScript
`name`, point `size`, optional-ligature `ligatures` flag and an `axes` list of
numeric CoreText axis `identifier`/`value` pairs. The product reads the complete JSON
record from `RINZU_TERMINAL_FONT` at startup; an absent or empty setting retains
Menlo-Regular at 13 points with optional ligatures enabled. JSON fields are
required and unknown fields are rejected. Input is limited to 8 KiB, names to
1,024 UTF-8 bytes without NUL, size to 1–512 points, and axes to 64 unique unsigned
32-bit identifiers with finite values. Axis order does not affect equality.

The selected base face must support every explicit axis and value. Each real
style also receives these values; a style that cannot preserve them falls back
to a configured real subset and the existing missing-trait synthesis policy.
Unsupported or out-of-range axes fail the candidate instead of silently dropping
settings. Intermediate variation handles retire during acquisition. The SDK
only derives fonts; validation, fallback and ownership remain Rinzu code.

`Pane.configureFont` applies a live configuration. `Pane.reloadFont` forces the
same acquisition path with a refreshed catalog even for equal settings, providing
an explicit font-recovery entry point. `withPaneConfigured` accepts initial
settings for embedded panes. Configuration editors and an OS font-notification
source are later integration work.

Live requests hold canvas admission, yield once to coalesce the current Main
turn, and wait for the current physical GPU frame to settle. A newer waiting
request supersedes its predecessor. Holds release in `finally`, including
cancellation and close. Renderer preflight checks each old atlas page's GPU lease
with the public one-byte channel read before retiring any resource.

A candidate owns a complete font book, shape/raster caches, measured grid and
decoration metrics. The pane rejects a grid without a complete cell, updates VT
pixel geometry and PTY rows/columns, then adopts the new generation in a
cancellation-masked block. Acquisition and geometry failures preserve the current
font owner and restore prior PTY geometry. Old atlas pages and shapes retire
before their fonts. The same canvas, presentation state, shell and input queue
survive the change; the next frame redraws the current content. Synchronized
output continues to follow its existing publication policy.

`Renderer.fonts()`, `shapes()`, `cache()` and `grid()` return the current generation's
resources. Callers retaining snapshots must reacquire them after replacement.
Equal live settings are a no-op; forced reload clears shapes and rasters. A
device change still requires a new renderer owner. No SDK, native or shader
change is needed for font configuration.

## Search result projection and fills

VT `Terminal.search` and session `search` return an immutable, content-free
`SearchResult`: source generation/revision, document rows/columns, at most 256
matches, and a `limitReached` flag. Each match preserves inclusive document-cell
endpoints and logical row/grapheme anchors from the existing `find` wire contract.
`Frame.firstRow` maps the history-plus-grid document into the current viewport.
The legacy byte API and canonical VT serialization remain unchanged.

`Pane.search(query, selected)` obtains a result from its own terminal and assigns
the next publication generation. `selectSearchMatch` changes the selected index
without PTY output, and `clearSearch` removes marks. An empty query uses the
explicit clear operation. `publishSearch` also accepts an asynchronously produced
result from the same terminal with an explicit monotonically increasing
generation. Regressed generations, conflicting same-generation payloads,
out-of-range selections and oversized or invalid ranges fail before adoption.
Identical payloads are idempotent even when a newer generation is supplied.

`search-overlay.rinzu` projects matches only when source generation, revision and
columns match the published frame. Cursor movement and viewport scrolling can
reuse the result; content edits, reflow, reset and alternate-screen changes
invalidate stale coordinates. The controller publishes a fresh result after an
edit. Renderer state retains neither query nor screen text, and projection uses
the synchronized presentation's current frame instead of pending terminal output.

Each row uses bounded interval events, then expands flags across complete wide
cells. Overlapping ordinary matches are unioned; the selected fill paints over
that union. A match inside a combining/emoji grapheme marks its atomic cell.
Coverage storage is at most 128 x 255 bytes (32,640 bytes), with 256 scratch event
slots. The immutable projection is cached by publication content, source epoch,
viewport position/dimensions and background color. Old masks remain owned after
new publication or clear. No search-specific timer is created.

Fills resolve into each cell's existing background slot before glyphs. Normal
gold uses RGB `f5c542` with alpha 80/255 and selected orange `ffa000` with alpha
136/255. Common-background colors are computed once per projection. The current
RGBA8 unorm path uses integer encoded-channel source-over; sRGB/P3 and linear-light
reference qualification remain separate work. Fills do not alter foreground,
clusters, ligatures or glyph/shape identity.
The maximum two-quads-per-cell bound remains unchanged. Managed publication can
therefore proceed while the previous frame's buffers/textures are GPU-leased.

Selected-result outlines paint above glyphs and SGR decorations. Each projected
row retains one selected interval expanded to whole wide cells, so the paint loop
does not rescan coverage masks. The outline is one logical point rounded to device
pixels (at least one pixel), clipped to tiny cells. White/black follows the
reference sRGB relative-luminance threshold of 0.179 against the frame's default
background. A 256-entry integer transfer table and integer weights implement this
decision in Rinzu; this does not change the current encoded-channel fill path.

`search-outline.rinzu` merges four opaque edges into the existing SGR row image,
above any overlapping premultiplied line pixels. The combined geometry/color key
contains no text. Its RGBA atlas entry shares all existing cache byte limits,
LRU, pinning, scale-generation and GPU settlement rules. A warm outlined frame
does not rerasterize. Outlines can allocate a row image on an undecorated row,
but still use at most one decoration quad per row, preserving the 65,411 maximum
and 65,536 capacity. Clear, stale results and an unselected search remove edges;
already returned layers and submitted packed bytes remain owned.

This adds the rendering/API path. A history-search panel, keybindings and
preedit integration remain later work.

## Selection projection and composition

VT and session `selection` return an immutable `SelectionSnapshot` containing
the source generation/revision, document dimensions and one inclusive `CellRange`.
The same normalization is used by `copy`: backward endpoints are ordered, wide
continuations expand to the whole cell, and logical row/grapheme anchors survive
in the owned result. The snapshot retains no screen text. `SearchMatch` remains
an alias of the same range shape, preserving its existing API and wire contract.

`Pane.select` takes document coordinates, obtains its own source snapshot and
publishes a new generation. `publishSelection` accepts an asynchronously produced
snapshot from that same terminal; `clearSelection` removes it. Regressed or
conflicting generations and invalid bounds fail before adoption. Identical
payloads are idempotent. Pointer routing, drag auto-scroll and clipboard policy
belong to phase 5 and are not enabled by this rendering API.

`selection-overlay.rinzu` projects only a matching VT generation/revision and
column count onto the published viewport. History scrolling reprojects the same
document range. Output, alternate-screen changes and resize hide stale ranges;
DEC 2026 holds the selection on the currently published content until release.
The cached immutable mask uses at most 128 x 255 = 32,640 bytes, covers whole wide
cells and is independent of font metrics and display scale. Clear/close retire
the retained source and mask; previously returned masks remain owned.

The selection fill uses RGB `4a90e2` with alpha 96/255. Encoded-channel integer
source-over folds cell background, selection, ordinary search and selected search
in that order into each existing opaque background slot. Glyphs, SGR decorations
and the cursor retain their ordering and foreground colors. No extra texture,
glyph shaping, rasterization, quad slot or timer is introduced. The existing
65,411-quad maximum remains below the 65,536 capacity. Linear-light/P3 reference
qualification and system accessibility color/edge preferences remain open.
No `rinzu.macos`, native or shader change is required.

## Glyph ownership and bounds

Each renderer owns one font set and device. Its persistent LRU cache is
limited to 512 entries and 8 MiB of allocated atlas pages. Raster identity
uses the selected glyph forms within that owner and scale generation. Foreground
color is applied at drawing time, so changing it reuses the same mask.
Native color glyphs use a white tint to preserve their RGB values. Temporary
fragment layouts and raster textures retire immediately after atlas upload; a
cached raster retains its placement and copied metrics. The separate bounded
shape LRU retains original CoreText lines until eviction or renderer close.

`atlas.rinzu` owns separate R8-backed alpha-mask and premultiplied RGBA8
color pages. A normal page is 512 by 512 pixels: 256 KiB for coverage and
1 MiB for color. Slots use
power-of-two size classes including a transparent one-pixel gutter on each edge.
Larger rasters use a page dimension that fits their padded extent. The byte
budget charges the complete texture allocation, including empty slots and
padding. An empty page can be retired to admit a different size class.

The renderer samples atlas pixel regions at integer device-pixel destinations
with nearest filtering. Consecutive glyphs on the same page and clip become a single
draw span; their paint order remains unchanged. The SDK's generic `pixelAlpha8` format samples a single
R8 channel as `(a,a,a,a)`, so the ordinary premultiplied batch shader applies
foreground color and alpha once. Only CoreText premultiplied white coverage
uses the generic stored-channel read API to extract alpha. Intrinsic grayscale
and chromatic color pixels retain RGBA, preserving their original RGB values.

A frame pins every cache entry it uses. Cache pressure can evict entries
from older frames; it cannot retire a texture referenced by the batch
currently being built. If all candidates are pinned, a frame-local map
deduplicates overflow rasters in a separate atlas. That map is bounded to
32,768 entries and 64 MiB of allocated pages. A source raster is limited to
4 MiB for CoreText RGBA or 16 MiB for synthetic coverage, and each dimension
to 4,096 pixels before texture allocation.
Exceeding a bound reports a rendering error. An upload failure releases
its reserved slot; a page leased by a GPU command cannot be overwritten.

The canvas settles physical GPU work before the next drawing callback.
The next frame retires overflow rasters and releases pins. A scale change
also retires the persistent cache and increments its generation. Window
shutdown joins drawing and timeout jobs before releasing rasters and
fonts. A font replacement swaps its resource generation after physical GPU
settlement; replacing the device requires a new renderer owner.

## Packed quad stream

`packed.rinzu` builds an immutable little-endian record for each background,
glyph, decoration, cursor or bell quad. Its layout is independent of the Rinzu
record ABI:

| Offset | Bytes | Meaning                                            |
| ------ | ----- | -------------------------------------------------- |
| 0      | 16    | Signed 32-bit device-pixel x, y, width, height     |
| 16     | 8     | Unsigned 16-bit atlas-pixel x, y, width, height    |
| 24     | 4     | Numeric `0xRRGGBBAA`, with alpha rounded to 8 bits |
| 28     | 4     | Unsigned 16-bit viewport width and height          |

The stream preserves the existing 65,536-quad limit and ordered texture/clip
spans. It uploads 32 bytes per quad instead of six 32-byte vertices: 2 MiB
instead of 12 MiB at the limit. Record validation, bounded allocation, tint,
clipping, atlas placement and paint order are Rinzu code. Atlas pages cache
their SDK texture identity at creation rather than querying native state for
each glyph, and retain their Rinzu pixel bounds rather than constructing a
native record per quad. Clip changes receive a frame-local version, so span
coalescing compares two integers without repeatedly reading native scissor fields.
The only GPU-specific code is a small Metal vertex/fragment shader
embedded in Rinzu. The vertex shader pulls one record by `vertex_id / 6` and
expands its six corners; the fragment shader converts atlas pixels to UVs and
keeps premultiplied blending. Existing public `drawTriangles` performs the vertex
pulling. A hardware `instance_id` draw API remains a separate SDK item.
The existing published SDK supplies every required OS operation.

`packed-canvas.rinzu` uses the public surface, frame clock and scope-job APIs.
The renderer adopts its canvas before job admission, including cancellation
before a returned value is received. Every submitted render waits for physical
GPU settlement in a cancellation-masked `finally`; a failed commit first tries
public `abandon` and waits if the command was already submitted. Resize mismatch
retries use the existing SDK status. Shutdown joins the draw job before retiring
the batch, view/clock, atlas and fonts. A zero-byte buffer write checks the
physical GPU lease before reset or destruction; failed checks leave CPU state
intact. Immutable byte snapshots remain valid across reset.

Record accumulation seals each group of 64 into a 2 KiB immutable byte block.
The current prefix holds at most 63 records and a full batch holds at most
1,024 completed blocks. Materialization joins completed blocks and the final
partial block in paint order. Draw spans use separate blocks of 64 references;
the last span remains directly reachable so consecutive draws can still merge
after a block is sealed. Reset and close release both completed and pending
blocks and the last-span reference. These collections and the unchanged wire
encoding are implemented in Rinzu.

Both RGBA8 offscreen targets and the BGRA8 surface have dedicated pipelines.
The original SDK `Batch2D` remains a comparison backend for the same Rinzu paint
plan. Comparisons permit at most one channel value for packed alpha rounding;
unchanged warm frames and JIT/relocated-AOT output must be byte identical.
This change retains the existing color space; sRGB/P3 validation remains open.

## Synthetic cell geometry

The product-owned `packages/cell-mask` package accepts exactly 434 scalars:
U+2500–U+257F Box Drawing, U+2580–U+259F Block Elements, U+2800–U+28FF
Braille, and Powerline U+E0B0–U+E0BF plus U+E0D2 and U+E0D4. Only one scalar
in a plain narrow cell uses that path. Wide cells, preedit, multi-scalar
graphemes and adjacent private-use characters such as U+E0C0 remain owned
by CoreText. The renderer never changes canonical VT cells for this choice.

Rinzu owns classification, all shape calculations, rasterization and cache
admission. The package has no native source or native binding. Rectangular
shapes compute active intervals only at vertical rectangle edges and reuse one
immutable byte row across each band. Braille composes four two-dot row patterns
directly, including clipped tiny grids, without constructing rectangle commands.
Curves, diagonals and polygons combine
coverage in at most one row of managed pixels, then return owned immutable bytes.
The 4,096-pixel dimension and 16 MiB output bounds remain unchanged. No scalar
allow-list or cell geometry is implemented in the generic macOS SDK.

The cache uses a separate cell namespace keyed by scalar, exact rounded
device width/height and line thickness, within its font/device/scale owner.
Thickness comes from unrounded generic CoreText face metrics and is clamped
to the cell. Each mask uses its exact grid rectangle rather than font raster
bounds. It shares atlas budgets, pins, overflow, generation and GPU lifetime
with ordinary text. Color, faint, inverse and cursor policy remain renderer
operations.

## SGR decorations

`decoration.rinzu` implements single, double, stepped curly, dotted and dashed
underlines (`4:1`–`4:5`, including `4` and `21`), strike (`9`) and overline
(`53`) in Rinzu. The existing VT snapshot supplies resolved foreground and
underline colors, including `58`/`59`, palette changes and inverse. Decorations
cover the original cell rectangles, including spaces and wide cells; they do not
depend on shaped cluster boundaries or modify canonical cells. Conceal and the
text blink phase suppress them. Faint uses premultiplied half-alpha colors. A
visible block cursor uses the cell background for foreground/default-colored
lines, while a distinct underline color is retained.

The regular face's underline position and thickness are rounded in device pixels.
Underline placement reserves room for a second stroke within the row. Strike is
placed 35% of the grid baseline above that baseline; overline uses the row top.
Tiny cells clip all strokes to their exact extent, with foreground strokes taking
precedence where they coincide. Dots, dashes and the two-level curly pattern keep
a continuous phase across the row, including fractional and wide-cell boundaries.
These are product geometry choices; independent reference/linear-light overlay
parity remains part of the unqualified phase 4 work below.

Each decorated row becomes one premultiplied RGBA image, drawn after glyphs and
before the bell. Vertical bands share immutable rows, and repeated pixel patterns
are built by doubling byte blocks. Text is absent from the cache key; exact device
geometry, visible styles and resolved colors determine identity. An undecorated,
concealed or blink-off row allocates no image. The existing glyph cache supplies
the persistent/overflow byte limits, LRU, frame pins, scale retirement and settled
GPU lifetime. A row is limited to 4,096 pixels per dimension and 4 MiB of pixels
before materialization. No native code or macOS SDK changes are needed.

At the current maximum 128×255 grid, cell backgrounds and glyphs plus one
decoration quad per row, clear, cursor and bell require at most 65,411 quads,
within the existing SDK limit of 65,536. Drawing every underline segment as a
separate quad would not preserve that bound.

## Presentation

The immutable VT frame exposes DEC 2026 state. Presentation admission
compares generation, dimensions, background, cursor and visible row
identity/offset/revision. An unchanged frame, including SGR-only output,
does not invalidate the canvas. The product canvas prepares only changed rows
and repaints a retained image through a bounded damage band, as described below.
`drawPacked` and the legacy batch keep the complete-repaint path for comparison
and fallback.

While synchronized output is active, admission retains the latest complete
frame. Reset publishes it atomically. The first held update starts a
one-second deadline; later output cannot postpone it. After timeout,
updates publish normally until synchronization resets. The timeout is
checked on Main, so it is not a real-time scheduling guarantee.

A scope-owned job checks active deadlines and stops with the pane. Physical
window resizing explicitly invalidates the canvas, even when no terminal cell
count changes. Steady idle output requires no polling job.

`presentation-clock.rinzu` owns 500 ms cursor/text phases and a 100 ms visual
bell. The immutable VT frame carries the monotonic BEL counter; OSC BEL
terminators do not increment it. Bell-only output is presentation damage. A
cursor move or style change starts a visible phase. Unchanged frames preserve
their existing deadlines. Late ticks advance once from the observed time, with
no catch-up burst. The bell is the final white overlay (alpha 48/255), and
blinking foreground preserves the cell background. These frames reuse cached
rasters.

The window's visible, minimized, occluded and key state control the product
clock. A hidden view also pauses when `Pane.refreshPresentation()` is called
after changing its visibility. Paused panes own no presentation deadline or
continuing timeout job, and consume hidden bell generations. Resume presents
the newest complete frame with a fresh visible blink phase. An inactive pane
keeps text/bell presentation but owns no cursor deadline. The current single
scope job checks active deadlines at most every 25 ms; this remains a Main
scheduler, with no display-link or hard real-time guarantee. It stops entirely
when no synchronization hold, blinking foreground/cursor or bell remains.
Clock arithmetic rejects regressing time and saturates at the signed time bound.
The clock supports suppressing visual bells for reduced motion; wiring system
accessibility preferences remains later application work.

After physical drawing settles, pause also releases the frame's glyph pins and
overflow atlas. Reusable persistent pages remain cached. Acquiring a glyph while
the frame is released is rejected until the next `begin`; resume re-pins warm
entries without rasterizing them again. The visibility handler waits for canvas
settlement before touching these resources.

Renderer and clock operations declare their ordinary `throws(Error)` boundary.
Sampling the local debug compiler showed its Future responsibility analysis
replaying synchronous drawing bodies inside nested test loops when those
boundaries were inferred. Explicit contracts let that analysis use checked
summaries. This changes static analysis cost; the drawing algorithm and runtime
resource ownership remain Rinzu.

The SDK addition for this path is generic AppKit occlusion state in
`Window.state()` and `eventWindowState.flags` (`windowOccluded`). Previously
occlusion-only notifications refreshed the physical frame clock but were
deduplicated out of the public event queue. Rinzu could therefore inspect
physical visibility only by polling, without a notification to re-arm a paused
product clock. The new state bit preserves those transitions; all terminal
deadlines, cursor policy, blink and bell logic remain Rinzu.

## Retained partial painting

The product canvas owns two opaque RGBA8 textures, with a combined 64 MiB limit.
Each dimension must also fit the published SDK's 8,192-pixel texture limit.
Larger surfaces use direct full repaint. Hidden/occluded presentation releases
both images and prepared rows after GPU settlement; resume reconstructs the
latest published frame. All policy, paint recording and damage calculation are
Rinzu code. The SDK, native sources and packed shader are unchanged.

The renderer retains at most 128 prepared rows. Row identity/offset/revision,
per-row search and selection masks, marked-text source, cursor state and the
visible text-blink phase determine reuse. Geometry, viewport, VT/palette epoch,
default colors, scale or font generation changes rebuild the scene. Global reverse
updates the VT color epoch even when both defaults are equal; duplicate mode
settings preserve the epoch. Reusable
rasters are checked against the current cache key, serial and atlas slot and
re-pinned before a dirty row can allocate/evict anything. Retired frame-local
rasters or evicted entries make their row rebuild. Existing atlas entry/byte,
overflow and physical GPU-lifetime limits still apply.

Changed rows contribute both old and new cell/ink bounds, including vertical
overhang. One full-width device-pixel band contains their union. Unchanged
neighboring glyphs that enter that band are replayed in the original global
background/cursor/glyph/marked/decorations/caret/bell order, preserving overlap
and blending. Separate edits can merge into a larger band. A quad is never
duplicated across dirty rectangles. Bell onset/removal and changes to the scene
geometry/epoch repaint the entire image, including margins.

The existing clear-only SDK render pass is sufficient: copy the previous opaque
image, set a scissor and clear/repaint only the dirty band into the other image.
Publish that image only after successful physical completion, then present it
with one quad. A failed or unreceived render cannot become the next damage base;
an image-identity mismatch forces a complete retry. Authority is invalidated before
CPU row adoption/packing too, so an encoding/capacity error cannot leave new CPU
rows associated with old pixels. An unchanged exposure uses
the existing image without row preparation, quad packing or offscreen upload.
The extra retained-copy quad raises the worst paint-pass bound from 65,411 to
65,412, below the existing 65,536 capacity. Records use blocks of 64 operations.

Partial updates still copy the full previous image, and every physical frame
presents one full image; this is not regional drawable preservation or a Metal
load pass.
The optimization reduces CPU preparation, packed transfer and glyph draws for
local changes. The 60/120 Hz, jitter and final performance gates remain open.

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
python3 tools/test_cell_masks.py --rinzu /path/to/toolchain/bin/rinzu
python3 tools/test_cell_render.py --rinzu /path/to/toolchain/bin/rinzu
```

Focused unit contracts cover fractional edge adjacency and wide cells,
atlas UVs and gutters, slot reuse, page reclamation and byte limits,
GPU-lease upload rollback, cache pressure/pins, warm reuse, scale retirement,
color emoji, allocation rejection and cleanup, unchanged/palette/cursor admission, and synchronized
release/timeout. The real-GPU renderer test requires byte-identical warm
readback and no extra rasterization, plus new rasters at 2x.

The desktop fixture also checks a physical resize that preserves the grid,
withheld frames during a synchronized command, atomic release and timeout
without another output event. The same cases run in JIT, moved signed AOT
and `open` AOT. Close and quit occur during continuous synchronized output,
alongside the existing input and shutdown contracts.

### Initial milestone: 2026-11-19 (`c34fa5f`)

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

### Shared atlas continuation: 2026-11-19

On the same arm64 macOS 26.6.2 / Xcode 27.2 / Rinzu 0.4.0 environment,
repository-wide formatting/checks, product and fixture checking, all three
VT unit tests and all seven desktop unit tests passed. The new atlas test
matched actual Metal readback against both a byte-exact CPU coverage
oracle and the previous standalone texture path. It also passed mask/color
separation, coalesced draw spans, slot reuse, cleared gutters, bounded page
reclamation, oversized rasters, failed upload rollback and reset
invalidation. The cache test confirmed pinned pixels survived eviction,
overflow used a separate page, and raster layouts retired after upload.
Warm-frame byte equality, fresh 2x rasters, color emoji and native resource
cleanup also passed in the renderer test.

After unlocking the desktop, all nine acceptance cases passed: close, quit
and startup cancellation in JIT, relocated signed AOT and `open` AOT.
Canonical output and terminal state matched across the three paths,
including sub-cell resize and synchronized release/timeout. Final PTY,
native and runtime resource counts were zero. Product and fixture bundles
passed signature/inventory verification. After source/cache removal and
relocation, the product excluded the test injector, started its login
shell and exited cleanly on SIGTERM with zero final runtime resources.
Every isolated input, application, cache and report was removed and its
absence verified. All three module locks still select the published SDK
v0.1.2 archive; this continuation changes no SDK code or version.

### Single-channel masks and synthetic corpus continuation

The full colored corpus passes actual Metal readback at 1x and 2x in JIT
and relocated AOT, with a maximum CPU/GPU channel delta of zero. Warm frames
are byte-identical, all 434 masks share one 256 KiB alpha page/draw span,
and final resources are zero. Sources and compiler cache are removed before
the AOT execution.

Before SDK publication, all 65 SDK integration cases passed without skips,
including native GPU/UI, JIT/AOT and ASan/UBSan. API comparison reported zero
breaking candidates. The exact distribution archive passed registration,
offline restore, native locks, all eight example checks, JIT, relocated
signed AOT and tamper rejection. Terminal checking, all eleven unit tests
and all nine JIT/relocated signed AOT/`open` acceptance cases also passed
against the local candidate. Canonical output matched, final resources
were zero, and the relocated product passed shell startup and signal teardown.

[SDK v0.1.3](https://github.com/remi0753/rinzu-macos/releases/tag/v0.1.3)
is tagged at `13b23ca`. Its archive SHA-256 is
`470459c14ba448cd3d801e583437e34324df79477c3a367badbf50b88b1160b1`.
The product, desktop package, desktop acceptance fixture and full-corpus
fixture now pin the same published archive, source inventory and declarations.
The uploaded asset digest matches the locally tested archive. All four
public pins restored offline. Without a local SDK override, all nine
desktop acceptance cases and the relocated product's startup/signal teardown
passed again, with matching canonical output and zero final resources.
The full 1x/2x corpus also passed in JIT and relocated AOT against those pins,
with a maximum channel delta of zero.

Final review tightened mask admission to premultiplied white pixels: intrinsic
grayscale color also retains RGBA. The cache regression passed again against
the public SDK, including white/grayscale/chromatic admission, pressure, pins,
scale retirement and cleanup. The final desktop acceptance run used that fix.
Every isolated input, binary, bundle, compiler cache, readback and log was removed
and removal was verified.

### Rinzu rasterizer continuation: 2026-11-20

The previous C rasterizer in `6379307` did not call OS APIs. It used a mutable
coverage buffer for convenient, fast pixel updates; it was not a demonstrated
language requirement. To measure the current Rinzu implementation, the product
now implements the entire cell-mask algorithm in Rinzu. The existing generic
SDK v0.1.3 supplies the same textures and GPU transfer operations.

The implementation uses the existing Rinzu APIs: ByteArray is immutable,
mutable class fields hold the working row, and `rinzu.number.sqrt` handles
distances. Checked Float-to-Int conversion requires an integral value, so
floor/ceiling originally used bounded integer searches, as did byte coverage
rounding. No new native
math or buffer API was added. These operations are included in the measurements.

The CPU runner also reports three samples per geometry. The same fixture was
run sequentially against the frozen C-backed package from `6379307`, including
its real Rinzu/native calls and byte copies. Times below are medians for all
434 freshly generated masks plus concatenation; compilation, file I/O, atlas
upload and GPU rendering are excluded. The clock resolution is one millisecond.
This uses the local Rinzu 0.4.0 toolchain exported from `target/debug/rinzu`,
on arm64 macOS 26.6.2 / Xcode 27.2; it does not measure an optimized release
toolchain's ceiling.

| Geometry                 | C-backed JIT | Rinzu JIT | C-backed relocated AOT | Rinzu relocated AOT |
| ------------------------ | -----------: | --------: | ---------------------: | ------------------: |
| 1x: 7 × 15, thickness 1  |         1 ms |     23 ms |                   1 ms |               20 ms |
| 2x: 14 × 30, thickness 2 |         1 ms |     39 ms |                   2 ms |               33 ms |

Fresh generation is slower than C in this environment. A complete cold corpus
can exceed a 60 Hz frame budget; these timings do not qualify the frame-rate
gate. The existing cache avoids rerasterizing unchanged glyphs, and the pure
function can run in a Worker. Presentation and cold-load scheduling still need
the remaining phase 4 performance work.

The actual Metal corpus passed at 1x/2x in JIT and relocated AOT, with a maximum
channel delta of zero. Warm frames were byte-identical with no rerasterization;
all 434 masks still shared one 256 KiB alpha page and draw span. All eleven unit
tests and all nine JIT/relocated signed AOT/`open` desktop scenarios passed using
the public SDK. Canonical output and terminal state matched, and final runtime,
PTY and native resources were zero. The relocated product passed login-shell
startup and signal teardown. Product and corpus AOT checks confirmed that the
removed native cell-mask entry points were absent. Every staged input, binary,
bundle, compiler cache, readback, report and log was removed and removal verified.

### Rinzu cold-mask optimization: 2026-11-20

`tools/benchmark_cell_masks.py` stages the same fixture and toolchain against
either a frozen package (`--ref 66aedef`) or the working implementation. It
builds an AOT executable, removes source/cache and runs it after relocation.
Each family sample batches five fresh corpus generations; the table reports
the median of five samples divided by the batch count. Compilation, file I/O,
atlas upload and GPU rendering are excluded. The environment remains the local
Rinzu 0.4.0 debug toolchain on arm64 macOS 26.6.2 / Xcode 27.2.

| Fresh corpus   | 1x before | 1x after | 2x before | 2x after |
| -------------- | --------: | -------: | --------: | -------: |
| All 434        |   19.2 ms |   9.6 ms |   33.0 ms |  16.2 ms |
| Box (128)      |    5.8 ms |   4.0 ms |   10.2 ms |   6.2 ms |
| Block (32)     |    0.8 ms |   0.4 ms |    1.2 ms |   0.4 ms |
| Braille (256)  |   10.2 ms |   2.6 ms |   14.0 ms |   3.2 ms |
| Powerline (18) |    2.4 ms |   2.0 ms |    7.4 ms |   6.2 ms |

Separate diagnostic hooks, injected only into the disposable benchmark copy,
split the original generic Canvas path into command construction and byte
materialization. Before optimization those phases took 3/18 ms at 1x and
4/31 ms at 2x. Retaining all command objects changes allocation/lifetime, so
these diagnostic times are not additive components of the ordinary raster call.
They identify materialization as the main cost. Braille alone accounted for
more than half of the initial 1x family cost.

The changes remove per-row active-rectangle collection, repeated rectangle
sorting for Braille, unnecessary record field reads, full-range coordinate
searches and Int-to-Float conversion inside byte rounding. Rectangle bands
alone reduced the full corpus to 15.8/23.8 ms. Direct Braille composition then
reduced it to 10.2/18.4 ms. Bounding the remaining searches to the actual cell
dimensions and hoisting immutable geometry produced the final 9.6/16.2 ms.
Coverage uses eight fixed floating-point thresholds; powers-of-two subtraction
preserves half-up ties without the precision change caused by adding 0.5.
All algorithms and byte generation remain Rinzu; no SDK or native change is
needed for this optimization.

The unchanged eight-geometry corpus remains byte-exact in JIT and relocated
AOT, including the maximum allocation and Worker ownership checks. Additional
units compare every Braille combination against the generic rectangle path
over twelve edge-case grids and check all byte-rounding ties, clipped coordinate
conversion and overlapping mixed-alpha rectangle bands. The benchmark checks
the fixed 1x/2x goldens and zero final runtime resources on every run.

```sh
python3 tools/benchmark_cell_masks.py --rinzu /path/to/rinzu --ref 66aedef
python3 tools/benchmark_cell_masks.py --rinzu /path/to/rinzu
```

This roughly halves cold corpus time. The 2x cold corpus still approaches a
60 Hz frame budget and exceeds a 120 Hz budget before upload and drawing.
Warm-cache reuse is unchanged; these CPU measurements do not qualify the
end-to-end frame-rate gate.

The optimized rasterizer also passed the real Metal 1x/2x corpus in JIT and
relocated AOT with channel delta zero, byte-identical warm frames, no extra
rasterization and zero final resources. All thirteen existing unit contracts
and the nine JIT/relocated signed AOT/`open` desktop cases passed against public
SDK v0.1.3. Canonical output and terminal state matched; PTY/native/runtime
resources were zero. The product bundle passed signature/inventory checks,
excluded the test injector and legacy native mask entries, and passed shell
startup and SIGTERM teardown. Each isolated run removed its copied inputs,
generated binaries, caches, readbacks and reports and verified their absence.

### Rinzu presentation clock continuation: 2026-11-20

All fifteen unit contracts passed on the same local toolchain, including 64-bit
time saturation, monotonic clocks, cursor/text phase changes, bell coalescing,
pause/resume, inactive cursor policy, reduced-motion suppression and closing.
The actual Metal renderer checked opaque foreground/background/cursor pixels
and bell overlay/expiry at 1x/2x, with no extra rasterization for phase-only
frames. The glyph-cache contract checked idempotent settled-frame release,
zero pins/overflow and rejection of new pins until the next frame.

Before SDK publication, all nine JIT/relocated signed AOT/`open` scenarios
passed against the local candidate. In each close/quit scenario, a second
ordinary SDK window fully covered the terminal window while it remained
ordered in. Covered and hidden output, including BEL, produced no continuing
frames, pins or presentation deadlines after settlement. Uncover/show restored
content and visible phases without replaying hidden bells. Steady idle content
requested no frames, and a visible bell expired without further PTY output.
The existing resize, synchronized release/timeout, input, shell and shutdown
contracts also passed. Canonical state/output matched and final PTY/native/
runtime resources were zero. The separate product bundle passed signature,
inventory, source/cache removal, shell-startup and SIGTERM checks.

The generic SDK candidate passed 65 integration, 42 GUI and 47 sheets/window-
state cases without skips, plus 12 interrupt modes, including real Metal and
ASan/UBSan. API comparison found zero breaking candidates. Its exact seven-file
source archive passed registration, offline restoration, all eight samples,
JIT, relocated signed AOT and tamper rejection before publication.

[SDK v0.1.4](https://github.com/remi0753/rinzu-macos/releases/tag/v0.1.4) is tagged
at `ee4b11e`. Its tested and published archive SHA-256 is
`2ab4e5bf073e61491f104ecdb363d5ac1eb6ab41efe264fe28b2d1c1adb67f60`.
All four consumers select that public URL, digest and source inventory.

After publication, all nine desktop scenarios and the relocated product's
startup/teardown passed again using those public pins without a local SDK
override. Output and terminal state matched; all final resources were zero.
The 434-scalar Metal corpus also passed against the public archive in JIT and
relocated AOT at both scales, with channel delta zero, byte-identical warm
frames and no extra rasterization. All isolated source copies, executables,
bundles, compiler caches, readbacks and reports were removed and removal verified.

## Font shaping validation (2026-11-20)

The previous `7593df8` path shaped each grapheme independently. The new path
retains neighboring context across a compatible run and exposes its actual
CoreText clusters. Pure Rinzu tests cover UTF-16/cell mapping, empty/wide cells,
style/gap/synthetic/cursor boundaries, ligature coalescing, raster-key reuse,
bounded LRU eviction, oversized leases and owned metadata after native retirement.

The generic native fixture independently builds CoreText lines for Latin ligatures,
Japanese fallback, ZWJ/modifier emoji, flags, combining accents, Arabic and pointed
Hebrew. With optional ligatures both enabled and disabled, glyph IDs, positions,
advances, direction and UTF-16 ranges match CoreText. Whole selections at 1x/2x
are byte-identical. Partial Latin/Japanese/emoji/combining/space selections also
match independent lines byte-for-byte after their source line retires. Normalizing
glyph positions before `CTFontDrawGlyphs` avoids context-dependent subpixel errors
seen when translating an existing run. Catalog/real styles/variable axes, empty and
invalid inputs, thread/handle ownership and final resources pass ASan/UBSan.
API comparison against v0.1.4 reports no breaking candidates.

The product corpus adds all seven text categories and four styles to the existing
434-scalar Metal fixture. It requires visible ink per row, byte-identical warm
frames and no new shaping/rasterization, then compares JIT with source/cache-removed
relocated AOT readbacks at 1x/2x. These checks do not qualify refresh-rate, shaping
latency or GPU-failure recovery gates.

### Local checkpoint before publication

All repository-owned files in both checkouts were formatted and checked before
testing. Seventeen distinct terminal unit tests passed across the full run and
the corrected shaping rerun; the final SDK also passed the focused shaping and
offscreen renderer reruns. The seven text categories/four styles and all 434
synthetic masks matched between JIT and relocated AOT at both scales. Warm frames
were identical without additional shaping/rasterization; final native/runtime
resources were zero. The mask/CPU golden channel delta remained zero.

The final generic SDK passed 28 headless native/Metal/sanitizer cases, 42 GUI
cases, 47 sheets/window-state cases and 12 interrupt modes. Its deterministic
8-file source candidate (SHA-256
`51842ca63b2087c52b5ce8bb949308dafbc3dda0ba5538f0588f52ebe702ac2b`) passed
registration, offline restoration, all eight samples, relocated signed AOT and
tamper rejection. API comparison against `ee4b11e` found no breaking candidates.

After unlocking the desktop on 2026-11-21, the full SDK integration suite passed
all 71 cases with no skips, including native frame presentation and canvas geometry
retry in JIT/AOT. All nine terminal real-window JIT/moved-signed-AOT/`open`
scenarios also passed against the local SDK before publication. Their canonical
output and state matched, the measured resize grid was 32×99, and final PTY/native/
runtime resources were zero. The independent product bundle passed signature,
inventory, shell-startup and SIGTERM teardown checks without the test injector.

SDK commit `e5f5703` and [v0.1.5](https://github.com/remi0753/rinzu-macos/releases/tag/v0.1.5)
were published only after those local gates passed. The uploaded eight-file archive
has the same SHA-256 shown above. All four consumers now pin the public URL, that
digest and source tree `68b2bd01ca46fb9da57edc904f5114ae62361fb8d98224faf9fef8f32bb5105b`.
Fresh public acquisition and all four offline restorations verified those pins.
The public archive also passed all nine real-window scenarios and the separate
product bundle without a local SDK override. The multilingual/four-style and
434-scalar corpus passed in JIT and source/cache-removed relocated AOT at 1x/2x.
Readbacks matched byte-for-byte, mask/CPU channel delta and warm extra
shaping/rasterization were zero, and final PTY/native/runtime resources were zero.
Each runner removed and verified all isolated inputs and generated files. The
remaining task toolchain, archive, reports, caches and formatting tools are cleaned
before delivery.

## SGR decoration validation (2026-11-21)

The locked public macOS SDK v0.1.5 was used without changes. Product and desktop
fixture checking passed after all 114 repository-owned files were formatted and
checked, including ignored probes and design documents. The new 1x/2x decoration
scene passes byte-exact CPU/Metal comparison with all five underline styles,
independent underline color, foreground strike/overline, faint and conceal.
Its warm frame is byte-identical without additional shaping or rasterization.

After source/cache removal and AOT relocation, all decoration, multilingual,
four-style and 434-scalar readbacks match JIT byte-for-byte at both scales. The
synthetic mask golden delta remains zero. Both executions finish with zero native
and runtime resources. The runner removed every staged input, generated binary,
cache, readback and report; absence of its workspace was verified separately.
These results do not qualify reference overlay/color parity or performance gates.

All 21 distinct terminal unit cases passed across disjoint batches: three cell
mask, three VT and fifteen desktop cases. The four new cases cover decoration
patterns/premultiplied colors, fractional/visibility/size bounds, real Metal
readback/cleanup and decoration-only blink deadlines. Previously completed cases
were accounted for separately; the other thirteen ran in nine isolated groups
with at most three groups in parallel. Every group's staged inputs, generated
files and workspace were removed, and the complete case set and absence of those
directories were verified. The ordinary runner's unit-package limit is now one
hour to accommodate independent case compilation; its per-case limit stays at
three minutes.

After unlocking the desktop, all nine real-window cases passed against the same
public SDK: close, quit and startup cancellation in JIT, relocated signed AOT and
`open` AOT. Real zsh output included all five underline styles, independent color,
strike/overline and wide Japanese text. Presented frames, 32×99 grid/PTY resize,
synchronized release/timeout, blink/bell, hidden/occluded pause/resume, steady idle,
application cursor bytes, Ctrl-C and continuous-output close/quit all passed.
The canonical output/state markers match across all three launch paths; final
PTY, native and runtime resources are zero.

Both product and acceptance bundles passed signature and inventory verification.
The runner deleted source and compiler cache before relocating the signed bundles;
`open` also used an invalid development resource root. The independent product
bundle excluded the native event injector, started its login shell and exited
cleanly on SIGTERM with zero final resources. Every staged input, bundle, binary,
cache, readback and log was removed, and absence of the test workspace was verified.
Temporary display/sleep assertions ended with the runner. These are automated
AppKit checks; manual IME/VoiceOver and the remaining phase 4 gates are separate.

## Packed stream validation (2026-11-21)

All 119 repository-owned files passed their formatters and format checks before
the final tests. Published macOS SDK v0.1.5 and all four archive/source pins are
unchanged. CPU construction, atlas bounds and frame ownership are Rinzu code;
Metal's small embedded shader is the only added GPU language code.

All 23 current unit functions passed in disjoint batches: 17 desktop, three
cell-mask and three VT cases. The final log names were checked against every
current unit declaration, with no missing or duplicate case. Packed coverage
includes exact little-endian offsets and boundary rejection, R8 and RGBA atlas
regions, RGBA/BGRA targets, negative origins, ordered texture/clip changes,
premultiplied faint paint, owned snapshots after reset, rejected reset/destruction
under physical GPU leases, idle/recording/submitted command settlement and
idempotent cleanup. The maximum case fills and renders all 65,536 records in a
2 MiB buffer, keeps one draw span and reads back the final pixel correctly.

The final image corpus passed in JIT and source/cache-removed relocated AOT.
All 434 synthetic masks match their CPU goldens at 1x/2x with channel delta zero.
Multilingual text, all four styles and SGR decoration rows match the legacy SDK
batch within the allowed channel tolerance; warm pixels and JIT/AOT readbacks
are byte identical. Additional warm shaping/rasterization and final native/runtime
resources are zero. Decoration-only CPU/Metal rows remain byte exact.

The product's packed canvas passed all nine unlocked-desktop scenarios: JIT,
relocated signed AOT and `open` AOT, each with close/quit/startup-cancel. State
and output match, including the 32×99 grid/PTY resize, real-shell input, SGR
decorations, synchronized output, blink/bell, hidden/occluded resume and steady
idle. Final PTY/native/runtime resources are zero. Both bundles passed signature
and inventory verification; the product excludes the native test injector and
passed shell startup/SIGTERM teardown after source and cache removal.

The isolated AOT comparison is reproducible after the format checks:

```sh
python3 tools/benchmark_packed.py --rinzu /path/to/toolchain/bin/rinzu
```

It prepares the glyph and pipelines before timing, reconstructs 4,096 backgrounds
and 4,096 atlas glyphs per sample, keeps two ordered spans, alternates backend
order and checks paired pixels exactly. Two warmups precede five measured pairs.
The workload excludes VT, CoreText shaping and presentation-clock jitter, and
uses the local Rinzu 0.4.0 debug toolchain on arm64 macOS 26.6.2.

| Measured pair | SDK build / frame ms | Packed build / frame ms |
| ------------- | -------------------- | ----------------------- |
| 1             | 29 / 30              | 54 / 55                 |
| 2             | 27 / 28              | 79 / 80                 |
| 3             | 30 / 30              | 54 / 55                 |
| 4             | 29 / 30              | 81 / 82                 |
| 5             | 28 / 29              | 54 / 56                 |
| Median        | 29 / 30              | 54 / 56                 |

The first pre-warmup build/frame was 34/36 ms for the SDK and 55/56 ms for
packed. Every measured frame writes 1,572,864 SDK vertex bytes or 262,144 packed
bytes; paired readbacks are byte exact and final native/runtime resources are
zero. These figures show a sixfold GPU buffer/transfer reduction and a CPU
regression for Rinzu byte construction on this toolchain. Construction dominates
the measured packed frame; allocation/GC attribution remains unmeasured. CPU
packing still needs optimization. The 60/120 Hz product gates, refresh cadence
and jitter remain unqualified.

Each runner removed and verified absence of its staged input, binary, bundle,
compiler cache, readback and resource reports. Formatting/measurement tools and
their outer temporary workspace are removed after the final checks.

## Packed CPU accumulation optimization (2026-11-21)

The CPU regression came primarily from growing immutable lists stored in class
fields. Each append copied the accumulated prefix. This applies to both quad
records and draw spans; the compiler's private local-loop construction optimization
does not apply to these escaping field updates. A CPU-only AOT probe at 8,192
records measured repeated fixed-byte accumulation at 33 ms with a growing list
and 2 ms with blocks of 64. Including the unchanged wire encoder measured
67 ms and 8 ms respectively. All probe outputs were byte exact.

The product now seals records and spans in blocks of 64 and keeps the final span
directly reachable for coalescing. It retains the 32-byte wire format, 65,536-quad
capacity, 2 MiB GPU buffer, paint order and physical GPU lease/settlement rules.
The implementation is entirely Rinzu; macOS SDK v0.1.5, its four pins and the
Metal shader are unchanged. It retains no previous-frame comparison cache.

After all 119 repository-owned files passed their formatters and checks, all 24
current unit cases passed in disjoint batches: 18 desktop, three cell-mask and
three VT. Log names were compared with every current declaration; there are no
missing or duplicate cases. The new GPU case crosses two completed span blocks
and partial record blocks with 130 spans and 132 quads, coalesces at both sealed
boundaries, verifies every output pixel, preserves prefix snapshots during later
appends/reset, and confirms old draws disappear after reset. Existing wire,
RGBA/BGRA parity, leased-buffer rejection, maximum capacity, cache/scale,
decoration and cleanup cases also passed.

All nine unlocked-desktop scenarios passed again in JIT, relocated signed AOT
and `open` AOT. Real-shell output/input, 32×99 resize, SGR styles, synchronized
output, blink/bell, hidden/occluded resume, close/quit/startup-cancel state and
output match. Product and acceptance bundles passed signature/inventory checks;
the product excludes the native test injector and passed shell startup/SIGTERM
teardown. Final PTY/native/runtime resources are zero.

The 1x/2x image corpus also passed in JIT and source/cache-removed relocated AOT:
all 434 masks retain CPU golden channel delta zero; multilingual text, four
styles and decoration pixels match the legacy backend within the existing
tolerance. Warm and JIT/AOT pixels are byte identical, with no additional warm
shaping/rasterization and zero final native/runtime resources. Decoration-only
CPU/Metal rows remain byte exact.

The same current fixture and Rinzu 0.4.0 debug toolchain measured a frozen
pre-change source and the optimized source sequentially. Each source was built
once, relocated after source/cache removal, then run at all four sizes. Each size
uses two warmups and five measured pairs, alternating SDK/packed order. Every
pair must have identical pixel readbacks and zero final native/runtime resources.

| Total quads | Previous packed build / frame ms | Blocked packed build / frame ms |
| ----------- | -------------------------------- | ------------------------------- |
| 8,192       | 55 / 56                          | 12 / 13                         |
| 16,384      | 199 / 203                        | 25 / 26                         |
| 32,768      | 734 / 737                        | 50 / 52                         |
| 65,536      | 3,249 / 3,252                    | 106 / 108                       |

Values are medians. At 8,192 quads CPU construction is about 4.6 times faster;
at maximum capacity it is about 31 times faster. The SDK vertex baseline in the
optimized run measured build/frame medians of 29/29, 58/59, 117/119 and 238/240 ms
at those sizes. The first optimized pre-warmup frame measured build/frame
13/14 ms at 8,192 quads. Transfer remains 32 bytes per quad, six times smaller
than the SDK's expanded vertices. This resolves the measured CPU regression.
The 65,536-quad frame still takes 108 ms; product 60/120 Hz cadence, VT/shaping,
refresh and jitter gates remain open.

Packed source SHA-256 values for this comparison:

- Previous: `288ac05b4f934363a02e3902c36e2d7ef2243311e2254d29959dcb46ff668d66`.
- Optimized: `d7eb781d1fe4f3cfb6c39f359c92076d7615069e5d29c02355287c475976a135`.

After all repository formatters/checks, reproduce the current measurements with:

```sh
python3 tools/benchmark_packed.py --rinzu /path/to/toolchain/bin/rinzu \
  --cells 4096 8192 16384 32768
```

`--cells` sets cells in each of the background and glyph layers. To compare a
source saved before editing, add `--baseline-packed /path/to/packed-before.rinzu`;
the runner replaces only its staged copy and prints the source digest. Each run
removes its staged inputs, binary, cache, readbacks and resource reports, including
failed builds. Temporary probe inputs and tools are removed after final checks.

## Missing-face font style validation (2026-11-21)

The preceding SGR, packed stream and CPU accumulation work was committed as
`dd38bf0` before this continuation. Missing-face synthesis adds no native or
SDK code and keeps all four published v0.1.5 archive/source pins unchanged.

All 120 repository-owned files passed their formatters and format checks before
testing. All 29 current unit functions passed in disjoint batches: 23 desktop,
three cell-mask and three VT. New coverage includes byte-exact bold/italic and
combined masks, signed slant ties, descender bounds, 2x bold width, maximum scale,
invalid dimensions/lengths and owned output. Trait policy tests cover real,
partial, mixed-face and color runs. The actual Monaco catalog/trait path keeps
four usable slots when styles are unavailable, preserves the configured family
and closes aliased native fonts once. Native layout/font resources return to zero.

The shared GPU scene checks regular/bold/italic/combined `g` against a CPU
coverage and baseline-placement oracle at 1x/2x, plus faint wide Japanese text,
color emoji, distinct styled raster identities and warm shape/raster/atlas reuse.
The complete corpus, including all 434 symbols and the existing multilingual,
four-real-style and SGR-decoration scenes, passed JIT and source/cache-removed
relocated AOT. New style readbacks and unchanged warm frames are byte identical;
synthetic cell golden channel delta and final native/runtime resources are zero.

After the console was unlocked, all 120 repository-owned files passed their
formatters and checks again. Product/fixture type checks and both signed bundles'
inventory/signature verification passed. JIT, source/cache-removed relocated AOT
and `open` AOT passed all nine close/quit/startup-cancel scenarios without skips.
Output and terminal states matched, including the 32x99 grid/PTY resize,
synchronized output, blink/bell/hidden/occluded resume, input and decorations.
PTY/native/runtime resources returned to zero in every execution path.

The relocated product bundle excluded the test injector, started its real shell
with a synthetic home, and exited on SIGTERM with zero final runtime resources.
The runner verified an unlocked console before opening each test application.
Every staged source, application, cache and report was removed, followed by the
dedicated formatting tools, logs and temporary root; removal was verified.
After the repository format/check procedure, reproduce this desktop run with:

```sh
python3 tools/test_desktop.py --rinzu /path/to/toolchain/bin/rinzu --skip-unit
```

## Font configuration validation (2026-11-21)

Missing-face synthesis was committed as `598ec64` before this continuation.
Font settings, variation policy, complete resource generations, canvas admission
holds and VT/PTY geometry replacement are implemented in Rinzu. The SDK, native
sources and Metal shader are unchanged; all four consumers retain the published
v0.1.5 archive/source pins.

All 121 repository-owned files passed their formatters and checks before tests.
All 31 current unit functions passed: 25 desktop, three cell-mask and three VT.
The final coverage audit matched every current declaration without missing or
duplicated cases. New coverage checks strict JSON settings, bounds, duplicate
axes and order-independent equality. The GPU scene applies actual installed
variable-font axes to all four selected style slots, replaces measured geometry,
retires the old font/shape/raster owner, and verifies warm reuse.

At 1x/2x, live font changes alter pixels; restoring the default restores exact
original pixels. Equal settings are a no-op and forced reload reconstructs exact
content with fresh caches. Unsupported axes, rejected geometry and an encoding
GPU lease preserve the active owner and pixels. Probes explicitly verify that
unsupported axes and GPU leases fail before the geometry callback runs.

The complete 434-scalar, multilingual, real/missing-style, decoration and font
configuration corpus passed JIT and source/cache-removed relocated AOT. All
readbacks match between execution modes; the synthetic-cell CPU golden channel
delta and additional warm shape/raster work are zero. Font configuration output
contains default, configured and actual variable-face frames at each scale.

Product/fixture checks, both signed bundles' inventory/signature verification,
and all nine real-window scenarios passed without skips. JIT, relocated signed
AOT and `open` AOT agree on output, state and the restored 32x99 grid/PTY. The
window fixture verifies that only the latest waiting request is adopted, invalid
geometry preserves the pane, explicit reload preserves its content, and the
original settings restore dimensions. The surface identity, real shell cwd/env
and input route survive every change. The relocated product also starts with
Monaco/18-point JSON settings, excludes the injector and exits on SIGTERM.
Final PTY/native/runtime resources are zero in every execution path.

All staged source, applications, executables, cache, readbacks and resource
reports were removed, including unsuccessful preparation attempts. Formatting
tools, logs and the dedicated temporary root were removed after final checks;
the repository audit found no task-generated binary or temporary file.

## Search overlay validation (2026-11-21)

Font configuration was committed as `2b58ad4` before this continuation. Typed
search snapshots, viewport metadata, bounded projection, publication and fills
are Rinzu code. The `rinzu.macos` SDK, native sources, shader and all four
published v0.1.5 archive/source pins are unchanged.

All 122 repository-owned files passed their formatters and checks before tests.
The final coverage audit matched all 35 current unit declarations without
missing or duplicated cases: 28 desktop, three cell-mask and four VT. New tests
cover typed/legacy range equivalence, the actual 256-match bound, wide and
combining cells, soft-wrap and history projection, overlap ordering, publication
conflicts and limits, the 32,640-byte coverage bound and owned masks after clear.
An actual DEC 47 transition preserves content revision while changing generation;
the primary-screen result correctly becomes inactive on the alternate screen.

At 1x/2x the GPU scene compares every pixel in blank normal/selected search cells
with independent expected RGBA bytes. Warm frames and clear are byte exact;
canonical VT bytes, shape/raster counts and atlas texture allocations stay
unchanged. Publication during an encoding GPU lease preserves the old packed
records. Search remains attached to the published frame during DEC 2026 and
becomes inactive when edited content is released. A fresh result restores marks.

The complete synthetic 434-scalar, multilingual, real/missing-style, decoration,
font-configuration and search corpus passed JIT and source/cache-removed relocated
AOT. All readbacks match between modes; synthetic-cell golden channel delta and
additional warm shape/raster work are zero. The existing VT/PTY compatibility
probe also passed in JIT and relocated AOT with identical UTF-8, selection/search
wire, logical-anchor, semantic, damage and real-shell markers and zero resources.

Product/fixture checks, both bundle signatures/inventories, all nine real-window
cases and the configured product's shell startup/SIGTERM teardown passed without
skips. JIT, moved signed AOT and `open` AOT agree on canonical output and the
restored 32x99 grid/PTY. The window fixture publishes the two real PTY matches,
changes selection without more output, clears marks, rejects a regressed
generation and hides stale ranges after new output. Final PTY/native/runtime
resources are zero throughout.

All staged sources, executables, bundles, cache, readbacks and reports were
removed on success and failed preparation. Formatting tools, logs and the task's
temporary root were removed after final checks, and the repository artifact audit
found no generated binary or temporary file from this work. These checks qualify
the current encoded-channel fill path; reference linear-light/P3 overlay parity,
selected-result outlines and the phase 4 performance gates remain open.

## Selection overlay validation (2026-11-21)

Search highlights were committed as `1e8ce05` before this continuation. Selection
snapshots, shared copy normalization, viewport projection, publication and
composition are Rinzu code. Native sources, the Metal shader, `rinzu.macos` and
all four published v0.1.5 archive/source pins are unchanged.

All 123 repository-owned files passed their formatters and checks before tests.
The final coverage audit matched all 39 current unit declarations exactly once:
31 desktop, three cell-mask and five VT. New tests cover backward ranges, CJK
continuations, combining and emoji graphemes, copy compatibility, soft-wrap
logical anchors, history scrolling, alternate-screen invalidation without a
revision change, publication conflicts and bounds, idempotence, the 32,640-byte
coverage limit, clear/close and ownership of previously returned masks.

At 1x/2x every blank selection pixel over `203040` matches independent RGBA
`30 54 7d ff`. Ordinary and selected search over that selection match
`6e 77 6a ff` and `9e 7d 3a ff`. Warm frames preserve shape/raster counts and
texture allocation; clear restores the original pixels and canonical VT bytes
stay unchanged. Selection publication preserves an encoding GPU lease's packed
records. DEC 2026 retains the published projection, release hides stale ranges,
and a fresh snapshot restores coverage using existing background slots.

The complete 434-scalar, multilingual, real/missing-style, decoration,
font-configuration, search and selection corpus passed JIT and source/cache-removed
relocated AOT with byte-identical readbacks. Cell golden channel delta and added
warm shape/raster work are zero. The legacy VT/PTY probe also passed in both modes
with matching copy/search wire, logical anchors and real-shell markers.

Product/fixture checks, both bundles' signatures/inventories, all nine real-window
cases and configured product shell startup/SIGTERM teardown passed without skips.
JIT, relocated signed AOT and `open` AOT agree on output, state and the restored
32x99 grid/PTY. The window fixture selects real PTY CJK/combining text in reverse,
changes to a wide continuation endpoint without output, composes with search,
clears coverage, rejects an older generation and hides stale coordinates after
new output. Final PTY/native/runtime resources are zero throughout.

Every staged input, executable, bundle, cache, readback, report and workspace was
removed, including failed preparation and interrupted discovery while distributing
the remaining unit groups. Formatting tools, logs and the dedicated temporary
root were removed after final checks. The repository audit found no artifact from
this work; its ten pre-existing cache libraries were preserved unchanged.
Pointer selection/auto-scroll/clipboard routing remains phase 5 work. Preedit,
selected-search outlines, linear-light/P3 qualification and the other phase 4
gates below remain open.

## Selected-search outline validation (2026-11-21)

Selection rendering was committed as `ee361da` before this continuation. The
selected interval, contrast decision, rounded edges, SGR composition and cache
identity are Rinzu code. Native sources, `rinzu.macos`, the packed shader and all
four published v0.1.5 archive/source pins remain unchanged.

All 124 repository-owned files passed their formatters and checks before tests.
The final coverage audit matched all 42 current unit declarations without missing
or duplicated successful cases: 34 desktop, three cell-mask and five VT. New tests
cover contrast, whole-wide/soft-wrap geometry, 1x/1.25x/1.5x/2x rounded edges,
immutable ownership, SGR/opaque-edge composition, tiny overlapping edges, invalid
bounds and the shared row extent/byte limits.

The independent Float sRGB oracle checks every red/green pair's monotonic blue
cut point against the actual integer transfer table. All 65,536 cut points agree,
qualifying the black/white decision for all 16,777,216 RGB byte colors. This checks
contrast only; the current fill path still uses encoded-channel composition.

The 1x/2x GPU scene checks every opaque white/black edge on dark/light backgrounds,
including wide glyphs and multiple rows. Outlines share the two existing SGR row
quads, retain foreground shaping, reuse combined rasters on warm frames, and clip
without adding edges at the scissor boundary. Publication while an outlined atlas
page is GPU-leased preserves the submitted packed bytes. Clear restores the
original SGR/light-background image exactly; final native/GPU resources are zero.

The full 434-scalar, multilingual, real/missing-style, decoration,
font-configuration, search, selection and outline corpus passed JIT and
source/cache-removed relocated AOT with byte-identical readbacks. Cell golden
channel delta and added warm shape/raster work are zero. Existing search/selection
scenes now include the selected outline in their pixel and reuse assertions.

Five existing unit cases initially reached the 180-second budget during the
parallel run. A sampled worker was preparing the compiled runtime and generating
JIT code. With concurrency reduced to three and the compilation-inclusive budget
set to 300 seconds, all five cases passed, along with the two previously unrun
cases. No assertion failure occurred. These compilation timings do not qualify
the phase 4 runtime performance gates.

Product/fixture checks, both signed bundle inventories/signatures, all nine
real-window cases and configured product shell startup/SIGTERM teardown passed
without skips. JIT, relocated signed AOT and `open` agree on canonical output,
state and the restored 32x99 grid/PTY. The real PTY fixture checks the selected
outline interval, changes selection without output, clears it and rejects stale
publications. Final PTY/native/runtime resources are zero throughout.

All staged sources, bundles, executables, cache, readbacks, reports and workspaces
were removed, including failed preparation and timed-out runs. Sampling output,
formatting tools, logs and the dedicated temporary root were removed after final
checks. The repository audit found no artifact from this work; its ten existing
cache libraries were preserved unchanged. Preedit, partial damage, recovery,
linear-light/P3, accessibility preferences, fairness and the final performance
gates remain open.

## Preedit presentation

`PreeditText.create` owns at most 64 KiB of UTF-8 text with a validated UTF-16
selection. It rejects surrogate-interior and out-of-range endpoints before
publication. Streaming UTF-8 decoding and the VT's Unicode 17 breaker/width
measurement produce immutable clusters, split at 64 source scalars. Display
controls become replacement characters; a zero-width leading cluster receives a
dotted circle. Selection overlap and an interior caret resolve to whole graphemes.

`Pane.preedit` anchors the buffer to the currently published frame, not pending
DEC 2026 output. `publishPreedit` has a monotonic publication generation with
conflict/regression checks and idempotence. `clearPreedit` removes the composition.
Source generation/revision, viewport, grid dimensions and cursor coordinates must
still match; cursor movement, editing, scrolling, resize and screen changes hide
stale text. Hidden terminal cursors do not display preedit. Once retired,
returning coordinates cannot revive it; a newer
explicit publication is required. Synchronization metadata alone preserves the
visual key, while the cached frame still carries current bell/sync metadata.
Clear/close release
retained state while previously returned snapshots/plans remain owned.

Projection wraps whole wide clusters, clips to the viewport and clamps the caret.
A cluster wider than the entire grid is omitted and marks the plan clipped.
Only visible cells are retained in the plan; the layout cache is scale-independent
and its identity contains no input text. `preeditCaret` returns the common grid's
rounded device-pixel bar rectangle for later candidate-position conversion.
It fails when no active composition is available.

`Frame.foreground` resolves the default foreground, including global reverse,
independently of the cursor's custom color. The immutable paint frame substitutes marked cells, repairing any partially
covered underlying wide cell to blank complete cells. Canonical VT rows, copy,
search and PTY bytes are unchanged. Normal glyphs draw first, followed by opaque
preedit backgrounds and CoreText-owned marked glyphs, including narrow synthetic
symbol candidates. Marked cells use resolved default foreground/background colors,
a single underline, and selected RGB `4a90e2` at alpha 128/255 over the default
background. Source search/selection fills do not tint marked cells. Row images
retain the marked underline while excluding search outlines inside its region.
The steady foreground bar draws last and suppresses the ordinary cursor blink
deadline until clear. Every cell still has at most one background/glyph slot,
every row one decoration quad and the frame one cursor; the 65,411/65,536 bound
and existing atlas budgets/lifetime rules remain unchanged.

This is the phase 4 rendering API. Native marked/replacement callbacks, OS IME
commit/cancel, focus policy, text-input/AX snapshots and screen-coordinate candidate
placement remain phase 5 work. It does not send the composition buffer to the PTY.

## Preedit validation (2026-11-21)

Selected-search outlines were committed as `52be21e` before this continuation.
Text validation, source anchoring, projection, paint replacement, outline
occlusion, caret geometry and publication are Rinzu code. Unicode measurement is
shared with VT storage; `Frame.foreground` exposes the resolved default color.
Native sources, `rinzu.macos`, the packed shader and all four published v0.1.5
archive/source pins are unchanged.

All 125 repository-owned files passed their formatters and checks before tests.
The final coverage audit matches all 47 current unit declarations: 39 desktop,
five VT and three cell-mask. Earlier preedit results were superseded by a final
five-case run after permanent retirement and synchronization-key refinements.
All selected cases passed without skips or timeouts, using a compilation-inclusive
300-second case budget.

New coverage includes the actual 64 KiB limit, linear UTF-8 decoding, UTF-16
surrogate boundaries, whole wide/combining/ZWJ/flag clusters, display controls,
zero-width dotted circles and the 64-scalar split. Layout tests cover wrapping,
bottom clipping, complete cells after wide replacement, fractional device edges,
immutable ownership, publication conflicts/regression and close. Cursor-only
movement retires a source without a content revision change; returning coordinates
or repeating its generation cannot revive it. A newer explicit publication can.
Bell metadata stays current, while a synchronization-only change preserves the
visual key.

At 1x/2x every marked-space pixel over `203040` matches normal `20 30 40 ff`,
selected `35 60 91 ff`, or underline `11 22 33 ff`. The entire steady caret
uses default foreground `112233`, independently of custom cursor color `ff0000`.
Selected search edges are excluded inside the marked region while its underline
survives. CJK/combining/emoji and narrow box drawing take CoreText; warm frames
add no shape/raster/texture work. Clear during an encoding row-atlas lease leaves
old packed records owned and restores the exact original glyphs/cursor/search
outline after settlement. DEC 2026 retains the published composition; released
output hides it and a fresh snapshot paints the new source. Canonical VT bytes
remain unchanged and the existing cell/row/cursor quad bound is maintained.

The complete 434-scalar, multilingual, real/missing-style, SGR, font-configuration,
search, selection, outline and preedit corpus passed JIT and source/cache-removed
relocated AOT with byte-identical readbacks. Cell golden channel delta and added
warm shape/raster work are zero. The independent all-RGB outline-contrast oracle
also passed.

Product/fixture checks, both signed bundle inventories/signatures, all nine
real-window cases and configured product shell startup/SIGTERM teardown passed.
JIT, relocated signed AOT and `open` agree on canonical output, state and the
restored 32x99 grid/PTY. The fixture publishes marked Japanese/combining/emoji text,
changes its selection without output, queries caret pixels, rejects stale and
surrogate-interior updates, clears and hides it after new PTY output. The source
screen/cursor remains unchanged by the rendering API. Final PTY/native/runtime
resources are zero in every mode.

All staged inputs, executables, bundles, cache, readbacks, reports and workspaces
were removed. Formatting tools, logs and the dedicated temporary root were
removed after final checks. The repository audit found no generated artifact
from this work; ten pre-existing cache libraries were preserved unchanged.
Native IME/AX/input integration remains phase 5 work; partial damage, recovery,
sRGB/P3, fairness and final performance qualification remain open.

## Retained damage validation (2026-11-22)

Preedit was committed as `5261e18` before this continuation. Prepared paint,
row stamps, raster re-pinning, old/new ink bounds, retained-image publication,
visibility retirement and failure authority are Rinzu implementation. Global
reverse advances the VT resolved-color epoch without editing stored row content;
repeating the mode leaves the epoch unchanged. Native sources, `rinzu.macos`,
all four v0.1.5 archive/source pins and the packed shader are unchanged.

All 127 repository-owned files passed their formatters and checks before tests.
All 50 current unit declarations passed: 42 desktop, five VT and three cell-mask.
The desktop declarations were divided into three disjoint 14-case groups in
isolated copies; their union matches the current declarations without omissions
or duplicate cases. VT was rerun after the reverse-epoch change, and the current
GPU case was rerun after adding CPU encoding-failure authority. The standard
runner now gives each case a compilation-inclusive 300-second budget and scales
the package deadline with its declarations. Superseded checks and failed setup
runs were cleaned through the same isolated-workspace finalizers.

At 1x/2x, sixteen retained states match a separate complete-repaint renderer byte
for byte, including multilingual/combining/emoji, synthetic cells, italic ink,
SGR, cursor movement, search/selection/preedit, clear, DEC 2026, bell and resume.
One row edit prepares one row and emits fewer quads than full repaint. Unchanged
exposure adds no row preparation, packed records or offscreen upload. Cursor
movement rebuilds both affected rows. Per-row operation tests cross sealed and
pending 64-operation blocks and verify half-open ink intersections.

Additional checks cover 1.25x/2.25x fractional scale, forced font replacement,
VT resize, physical target resize, text-only blink and equal-default-color global
reverse. The latter changes custom cell pixels despite unchanged default colors
and row content; a repeated mode produces no image update. Cache pressure rejects
retired overflow, evicted serials and old-scale rasters before reuse.

A one-quad batch deliberately fails after CPU row adoption and the retained copy
quad. The next attempt must fully repaint and equal the independent oracle.
Another prepared attempt is deliberately never rendered/published and also
forces a full retry. Hidden release clears frame pins and both images. Oversized
and over-budget image pairs return to direct painting without retaining textures.
The complete 434-scalar, multilingual, style, decoration, font, search, selection,
outline, preedit and retained-damage corpus passed JIT and source/cache-removed
relocated AOT with byte-identical readbacks, cell golden delta zero, warm reuse
and zero final resources. The all-RGB contrast oracle also passed.

One earlier relocated AOT desktop run timed out waiting for an additional frame.
Named waits now retain frame/clock/window diagnostics on failure. Three relocated
AOT close-scenario probes then passed with zero resources, without a product-code
change for that timeout; its initial cause was not reproduced. With these
retained diagnostics, the final complete matrix passed all nine cases:
JIT, source/cache-removed relocated signed AOT and LaunchServices `open`, each
with close/quit/startup-cancel. Canonical output, state and the restored 32x99
grid/PTY match. The real fixture checks retained-image retirement while
hidden/occluded, bounded recreation on resume and unchanged exposure without
an offscreen repaint. Both bundle inventories/signatures and configured product
shell startup/SIGTERM teardown passed; final PTY/native/runtime resources are zero.

All isolated runs removed their staged inputs, executables, bundles, caches,
readbacks, reports and workspaces, including failed/superseded preflights and the
AOT timeout. The final audit matched all current unit declarations and the nine
canonical desktop results. Formatting tools, diagnostic samples, logs and the
dedicated temporary root were removed after final checks; no task-generated
repository artifact remains. Ten pre-existing cache libraries were preserved
unchanged. The design still uses one full-width damage band and whole-image copies. sRGB/P3,
linear-light goldens, automatic recovery/preferences, fairness and 60/120 Hz
performance qualification remain open.

## Canonical color foundation (2026-11-22)

`packages/render-color` defines owned straight-alpha RGBA8 sRGB, tagged Display
P3 admission, encoded native premultiplication boundaries and linear-light
source-over with independent opacity and coverage. All conversion, validation,
transfer tables and row-padding preservation are Rinzu code. The package has no
native dependency. Transfer tables are generated deterministically with
`python3 -B tools/color_tables.py`; ordinary checks use `--check`.

Run the comparison after the repository format checks:


The oracle uses pinned source hashes; ordinary tests never rewrite them. This
checkpoint establishes the CPU contract. Production sRGB Metal integration and
GPU color comparison are the next separate checkpoint.

## Linear-light Metal integration (2026-11-22)

Packed records now use hardware triangle instancing. The generic `rinzu.macos`
SDK adds checked instance/base-instance ranges, sRGB textures and surfaces,
linear blending and encoded readback. The product admits straight RGBA8/P3 color
images in Rinzu, decodes encoded color once and keeps mask coverage independent
of tint opacity. Retained targets and visible surfaces both use sRGB formats.
Selections, search fills, decoration colors and preedit backgrounds share the
canonical linear-light CPU policy.

The GPU fixture compares 4,096 independently generated color/coverage/opacity
cases at each of 1x and 2x in JIT and source/cache-removed relocated AOT. Every
channel differs from its CPU oracle by at most one. The pinned 434-scalar mask
coverage goldens remain unchanged; the verifier independently encodes that
linear coverage for sRGB target comparison. The existing multilingual, style,
font configuration, search, selection, outline, preedit, fractional-grid and
retained-damage corpus also passed in both modes. Ten affected unit declarations
passed across disjoint batches, including real atlas upload, packing/leases,
decoration, overlays, glyph cache and offscreen cleanup. Final resources were zero.

The SDK's generic implementation was committed locally at `27a4466` and
qualified as 0.2.0 through its native, Source JIT/AOT, GUI, sanitizer, cancellation
and source-archive distribution suites. At that checkpoint external publication
awaited explicit approval, so the app
selected the exact eight-file source snapshot under
`vendor/rinzu-macos`, with portable relative dependencies and local module locks.
No terminal policy was added to that SDK. The source inventory checker then
verified every byte against `source.json`; all eight files matched the qualified source archive
SHA-256 `938ba4adea3770e7f9374f07cdc9a09f6ab2b168e207ac3b3aaf30dcb77c51e0`.
No executable or generated cache was vendored.

```sh
python3 -B tools/check_macos_sdk.py
python3 -B tools/test_gpu_color.py --rinzu /path/to/rinzu
python3 -B tools/test_cell_render.py --rinzu /path/to/rinzu
```

## Owned environment and rendering recovery (2026-11-22)

The product projects generic SDK environment snapshots onto Rinzu font and
presentation policies. Font changes coalesce into a settled catalog/style/shape/
atlas transaction. Requested settings survive fallback and later catalog changes;
auto reload waits for in-flight manual settings transactions. Contrast selection
and search fills, independent non-color selection edges, cursor/caret contrast,
bell border/opacity and reduced-motion suppression leave VT data and stored
palette unchanged.

Display-paced canvases admit work through the shared pure Rinzu FIFO scheduler.
GPU failure first drains physical work, then drops pins, rows, retained images
and presentation deadlines. Rebinding replaces GPU/font resources while keeping
the view and terminal model. Three consecutive failures stop automatic retries;
only a completed visible frame resets the count. Explicit recovery, OS wake/device
change or a real focus/visibility resume can restart it. Ordinary repeated state
notifications do not renew the retry budget.

Preparation of rows/damage and encoding of GPU commands now use separate methods.
This keeps the retained-image authority rules while avoiding excessive compiler
error-flow state duplication. A full product check completed in 111 seconds with
the local debug toolchain after earlier diagnostic attempts exceeded 300 seconds. This is a compile-time observation, not a frame-time measurement.

After all repository-owned files passed formatting and format checks, the full
pixel corpus passed JIT and source/cache-removed relocated AOT at 1x and 2x.
Nine additional snapshots per scale cover preference combinations, returning to
normal, three bell policies and a contrast cursor. Retained results equal full
repaints; CPU color/edge checks, warm row reuse and unchanged VT snapshots pass.
All three affected decoration unit declarations also pass, including independent
two-outline colors, preedit removing both outlines while retaining SGR and
rejecting a third outline.

The real-window recovery fixture injects 1 or 3 error statuses only after real
Metal completion in its isolated test SDK. Both JIT and source/cache-removed
relocated AOT pass: the third failure pauses without active presentation timers,
queue turns, pins, retained images or presentation deadlines; explicit resume
rebuilds resources, preserves VT state and yields byte-exact full-repaint pixels.
No native/runtime resources remain. This is controlled completion failure,
not a physical GPU-removal or driver-crash capture. SDK source inventory remains
byte exact. [Lifecycle, contracts and runners](rendering-lifecycle.md) describe
ownership, cancellation, display clocks and the timing measurement boundaries.

## Final desktop and two-surface qualification

The final implementation is committed in `b423e6e`. All nine real-window cases
passed: JIT, source/cache-removed relocated signed AOT and LaunchServices `open`,
each with close, quit and startup cancellation. Product and fixture inventories
and signatures pass; configured shell startup and SIGTERM teardown pass. Final
PTY, native and runtime resources are zero. These cases include automatic font
notifications, an overlapping manual font settings transaction, explicit Device
replacement with unchanged surface/model and hidden/occluded retained-image
retirement. A failed preflight exposed a startup environment-redraw race: the
Pane now owns the empty VT frame before initial layout/shell readiness. Every
final mode explicitly redraws during startup. OS reloads also wait for manual font
transactions instead of superseding them. Failed and superseded runs remove
their workspaces too.

With the desktop matrix and other task compilers stopped, two actual canvases
shared one admission queue. JIT and relocated AOT both verify mutual exclusion,
hot/cold progress, idle/hidden presentation timers at zero, released pins/images,
resumed current pixels, unchanged VT state and zero final resources. The existing
pure queue cases additionally cover equal service across four panes and all 64
admissions. The window's CADisplayLink reported 60 Hz; a 120 Hz screen was
unavailable, as confirmed by the user.

| Product measurement                               | JIT       | Relocated AOT |
| ------------------------------------------------- | --------- | ------------- |
| Warm callback interval median, 120 samples        | 16.667 ms | 16.666 ms     |
| p95 absolute jitter from 16.667 ms                | 0.054 ms  | 0.065 ms      |
| Maximum observed callback interval                | 16.755 ms | 16.864 ms     |
| Retained preparation/encoding p95                 | 1 ms      | 1 ms          |
| Submission through GPU completion delivery p95    | 2 ms      | 2 ms          |
| Model damage to GPU completion p95, idle baseline | 37 ms     | 34 ms         |
| Model damage to GPU completion p95, hot partner   | 20 ms     | 20 ms         |

Each surface is 320×180 logical points with an independent 2×20 VT grid and a
hidden cursor. The hot producer changes a cell every millisecond. Cadence uses
120 warm retained/exposure frames after that producer stops; these timings do
not characterize full-screen text damage or 65,536-quad streams.

Latency uses 20 baseline and 40 hot-partner updates. Baseline updates can wake a
paused display link, while the partner keeps clocks warm. These are observations
of this fixture, not a claim that arbitrary load improves latency or a matched
100 MiB PTY comparison. Preparation/GPU-wait diagnostics have 1 ms resolution;
GPU wait includes completion delivery, not just device execution. Callback time
and retained pixels do not measure optical presentation or OS key-to-visible
latency. Full commands and measurement boundaries are in
[rendering lifecycle](rendering-lifecycle.md).

## Qualification limits and the worker decision

Phase 4 software checkpoints and available-screen qualification are complete.
120 Hz remains unmeasured. Actual hardware unplug/driver failure, Intel, optical
input latency and the phase 12 parser, transfer, 100 MiB partner-input, idle
CPU/RSS and Ghostty comparison gates remain separate qualifications. Finer damage
regions are a later optimization; current correctness uses one full-width band.

The [recorded Rinzu parser benchmark](phase2.md) remains about 0.28 MiB/s; this
change does not alter that parser. `Session.nextEvent` still feeds an owned PTY
chunk synchronously. At that recorded rate a 16 KiB chunk implies about 56 ms of
work (an estimate, not a new capture), beyond a 60 Hz frame period. The phase 4
architecture decision is therefore to keep parser/model behavior in Rinzu and
isolate bulk PTY/parser work from Main using the owned helper/transport work in
phase 7. Worker lifecycle, bounded admission/ACK, ordering and recovery belong
there; no terminal parser policy belongs in the macOS SDK. The paint-only
fairness fixture does not qualify bulk-parser GUI responsiveness.

At that checkpoint, all 167 owned repository files passed their formatters and
checks before final executable tests. SDK source bytes matched the fixed eight-file
inventory. Task cleanup removed all copied sources, executables, bundles, caches,
reports, logs, tools and the SDK worktree. The ten pre-existing repository cache
libraries were preserved unchanged. Public SDK publication and migration are
recorded below.

## Published SDK 0.2.0 migration (2026-11-22)

Following explicit publication approval, SDK commit `27a44664a04514058c31a4298e2a2b82444d7bbd`
was pushed to upstream main with its existing annotated `v0.2.0` tag. The
[public release](https://github.com/remi0753/rinzu-macos/releases/tag/v0.2.0)
contains the exact previously qualified eight-file source archive. The asset was
downloaded from its public URL and matches SHA-256
`938ba4adea3770e7f9374f07cdc9a09f6ab2b168e207ac3b3aaf30dcb77c51e0`.
Its source-tree digest is
`290936b1e77e5780280e3840c81fb1208f0a37ee8266ee6b2f5f7ff460c52867`.

All seven direct consumers now select that public URL and archive/tree pair:
the product, desktop SDK and desktop/cell-render/GPU-color/render-recovery/
frame-admission fixtures. The application-local SDK source snapshot was removed.
`tests/macos-sdk.json` records the public pin and original per-file hashes;
`tools/check_macos_sdk.py` verifies declarations, SDK integrity, locks and any
installed source. General OS APIs remain upstream; application logic remains
Rinzu. Rendering implementation and goldens are unchanged by this dependency
migration. Test staging restores each fixture from the public pin, and controlled
recovery injection operates only on an isolated copy of its installed source.

Public distribution acceptance passed after publication: all eight examples were
registered and checked, archive/offline restoration kept its lock unchanged,
resource and Metal probes passed JIT and relocated signed AOT after source/cache
removal, and a modified bundle asset was rejected. The seven application
consumers also passed fresh online and subsequent offline restores in an empty
isolated cache without changing their locks. The recovery runner's default source
selection produced the same controlled-error provider as before, while leaving
the installed public source byte exact.

On the public dependency, the product and desktop fixture passed type checking.
The 4,096-case P3/linear-light GPU corpus at both scales passed JIT and relocated
AOT within one channel unit. The full 434-mask, shaping, style, font configuration,
decoration, search/selection/preedit, retained-damage and accessibility corpus
also passed at 1x/2x in both modes, including warm reuse and zero final resources.
Outline contrast matched the reference Float sRGB computation for all 16,777,216
RGB inputs. Existing goldens were unchanged.

All nine public-SDK real-window cases passed: JIT, source/cache-removed relocated
signed AOT and LaunchServices `open`, each with close, quit and startup cancel.
Output, terminal state and teardown matched with zero final PTY/native/runtime
resources. Product and fixture bundle signatures and inventories passed; the
relocated product excluded test code and passed configured font/shell startup and
SIGTERM teardown.

All 157 owned application files passed formatting and format checks before the
public-dependency suites and after this record was updated. Application module
registration regenerated its local compiler cache; those generated files are
removed along with every isolated input, executable, bundle, cache, report, tool
and log from publication and validation. Installed immutable module sources remain
available for offline restores. Product Rinzu/native/shader sources are unchanged
by this migration.
