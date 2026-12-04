# Plan Intelligence Dashboard Design

> **Requirements gate.** Read this when the user asks for a dashboard, a "designed"
> sheet, or four or more charts at once. It runs the design: the questions, the
> archetype, the brief and the checks. Two more files hold the data it uses;
> read only the parts you need: from `references/authoring/intelligence/design/layouts.md`, the section
> for the chosen archetype; `references/authoring/intelligence/design/playbooks.md` only when the
> question matches a business subject there (plan vs actual, profit and loss,
> opex, forecast, revenue and margin, workforce, pipeline, operational KPIs) or
> the chart for a slot is unclear. The build itself follows `references/authoring/intelligence/charts.md` (fields, buckets,
> the script, the write and the readback) and `references/authoring/intelligence/text-box.md`. One or
> two charts on a named sheet need only charts.md.

## Contents

- [Flow](#flow)
- [Discovery](#discovery)
- [Data](#data)
- [Pick an archetype](#pick-an-archetype)
- [Rules](#rules)
- [Text slots](#text-slots)
- [Design Brief](#design-brief)
- [Self-check](#self-check)
- [Several sheets](#several-sheets)
- [Must / Prefer / Avoid](#must--prefer--avoid)
- [Examples](#examples)

## Flow

For a supplied screenshot, mockup or measured image spec, follow
`references/authoring/intelligence/design/image-reference.md` (SKILL.md index)
instead of choosing an archetype.
It supplies the placements and fidelity notes for the same Design Brief and
chart build below; it does not add another write path.

1. If the request does not say who the sheet is for or what it should answer,
   ask ([Discovery](#discovery)).
2. Get the definition once in this turn with `plan_chart.py getdef` (charts.md
   step 2), in a new folder, never by hand; then read the model's fields from that file
   (`plan_chart.py fields`, charts.md step 4).
3. Choose the fact table ([Data](#data)), pick the archetype from the question,
   then the variant from the question and the data; take its regions from that
   archetype's section of `references/authoring/intelligence/design/layouts.md`.
4. Fill each slot with a chart type and fields from the model, using the
   [Rules](#rules) and, when the subject has one, the matching playbook in
   `references/authoring/intelligence/design/playbooks.md`; never invent a field.
   Write the title and any text slot by [Text slots](#text-slots).
5. Run the [Self-check](#self-check), then post the Design Brief and wait for
   the user's "yes" (one turn).
6. After the yes, in that turn, run `plan_chart.py getdef` again into a new
   folder and build only from that fresh copy, never from the step 2 file: the
   Plan may have changed while the brief waited. If the target sheet now has
   visuals or a brief field is gone, post the updated brief and wait again.
7. For a new sheet, on a copy of the fresh `getdef.json`, add its entry as
   `references/authoring/sheets.md` describes (a new `recordGuid`, `sheetType`
   `REPORTING`). Write `charts.json` with each slot's `region` (text slots are
   `{"type": "TEXT", ...}` entries in the same list) and build it as charts.md
   describes: `add`, one `plan_chart.py update` carrying the sheet and its
   visuals, then the readback. For an existing empty Intelligence sheet, use
   its entry unchanged instead.

## Discovery

Ask only what the request leaves open, in one message, then continue:

| Ask | Why | Skip when |
|---|---|---|
| Who reads it (leadership, finance team, analysts, operators)? | Picks the archetype | The request names the audience |
| What one question should it answer? | Picks the hero and the playbook | The request states it ("are we on plan?") |
| Which comparison (plan, prior year, forecast)? | Picks the buckets | The model has only one |

"Build a dashboard" alone needs the first two. "A sales dashboard for
leadership" needs none: use Executive summary and the Sales subject.

## Data

- **One fact table per sheet:** the table (or measure table) that holds most of
  the measures the question needs. Take dimensions from that table, or from
  dimension tables whose names tie to it (`Region Master` for a region key).
  `fields` does not show relationships: when a slot needs a table you cannot tie
  to the fact table, ask, or leave the slot's question out and say so.
- **Measures:** a model measure first; otherwise a numeric column with its
  default aggregation counts as the measure (a summed `PL` column is a plan
  measure). Ratios and averages only as model measures. Among similar measures,
  take the one whose name matches the question and has no fixed year or
  department ("Actuals Calc" over "Actuals 2019"), and name the choice in the
  notes.
- **Words to columns:** when the user's word maps to a column only by a guess
  ("countries" to `Sub Region`), name the column in the brief notes; the user's
  "yes" confirms it. Never query values to check.
- **Dates:** `fields` marks each date column with its grain, its number of
  points and its range (`month grain, 16 points 2013-09-01..2014-12-01`). Use,
  in order: a `month grain` date column on the fact table; else Year and Month
  columns; else a date table tied by name (`Date`, `Time`) with Year and Month.
  Never a `finer than month` or `time of day` column as the axis. Otherwise there
  is no trend: say so and use a variant without one. When `fields` says the
  date grain is unavailable, treat a date column as month grain only when the
  user says it holds month starts.
- **Periods:** the script cannot filter visuals to a period. When actual and
  plan may cover different periods, say in the notes that totals compare all
  periods.
- **Value counts** (slices, bars, points, rows) are not in `fields`. Unless the
  user gave them, write the assumption in the brief notes ("Country: 20 bars or
  fewer assumed") so the user can catch it.
- **Existing sheets:** read their titles and visuals in the definition. Do not
  add a near copy of a dashboard the Plan already has; say so and pick another
  angle or variant, or ask.

## Pick an archetype

| The user's question | Archetype |
|---|---|
| "How are we performing?", "Are we on track, and why?" — overview, KPIs, headline, even when it also asks which categories drive it | Executive summary |
| "Is something wrong right now?" — status, exceptions, monitoring | Operational monitor |
| "Let me explore / break it down" — drivers only, many angles, detail | Analytical canvas |
| "Relative to what?" — rank, pair or benchmark entities or scenarios | Comparative benchmark |
| "Here is what happened and why" — an argument the user states, with commentary | Story page |

The question decides first: every dimension it names ("which countries and
products") gets a slot. A performance question with drivers ("how are value and
volume performing, and which categories drive them?") is Executive summary A:
the KPIs and trend answer "how", the variance and exceptions slots answer
"which"; offer Analytical canvas B as the alternative in the brief.
Then pick the variant by its signal in
`references/authoring/intelligence/design/layouts.md`; when two variants or archetypes fit equally,
offer both in the brief (below) instead of picking silently. With fewer
headline measures than the variant has KPI slots, pick the variant that fits (C
for 1-2 KPIs, A for 3-4, B for 5-6), unless that drops a dimension the question
names: then take another variant or archetype that has room (for example
Comparative benchmark A). Story
page needs the user's own points; without them, use Executive summary C and say
so.

Additional signals: a dashboard with a slicer (a "<field> dropdown", slicer or
filter) fits Executive summary S, whose slicer strip sits beside the title;
profitability with a tall regional driver fits Executive summary D; a pipeline with deal detail fits Analytical canvas D; a target-status
wallboard with a wide trend fits Operational monitor D; before-after exploration
of ranks and ranges fits Comparative benchmark D. These are alternatives, not
extra charts to append to another variant. Business-subject mappings live under
Additional subjects in `references/authoring/intelligence/design/playbooks.md`
(SKILL.md index).

## Rules

The archetype slot, KPI-band and title-row rules apply to question-led designs.
For image references, the supplied composition decides those elements; the
shared data, supported-type and validation rules still apply.

- Reading order: headline KPI cards first, then the trend and drivers, then
  detail. Every layout except Story page has a KPI band; fill it with 2-4 cards.
- 12 charts or fewer on a sheet; KPI cards as the variant has slots, never more than 6.
- Give a KPI card a comparison (`PY` or `PL` bucket) whenever the model has one.
- One headline: the Hero slot holds the chart that answers the user's question,
  at the size the variant gives it; never a single-value card.
- Fill every slot, and never pad one with a field that does not answer the
  question. When the model cannot fill a slot, switch to a variant or archetype
  with fewer slots; only when none fits, leave the slot out and say why in the
  brief notes.
- Pie and donut: 5 slices or fewer. Bars: about 20 categories or fewer. Lines: 7
  or more points in time. Otherwise pick another type (playbooks, "Chart choice
  by question").
- Low-cardinality `stack` fields only; a stack of dozens of values on a small tile
  triggers the chart's data-volume warning.
- The same measure keeps the same role (AC, PY, PL) on every chart of the sheet,
  so its colour stays the same.
- Gauges only on operational status; never on an executive summary.
- Time axis: one column at month grain (a year-month column, or a date table's
  month column), never a daily date. Two or more `axis` columns make a drill
  hierarchy that opens at the first level: Year, then Month shows only the years
  until the user drills down; say so in the brief. Never Month alone across
  several years (the years merge). Pick the column by the Dates rule in
  [Data](#data); its point count from `fields` decides the chart: 7 or more
  points a line, 6 or fewer (and any Year-first hierarchy) columns, not a line:
  `COLUMN_VERTICAL` for one measure, `COLUMN_ADDITIONAL_MEASURE_COLUMN_VERTICAL`
  for several.
- Exceptions and rankings read worst first; the script does not sort, so say the
  user can sort them in the editor.
- A `TABLE` lists rows (one or more category columns) with 1-4 measures; use it
  for a detail or exception list, not for a headline.
- Every sheet gets a `TEXT` title in row 1 ([Text slots](#text-slots)).
- A new dashboard sheet takes the title's line 1 as its name unless the user
  named it. The brief's `sheet: ... (new)` line is the offer of a new sheet; no
  separate question is needed.

## Text slots

- **Title:** two lines. Line 1 names the sheet in a few words ("Sales
  leadership", "Regional performance"), never "Overview", "Dashboard" or the
  default sheet name. Line 2 is the question the sheet answers and the scope
  the charts share ("Where are sales growing, and which regions lag? Retail
  orders, 2024 vs 2025"). A Story page instead puts its thesis in line 1.
- **Figures:** a number in a title or callout only when the user supplied it.
  The skill does not read data values, so never compute or guess one from field
  names.
- **Story page text:** the user's own points, one per line. Without them, ask,
  or use Executive summary C.
- **Footer** (optional, last row when free): the model and table the sheet
  reads, for example "Source: DEMO Dataset, Retail - Orders".

## Design Brief

Post this in chat before the write, then end the turn. Write only after the user
says yes; on changes, post the updated brief once more. Each slot names its type,
its fields and, after the dash, the question it answers.

```yaml
sheet: Sales leadership (new)
archetype: Executive summary A (3-4 KPIs, one headline trend)
playbook: Sales
slots:
  - Title: TEXT - "Sales leadership" / "Are we growing, and where? Retail orders, 2024 vs 2025"
  - KPI 1: CARD - Revenue (AC) vs Revenue PY (PY) - how much did we sell?
  - KPI 2: CARD - Gross margin % (AC) - are we keeping our margin?
  - KPI 3: CARD - Orders (AC) vs Orders PY (PY) - is volume growing?
  - KPI 4: CARD - Profit (AC) vs Profit PY (PY) - what did we earn?
  - Hero: LINE - Revenue by Year-Month - how is revenue trending?
  - Variance: COLUMN_HORIZONTAL - Revenue vs Revenue PY by Region - which regions grew?
  - Exceptions: TABLE - Product with Revenue, Revenue PY - which products fell back?
notes: no plan measure in the model; exceptions can be sorted worst first in the editor
alternative: Analytical canvas B (KPI band, a trend with one side chart, two breakdowns and a detail table) - reply "alternative" to use it
```

- **Layout options:** when two variants or archetypes fit equally, write the
  one you recommend as `archetype:` and the other as `alternative:` with its
  trade-off in a few words. At most two; build the one the user names.
- **Labels:** in the slot lines, write each field as the label the chart will
  show ("Revenue", not "Sum of Sales" or a raw column name), and give that
  label as the field's `label` in `charts.json`.

A request for one or two charts, or one that already names every chart and
place, skips the brief.

## Self-check

Before posting the brief, fix any of these:

- [ ] Every field came from `plan_chart.py fields`; no measure or column is guessed.
- [ ] Every slot of the variant is filled, or the notes say why one is left out;
      each answers a different question, and every dimension the question
      names has a slot.
- [ ] The sheet opens with 2-4 KPI cards (Story page excepted), each with a PL
      or PY comparison when the model has one.
- [ ] Every `TABLE` value is a model measure, never an aggregated column.
- [ ] The hero (or the variant's first chart when it has no Hero slot) is a
      chart, not a card, and answers the user's question.
- [ ] No KPI card shows only a total that the chart beside it already shows; a
      card with a comparison the chart lacks is fine.
- [ ] Ratios (margin %, rates, averages) are model measures, never summed columns.
- [ ] Each time axis is a `month grain` column (or Year then Month), and a line
      has 7 or more points by its `fields` count; other value-count assumptions
      are in the notes.
- [ ] Donuts have 5 slices or fewer; bars about 20 categories or fewer.
- [ ] A measure keeps one role (AC, PY, PL) across the sheet; at most two
      comparisons in one visual.
- [ ] The title follows [Text slots](#text-slots) and holds no figure the user did not give.
- [ ] Every field that would show a raw or "Sum of" name has a plain `label`, and
      no text box repeats a title a chart already shows.
- [ ] The brief notes any missing comparison, a Year-first drill and the sort
      to apply in the editor.

## Several sheets

For a multi-sheet request, pick per sheet and add all sheets and visuals in one
Update Definition. Common compositions:

| Request | Sheet 1 | Sheet 2 | Sheet 3 |
|---|---|---|---|
| A leadership report with detail | Executive summary | Analytical canvas | Comparative benchmark (rankings) |
| An operations report | Operational monitor | Analytical canvas | Story page (review), with the user's points |
| A quarterly review | Story page | Comparative benchmark | Analytical canvas (appendix) |
| "Cover everything" | Executive summary | Comparative benchmark | Analytical canvas |

When two sheets share an archetype, use different variants (two sheets: two
variants; three or more: at least two). If even the variants cannot tell the
sheets apart, merge them. Every sheet gets its own title.

## Must / Prefer / Avoid

### Must

- Ask the discovery questions the request leaves open before picking a layout.
- Pick the archetype from the user's question and the variant from the data.
- Use the variant's regions exactly, on a new or empty Intelligence sheet.
- Use only fields that `plan_chart.py fields` returned.
- Run the self-check, post the Design Brief and wait for "yes" before a
  dashboard write.

### Prefer

- The model's measures over aggregated columns.
- Comparisons (PY, PL) on KPIs and bars when the model has them.
- The playbook that matches the subject; variant A when the signals tie.

### Avoid

- Do NOT mix regions from two variants on one sheet.
- Do NOT place a layout on a sheet that already has visuals; offer a new sheet, or re-place its charts with brownfield edits when the user asks for a re-layout.
- Matrix additions require saved native templates through Native definition
  editor in the SKILL.md index. Fresh Facet Super Filters use
  the Super Filters reference; other native template copies use the definition
  editor. Do not initialize unsupported types from runtime AI projections.
- Do NOT put a number from the model in a title or callout; the skill does not read values.

## Examples

### Example 1 -- Leadership dashboard

**Prompt:** "Build a sales dashboard for leadership on a new sheet."
**Flow:** no discovery needed; read fields; Executive summary A with the Sales
playbook (Revenue, Margin %, Orders, Profit and a month column); self-check;
post the brief; on "yes", run `getdef` again, add the sheet, the title and 7
visuals to that fresh copy in one update; read back.

### Example 2 -- Vague request

**Prompt:** "Build a dashboard for this Plan."
**Flow:** ask who it is for and the one question it should answer; then read
fields and continue from step 3.

### Example 3 -- Compare regions to plan

**Prompt:** "Show how each region does against plan for revenue, cost and margin."
**Flow:** Comparative benchmark B with three pairs (rows 2-5, 6-9, 10-12) under
the title, using the plan-vs-actual playbook; cost reads lower as better, so say
so in the subtitle; brief; build.

### Example 4 -- Story page

**Prompt:** "Make a story page with commentary about the Q3 dip."
**Flow:** ask for the points to make about the dip (what caused it, what is being
done). With them, Story page A: a waterfall or line as the anchor, the points
as commentary, the user's next step as the so-what; brief; build. Without them,
Executive summary C, and say the commentary is left to the user.
