# Scroll response measurements

## Follow-up at `fdc6807`

The prior scroll fixture isolates viewport movement after the shell has finished
printing. This follow-up also covers native keyboard input, PTY echo and command
output, and input during sustained output. The endpoint for visible changes is
GPU completion for the frame containing the requested change.

| Order | Path | Cost to verify |
| ----- | ---- | -------------- |
| 1 | AppKit input → Pane → VT/renderer | The wheel drain adds up to 8 ms before model work. A viewport change then projects and publishes the entire visible text before yielding Main. Measure ingress, projection and frame completion separately. |
| 2 | VT frame → IME/accessibility | Even when VT reuses immutable rows, the document builder reads every cell and builds UTF-16 spans. The SDK serializes a rectangle for every span and AppKit parses and validates it. Check reuse of row text, span geometry and SDK work while preserving the current geometry and UTF-16 mappings. |
| 3 | Shell output → PTY → VT | VT parses each owned read synchronously on Main. Printable bytes still pass through grapheme bookkeeping and cell updates individually. Record read delivery, VT feed time, chunk sizes, and short command/echo response before changing the common path. |
| 4 | VT → retained paint → Metal | Inspect frame invalidation, clock/admission wait, row preparation, encoding and completion delivery. An ordinary viewport shift reuses row preparation, then encodes the full target. Measure these costs with the same viewport and styles before changing the retained renderer. |

Keep the checks for exact wheel movement, native input order, PTY bytes,
rendered pixels, and job/resource teardown. Use `fdc6807` with SDK `f4af4b7` for
the new comparison and label diagnostic spans that can overlap.

At `fdc6807`, the larger viewport spent median 10 ms projecting the document,
9 ms building span rectangles, and 26 ms publishing to AppKit for one history
step. The VT snapshot and renderer update took 1 and 3 ms. The frame's CPU
paint/encoding span was 17 ms, and its Metal completion wait was 5 ms. The
same workload at 720×468 points spent 4 / 3 / 8 ms on input projection,
geometry, and publication.

The bulk producer delivered 76,515 bytes. At 1280×800, the median read was
1,024 bytes and took 5 ms to parse, 14 ms to snapshot and update the renderer,
and another 45 ms in request/input processing, which includes the visible
document and its publication. The key injected while output was active took
253 ms to reach the PTY write receipt. A short command alone took 229.5 ms
median through GPU completion, with a median paint span of 52.5 ms. Full-width
VT scrolling marked every row with a new revision even when the row's cells
were simply moved. That invalidated the cached projections and row paint
preparation during ordinary line output.

### Changes

- The wheel FIFO waits 2 ms for adjacent packets. A non-wheel input still
  drains preceding movement first. Pointer packets skip keyboard proposal
  construction and unchanged status messages skip the AppKit update.
- Rinzu retains the previous viewport's encoded row strings and pairs of
  UTF-16 lengths and cell widths. A new viewport joins its row text, computes
  soft-wrap separators, and locates the caret and selection endpoints.
  `rinzu.macos` accepts these metrics with shared device-pixel edges. This
  avoids creating and serializing a rectangle for each cell in Rinzu. The
  SDK validates the text and grid before exposing the usual AppKit spans.
  Composition can still publish its explicit, independently positioned spans.
- The VT parser writes a ground-state ASCII run in batches within each row.
  It enters the general printer at row boundaries to preserve graphemes,
  wrapping, and semantic flags. Whole-row movement retains its cell-content
  revision while still marking the destination in wire damage. This allows
  both VT and the renderer to reuse content during scroll and command output.
- The PTY pump yields when completed reads accumulate at least 4 KiB of
  output. It parses and acknowledges each delivered chunk before yielding.

### Signed AOT comparison on 2026-11-23

The signed fixture ran after removing its source and compiler cache. Each
viewport used four warmups, 20 individual wheel events, 20 key/command pairs,
one 120-event wheel burst and one 900-line command. The child was zsh. The key
measurement ends on the GPU frame that includes its PTY echo. The command
measurement matches the GPU frame's VT revision to the response from the
child. During bulk output the fixture verifies the extra key's PTY write
receipt and checks the key reported by the child. Both versions read
76,515 bytes during the bulk measurement and scrolled exactly 120 rows during
the burst. Timings use the 1 ms monotonic clock.

| Measurement (ms) | 720×468 baseline → improved | 1280×800 baseline → improved |
| ---------------- | --------------------------: | ---------------------------: |
| Single-row scroll to model, median / p95 | 28 / 62 → 5.5 / 6 | 60.5 / 116 → 9 / 10 |
| Single-row scroll to GPU completion, median / p95 | 43.5 / 79 → 31 / 43 | 127.5 / 139 → 34.5 / 70 |
| Key echo to GPU completion, median / p95 | 22 / 64 → 15 / 18 | 56.5 / 114 → 13.5 / 22 |
| Enter to command response GPU completion, median / p95 | 64 / 99 → 19 / 21 | 229.5 / 258 → 24.5 / 62 |
| 120-event scroll burst to GPU completion | 118 → 100 | 249 → 180 |
| 900-line command to final GPU completion | 3,582 → 1,437 | 8,614 → 3,030 |
| Key to PTY write receipt during the 900-line command | 49 → 18 | 253 → 157 |

