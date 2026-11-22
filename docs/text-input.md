# Text input ownership

The phase 5 application controller lives in the pure Rinzu
`rinzu_terminal.text_input` package. Each Pane owns one authority and its existing
bounded input FIFO. The public macOS SDK remains pinned to v0.2.0; all terminal
delivery and composition policy stays in the application.

An input producer captures `{owner, epoch}` and a positive monotonically
increasing serial before queuing an event. `Pane.routeInput` rejects duplicate
serials, foreign or unissued bindings, revoked epochs and closed owners.
Permission changes, VT geometry/reset generations and queue overflow revoke the
old epoch. `Pane.deliverInput` stamps application-owned events and adapts the
existing legacy SDK key stream; a future native text-input producer must use its
captured binding with `routeInput`.

Keys explicitly belong to the terminal, text system or menu. Only terminal-owned
legacy key-down events reach the encoder. Text-system keys and raw keys during
composition cannot duplicate committed text. Command keys stay with the menu;
key releases remain ignored until the mode-aware keyboard protocols are added.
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
Output that invalidates a composition's source frame also revokes its owner.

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

This checkpoint supplies application policy and automated application ingress.
The SDK's drawing surface still lacks `NSTextInputClient` and AX text queries.
Actual macOS IME callbacks, replacement ranges, candidate screen coordinates,
visible-text/selection AX snapshots, pointer routing and manual IME/VoiceOver
qualification remain phase 5 work.

## Validation (2026-11-22)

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

All seven dependency graphs include the application-owned Rinzu input package
and pass offline restoration. The public macOS SDK archive/tree pins and all
seven installed eight-file source inventories are unchanged. All 163 owned
repository files passed formatting and format checks before tests and after
this record was updated. All temporary inputs, outputs, binaries, bundles,
caches, reports, tools and logs, including failed runs, are removed after
validation.
