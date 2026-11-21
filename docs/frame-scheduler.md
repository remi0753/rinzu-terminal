# Frame admission

`packages/frame-scheduler` is a native-free Rinzu admission queue owned by Main.
A stable, non-reused application/window identity scopes up to 64 pane tickets.
There is at most one queued turn per pane and one active physical frame. A hot
pane rejoins the tail; invalidation cannot move it ahead of waiting panes.

The renderer must release a turn in its `finally` path after GPU settlement.
Cancellation drops queued work. Unregister/close retain an active lease until
release, and reject late invalidation. Serials are never reused within an owner;
callers must not reuse an owner identity for a different scheduler generation.

The two pure Rinzu unit cases cover 30,000 hot invalidations across 100 rounds,
equal service for four panes, all 64 admissions, foreign-owner rejection,
coalescing, cancellation, closing an active frame, late requests and duplicate
release. Test inputs and all generated files are isolated and removed on exit.

The queue is connected to visible canvas frames by `Renderer.canvasScheduled`.
Its shared lease spans both offscreen and visible GPU completion. The real
two-surface fixture covers hot/cold progress, idle/hidden retirement and resumed
current pixels. See [rendering lifecycle](rendering-lifecycle.md) for the ownership
and recovery contract and the measurement runner.
