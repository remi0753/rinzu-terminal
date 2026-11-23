# Text input ownership

The phase 5 application controller lives in the pure Rinzu
`rinzu_terminal.text_input` package. Each Pane owns one authority and its existing
bounded input FIFO. Terminal delivery, composition, visible-document mapping
and permission policy stay in the application. Generic AppKit protocol bridging
lives in the external `rinzu.macos` SDK.

An input producer captures `{owner, epoch}` and a positive monotonically
increasing serial before queuing an event. `Pane.routeInput` rejects duplicate
serials, foreign or unissued bindings, revoked epochs and closed owners.
Permission changes, VT geometry/reset generations and queue overflow revoke the
old epoch. `Pane.deliverInput` stamps application-owned events and adapts the
existing legacy SDK key stream. Native input carries the epoch captured by the
SDK before dispatch and reaches the same authority.

Keys explicitly belong to the terminal, text system or menu. Only terminal-owned
keys reach the mode-aware encoder. Text-system keys and raw keys during
composition cannot duplicate committed text. Command keys stay with the menu.
Releases require explicit opt-in and an admitted matching press; they are
reported only when the foreground application requests Kitty event types.
Repeat metadata survives raw-key delivery.

Preedit and cancel affect only rendering. Commit is the only composition event
that can append UTF-8 bytes to the PTY FIFO, and an empty commit still clears the
composition. Text is limited to 65,536 UTF-8 bytes; preedit selection uses UTF-16
units and cannot split a surrogate pair. CJK, combining scalars and ZWJ emoji
retain their original text. The existing renderer owns grapheme/cell projection.

The synchronous admission callback runs without awaiting or reentering its
owner. Full admission preserves the serial and active preedit for retry. A
successful admission consumes the serial before flushing the PTY, so a later
flush error cannot make the same packet insert again. Disabling input drops
unsubmitted Pane FIFO frames and prevents `submit` from bypassing the authority;
already submitted PTY frames are outside this controller's cancellation scope.
Reset or geometry changes that invalidate a composition's source revoke its owner.

After repository-wide formatting and format checks:

```sh
python3 -B tools/test_text_input.py --rinzu /path/to/rinzu
python3 -B tools/test_desktop.py --rinzu /path/to/rinzu --skip-unit
```

The pure suite covers UTF-16/byte bounds, single delivery, ownership, retry,
reentrancy and revocation. Its 512-cycle fixture runs in JIT and relocated AOT
after removing source/cache, with resource reports. The real-window fixture
feeds owned events through Pane into an actual zsh PTY: it reads exactly the
committed Japanese/emoji bytes and the following raw key, while marked, cancelled,
suppressed, blocked, duplicate and stale events contribute no bytes.

## Native input and accessibility

`NativeInput` retains owned SDK ingress in a 256-packet, 4 MiB queue. Source
sequence, captured epoch, projection revision and replacement base survive
queuing and full-PTY retries. Commit acknowledges after admission; focus loss,
disabling input, reset, close and overflow revoke unsubmitted work. The SDK
publishes focus loss before deactivating its input context, so late IME
callbacks cannot acquire a new owner. Key-up never reinterprets text.

Rinzu builds one immutable UTF-16 document from the presented frame, including
CJK/emoji clusters, hard lines, soft wraps, concealed spaces and owned preedit.
Its geometry drives candidate rectangles, AX line/range/point queries and AX
selection proposals. AX reading selection is independent of the terminal input
caret. Selecting terminal output cannot synthesize deletion or PTY bytes.
Marked replacement is restricted to owned composition storage. Ordinary output
reanchors that composition; reset/geometry generations revoke it. A hidden TUI
cursor still has an input position; a history viewport is restored before new
input. Synchronized output exposes only its presented frame.

Projection is capped at 1 MiB UTF-8 and 32,768 mapped spans. On overflow, a
limited projection retains owned composition and its candidate geometry while
omitting canonical AX text and rejecting AX selection. It does not truncate a
surrogate pair or terminate the terminal.

SDK publication is **held by the user**. The seven consumers use the sibling
checkout `../../rinzuModules/rinzu-macos` at the revision in `tests/macos-sdk.json`.
`tools/check_macos_sdk.py --require-installed` verifies the revision and its
nine source hashes. The ordinary viewport uses shared pixel edges and cached
UTF-16 row cluster lengths. Active composition uses explicit per-cluster
geometry so the text system can query the composing ranges and caret.

## Mode-aware input and permissions

The VT core exposes an immutable `InputModes`. Rinzu encodes legacy cursor and
keypad modes, F1–F20, modifyOtherKeys and progressive Kitty flags, including
alternate keys, repeat/release types and associated text. Native physical-layout
commits can supply associated text; IME, pending dead keys, Unicode Hex Input
and non-key insertion remain text commits. A press ledger binds releases to the
admitted epoch, source and press. Changing modes cannot manufacture an orphan
release. Large associated-text commits are streamed in bounded frames.

