# Scroll response measurements

## Follow-up at `38772d1`

The final CPU paint for a 120-row jump at 1280×800 took a median 84 ms.
Shaping and raster preparation were the largest steady costs. Sampling also
found the Rinzu collector under the quad encoder. The 720×468 bulk key's
38 ms observation included 34 ms before application ingress.

| Order | Path | Verification |
| ----- | ---- | ------------ |
| 1 | Packed quads | Measure the bytes and allocations needed to emit the same 32-byte records. Compare exact output and stack samples during retained row replay. |
| 2 | Cold shaping and raster preparation | Measure shape misses and reuse of raster identities across rows. Keep CoreText ordering, fallback faces, cluster boundaries, and atlas lifetimes intact. |
| 3 | Bulk key ingress | Record injection, native delivery, PTY admission and receipt alongside Main-thread paint intervals. Repeat at 720×468 to identify which interval accounts for the largest samples. |

Compare the previous and candidate builds at both viewport sizes after builds
finish. Record the 120-row endpoint, ordinary scroll and key response, and the
900-line command through its final completed frame.

### Changes and isolated checks

- The packed renderer builds four 64-bit words per quad and emits a byte
  array for up to 64 quads at once. Rinzu `dee84a62` adds `packInt64LE` for
  immutable little-endian packing. The CPU/GPU record layout, validation,
  quad order and draw spans are shared by both versions.
- A single zero-baseline glyph in a disjoint native run produces its existing
  raster key in one formatting operation. Composite, offset or overlapping
  glyphs use the full run and relative geometry. SDK `79ba171` walks ordered
  CoreText cluster boundaries directly and reserves the native glyph storage.
  Unordered indices still use the sorted-boundary lookup.
- The VT keeps printable ASCII strings in each terminal state and reuses them
  while constructing snapshots. Combined graphemes and other scalars still
  use the original cell text path. The PTY pump yields after a completed read
  at 4 KiB or 5 ms and uses the existing intermediate paint budget.

An isolated JIT/AOT probe matched 4,096 packed records and the existing
geometry, opacity and byte-order assertions. Across three alternating AOT
runs of 131,072 quads, median time was 170 → 150 ms, managed allocation was
164.4 → 101.5 MB and the number of allocated managed objects was
529,671 → 400,566. The Rinzu byte-construction suite passed four tests,
including JIT/relocated AOT and worker GC stress.

The native probe matched 245 canonical CoreText snapshots. For the bulk
fixture's mixed lines, the median thread CPU time for 245 shapes was
93.0 → 90.6 ms across alternating runs. The SDK's 49 native checks, including
Metal and ASan/UBSan, passed.

The ASCII reuse probe matched all paint cells and cursor geometry across 64
mixed-text viewports in JIT and AOT. In three alternating AOT runs at 27 rows
by 87 columns, the combined snapshot time for 160 output chunks fell from
350 to 331 ms. Managed allocation across feed and snapshot fell from 240.4
to 181.8 MB. All 12 VT unit tests passed.

### 720×468 key outliers

The fixture now times the synchronous AppKit injection call, delivery to Pane,
PTY admission and settlement, and the fixture polling interval. It records
the longest individual paint and PTY callback that overlaps ingress delay.
A byte offset selects when the same `x` is injected during the stream.

The 38 ms sample from the previous pass had only the ingress and receipt
breakdown. In a new 720×468 baseline launch at 8 KiB, a 35 ms observation
contained 30 ms before Pane ingress. AppKit injection returned within the
same measured millisecond. A PTY callback covered 29 ms of the wait, with
28 ms in the VT snapshot and renderer update stage. The CPU paint intervals
fell outside that wait. Stack samples in separate runs showed snapshot work in
`Pane.updateFrame`, including decoding printable cell text, and Rinzu
collection during PTY processing and rendering. The pump checks its 5 ms
yield deadline after each read, so one snapshot can run past that deadline.
Another probe under the sampler waited 97 ms for ingress, with 90 ms
overlapping a CPU paint. Both kinds of synchronous Main work can delay
delivery.

### Signed AOT comparison on 2026-11-23