At the larger viewport, single-row input document construction and span
geometry fell from medians of 10 and 9 ms to below clock resolution. SDK
publication fell from 26 to 3 ms. The final frame's CPU paint and encoding
span still took a median 17 ms for a one-row scroll. Its Metal completion
wait was 5 ms. For the 120-row jump, the final CPU paint span took 143 ms.
The new viewport needs all its rows prepared and encoded for that jump.

For the larger bulk case, the median 1,024-byte read took 5 → 2 ms to parse,
14 → 5 ms to snapshot and update the renderer, and 45 → 4 ms to process
requests/input including the input snapshot. The diagnostic spans can overlap
frame timing. The final full-target paint, Main scheduling during large
output, and the display clock remain relevant to input latency. The fixture
observes GPU completion delivery. Optical presentation and 120 Hz remain
unmeasured.

Both builds use the local debug Rinzu 0.4.0 toolchain with executable SHA-256
`7663ad2d2ed3b76ea4ded6ebd19eb152e9ed09e964fdfd2e2f18c2167d2174e7`.
The measurements start after the application has warmed. One bundle build
exceeded the original 20-minute build deadline during compilation.
The runner now allows 40 minutes for that step.

```sh
python3 -B tools/benchmark_scroll.py --rinzu /path/to/rinzu \
  --ref fdc6807 --sdk /path/to/sdk-at-f4af4b7
python3 -B tools/benchmark_scroll.py --rinzu /path/to/rinzu
```

### VT feed timing

A headless AOT probe fed the same input to both versions of the VT in a 24×80
grid. Each sample feeds eight identical chunks. The ASCII input repeats
letters, digits and CR/LF. The mixed input repeats UTF-8, emoji, SGR and CR/LF.
One warmup preceded three samples for each workload. The clock measures feed
time through the last state mutation.

| Input per sample | Baseline median (range) | Improved median (range) |
| ---------------- | ----------------------: | ----------------------: |
| 311,296 bytes ASCII | 2,510 ms (2,328–2,794) | 1,446 ms (856–1,585) |
| 286,720 bytes mixed | 2,788 ms (1,986–3,093) | 1,959 ms (1,858–2,352) |

### Validation for the follow-up

SDK `4aff720` passed the five source checks and all 49 native cases with
AppKit, Metal and ASan/UBSan. After an intermittent IME framework crash in the
first native suite run, the baseline and optimized SDKs each passed two
repetitions of the focused input probe, and the complete SDK rerun passed.
The product type check passed against the qualified sibling SDK. Seven SDK
dependency inventories matched, and all seven locks restored offline.

The offscreen Metal corpus matched JIT and relocated AOT at 1× and 2×.
It includes 434 masks, font styles, text shaping, selection/search/preedit,
retained damage and 64 scroll states with fractional-scale coverage. The
tests compare retained painting with a complete repaint and verify that
native and runtime resources return to zero.

The extended native keyboard, IME, mouse, selection, paste, clipboard and
focus scenarios produced the same results in JIT and relocated signed AOT.
Both runs released all PTY, native and runtime resources.

## Previous baseline

The 2026-11-22 baseline uses application checkpoint `37d4c37` and local SDK
`17e37fa`. The fixture drives native wheel events through the production Pane,
VT, input projection and Metal canvas. It uses default fonts, 600 controlled
history lines containing ASCII/CJK/emoji, four warmups, 20 single-row scrolls
and one burst of 120 events. Every event must contribute exactly one row to
the final viewport; discarded input cannot improve the timing.

The signed AOT bundle runs after source/cache removal. A probe in the disposable
copy records which viewport entered each draw and publishes that identity only
after GPU completion. Timing ends at completion delivery for the requested
viewport, rather than at model mutation or frame admission. The application's
normal drawing and input paths remain in use. All task compilers were stopped
during the baseline measurements. Times have 1 ms resolution.

| Baseline measurement                   | 720×468 points, 27×87 cells | 1280×800 points, 49×158 cells |
| -------------------------------------- | --------------------------: | ----------------------------: |
| Single-row model median / p95          |                24.5 / 28 ms |                  124 / 133 ms |
| Single-row GPU completion median / p95 |                116 / 133 ms |                  328 / 353 ms |
| Preparation/encoding span median / p95 |                 86 / 101 ms |                197.5 / 221 ms |
| Last frame's GPU wait median / p95     |                    3 / 4 ms |                      4 / 7 ms |
| 120-event burst, final GPU completion  |                    6,738 ms |                     21,178 ms |
| Frames completed during that burst     |                          35 |                            37 |

The synchronous VT snapshot alone took a median 4 / 11 ms per update.
Visible-document construction, span geometry and SDK publication took
3 / 6 / 11 ms at the smaller size and 8 / 20 / 44 ms at the larger size.
These diagnostic intervals overlap the complete event-to-GPU interval; they
must not be added to the preparation figure as independent CPU samples.

