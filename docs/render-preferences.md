# Transient rendering preferences

`packages/render-preferences` owns the terminal's presentation policy in Rinzu.
The OS adapter supplies reduce-motion, increase-contrast and differentiate-without-
color booleans. The opaque renderer already satisfies reduce-transparency.
Configured fonts, palette and VT data remain separate from these transient values.

Higher contrast uses white selection/search fills with the reference opacities,
and a stronger visual bell. Higher contrast or differentiation requests visible
selection edges. Differentiation uses a bell outline; reduced motion suppresses
the visual bell in the existing presentation clock.

`Projection` coalesces monotonic OS/catalog snapshots. Only successful adoption
acknowledges a font generation. An older successful load cannot acknowledge a
newer catalog, and failed loads remain pending. Current preference values can
arrive before their notification drains. Close rejects later observations and
completion acknowledgments.

The native-free unit cases verify the independent linear-light fill vectors,
selection edges, bell opacity, stale observations, overlapping font generations,
failed adoption and close. The integration below connects these values to the
renderer and OS observation jobs.

## Application integration

The Pane opts into generic OS environment snapshots and projects their owned
preference bits onto the renderer. Contrast selection/search colors, independent
selection edges, contrast cursor/caret, bell opacity/border and reduced-motion
suppression are transient presentation. VT cells, palette, selection source and
stored font choices remain unchanged. Changed preferences invalidate prepared
rows and retained authority; unchanged exposure reuses the prepared rows.

Font notifications coalesce into a scope job. It waits for physical settlement,
rebuilds the font catalog, styles, shaping and atlas generation, and updates grid
geometry through the existing font transaction. A missing face uses a monospaced
fallback; unsupported axes may fall back to Menlo without axes. The requested
configuration remains available for a later catalog change to restore it. Only a
successful adoption acknowledges the observed font generation. OS reloads wait
for in-flight manual settings transactions so an older requested face cannot
supersede a user change. Failures are
bounded to three attempts per refresh job, and close rejects late snapshots.

The pixel fixture covers normal, high contrast, differentiation without color,
their combination, returning to normal, three bell policies and a contrast cursor
at 1x/2x. Each retained result is compared with an independent complete repaint.
The desktop fixture posts notifications within its own process and exercises the
same automatic font route; it does not change installed fonts or OS preferences.
See [rendering lifecycle](rendering-lifecycle.md) for device recovery and clocks.