The signed app launches alternated after the builds had finished. There were
nine launches per version at 720×468 and seven at 1280×800 for the standard
4 KiB key probe. The table reports launch medians. GPU completion is software
observation of the completed frame.

| Measurement | 720×468 baseline → follow-up | 1280×800 baseline → follow-up |
| ----------- | ---------------------------: | ----------------------------: |
| 120-row jump to GPU completion (ms) | 51 → 53 | 114 → 106 |
| Last CPU paint for the jump (ms) | 31 → 32 | 86 → 79 |
| Single-row scroll to GPU completion (ms) | 17 → 17 | 34 → 34 |
| Key echo to GPU completion (ms) | 15 → 15 | 12.5 → 11 |
| 900-line command to final GPU completion (ms) | 793 → 796 | 1,703 → 1,566 |
| Bulk key injection to observed PTY write receipt (ms) | 7 → 9 | 6 → 6 |
| Bulk key injection to Pane ingress (ms) | 4 → 4 | 0 → 0 |
| Managed allocation across the launch (MB) | 629.7 → 529.4 | 1,290.3 → 1,092.3 |

The larger viewport prepared 49 fresh rows and 49 new shapes for the jump.
All required glyph rasters were already in the atlas. Median row preparation
was 77 → 45 ms, including 23 → 20 ms in shape lookup and shaping and
24 → 17 ms in raster lookup, glyph positioning and paint recording. Quad
construction was 9 → 8 ms. Whole-paint medians include different placements
of pauses across launches. Follow-up CPU paints ranged from 52 to 87 ms,
compared with 58 to 87 ms for the baseline. The median software GPU wait
was 4 ms.

Three one-second stack samples per version covered the jump and adjacent
frames. The packed quad path still encountered `rinzu_managed_collect`.
There were 151 collector samples under quad construction out of 467 samples
on that path for the baseline, and 137 out of 416 for the follow-up. The
isolated allocation change reduces the bytes that reach the collector.
Collection can still extend a synchronous draw.

At 720×468 the standard key probe ranged from 3–43 to 4–57 ms. The 57 ms
follow-up sample spent 53 ms before Pane ingress, 47 ms of that interval
overlapping a CPU paint. At 1280×800 the range was 6–73 → 6–67 ms. The longest
1280×800 samples in both versions had already admitted the key by 6 ms and
then waited for delivery of the PTY receipt.

The separate 720×468 sweep completed three launches per version at each of
8,192, 24,576 and 49,152 bytes. One baseline launch at 49,152 bytes timed out
waiting for the exact receipt and was retried. At that offset the baseline's
completed receipts were 7–8 ms; the follow-up's were 8, 71 and 77 ms. The
71 ms observation followed a receipt delivered at 5 ms and a CPU paint that
blocked the fixture's poll. The 77 ms observation spent 73 ms reaching Pane,
66 ms of that interval overlapping a CPU paint.

In a separate test-only native trace, four launches per version at each size
recorded the successful `write` of `x` using the same monotonic clock as the
fixture. The OS accepted all 16 writes within 1 ms of Pane admission. Two
720×468 baseline probes at 8 KiB wrote at 4 ms and observed the receipt at
67–68 ms. CPU paint accounted for 57–59 ms between the write and receipt
delivery. The follow-up's native ingress at that offset ranged from 4 to
22 ms in the four traced launches. This trace measures terminal delivery
through the OS write and also shows how painting can delay its observation.
Seven more traces per version at 49,152 bytes had a 4 ms median from injection
to OS write in both versions. In one follow-up launch, the OS write completed
at 4 ms, Main delivered the receipt 34 ms later, and the fixture observed it
at 42 ms.

The 24 Metal images from the final-source JIT matched the intermediate JIT
build that contained the packing and shaping changes. That build's relocated
AOT run matched the same 24 images and released all resources. The signed
final app exercised the same VT snapshot path through AppKit, zsh and Metal
in all completed measurement runs.

For the follow-up build, use a toolchain built from Rinzu `dee84a62` or later
with `packInt64LE` and the verified SDK `79ba171`. The baseline uses the
previous SDK `35f5a43`. The standard key probe starts after 4,096 bytes, and
`--key-after-bytes` runs the probe at another point in the same stream.

