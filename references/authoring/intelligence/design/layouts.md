# Plan Dashboard Layouts

The archetype layouts for a designed Intelligence sheet. Read
`references/authoring/intelligence/design.md` first: it picks the archetype and the variant, writes the
text slots and posts the Design Brief. This file only holds the regions.

## Contents

- [How to use a layout](#how-to-use-a-layout)
- Executive summary: [A](#executive-summary-a--kpi-row-and-hero), [S (slicers)](#executive-summary-s--kpi-row-hero-and-slicers), [B](#executive-summary-b--kpi-strip), [C](#executive-summary-c--headline-hero), [D](#executive-summary-d--trend-and-tall-driver)
- Operational monitor: [A](#operational-monitor-a--four-up-status), [B](#operational-monitor-b--wallboard), [C](#operational-monitor-c--exceptions-first), [D](#operational-monitor-d--status-and-wide-trend)
- Analytical canvas: [B](#analytical-canvas-b--hero-supports-detail), [C](#analytical-canvas-c--small-multiples), [D](#analytical-canvas-d--pipeline-and-detail)
- Comparative benchmark: [A](#comparative-benchmark-a--variance-and-comparison), [B](#comparative-benchmark-b--stacked-pairs), [C](#comparative-benchmark-c--rank-shift), [D](#comparative-benchmark-d--before-after-lab)
- Story page: [A](#story-page-a--anchor-and-commentary), [B](#story-page-b--three-beats), [C](#story-page-c--annotated-hero)

## How to use a layout

Layouts are pages of the 12x12 grid (`[c1, r1, c2, r2]`, 1-based, inclusive).
Each one fills the whole sheet and starts with a title row (`[1,1,12,1]`; in
Executive summary S the title shares rows 1-2 with the slicers), so use a new or
empty Intelligence sheet. Copy each slot's region into the chart's
`region` exactly; the script adds the margin and gutters and rejects overlaps.
Never convert a region to coordinates yourself, and never mix regions from two
variants on one sheet.

Every layout except Story page opens with headline KPIs under the title: KPI
cards first, then the trend and drivers, then detail. Where a layout shows four
KPI slots in rows 2-3 and the model has fewer headline measures, widen the cards
to fill the band: 3 cards `[1,2,4,3]` `[5,2,8,3]` `[9,2,12,3]`, 2 cards
`[1,2,6,3]` `[7,2,12,3]`. Leave the band out only when the user declines it or
the model has no headline measure, and say so in the brief.

Pick one variant by its signal; default to A when the signals tie. Suggested
types are starting points: change a type with "Chart choice by question" in
`references/authoring/intelligence/design/playbooks.md`.

Slicers: only Executive summary S has room for them. For a dashboard "with a
<field> dropdown" (or slicer, or filter), use S and build each slicer as a
`SLICER` entry (Facet builder in `references/authoring/intelligence/slicers.md`,
SKILL.md index) on a model column; no same-sheet template is needed. Never put a
slicer on another variant's regions: when the question needs another archetype,
offer S as the alternative, or leave the slicer out and say so. Other native
Super Filter copies require a saved template through brownfield advanced. If the
requested control is unsupported, disclose the gap.

### Executive summary A — KPI row and hero

Signal: 3-4 KPIs and one headline metric with a trend. With a slicer, use S.

| Slot | Region | Suggested type |
|---|---|---|
| Title | `[1,1,12,1]` | `TEXT` title |
| KPI 1 | `[1,2,2,5]` | `CARD` (AC + PY or PL) |
| KPI 2 | `[3,2,4,5]` | `CARD` |
| KPI 3 | `[5,2,6,5]` | `CARD` |
| KPI 4 | `[7,2,8,5]` | `CARD` |
| Hero | `[9,2,12,5]` | `LINE` or `COLUMN_VERTICAL` over time |
| Variance | `[1,6,7,12]` | `COLUMN_HORIZONTAL` (AC + PY) by entity |
| Exceptions | `[8,6,12,12]` | `TABLE` of entities with their measures (8 rows or fewer) |

### Executive summary S — KPI row, hero and slicers

Signal: Executive summary A, plus one or two slicers the user asked for. The
title and the slicer strip share rows 1-2; everything else moves down two rows.
One slicer takes `[7,1,12,2]`; with more than two, ask which two to keep.

| Slot | Region | Suggested type |
|---|---|---|
| Title | `[1,1,6,2]` | `TEXT` title |
| Slicer 1 | `[7,1,9,2]` | `SLICER` (dropdown for long lists) |
| Slicer 2 | `[10,1,12,2]` | `SLICER` |
| KPI 1 | `[1,3,2,6]` | `CARD` (AC + PY or PL) |
| KPI 2 | `[3,3,4,6]` | `CARD` |
| KPI 3 | `[5,3,6,6]` | `CARD` |
| KPI 4 | `[7,3,8,6]` | `CARD` |
| Hero | `[9,3,12,6]` | `LINE` or `COLUMN_VERTICAL` over time |
| Variance | `[1,7,7,12]` | `COLUMN_HORIZONTAL` (AC + PY) by entity |
| Exceptions | `[8,7,12,12]` | `TABLE` of entities with their measures (6 rows or fewer) |

### Executive summary B — KPI strip

Signal: 5-6 KPIs of equal weight, no single headline metric.

| Slot | Region | Suggested type |
|---|---|---|
| Title | `[1,1,12,1]` | `TEXT` title |
| KPI 1 | `[1,2,2,4]` | `CARD` |
| KPI 2 | `[3,2,4,4]` | `CARD` |
| KPI 3 | `[5,2,6,4]` | `CARD` |
| KPI 4 | `[7,2,8,4]` | `CARD` |
| KPI 5 | `[9,2,10,4]` | `CARD` |
| KPI 6 | `[11,2,12,4]` | `CARD` |
| Trend | `[1,5,6,12]` | `LINE` (several measures) |
| Top movers | `[7,5,12,12]` | `COLUMN_HORIZONTAL` by entity |

### Executive summary C — Headline hero

Signal: 1-2 KPIs and one chart that makes the point (bridge, big trend).

| Slot | Region | Suggested type |
|---|---|---|
| Title | `[1,1,12,1]` | `TEXT` title |
| KPI 1 | `[1,2,3,6]` | `CARD` |
| KPI 2 | `[1,7,3,12]` | `CARD` |
| Hero | `[4,2,12,12]` | `WATERFALL_SINGLE_MEASURE_VERTICAL` or `LINE` |

### Executive summary D — Trend and tall driver

Signal: profitability or growth with three headline measures, one trend and a
driver that needs a tall panel. The two lower views explain different dimensions.

| Slot | Region | Suggested type |
|---|---|---|
| Title | `[1,1,12,1]` | `TEXT` title |
| KPI 1 | `[1,2,4,3]` | `CARD` |
| KPI 2 | `[5,2,8,3]` | `CARD` |
| KPI 3 | `[9,2,12,3]` | `CARD` |
| Hero | `[1,4,8,8]` | `LINE` or `COLUMN_VERTICAL` |
| Tall driver | `[9,4,12,12]` | `COLUMN_HORIZONTAL` by region or entity |
| Breakdown | `[1,9,4,12]` | `COLUMN_VERTICAL` by category |
| Mix | `[5,9,8,12]` | `DONUT_CHART` or `COLUMN_HORIZONTAL` |

### Operational monitor A — Four-up status

Signal: 3-4 status measures with targets, a time column, an exception list.

| Slot | Region | Suggested type |
|---|---|---|
| Title | `[1,1,12,1]` | `TEXT` title |
| Status 1 | `[1,2,3,4]` | `ANGULAR_GAUGE`, `LINEAR_GAUGE_HORIZONTAL` or `CARD` |
| Status 2 | `[4,2,6,4]` | same as status 1 |
| Status 3 | `[7,2,9,4]` | same as status 1 |
| Status 4 | `[10,2,12,4]` | same as status 1 |
| Time series | `[1,5,12,8]` | `LINE` |
| Exceptions | `[1,9,7,12]` | `TABLE` of items with their measures |
| Breakdown | `[8,9,12,12]` | `COLUMN_HORIZONTAL` (AC + target in PL) by site |

### Operational monitor B — Wallboard

Signal: viewed from a distance; two headline measures, four secondary ones.

| Slot | Region | Suggested type |
|---|---|---|
| Title | `[1,1,12,1]` | `TEXT` title |
| Primary 1 | `[1,2,6,9]` | `CARD` or `ANGULAR_GAUGE` |
| Primary 2 | `[7,2,12,9]` | `CARD` or `ANGULAR_GAUGE` |
| Sub 1 | `[1,10,3,12]` | `CARD` |
| Sub 2 | `[4,10,6,12]` | `CARD` |
| Sub 3 | `[7,10,9,12]` | `CARD` |
| Sub 4 | `[10,10,12,12]` | `CARD` |

### Operational monitor C — Exceptions first

Signal: the list of exceptions is the working surface.

| Slot | Region | Suggested type |
|---|---|---|
| Title | `[1,1,12,1]` | `TEXT` title |
| Status 1 | `[1,2,3,3]` | `CARD` |
| Status 2 | `[4,2,6,3]` | `CARD` |
| Status 3 | `[7,2,9,3]` | `CARD` |
| Status 4 | `[10,2,12,3]` | `CARD` |
| Exceptions | `[1,4,12,8]` | `TABLE` of items with their measures |
| Timeline | `[1,9,6,12]` | `LINE` |
| By entity | `[7,9,12,12]` | `COLUMN_HORIZONTAL` |

### Operational monitor D — Status and wide trend

Signal: a wallboard needs three headline metrics, their target status and a
full-width trend, rather than the oversized cards of variant B. Requires three
real target partners; otherwise choose an actual-only layout.

| Slot | Region | Suggested type |
|---|---|---|
| Title | `[1,1,12,1]` | `TEXT` title |
| KPI 1 | `[1,2,4,4]` | `CARD` |
| KPI 2 | `[5,2,8,4]` | `CARD` |
| KPI 3 | `[9,2,12,4]` | `CARD` |
| Status 1 | `[1,5,4,7]` | `LINEAR_GAUGE_HORIZONTAL` |
| Status 2 | `[5,5,8,7]` | `LINEAR_GAUGE_HORIZONTAL` |
| Status 3 | `[9,5,12,7]` | `LINEAR_GAUGE_HORIZONTAL` |
| Trend | `[1,8,12,12]` | `LINE` |

### Analytical canvas B — Hero, supports, detail

Signal: one main question with a few angles and a detail list.

| Slot | Region | Suggested type |
|---|---|---|
| Title | `[1,1,12,1]` | `TEXT` title |
| KPI 1 | `[1,2,3,3]` | `CARD` (AC + PL or PY) |
| KPI 2 | `[4,2,6,3]` | `CARD` |
| KPI 3 | `[7,2,9,3]` | `CARD` |
| KPI 4 | `[10,2,12,3]` | `CARD` |
| Hero | `[1,4,8,7]` | `LINE`, `SCATTER_PLOT` or `COLUMN_VERTICAL` |
| Support 1 | `[9,4,12,7]` | `COLUMN_HORIZONTAL` or `DONUT_CHART` (5 or fewer slices) |
| Support 2 | `[1,8,5,12]` | `COLUMN_VERTICAL` or `STACKED_COLUMN_VERTICAL` |
| Detail | `[6,8,12,12]` | `TABLE` by a finer category (model measures only) |

### Analytical canvas C — Small multiples

Signal: the same view of several measures (one measure per panel, same category).

| Slot | Region | Suggested type |
|---|---|---|
| Title | `[1,1,12,1]` | `TEXT` title |
| KPI 1 | `[1,2,3,3]` | `CARD` (AC + PL or PY) |
| KPI 2 | `[4,2,6,3]` | `CARD` |
| KPI 3 | `[7,2,9,3]` | `CARD` |
| KPI 4 | `[10,2,12,3]` | `CARD` |
| Panel 1 | `[1,4,3,6]` | one type for all panels, e.g. `LINE` |
| Panel 2 | `[4,4,6,6]` | same |
| Panel 3 | `[7,4,9,6]` | same |
| Panel 4 | `[10,4,12,6]` | same |
| Panel 5 | `[1,7,3,9]` | same |
| Panel 6 | `[4,7,6,9]` | same |
| Panel 7 | `[7,7,9,9]` | same |
| Panel 8 | `[10,7,12,9]` | same |
| Ranking | `[1,10,12,12]` | `COLUMN_VERTICAL` |

Use 4 panels (`[1,4,6,6]` `[7,4,12,6]` `[1,7,6,9]` `[7,7,12,9]`) when there are
only four measures.

### Analytical canvas D — Pipeline and detail

Signal: a pipeline, recruiting or conversion question needs a tall stage view,
two supporting breakdowns and a readable detail list. Without model measures
for the list, use a category bar chart there and disclose the substitution.

| Slot | Region | Suggested type |
|---|---|---|
| Title | `[1,1,12,1]` | `TEXT` title |
| KPI 1 | `[1,2,3,3]` | `CARD` |
| KPI 2 | `[4,2,6,3]` | `CARD` |
| KPI 3 | `[7,2,9,3]` | `CARD` |
| KPI 4 | `[10,2,12,3]` | `CARD` |
| Stages | `[1,4,4,12]` | `FUNNEL` or `COLUMN_HORIZONTAL` |
| Period comparison | `[5,4,8,8]` | `COLUMN_VERTICAL` |
| By owner or source | `[5,9,8,12]` | `COLUMN_HORIZONTAL` |
| Detail | `[9,4,12,12]` | `TABLE` or `COLUMN_HORIZONTAL` |

### Comparative benchmark A — Variance and comparison

Signal: 4-12 entities compared on one measure against PY or plan.

| Slot | Region | Suggested type |
|---|---|---|
| Title | `[1,1,12,1]` | `TEXT` title |
| Headline variance | `[1,2,8,6]` | `COLUMN_HORIZONTAL` (AC + PY or PL) by entity |
| Total | `[9,2,12,6]` | `CARD` (AC + PY or PL) |
| Comparison | `[1,7,12,12]` | `COLUMN_VERTICAL` (AC + PY or PL) by entity |

### Comparative benchmark B — Stacked pairs

Signal: 2-4 measures, each against plan or PY.

| Slot | Region | Suggested type |
|---|---|---|
| Title | `[1,1,12,1]` | `TEXT` title |
| Pair 1 chart | `[1,2,9,5]` | `COLUMN_HORIZONTAL` (AC + PL) by entity |
| Pair 1 total | `[10,2,12,5]` | `CARD` (AC + PL) |
| Pair 2 chart | `[1,6,9,9]` | same as pair 1 |
| Pair 2 total | `[10,6,12,9]` | `CARD` |
| Pair 3 chart | `[1,10,9,12]` | same as pair 1 |
| Pair 3 total | `[10,10,12,12]` | `CARD` |

Two pairs take rows 2-7 and 8-12 (charts `[1,r1,9,r2]`, totals `[10,r1,12,r2]`).
Four pairs sit two by two so every chart keeps at least 3 rows: charts
`[1,2,4,6]` `[7,2,10,6]` `[1,7,4,12]` `[7,7,10,12]`, totals `[5,2,6,6]`
`[11,2,12,6]` `[5,7,6,12]` `[11,7,12,12]`.

### Comparative benchmark C — Rank shift

Signal: 8 or more entities ranked across two periods.

| Slot | Region | Suggested type |
|---|---|---|
| Title | `[1,1,12,1]` | `TEXT` title |
| KPI 1 | `[1,2,3,3]` | `CARD` (AC + PL or PY) |
| KPI 2 | `[4,2,6,3]` | `CARD` |
| KPI 3 | `[7,2,9,3]` | `CARD` |
| KPI 4 | `[10,2,12,3]` | `CARD` |
| Slope | `[1,4,12,8]` | `SLOPE_GRAPH` (axis period, stack entity) |
| Current ranking | `[1,9,12,12]` | `COLUMN_HORIZONTAL` |

### Comparative benchmark D — Before-after lab

Signal: compare the direction, range and ranking of entities across two real
periods or scenarios. Verify each selected type's buckets with `types`; if the
model cannot distinguish these questions, choose variant A instead of repeating
the same comparison five times.

| Slot | Region | Suggested type |
|---|---|---|
| Title | `[1,1,12,1]` | `TEXT` title |
| KPI 1 | `[1,2,6,3]` | `CARD` |
| KPI 2 | `[7,2,12,3]` | `CARD` |
| Rank change | `[1,4,4,8]` | `SLOPE_GRAPH` |
| Direction | `[5,4,8,8]` | `ARROW_PLOT_HORIZONTAL` |
| Range | `[9,4,12,8]` | `RANGE_PLOT_HORIZONTAL` |
| Target comparison | `[1,9,6,12]` | `DOT_PLOT_HORIZONTAL` |
| Current ranking | `[7,9,12,12]` | `PIN_HORIZONTAL` |

### Story page A — Anchor and commentary

Signal: one chart proves the point; the user gave 2-4 points to explain it.

| Slot | Region | Suggested type |
|---|---|---|
| Title | `[1,1,12,1]` | `TEXT` title: the thesis |
| Anchor | `[1,2,7,9]` | The chart that proves the thesis (`WATERFALL_SINGLE_MEASURE_VERTICAL`, `LINE`, `COLUMN_HORIZONTAL`) |
| Commentary | `[8,2,12,9]` | `TEXT` callout: the user's points, one per line |
| So what | `[1,10,12,12]` | `TEXT` callout: what it means and the next step, from the user |

### Story page B — Three beats

Signal: the story has three steps, each with its own chart.

| Slot | Region | Suggested type |
|---|---|---|
| Title | `[1,1,12,1]` | `TEXT` title: the thesis |
| Beat 1 chart | `[1,2,7,5]` | Chart for step 1 |
| Beat 1 text | `[8,2,12,5]` | `TEXT` callout: step 1 |
| Beat 2 chart | `[1,6,7,9]` | Chart for step 2 |
| Beat 2 text | `[8,6,12,9]` | `TEXT` callout: step 2 |
| Beat 3 chart | `[1,10,7,12]` | Chart for step 3 |
| Beat 3 text | `[8,10,12,12]` | `TEXT` callout: step 3 |

### Story page C — Annotated hero

Signal: the shape of one chart is the argument.

| Slot | Region | Suggested type |
|---|---|---|
| Title | `[1,1,12,1]` | `TEXT` title: the thesis |
| Hero | `[1,2,12,10]` | `LINE`, `AREA` or `WATERFALL_SINGLE_MEASURE_VERTICAL` |
| Callout | `[1,11,12,12]` | `TEXT` callout: one-sentence reading of the chart |