## Improvements

- Rinzu caches the device-pixel grid edges used by input spans. Fractional
  scales, wide cells and newlines retain the original geometry; requests
  extending beyond the table use the original bounded calculation.
- VT keeps only the previous immutable viewport and reuses resolved cells when
  generation, dimensions, logical identity, offset and row revision match.
  Cursor and frame metadata remain fresh, including alternate-screen/reset and
  palette changes.
- Retained painting reuses overlapping rows when the viewport moves. Immutable
  commands share storage; cell edges and font baselines move independently.
  Changed-height synthetic masks and incompatible decoration layers rebuild.
  A viewport move still repaints the full GPU target; it never copies an
  unshifted old image.
- Shape entries retain their immutable font/matrix identifiers. Glyph-relative
  zero coordinates avoid a JSON number/encoder allocation for each painted
  character. Font identity, glyph identity and relative geometry still identify
  each raster.
- One scope-owned job collects adjacent wheel events for up to 8 ms. The FIFO
  preserves gesture phases, fractions, per-event clamping and input order.
  Contiguous history scrolls publish their final viewport together; a following
  non-wheel event first finishes that history update. Focus, reset and close
  retain the existing revocation and resource ownership.
- SDK `f4af4b7` assembles generic input snapshot span numbers in Rinzu without
  a JSON value tree per span. JSON text escaping, exact finite coordinate round
  trips and bounds passed JIT/AOT. Native code is unchanged. The SDK remains
  unpublished at the user's request.

## Measured result

The same signed-AOT fixture and toolchain, with SDK `f4af4b7`, produced:

| Improved measurement                   | 720×468 points, 27×87 cells | 1280×800 points, 49×158 cells |
| -------------------------------------- | --------------------------: | ----------------------------: |
| Single-row model median / p95          |                  25 / 55 ms |                   60 / 112 ms |
| Single-row GPU completion median / p95 |                42.5 / 76 ms |                103.5 / 136 ms |
| Preparation/encoding span median / p95 |                  10 / 47 ms |                    17 / 63 ms |
| Last frame's GPU wait median / p95     |                    3 / 5 ms |                      5 / 5 ms |
| 120-event burst, final GPU completion  |                       89 ms |                        228 ms |
| Frames completed during that burst     |                           1 |                             1 |

Single-row completion medians improved 2.7× / 3.2×. Burst completion improved
75.7× / 92.9× while preserving every requested row and per-event clamping.
The burst ends at exactly 120 rows of movement, rather than dropping events.
Other task builds and tests were suspended during this measurement and resumed
in a `finally` block. Both runs retired native, PTY and runtime resources.

The cached VT projection's median interval fell below the 1 ms clock resolution.
Document / span geometry / SDK publication medians were 3 / 2 / 8 ms at the
smaller size and 10 / 9 / 26 ms at the larger size. These are diagnostic spans,
not independent timing components to add to the overall preparation figure.
The large viewport still has visible-document and synchronous OS snapshot cost;
these results do not meet or claim a 16.7 ms input-to-presentation budget.

Both measurements use the same local Rinzu toolchain export, whose executable
SHA-256 is `190bd1c6baf70938a7206d0221052f94c5dab2083c1ca93d2cedd98c0def5f4f`.
This is an application optimization comparison on the available 60 Hz display,
not the final release-toolchain or 120 Hz performance gate.

## Correctness validation

Nine pure desktop model tests and four VT frame tests passed. The GPU corpus
adds 64 scroll states across 1x, 1.25x, 2x and 2.25x, comparing retained painting
with an independent complete repaint. It includes bidirectional movement,
CJK/combining/emoji, backgrounds, synthetic masks, decorations and moving
selection/search overlays. JIT and relocated source/cache-removed AOT pixels matched, including the existing
434-mask, text/style, preedit, damage, retry and accessibility-preference corpus.
Warm caches and zero native/runtime resources were verified. Extended input
integration passed JIT and relocated signed AOT. The ordinary close/quit/cancel
matrix passed all nine JIT/relocated-AOT/LaunchServices paths, with identical
state/output and zero PTY/native/runtime resources. The separate source-free
product bundle passed shell startup, signal teardown, test-code exclusion and
post-startup resource-inventory/signature verification.

## Reproduction

Run all repository formatters and format checks first, then:

```sh
python3 -B tools/benchmark_scroll.py --rinzu /path/to/rinzu \
  --ref 37d4c37 --sdk /path/to/sdk-at-17e37fa
python3 -B tools/benchmark_scroll.py --rinzu /path/to/rinzu \
  --sdk /path/to/qualified-sdk
```

The fixture and tool stay identical when `--ref` replaces the production
packages. Source SHA-256 values identify the measured implementation. Stop
other task compilers and GPU tests before comparing timings. The runner removes
its source copies, applications, binaries, reports and caches even on failure.

This workload measures controlled native event injection and GPU completion,
not optical presentation or sustained bulk PTY output. The separate pixel
corpus verifies text, styles, overlays, preedit and retained painting. Runtime,
PTY and native resources must return to zero after each run.