```sh
python3 -B tools/benchmark_scroll.py --rinzu /path/to/baseline/rinzu \
  --ref 38772d1 --sdk /path/to/rinzu-macos-at-35f5a43 --repetitions 7
python3 -B tools/benchmark_scroll.py --rinzu /path/to/follow-up/rinzu \
  --repetitions 7
python3 -B tools/benchmark_scroll.py --rinzu /path/to/follow-up/rinzu \
  --key-after-bytes 8192 --repetitions 3
```

## Follow-up at `c184486`

The 1280×800 bulk fixture gained five intermediate paints while its final
frame took 212 ms longer. The key receipt arrived sooner. The 120-row scroll
jump still spent 101 ms on its final CPU draw, including 63 ms of row
preparation.

| Order | Path | Cost to verify |
| ----- | ---- | -------------- |
| 1 | Bulk PTY reads and presentation | Sum VT feed, frame publication, input projection, and CPU drawing over the entire command. Compare paint counts and verify the same injected key's write receipt and the child's final output. |
| 2 | Cold scroll frame | Separate span construction, font shaping and UTF-16 decoding, glyph playback preparation, and the remaining row and quad costs. Preserve native shaping context and compare the same 120-row jump. |
| 3 | Input publication | The compact grid avoids shipping per-cell rectangles, but the SDK still allocates an array of boxed values for every validated cluster. Evaluate compact native storage with the same input and accessibility queries. |

Compare signed AOT builds with the same fixture, matching display geometry,
and alternating launch order. Use `c184486` to check key response and compare
the final bulk frame with `b31e76a` as well. Keep the pixel and native input
checks, including fractional scales and mixed writing systems.

### Changes

- Resolve the default foreground and background once per VT viewport
  snapshot. Cells with explicit palette or RGB values still resolve their
  own colors, including reverse video and explicit underline color.
- Scan each row's shaping boundaries once, keep the nonblank extent of each
  span, and assemble its UTF-8 in one concatenation. During retained row
  preparation, collect SGR flags while examining the backgrounds and skip
  decoration planning for rows without decoration attributes.
- SDK `35f5a43` stores validated input geometry as contiguous native spans.
  Range queries use the ordered UTF-16 offsets, and grid publication avoids
  allocating arrays and numbers for each cell. CoreText snapshots omit
  object-key sorting while retaining glyph and run order, UTF-16 ranges, and
  numeric values.

The PTY pump still yields after a completed read at 4 KiB or 5 ms. It requests
the first and last frame of an output burst promptly and uses the 8 KiB or
64 ms paint budget for intermediate frames. The benchmark distinguishes the
exact PTY write receipt from the fixture's observation of that receipt. It
also measures the final frame containing `BULK-DONE` and verifies that the
key queued during the stream reaches the child as `x`. The scroll fixture
verifies the full 120-row movement and the completed Metal frame for the new
viewport.

An isolated SDK probe used a 158-column by 49-row grid and mixed text from
the bulk fixture. Sixty validated grid conversions took a median 216 ms
with boxed spans and 2.7 ms with contiguous geometry. The median for 245
single-line shape snapshots fell from 156 to 79 ms.

### Bulk regression

`c184486` gave AppKit more opportunities to run during PTY output. Those turns
also let the display clock start more paints before the same stream finished.
Each such paint can prepare a fresh viewport and pack thousands of quads. In
the original trial at 1280×800, a bulk paint's median row preparation fell
from 80 to 63 ms. The count grew from 14 to 19 and the last frame took
2,236 → 2,448 ms.

The stage tracer reproduced this mechanism in five alternating launches per
revision while the separate AOT pixel suite was compiling. From `b31e76a` to
`c184486`, the count rose from 14 to 21 and the median of each launch's sum
of row preparation and quad construction rose from 1,721 to 2,012 ms. The
1280×800 fixture finished in 2,687 → 3,044 ms. The follow-up brought those
numbers to 19 paint attempts, 1,266 ms of combined paint work, and 2,085 ms to
the final frame in the same trial. The extra paints accounted for most of the
regression in that comparison. The independent input projection optimization
also reduces work on every accompanying PTY publication.

### Signed AOT comparison on 2026-11-23

