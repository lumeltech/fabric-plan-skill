# Intelligence workspace acceptance and layout

Continues the External Context and rich Intelligence workspaces guide: how to accept a built
workspace, present and bind it, show it on Home, and fit it to a Reading viewport.

## Contents

- [Acceptance and graceful degradation](#acceptance-and-graceful-degradation)
- [Presentation, source binding and Home](#presentation-source-binding-and-home)
- [Fit a layout to a Reading viewport](#fit-a-layout-to-a-reading-viewport)

## Acceptance and graceful degradation

- Before create: validate semantic fields/member values; Context off axes; input-binding consistency; same-table ID descriptors; native visual source roles; typed single/range filters; fresh identities; no stale hashes; geometry and required modules.
- After import: export/poll/read back Context on the **owner**, both mirrors, selected members, bindings, dashboard direct visual types, active card state and embedded owner reference. Compare the exported page-local embedded placement with the requested rectangle.
- Behavior is a separate gate: Context switch/input retention, ordinary slicer selection/clear, KPI query refresh and lock/security checks. API/property persistence or schema checks alone do not establish these outcomes. Remain API-only; do not introduce UI steps or ask the user to hand-fix JSON.
- The fresh reference export confirms saved native shapes; generated constructors have offline tests and mocked API transactions. Newly generated visual initialization, rendering and dynamic propagation still require destination acceptance. The bundled public schema currently omits some observed Intelligence declaration enums and disagrees with the native `Edit` input enum; preserve the native evidence and record schema conflicts rather than falsely claiming all schemas pass.
- If an optional KPI/slicer cannot bind, omit that visual with a coverage entry and relayout the rest. If Context cannot be built safely, do not silently turn it into Scenario rows or unbound editable data. Retain independent sheets and report the affected scope. A page with missing controls is a partial workspace, not equivalent to the requested rich dashboard.

## Presentation, source binding and Home

- Read the planning presentation guide. With the application-baseline profile,
  builds require rich Intelligence dashboards above their embedded Planning grids.
  `present-planning` writes the complete native TEXT header and semantic measure
  palette; build and provision apply these defaults when the spec carries the
  profile, and `check-application-presentation` checks coverage offline. An explicit request
  to skip runtime validation still takes precedence.
- Read the measure source bindings guide before assigning or replacing measures.
  `resolve-measure-binding` constructs exact PowerBI, Visual and InfoBridge
  identities with typed metadata. Native companion records are not sheet outputs.
  Reconcile ordinary filter cards with changed chart assignments; captions alone
  do not identify a source.
- With the application-baseline profile, Home is required alongside rich Planning
  headers, measure colors and embedded Intelligence dashboards. Read the
  application defaults guide and run `check-application-defaults`. Home visibility
  and the authored Everyone Home layout are published in the definition;
  role-specific Home content is prepared locally only. Do not silently downgrade a
  profiled application to grids or dashboards without its landing page.

## Fit a layout to a Reading viewport

Measure the drawable area between the open panes and toolbars at fit-to-width. Set `dashboard.viewport` to an object such as `{"width": 1600, "height": 1000}`. For the default layout the builder uses this aspect ratio and reserves enough space for the page count, slicers and matrix. The stacked preset can grow its bottom matrix. Content that needs more space keeps its height.

For a custom pixel layout, add `fitColumns` alongside the existing `width`, `height` and `rectangles`. The initial height represents the minimum design height when fitting is enabled. For example, a left rail with three filters and a main column with a matrix above two charts could declare:

```json
{
  "bottomMargin": 24,
  "fitColumns": [
    {"rows": ["slicer:0", "slicer:1", "slicer:2"], "weights": [1, 1, 2]},
    {"rows": ["grid", ["chart:0", "chart:1"]], "weights": [2, 1]}
  ]
}
```

List each column from top to bottom. Group adjacent visuals that share a top and height into one row. Weights distribute **additional** height. Equal weights add equal height, so start comparable charts at equal heights. A zero weight keeps a row at its authored height as earlier rows expand. Headers and navigation above a stack can stay at their original coordinates. Declare every column that should reach the common bottom margin. Horizontal positions, existing gutters, and source identities are preserved. With a fixed custom layout, omit `fitColumns` to retain the supplied dimensions. Use separate target layouts for materially different Reading viewports when one saved arrangement cannot serve both.

`runtime.stack_layout` does this arithmetic in integer canvas units: `fit_stack(top, bottom, gap, weights)` returns `(y, height)` pairs whose final edge lands on the requested bottom, `reading_height(width, viewport)` converts a canvas width into the height available in a drawable `{"width", "height"}` area, and `fill_columns(rectangles, columns, bottom)` distributes surplus height over the `fitColumns` rows while retaining authored gutters. Each rejects non-positive weights, unaligned rows, repeated slots and a clipping baseline, so rounding preserves the final edge.

Measure the bottom gap of **each column** against the target viewport, then compare the final edge of the last chart, matrix and slicer with the common baseline within one canvas unit; apply the same check across rows for horizontal layouts. A slicer offering more choices takes a larger share of the rail than a comparable one. When an embedded matrix has additional pages, extend its page-local rectangle into the available space and refit the adjacent stacks. Reserve space for fixed headers and navigation and subtract gutters before allocating the remainder. If no viewport is available, state the assumed target aspect ratio. Treat the output as a prediction for one viewport: saved dimensions are not observed row counts, and changing an existing embedded matrix's rectangle keeps its placement identities. In one worked case a 2240 × 960 page left roughly 400 screen pixels below its content in a 2523 × 1491 drawable area despite a 24-unit bottom margin; at that width a 1320-unit canvas lets a matrix starting at y = 196 use 1100 units of height with the same margin. Those numbers are the example, not a template.