Pointer input shares the presented document and font grid. Wide continuation
cells select whole graphemes. Source revisions and logical line anchors reject
stale drags; dragging beyond a vertical edge scrolls history. Precision and
momentum fractions survive only their gesture and are committed after input
admission. Shift overrides application mouse capture. SGR pixel reports use
the event's captured backing scale, floor interior points and clamp edges.
The alternate screen can translate ordinary wheel input into cursor keys.

Copy reads the presented UTF-16 document, including concealed spaces. History
selections outside that projection use a bounded Rinzu VT copy that checks the
source revision and logical anchors and preserves concealment. Paste
uses at most 8 MiB, emits 16 KiB frames and keeps a single bracketed-paste pair.
Large or control-bearing content requires confirmation. An exclusive stream
holds newly generated VT replies until its closing delimiter has entered the
same FIFO. Cancellation never emits an unmatched closing delimiter.

OSC 52 accepts canonical base64/UTF-8 for supported clipboard selections. Each
read or write needs its own foreground permission. ECHO-off rejects clipboard
reads; explicitly approved writes also work in TUIs that disable ECHO. A changed
process, focus loss, reset, close and expired ownership reject the answer. A cancelled
read returns an empty reply without reading the clipboard. Replies retain
their original reset generation and are bounded by 16 frames / 64 KiB.

Before showing an input sheet, both user input and VT replies stop and already
admitted writes settle. The application verifies that actual written bytes stay
unchanged while the sheet is open. Generic SDK activation flags distinguish
the application's own sheet from application deactivation. An event-sequence
barrier prevents a pre-prompt notification from revoking a later ticket.

OSC 8 links are resolved only from the current presented cell. An explicit
Command-click can open bounded HTTP, HTTPS or mailto URLs. Terminal output
alone cannot invoke an external URL.

## Human acceptance

After formatting and checking the repository, open one isolated signed window:

```sh
python3 -B tools/test_manual_input.py --rinzu /path/to/rinzu
```

Use a Rinzu toolchain with `rinzu.bytes.packInt64LE` (Rinzu `dee84a62` or later).
Use `--section ime`, `--section keyboard`, or `--section accessibility` to
repeat a group. Use `--section fka` to repeat the sheet and focus check by
itself. The runner reports an IME byte mismatch and allows the following
groups to continue.

Enable the Japanese Romaji and Unicode Hex Input sources beforehand. Follow
the numbered window titles and pause after each step until the title changes.

1. Type `ka`, observe marked `か`, then press Escape. Confirm that the mark
   disappears. The fixture checks that cancellation did not write to the PTY.
2. Type `nihon` and Space. Check that the candidate list appears beside the
   active composition. Select `日本` and press Return once. The fixture checks
   that this sent exactly six UTF-8 bytes and did not submit the shell line.
3. In ABC, type `aA[]` with the physical US keys. Press Option+2 for `™`, then
   press Option+E, release Option and press E for `é`. Press Return. The PTY
   must receive `aA[]™é` exactly.
4. Use the macOS Character Viewer to insert `😀`. Press Return.
5. Select Unicode Hex Input. Hold Option, type `65E5`, release Option and check
   that `日` appears once. Press Return. The fixture restores ABC for the next
   step. If a keyboard line shows `RETRY`, repeat that line.
6. With VoiceOver, navigate to the Terminal text area and read `A日😀B`.
   Select `日😀` and check that the text and selection are spoken in order, the
   CJK character and emoji are whole, and selection does not move the shell
   cursor. Turn VoiceOver off after the check.
7. In System Settings, open Accessibility → Keyboard and turn on Full Keyboard
   Access. Return to the test window, type `sheet` and press Return. Use Tab and
   Shift+Tab to move the visible focus between the confirmation buttons.
   Activate Cancel with Space. Record if the focus does not move.
8. Confirm that focus returns to the terminal without a click, then type
   `done` and press Return. The fixture checks that the sheet sent zero bytes
   and the terminal received the completion line after focus returned.

When a physical JIS keyboard is available, repeat the layout check using its
yen and underscore keys. Record the input source and the characters delivered,
including the source's setting for the yen key. A US keyboard does not exercise
those physical keys.

Record the visible mark/candidate position, spoken output, selected range and
focus movement separately from the fixture's PTY assertions. Restore any
input sources or accessibility settings changed during the check. The
fixture restores its original selected input source and removes the copied
inputs, caches, reports and bundle on completion, timeout or interruption.

The SDK's 49 native cases, ASan/UBSan, source core JIT/AOT, eight unchanged
examples and local archive distribution probes passed. Synthetic event
injection failed to start Kotoeri composition in a standard NSTextView on
this machine. The physical-input observations below came from the signed
acceptance window.

### Physical input results (2026-11-23)

The trials used the local SDK `79ba171` and the application at `9e07c25`.