After compilation had finished, each signed version ran seven times at each
size in rotating order on the same arm64 Mac. Both historical builds used
SDK `4aff720`, and the follow-up used `35f5a43`. Each launch exercised 20
single-row scrolls, 20 key and command pairs, a 120-event scroll jump and the
900-line zsh stream. Times are medians across launches in version order
`b31e76a` → `c184486` → follow-up. GPU completion means software observation
of the completed frame.

| Measurement | 720×468 | 1280×800 |
| ----------- | ------: | -------: |
| 900-line command to final GPU completion (ms) | 1,068 → 1,063 → 789 | 2,212 → 2,417 → 1,580 |
| Bulk key injection to observed PTY write receipt (ms) | 14 → 9 → 7 | 146 → 19 → 6 |
| Paint preparations during the 900-line command | 12 → 13 → 11 | 14 → 19 → 15 |
| 120-row jump to GPU completion (ms) | 68 → 71 → 44 | 148 → 133 → 110 |
| Last CPU paint for the 120-row jump (ms) | 45 → 53 → 29 | 116 → 101 → 84 |
| Single-row scroll to GPU completion (ms) | 18 → 17 → 17 | 34 → 34 → 34 |
| Key echo to GPU completion (ms) | 15 → 15 → 15 | 13 → 13 → 11.5 |

All seven follow-up launches at 1280×800 finished the 900 lines in
1,336–1,612 ms, compared with 2,095–2,529 ms for `c184486`. The larger
viewport's observed key receipt range fell from 18–82 to 5–7 ms. At 720×468
the median fell from 9 to 7 ms, and the range widened from 5–30 to 4–38 ms.
The 38 ms sample spent 34 ms reaching input ingress. A separate 36 ms sample
spent 32 ms between receipt delivery and the fixture observing it.

At 1280×800, the median of each launch's combined row preparation and quad
construction over the 900 lines was 1,343 → 1,497 → 978 ms. Median cumulative
SDK input publication time fell from 242 to 28 ms versus `c184486`. The
measured PTY feed stayed close at 164 → 174 ms. These are wall intervals
inside the Main callbacks. The input stage includes SDK publication when it
runs inside the same callback.

### Cold scroll frame

A 120-row jump replaces every visible row. At 1280×800 the benchmark
prepares 49 rows, reuses zero row records, and writes 3,725 quads for the
new viewport. Row preparation includes building spans, looking up or shaping
their text, reconstructing terminal clusters, and resolving and recording
glyph rasters. The quad stage then encodes those records for Metal. Timings
use 1 ms monotonic intervals around whole spans and clusters. They include
time descheduled on Main. Each stage and the complete paint have independent
medians across launches.

| Final CPU paint stage at 1280×800 | `c184486` (ms) | Follow-up (ms) |
| -------------------------------- | -------------: | -------------: |
| Whole paint | 101 | 84 |
| Row preparation | 92 | 48 |
| Within preparation, span construction | 38 | 4 |
| Within preparation, shape lookup and CoreText snapshot | 27 | 20 |
| Within preparation, cluster mapping | 2 | 2 |
| Within preparation, raster preparation and recording | 19 | 23 |
| Packed quad construction | 9 | 9 |

The remaining steady costs are shaping and raster preparation for new rows.
The last CPU paint ranged from 55 to 86 ms in the follow-up. In individual
launches, the higher elapsed time appeared either in row preparation or in
quad construction. The median software GPU wait was 4 ms. Two separate
one-second `sample` captures around the jump included neighboring frames and
found 77 and 71 samples in the Rinzu collector under the packed quad encoder.
The first capture also showed collection while pinning retained glyphs.
The `encode` function in `packed.rinzu` still constructs a managed byte list
and byte array per quad. Reducing those allocations could shorten the longer
Main-thread draws.

### Correctness checks

The JIT and AOT differential probe matched the baseline on 256 mixed
shaping sequences and the 8 KiB span boundary. It also matched resolved VT
colors and cursor geometry through palette changes, reverse video,
scrolling, and the alternate screen. The 12 VT unit tests and all 49 native
SDK cases passed, including ASan/UBSan coverage for SDK input, shaping, and
Metal. Desktop unit discovery and execution exceeded the outer 500 s limit
for `test_shaping_boundaries_and_utf16_mapping`. The same assertions and
production span functions passed in an isolated JIT and AOT package.

