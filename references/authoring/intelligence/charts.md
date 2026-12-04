<!-- Mode reference for the `plan-cli` skill. Loaded on demand from `SKILL.md` when the request adds a chart to a Plan's Intelligence sheet. -->

> **PRE-MUTATION REQUIREMENTS GATE (mandatory)**
> Require the workspace, Plan, Intelligence sheet and each chart's data (at least
> one measure, plus a category unless the type takes none). The type may be named
> or inferred; see [Choose the chart type](#choose-the-chart-type). Missing or
> ambiguous targets or fields require one clarifying question before any write.
> Naming the Plan, sheet and data IS confirmation: echo the Plan `displayName` +
> `id`, sheet, chart types and fields, then make the single write.

# plan-cli charts -- add charts to an Intelligence sheet

> **Scope**: adds new charts to an existing Intelligence (`REPORTING`) sheet of a
> Plan that has a semantic model bound, using fields from that model. It never
> changes an existing visual (see Brownfield edits in the SKILL.md index), never
> adds charts or pivot assignments to a Planning sheet, and never changes the model.
> Planning input/formula and reusable Blend sources have a separate, narrower
> COLUMN_VERTICAL flow in Linked charts in the SKILL.md index; use that contract
> rather than inventing a model field or changing an existing chart's fields.
>
> **Permissions**: Update Definition needs read/write on the Plan and
> `Item.ReadWrite.All`. `fields` uses Power BI Execute Queries: Read and Build on
> the model, tenant setting *Dataset Execute Queries REST API*, `Dataset.Read.All`;
> 120 queries/minute per user; no service principal on RLS/SSO models. The script takes
> its tokens from the existing `az` sign-in; if a token call fails, ask the user to
> sign in.

## Contents

- [What a chart is](#what-a-chart-is)
- [The script](#the-script)
- [Add charts](#add-charts)
- [Choose the chart type](#choose-the-chart-type)
- [Assign the data](#assign-the-data)
- [Layout](#layout)
- [Verify with a readback](#verify-with-a-readback)
- [Errors and troubleshooting](#errors-and-troubleshooting)
- [Must / Prefer / Avoid](#must--prefer--avoid)
- [Examples](#examples)

---

## What a chart is

A chart is one visual on an Intelligence sheet. It is stored as two parts under
`sheets/<sheetId>/visuals/<visualId>/` (`properties.json`, `writeback.json`) and
registered in that sheet's `workloadItemEntityVisuals` in `definition.json` as
`{"visualType": "ANALYTICS_PLUS", "visualId": ..., "isEmbedded": false}`. A
`TABLE` is registered as `"TABLE"`, with `visualType: 15` and no `visualState`.

`properties.json` holds `visualType: 50`, the `chartType`, the position and size,
the `pivotAssignments` (which model field goes in which bucket) and a large
`visualState`. The published schema types `visualState` only as an object, and a
chart saved without the right one renders with black bars and no labels. Never
write `visualState` by hand: `scripts/plan_chart.py` builds it from bundled
assets captured from charts made in the Plan editor, and the chart applies its
type's own defaults (legend, markers, colours) when it loads.

> **Observed, not documented (Nov 2026).** The published schema documents only
> the `PLANNING` registration; `ANALYTICS_PLUS`, `TABLE`, `BI_TEXT`, visual types
> 50/15/202 and the bundled `visualState` come from editor-saved visuals,
> verified by readback and rendering. If the service rejects them, report the
> error; do not retry with edits.

## The script

Run `scripts/plan_chart.py` (Python 3, standard library) by its commands only: do not
read its assets, import it, or call its functions from your own code.

| Command | What it does |
|---|---|
| `create --workspace <id> --name <name> [--definition definition.json]` | Creates a Plan once and waits (semantic-model.md) |
| `getdef --workspace <id> --plan <id> --out getdef.json` | Sends Get Definition **once**, waits (`Retry-After`), saves the result; prints the bound model and sheets |
| `types [--family <text>]` | Lists the chart types the Plan visual picker offers, with each type's buckets, for example `--family pie` |
| `fields --definition getdef.json --out fields.json [--search <text>]` | Reads the bound model's columns and measures, read-only (DAX `INFO.VIEW` and `COLUMNSTATISTICS()` queries through Power BI `executeQueries`; marks each date column's grain), saves the full list and prints the matching ones. `INFO.VIEW` works through Execute Queries in practice though documented as unsupported; if refused, see [Errors](#errors-and-troubleshooting) |
| `add --definition getdef.json --fields fields.json --spec charts.json --out body.json` | Checks every field against `fields.json`, builds each chart, and writes the complete Update Definition body. A spec that holds only `TEXT` entries needs no `--fields` |
| `update --workspace <id> --plan <id> --body body.json` | Sends Update Definition **once** with that body and waits |

`create`, `getdef` and `update` print the operation id at once; exit `3` means still running: rerun with `--operation <id>`, never a new request. `getdef.json` is the Get Definition result plus `source`, the Plan it came from; `update` refuses a body built from another Plan.
Exit code `2` means the request was refused; the message says why. Fix the spec
or ask the user; never edit `body.json` by hand.

## Add charts

Use Finding Workspaces and Items in Fabric, the Fabric Control-Plane API and the
Long-Running Operations pattern in COMMON-CLI.md (linked from SKILL.md). Every
`api.fabric.microsoft.com` call, including LRO polls, carries
`x-ms-fabric-skill: plan-cli`; the script sets it on its own model queries.

1. **Resolve the workspace and Plan** by listing and exact-name filtering.
2. **Get Definition, once.** `plan_chart.py getdef --workspace <workspaceId>
   --plan <planId> --out getdef.json`. It sends the one request with the
   telemetry header, prints the operation id at once and a line per poll, waits
   for the operation and saves the result. It can take several minutes: let it
   run, and never stop it to start again. Do not send Get Definition yourself
   with `az rest`, `curl` or `fabric_lro`, and never run `getdef` twice for the
   same Plan before the update: if it exits `3` or was stopped, rerun it with
   `--operation <id>` from its output, which only keeps waiting.
3. **Check the Plan.** `definition.json` must have a `semanticModelReference`;
   if not, stop and say a model must be connected first. The named sheet must
   exist with `sheetType: "REPORTING"`. If the user asked for a new Intelligence
   sheet too, add its entry to `definition.json` in `getdef.json` first, as the
   sheets reference describes, so both land in the one update.
4. **Read the fields.** `plan_chart.py fields --definition getdef.json --out
   fields.json --search <word from the request>`. Search again with other words
   if needed; the file always holds every field.
5. **Choose each chart's type and fields** ([type](#choose-the-chart-type),
   [data](#assign-the-data)) and write `charts.json`.
6. **Build.** `plan_chart.py add --definition getdef.json --fields fields.json
   --spec charts.json --out body.json`. On exit `2`, correct the spec (the error
   names the bad field and suggests close matches) or ask the user.
7. **Write once.** `plan_chart.py update --workspace <workspaceId> --plan
   <planId> --body body.json`. It sends the one Update Definition, waits for the
   operation and never fetches a `/result` (an update has none). On exit `3`, or
   if it was stopped, rerun it with `--operation <id>`; never send the update
   again. If it reports that the update may have been applied, read back first.
8. **Read back** and report ([Verify](#verify-with-a-readback)).

`charts.json`:

```json
{"sheet": "Sales overview", "charts": [
  {"type": "COLUMN_VERTICAL", "title": "Revenue vs COGS by category", "fields": [
    {"bucket": "axis", "table": "DimProduct", "column": "ProductCategoryName"},
    {"bucket": "AC", "table": "Sales Measures", "measure": "Revenue"},
    {"bucket": "PY", "table": "Sales Measures", "measure": "COGS"}]}]}
```

`sheet` is the sheet's `displayName` or `recordGuid`. `title` is optional (the
chart's layer name; the chart draws its own heading from the fields). Add
`"region": [c1, r1, c2, r2]` to a chart to place it ([Layout](#layout)). Super Filters
(`"type": "SLICER"`): see Super Filters in the SKILL.md index.

## Choose the chart type

Use the type the user names; map common words with this table, and run `types`
for anything else. The script accepts only types the picker offers.

| User says | Type |
|---|---|
| column, vertical bar | `COLUMN_VERTICAL` |
| bar, horizontal bar | `COLUMN_HORIZONTAL` |
| stacked column / stacked bar | `STACKED_COLUMN_VERTICAL` / `STACKED_COLUMN_HORIZONTAL` (needs a `stack` field) |
| line / area | `LINE` / `AREA` |
| column and line, combo | `COLUMN_ADDITIONAL_MEASURE_LINE_VERTICAL` (2+ measures in `AC`) |
| pie / donut | `PIE_CHART` / `DONUT_CHART` |
| waterfall | `WATERFALL_SINGLE_MEASURE_VERTICAL` |
| KPI, card, single number | `CARD` |
| gauge | `ANGULAR_GAUGE` |
| scatter, bubble | `SCATTER_PLOT`, `BUBBLE_PLOT` |
| funnel, treemap, radar, histogram | `FUNNEL`, `TREE_MAP`, `RADAR_CHART`, `HISTOGRAM` |
| table, list, detail rows | `TABLE` (a separate visual; see below) |
| title, heading, note, footer | `TEXT` (no fields; `references/authoring/intelligence/text-box.md`) |
| page tabs; decomposition tree | `PAGE_NAVIGATOR`, `DECOMPOSITION_TREE` (`references/authoring/intelligence/navigation-and-trees.md`) |

If the user names no type: a single total is `CARD`; a date or period category
is `LINE`, but only on a column `fields` marks `month grain` (or year, for a
yearly trend); a few categories is `COLUMN_VERTICAL`; more than about 12 categories is
`COLUMN_HORIZONTAL`. Say which type you chose. Spline and stepped lines are not
offered by the Plan picker; use `LINE` or `AREA` and say so.

**Date grain.** An axis groups by every distinct value. Use a date on a trend
axis only when `fields` marks it `month grain` (or `year grain`); a `finer than
month` or `time of day` column draws a point per day or second, so say the model
has no monthly date and offer another chart or a card. Never invent a month
column or DAX.

`TABLE` is the Plan's Table visual, not a chart: it goes in the same `charts`
list and takes `rows` and `ameasure` only. A Table has no column bucket; a
cross-tab (rows by columns) is a Matrix, which needs a saved native Matrix
template through brownfield advanced. Without that template, disclose
the initialization gap and offer a `TABLE` or stacked chart. The table draws its own
styling on load. Rows may come from different tables of the model.

**Table values are model measures only:** an aggregated column in `ameasure`
leaves the table empty ("No rows to display", Nov 2026) and `add` refuses it.
Show such a value (for example a row count) in a chart instead, where
`aggregation: "count"` works, label it plainly ("Transactions (rows)") and say so.

## Assign the data

Each field names a `bucket`, a `table`, and exactly one of `column` or
`measure`, spelled as `fields` lists them. The script fills the data type and
format string from the model; do not supply them.

| Bucket | Takes | Notes |
|---|---|---|
| `axis` | Category columns | Required unless `types` says "category optional" (gauges, card). Two or more give a hierarchy where the type allows it |
| `AC` | Actual measure(s) | Every chart needs at least one measure; most types take one, line, area and combos take several |
| `PY`, `PL`, `FC` | Comparison measures | Previous year, plan and forecast; up to one each |
| `stack` | A grouping column | Required by stacked types; colour or series split |
| `rows`, `ameasure` | `TABLE` only: row columns, and the measures | At least one field in all; columns in `ameasure` are summarized |
| others | As `types` lists them | For example `bands` (gauge), `VA1`... (multi-axis combo), `BP` (box plot) |

- **Measures** are used as they are, with no `aggregation`.
- **Columns in a measure bucket** are summarized: give `aggregation` (`sum`,
  `average`, `min`, `max`, `count`) or let the script use the model's default;
  a column with no default needs one. The chart labels it, for example "Sum of
  UnitCost".
- **Histogram** needs a numeric or date category.
- **Hidden fields** are allowed but reported; prefer a visible one.
- Never guess a field. If no listed field fits, ask which one to use.
- **Labels:** add `"label": "Revenue"` to a field to show plain words instead of
  the model name or "Sum of Sales" (on the axis, legend, card and table header).
  It is the editor's own rename (`customName` with `isRenamed`); the field
  binding is unchanged. 60 characters or fewer.

## Layout

Each chart takes one of three placements. Never compute coordinates yourself.

| Placement | When | Example |
|---|---|---|
| none | The user did not say where | Tiled in the free part below existing visuals (1-4 columns by count) |
| `region` | The user described a layout ("KPIs on top, a big trend below") | `"region": [1, 1, 3, 2]` |
| `position` + `size` | Exact user fractions or measured image-reference bounds (SKILL.md index) | `"position": {"x": 0.5, "y": 0}, "size": {"width": 0.5, "height": 0.5}` |

A `region` is `[c1, r1, c2, r2]` on a 12x12 grid: columns and rows 1-12,
inclusive, top-left first. The script supplies canvas fractions, margins and
gutters. Choose regions directly for small layouts; dashboards use the selected
archetype in `references/authoring/intelligence/design/layouts.md` (SKILL.md index).

The script stops (exit 2) when a chart leaves the canvas, a region is not
on the grid, or a chart overlaps another new chart or an existing visual
(charts may sit on a background shape). Charts without a placement go below
everything placed. If there is no room, choose free regions or use a new sheet.

A chart that splits by a column with many values (a `stack` of dozens of
subcategories) on a small tile shows the chart's own "Data volume warning" until
someone dismisses it. Prefer a low-cardinality `stack` field or a larger chart.

## Verify with a readback

Run `getdef` again (once, to a new file such as `readback.json`) and confirm, for every chart `add` reported:

- the sheet's `workloadItemEntityVisuals` lists its `visualId` as `ANALYTICS_PLUS`
  (`TABLE` for a table);
- `sheets/<sheetId>/visuals/<visualId>/properties.json` exists with the expected
  `chartType` (none for a table) and one `pivotAssignments` entry per requested field;
- every part that existed before is still present.

The service may add a `cube` key to `definition.json` and `cube/cube.json` or
`connectedPlanning/infobridge.json` parts; that is expected. An existing visual
whose `properties.json` holds only `$schema` and `eventTriggers` was added in the
editor and not yet configured; leave it as it is.

Report the Plan `displayName` + `id`, the sheet, and each chart's type, title and
fields. A chart's look is only confirmed in the Plan editor; say that the user can
open the sheet to see it.

## Errors and troubleshooting

| Condition | Action |
|---|---|
| Plan has no semantic model | Stop; say a model must be connected first (semantic-model mode) |
| Sheet not found, or it is a Planning sheet | Ask which Intelligence sheet; offer to add one |
| Field not in the model (exit 2 with suggestions) | Use the suggested name only if it is clearly what the user meant; otherwise ask |
| `fields` fails with HTTP 401/403 | No Read or Build permission on the model, or tenant setting *Dataset Execute Queries REST API* off; say which. Do not guess fields |
| `fields` says the query was refused (an error inside a 200, for example INFO functions not allowed) | Say the field list cannot be read. Continue only if the user gives each field's exact table and name, `dataType`, and for a value column its aggregation; ask for any missing, never guess. Put them in the spec, run `add --no-model-check`, and say the fields were not checked |
| `create`, `getdef` or `update` lost contact | Rerun with the `--operation <id>` it printed; if none was printed, read back with `getdef` before sending again |
| `--fields` from a different model | Run `fields` again for this Plan |
| No room on the sheet | Choose free regions, or add the charts to a new sheet |
| Chart overlaps a chart or an existing visual | Pick a free region, or move it first (brownfield) |
| `429` | Wait for `Retry-After`, then retry the same request once |
| Operation stays `Running` | Report it with the operation id; do not send a second Get Definition or update |
| Readback is missing a chart | The write did not persist; report it. Do not claim success |

## Must / Prefer / Avoid

### Must

- **Build every chart with `scripts/plan_chart.py add --fields`**; send its body unchanged with `plan_chart.py update`.
- **Get Definition and Update Definition only through `getdef` and `update`**, each once per request.
- **Check fields against the bound model** with `fields`; never invent a table, column or measure.
- **Send every part Get Definition returned**, with one Update Definition for all charts.
- **Read back** before saying a chart was added.

### Prefer

- One `fields` run per request; filter the saved `fields.json` (or rerun `fields --search`) rather than reading the whole file.
- The user's words for titles; otherwise leave `title` out.
- Automatic layout when the user gave no layout; `region` when they described one;
  `position` only for exact fractions the user gave or image-reference placements.

### Avoid

- Do NOT write or edit `visualState`, `properties.json` or `body.json` by hand, or
  compute `position` from a region yourself.
- Do NOT change existing visuals here; use brownfield. Never touch a Planning sheet's visuals.
- Do NOT change the semantic model, or run any DAX other than the script's read-only field queries.
- Do NOT put an aggregated column in a `TABLE`'s values; tables take model measures only.
- Do NOT use `--no-model-check` unless the field queries are refused and the user named exact table and field names.
- Do NOT append `?updateMetadata=true` or any other undocumented query parameter.

---

## Examples

### Example 1 -- One chart, named fields

**Prompt:** "On the Overview sheet of the Budget 2027 Plan in Finance, add a column
chart of Revenue by product category."

**Flow:** resolve the Plan; Get Definition once; the model is bound and Overview is
`REPORTING`; `fields --search revenue` then `--search category`; spec
`COLUMN_VERTICAL` with `axis` = the category column and `AC` = the Revenue measure;
`add`; one Update Definition; readback; report the chart.

### Example 2 -- Several charts, type inferred

**Prompt:** "Add a KPI for total revenue and a monthly revenue trend to Overview."

**Flow:** `CARD` with `AC` = Revenue (no category); `LINE` with `axis` = the date
column `fields` marks `month grain`, and `AC` = Revenue. Both in one spec and one
update; say the types chosen. If no date column has month grain, add the card,
say there is no monthly date to trend on, and offer a column chart instead.

### Example 3 -- Field not found

**Prompt:** "Add a pie of Margin by region."

**Flow:** `fields --search margin` finds `Gross Margin %` and `Sales Quota Gross
Margin`. Ask which one; make no write.

### Example 4 -- Out of scope

**Prompt:** "Change the existing revenue chart to a line chart." / "Add a chart to
the Planning 1 sheet."

**Flow:** refuse: this skill adds new charts to Intelligence sheets only; it does
not edit existing visuals or Planning sheets. No write.

---

## Microsoft Learn

- [Plan definition](https://learn.microsoft.com/en-us/rest/api/fabric/articles/item-management/definitions/plan-definition)
- [Get Plan Definition](https://learn.microsoft.com/en-us/rest/api/fabric/plan/items/get-plan-definition)
- [Update Plan Definition](https://learn.microsoft.com/en-us/rest/api/fabric/plan/items/update-plan-definition)
- [Datasets - Execute Queries](https://learn.microsoft.com/en-us/rest/api/power-bi/datasets/execute-queries-in-group)
