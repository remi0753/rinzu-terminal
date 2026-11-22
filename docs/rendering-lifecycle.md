# Rendering lifecycle

Rendering policy, frame admission, prepared rows, damage, preference projection
and recovery are Rinzu application code. The macOS SDK supplies generic owned
OS notifications, sRGB resources, instance draws, surface device binding and
visible display clocks.

`Renderer.drawRetained` prepares rows/damage before encoding commands. Keeping
these operations in separate methods also bounds the compiler's error inference.
Preparation does not publish an image. `PackedCanvas` publishes the retained
image only after its offscreen command physically completes, and releases frame
admission only after the visible command settles. Errors and cancellation follow
the same physical drain path.

`Renderer.canvasScheduled` accepts a shared `Scheduler` for the window's
canvases. It has at most 64 registered tickets, one queued request per canvas and
one active physical frame. A hot canvas rejoins the tail. Held, hidden or stopped
canvases drop queued requests; unregistering an active ticket retains its lease
until physical settlement. `Renderer.canvas` is the single-canvas convenience
entry. A future split-pane owner must supply one shared scheduler.

GPU completion errors suspend presentation, clear prepared rows, release pins
and retained images, and request a replacement Device. Rebinding preserves the
native view/clock identity while replacing packed buffers, font/shape resources
and atlases. The terminal model and requested font preferences are unchanged.
Unused acquisitions are closed on failure. The renderer owns its replacement
Devices and closes them after their resources; its initial Device stays with the
original caller/Session owner.

Three consecutive frame/acquisition failures stop automatic retries. Successful
resource acquisition alone does not reset the budget; a physically completed
visible frame does. Explicit `Pane.requestDeviceRecovery`, an OS wake/device
change, or a real visible/focus resume can restart recovery. Repeated window-state
notifications with unchanged visibility/focus do not reset the budget. A stopped
owner never restarts. Stop the scope and join its jobs before closing a renderer.

`View.displayClock(240)` caps product admission to the screen's reported maximum
refresh rate. On supported macOS versions it uses CADisplayLink; the generic SDK
retains a timer fallback for older systems. No active presentation timer remains
for steady idle, hidden or faulted content. Application shutdown/signal jobs are
separate from presentation timers.

`PackedCanvas.paintMillis` measures wall time spent preparing/encoding a draw.
`gpuMillis` measures submission through completion delivery, including scheduler
and callback delivery time; it is not GPU execution time. `lastTime`/`lastDelta`
are callback timestamps. Neither these timestamps nor retained-image readback
measure optical presentation or OS key-to-visible latency.

After formatting/checking all repository files, run:

```sh
python3 -B tools/test_cell_render.py --rinzu /path/to/rinzu
python3 -B tools/test_render_recovery.py --rinzu /path/to/rinzu
python3 -B tools/test_desktop.py --rinzu /path/to/rinzu --skip-unit
python3 -B tools/test_frame_admission.py --rinzu /path/to/rinzu
```

The recovery test changes only its isolated SDK copy. It injects 1 or 3 error
statuses after actual Metal completion, prints the test provider's hash, checks
bounded idle/pin/image retirement and compares recovered content with a complete
repaint. It does not simulate hardware removal or claim an actual driver crash.
The original SDK source and its fixed inventory remain unchanged.

The two-surface fixture checks mutual exclusion and progress for hot/cold
canvases, idle/hidden presentation timers, pin retirement, resumed current pixels
and final native/runtime resources. It measures model damage to completed GPU
work and warm callback cadence. It does not qualify the phase 12 100 MiB PTY
workload or OS input-to-visible performance gate. Run timing measurements without
other task compilers or acceptance applications running.

Every runner removes copied sources, binaries, caches, reports and logs on both
success and failure. The published SDK is selected by portable archive locks. Run `rinzu modules sync`
once before testing; cached archives support subsequent offline restoration.
Recovery tests copy the installed public source before injecting completion
errors, so the installed archive inventory stays unchanged. `--sdk` remains an
explicit override for testing an unpublished local candidate.