All 24 Metal corpus outputs matched `c184486` byte for byte in JIT and
relocated AOT, including fractional backing scales, mixed scripts, cursor and
text decorations, preedit, selection, search, and fallback fonts. Both modes
released their resources. The desktop JIT interaction fixture passed the
keyboard, IME, mouse, copy, paste, clipboard, and focus checks. All seven local
SDK dependency inventories matched the pinned revision.

To build the same fixture at each revision, use the installed, hash-checked
SDK for the current version and a checkout of SDK `4aff720` for the earlier
versions. Run the app measurements with access to the macOS desktop and
avoid concurrent builds when comparing latencies.

```sh
python3 -B tools/benchmark_scroll.py --rinzu /path/to/rinzu \
  --ref b31e76a --sdk /path/to/rinzu-macos-at-4aff720 --repetitions 7
python3 -B tools/benchmark_scroll.py --rinzu /path/to/rinzu \
  --ref c184486 --sdk /path/to/rinzu-macos-at-4aff720 --repetitions 7
python3 -B tools/benchmark_scroll.py --rinzu /path/to/rinzu --repetitions 7
```

## Follow-up at `b31e76a`

The 1280×800 fixture still spent 17 ms in median CPU paint during one-row
scrolling and 143 ms on the last frame of a 120-row jump. During the 900-line
command, the key's PTY receipt arrived 157 ms after injection. Split those
intervals before deciding whether the SDK or runtime needs a change.

| Order | Path | Cost to verify |
| ----- | ---- | -------------- |
| 1 | Font grid and glyph placement | Pixel conversion searches a range of 65,536 integers on each call. Replace the search with a bounded integral conversion and compare signed positions, half pixels, the input limits and fractional-scale GPU output. |
| 2 | PTY read, input and write settlement | The 4 KiB yield covers data volume. Measure native delivery, PTY admission and settlement separately and bound the time between yields even when consecutive reads are small. |
| 3 | Row preparation and packed paint | Raster-key construction visits every glyph in the shaped span once per cluster. Check whether indexing the native order can restrict each visit to the requested range. Split CPU paint into retained row preparation and quad construction. Compare fresh viewports and steady scrolling with the full-paint pixel oracle. |

Any reuse of shifted pixels must account for independently rounded cell edges
and glyph baselines, ink that crosses row boundaries, and cursor, selection
and composition overlays. CoreText reports a line height of 15.1328125 points
for the default 13-point Menlo-Regular. At 2×, one-row movement spans both 30
and 31 device pixels. In a 49-row grid, 26 of 48 overlapping rows differ in
edge and baseline movement or in cell height. A uniform translation would
change those pixels, so whole-target repaint remains the fallback on a
viewport shift.

### Changes

- Pixel conversion rounds to an adjacent integer using binary64 spacing at
  2⁵², then compares with the original input to select the required integer.
  Nearest-pixel rounding retains the existing signed half-pixel and extent
  rules. Grid-aligned rasters use the grid directly.
- The PTY pump yields after a completed read when it reaches 4 KiB or the
  5 ms deadline. VT feed, replies, and native input maintain their existing
  order. A single read can run beyond the deadline before it yields.
- Each cached shape records the order and contiguity of the UTF-16 positions
  in its native runs. Contiguous runs provide direct offsets, ordered runs
  use binary search, and nonmonotonic runs scan in native order. The key and
  synthetic style flags share the selected glyphs, including fallback faces.

### Output yield trial

Three alternating signed runs at each size showed a cost to the 5 ms yield
when every read still asks for a frame. The bulk key's receipt (including
fixture observation) dropped from 62 to 12 ms at 720×468 and from 178 to
131 ms at 1280×800. The same command's final frame took 1,365 → 1,561 ms
and 2,974 → 3,727 ms. The larger viewport prepared and packed more frames
with the extra opportunities to paint.

