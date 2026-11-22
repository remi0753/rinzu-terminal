# Scroll response measurements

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
