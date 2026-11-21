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
failed adoption and close. The next application integration connects these
values to the existing renderer and OS observation jobs.