Use the PTY's existing event record to report whether another read is
already queued. An initial 4 KiB or 32 ms draw batch reduced the larger
viewport's bulk key observation from 137 to 12 ms in an alternating run.
It still ran 21 paint preparations during the bulk workload versus 15 on
the baseline, and the final frame took 2,510 → 3,010 ms. The final version
uses an 8 KiB or 64 ms draw budget and requests the first frame of each burst
immediately. Every VT feed, native input snapshot, and write receipt stays in
order. A read with no known successor requests its frame immediately, and EOF
flushes any pending presentation.

### Signed AOT comparison on 2026-11-23

The baseline and final builds each ran three times per viewport in alternating
order, using SDK `4aff720` and the same local toolchain as the previous
comparison. Each launch used the same zsh fixture with 20 single-row events, 20
key/command pairs, a 120-event scroll burst, and 900 output lines after warmup.
The table reports the median across launches of each run's median or p95.

| Measurement | 720×468 baseline → final | 1280×800 baseline → final |
| ----------- | -----------------------: | ------------------------: |
| Single-row scroll to GPU completion, median / p95 (ms) | 17 / 34 → 17 / 35 | 34 / 61 → 34 / 63 |
| Key echo to GPU completion, median / p95 (ms) | 15 / 15 → 15 / 16 | 13 / 26 → 12.5 / 24 |
| Enter to command response GPU completion, median / p95 (ms) | 18 / 22 → 18.5 / 22 | 23 / 49 → 22.5 / 52 |
| 120-event scroll to GPU completion (ms) | 80 → 68 | 149 → 134 |
| Last CPU paint in the 120-event burst (ms) | 63 → 45 | 117 → 101 |
| Key injection to observed PTY write receipt during bulk output (ms) | 14 → 5 | 29 → 19 |
| 900-line command to final GPU completion (ms) | 1,073 → 1,082 | 2,236 → 2,448 |
| Paint preparations during the 900-line command | 12 → 14 | 14 → 19 |

At 1280×800, the bulk key probe ranged from 27–103 ms on the baseline and
18–19 ms on the final version. The median time from injection to application
input ingress fell from 19 to 9 ms. The final version ran more paint
preparations during bulk output, with median preparation time per bulk frame
falling from 80 to 63 ms. The final frame still arrived 212 ms later. The
large scroll jump cut preparation of 49 fresh rows from 108 to 63 ms, with
about 100 ms remaining in the last CPU paint at this size. The visible-change
endpoint in the fixture is software observation of GPU completion.

The benchmark records the wall time from native key injection to AppKit event
delivery, PTY admission, and delivery of the exact write receipt. It reports
how much later its polling loop observed that receipt. CPU draw timing
separates retained row preparation from construction of packed quads.

### Correctness checks and isolated timings

All 24 Metal corpus outputs matched `b31e76a` byte for byte. The corpus covers
434 cell masks at 1× and 2×, and 64 scroll states spanning 1×, 1.25×, 2×, and
2.25×. It includes selection, search, composition, and fallback fonts. JIT and
relocated AOT produced the same pixels and released all resources. The final
build passed the JIT native input fixture for keyboard protocols, IME, mouse,
selection, paste, clipboard, and focus. A relocated signed AOT run passed
these cases with the 4 KiB draw batch. Native PTY tests with ASan and UBSan
verified the queued-read flag, FIFO order, acknowledgement, shutdown, and
zero live PTY resources. The signed scroll fixture exercised the final policy
at both sizes.

The standalone geometry probe compared both implementations through the full
65,535-interval range with integer and half-pixel boundaries, fractional
samples, both pixel signs, rejected values and the maximum extent. JIT and AOT
agreed with the old results. In three samples of 600,000 conversions, JIT
median time went from 1,726 to 411 ms and AOT from 746 to 168 ms.

The AOT shaping probe checked raster keys at every UTF-16 offset of the same
CoreText layouts. For 120 passes, median key construction went from 166 to
33 ms on 145 ASCII code units and from 119 to 72 ms on a 109-unit mixed line
with fallback, RTL, combining marks, and emoji.

```sh
python3 -B tools/benchmark_scroll.py --rinzu /path/to/rinzu \
  --ref b31e76a --repetitions 3
python3 -B tools/benchmark_scroll.py --rinzu /path/to/rinzu --repetitions 3
```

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