| Check                                  | Result                                                                                                                                                                                                                                                                                         |
| -------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Japanese Romaji conversion and commit  | The PTY received the six UTF-8 bytes for `日本` exactly once. The first Return committed the composition and left the shell line open. Candidate placement remains unverified visually.                                                                                                        |
| Japanese Romaji cancellation           | The retry recorded a Return followed by a `か` commit. Physical Escape cancellation remains unverified.                                                                                                                                                                                        |
| Physical US keyboard                   | ABC, Option+2 and the Option+E dead key delivered `aA[]™é` exactly. A physical JIS keyboard was unavailable.                                                                                                                                                                                  |
| Character Viewer and Unicode Hex Input | The PTY received `😀` and `日` exactly.                                                                                                                                                                                                                                                        |
| VoiceOver                              | The fixture displayed `A日😀B`. Spoken text, range selection and cursor behavior remain unverified by the user.                                                                                                                                                                                |
| Full Keyboard Access                   | With the setting enabled, the user activated Paste with Space. The fixture observed the approval. Cancel via keyboard and focus return with the setting enabled remain unverified. The separate cancellation trial with the setting off confirmed zero PTY writes and restored terminal focus. |

## Desktop integration checkpoint (2026-11-22)

The extended fixture passed JIT and source/cache-removed relocated signed AOT.
It covers keyboard/release/Kitty/modifyOtherKeys/Unicode, SGR cell/pixel mouse,
wide copy, OSC 8, ordinary/96 KiB bracketed paste, OSC 52 read/write/cancel,
ECHO-off read denial, activation loss, reset, concealed offscreen copy,
precision scroll, outside drag and focus reports. Exact bytes were checked
through the real PTY; denied reads did not access the private OS pasteboard.
Native, PTY and runtime resources returned to zero.

The termination-while-sheet case injects the owned application's termination
delegate proposal and waits for the real SDK event route to stop the Pane.
The pending paste returns false and the sheet settles. This proposal differs
from normal Quit UI acceptance: AppKit defers `NSApp.terminate` with an attached
sheet on this host. The ordinary nine-route desktop matrix separately exercises
normal termination. Its post-optimization JIT, source/cache-removed relocated
signed AOT and LaunchServices runs passed close/quit/startup-cancel, including
native text/AX callbacks, resize, fonts, device recovery, synchronized output
and real Ctrl-C. Canonical state/output matched and PTY/native/runtime resources
were zero. The independent product bundle passed source-free shell startup,
signal teardown and unchanged resource-inventory/signature checks.

```sh
python3 -B tools/test_interactions.py --rinzu /path/to/rinzu \
  --sdk /path/to/rinzu-macos
python3 -B tools/test_interactions.py --rinzu /path/to/rinzu \
  --sdk /path/to/rinzu-macos --close-sheet-only
```

## Native checkpoint validation (2026-11-22)

The qualified local SDK `17e37fa` passed all 49 native cases, sanitizers,
source JIT/AOT, eight unchanged examples and archive registration/offline/
relocation/tamper checks. The application checkpoint passed the complete nine
real-window cases: JIT, relocated signed AOT and LaunchServices, each with
close, quit and startup cancellation. Direct NSTextInputClient callbacks,
owned replacement/cancellation, candidate coordinates, AX text/selection/
line/range/point/focus and exact real-PTY UTF-8 delivery passed. Product bundle
inventory/signature, startup and signal teardown passed. Final tracked
PTY, native and runtime resources were zero.

The dedicated human window reached its cancellation prompt and expired while
waiting for input. Normal Japanese IME, physical keyboard layouts, VoiceOver
and Full Keyboard Access therefore remain pending human acceptance; this
run is not recorded as a manual pass. The user can perform that check later.

## Initial ownership validation (2026-11-22)

All five pure ownership units and the desktop FIFO unit passed. The 512-cycle
fixture passed JIT and source/cache-removed relocated AOT, with exactly 512
commits, 3,584 committed bytes and no raw-key deliveries during composition.
Both backends also passed full-commit retry, surrogate-boundary rejection and
the 65,536-byte commit limit. Tracked final resources were zero. The standalone
pure AOT image does not link the native callback pool; its `callback_in_flight`
category is reported as unsupported, rather than counted as zero.

Product and desktop fixture checks passed. All nine real-window cases passed:
JIT, source/cache-removed relocated signed AOT and LaunchServices `open`, each
with close, quit and startup cancel. The close/quit cases read exactly
`e697a5f09f98807a` from the actual zsh PTY (`日😀z`); cancelled, suppressed,
blocked, duplicate and stale events added no bytes. Resize revoked the old
binding; startup cancel rejected late insertion. Existing terminal state,
rendering and teardown matched, and final PTY/native/runtime resources were zero.
Both signed bundles passed inventory/signature checks; configured product
font/shell startup and SIGTERM teardown passed too.

At the initial ownership checkpoint, all seven dependency graphs included the
application-owned Rinzu input package and passed offline restoration. That
checkpoint used the public v0.2.0 archive and eight-file inventory. The native
input checkpoint above now uses the explicitly held local SDK. All 163 owned
repository files passed formatting and format checks before tests and after
this record was updated. All temporary inputs, outputs, binaries, bundles,
caches, reports, tools and logs, including failed runs, are removed after
validation.
