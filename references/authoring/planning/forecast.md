<!-- Mode reference for the `plan-cli` skill. Loaded on demand from `SKILL.md` when the request adds a Forecast column, an input editable only when a formula holds, or an input entered only at parent rows to a Planning grid. -->

> **PRE-MUTATION REQUIREMENTS GATE (mandatory)**
> Before the write, the request must identify the workspace, the Plan, the
> Planning sheet whose grid already has fields, and for each column its name and:
> - **Forecast:** the actuals column (a model value in the grid), the last
>   closed day, and the horizon's first and last day. The grid's Columns must hold
>   a date hierarchy (Year, then Quarter or Month) at the grain the user asked for.
> - **Editable when:** the input's range (as for any input) and a condition over
>   other grid columns.
> - **Anchored input:** its range and the parent row levels it is entered at.
>
> If any of these is missing or ambiguous, such as "add a forecast" with no
> closed period or horizon, ask one clarifying question and stop before any
> write. A request that names them IS the confirmation: echo the Plan
> `displayName` + `id`, the sheet and each column, then make the single write.

# plan-cli Planning forecast, conditional editing and anchors

> **Scope**: appends a **Forecast** column, a Number input that is **editable
> only when** a formula holds (with an optional on-change formula), or an input
> **anchored** to parent row levels, with `plan_planning.py add-column`. It never
> changes an existing column. Open periods start blank or from a number, another
> column or a formula (a growth forecast). Trend or statistical forecasts,
> anchors on column levels, other input types, attribute
> formulas and writeback are not supported yet. Ordinary input and formula
> columns are in the Planning columns reference in the SKILL.md index; read it
> for the flow, the range rules and formula syntax.
>
> **Permissions**: Update Definition needs read/write on the Plan and
> `Item.ReadWrite.All`. Uses the existing `az`
> sign-in; if a token call fails, ask the user to sign in.

## Contents

- [What each column does](#what-each-column-does)
- [The column spec](#the-column-spec)
- [As-of (to-date) columns](#as-of-to-date-columns)
- [Flow and readback](#flow-and-readback)
- [Errors and troubleshooting](#errors-and-troubleshooting)
- [Must / Prefer / Avoid](#must--prefer--avoid)
- [Examples](#examples)

---

## What each column does

| Kind | In the grid | Saved as |
|---|---|---|
| Forecast | Closed periods show the actuals column, read-only; open periods start blank for planners to fill | `measure_type.Forecast` in `dataInput.json`: `closed_period_config.method.LinkToMeasure` = the actuals id, `open_period_config.method.DataInput` = `"Blank"`, `{"StaticValue": n}`, `{"Measure": <column id>}` or `{"Formula": "<formula>"}`, `closed_period_till`, `forecast_period` (UTC dates plus epoch seconds) |
| Editable when | An input whose cells open only where the condition holds | `allow_input` = `{"BasedOnFormula": "<formula with M_<id>>"}`; `onChange` goes to `on_change_formula` |
| Anchored input | Entered once per parent row (for example per Region) in the Grand Total column; child rows are read-only | `manage_measures[].anchor_config`: `row_dimensions` (the parent row ids), `col_dimensions` `[]`, `display_at_all_levels` false, `dimension_hash` |

`dimension_hash` is the lowercase hex XXH3-64 of every row field id joined
by `-`, then `__`, then every column field id joined by `-` (all of the grid's
fields, not only the anchored ones). The script computes it; `check`
recomputes it, so an anchor goes stale if the grid's rows or columns change.

A Forecast also marks the grid's column fields as time levels
(`isTimeDimension` true, `timeIntervalUnit` Year, Quarter or Month, `isNative`
removed), as the probe saved it.

> **Observed, not documented (Dec 2026).** On a probe Plan with Region > Sub
> Region rows and Year > Quarter columns, one Update Definition saved all three
> exactly. In the editor the Forecast showed 2024 and 2025 actuals in grey
> read-only cells, 2026 blank, and a Grand Total equal to the closed actuals;
> the anchored input showed only on Region rows of the Grand Total column, with
> Sub Region cells read-only. The editable-when lock and the on-change formula
> **saved but were not checked** in the editor: say so in the report. The
> Forecast was only tried with the time-level column fields; period formulas
> computed without them. Month levels were tried later (Dec 2026): Year >
> Quarter > Month, on plain Date columns and on the date hierarchy, rendered
> with every 2025 month grey and every 2026 month open; an `openDefault` of
> `COLUMN.ADDMONTH(-1) * 1.1` started January from December's closed actuals
> × 1.1 and compounded each month. A Year-only axis and other horizons were
> not tried. The [Plan definition](https://learn.microsoft.com/rest/api/fabric/articles/item-management/definitions/plan-definition)
> reference lists `dataInput.json` but not these shapes.

## The column spec

The same `add-column` spec as other columns:

```json
{ "sheet": "Planning 2",
  "columns": [
    { "type": "forecast", "name": "Forecast", "actuals": "Actuals",
      "closedThrough": "2025-12-31",
      "horizon": { "start": "2026-01-01", "end": "2026-12-31" } },
    { "type": "input", "name": "Adjustment", "min": 0, "max": 1000000,
      "editableWhen": "[Actuals] > 100", "onChange": "MIN([Actuals], 1000000)" },
    { "type": "input", "name": "Region target", "min": 0, "max": 1000000,
      "anchor": { "rows": ["Region"] } } ] }
```

| Key | Kind | Takes |
|---|---|---|
| `actuals` | forecast | Header of a model value in the grid's Values (not an input or formula) |
| `closedThrough` | forecast | Last closed day, `YYYY-MM-DD`, before the horizon starts |
| `horizon` | forecast | `{"start", "end"}` as `YYYY-MM-DD`; stored as UTC |
| `openDefault` | forecast | Optional starting value of open periods: a number, `{"column": "<Number column>"}` or `{"formula": "[Actuals] * (1 + {Growth rate})"}` (columns and page parameters, like a formula column). On a grid with a Month level, `{"formula": "COLUMN.ADDMONTH(-1) * 1.1"}` grows the Forecast 10% over its own previous month; `COLUMN.ADDQUARTER` and `COLUMN.ADDYEAR` were not tried and are refused. Model units: a grid shown "in Millions" shows 5000000 as 5.00 |
| `columnTimeLevels` | forecast, formula | Optional `{"Table[Column]": "Year" \| "Quarter" \| "Month"}` for a Columns field whose name isn't a known level. Known: Year, Yr, Fiscal Year; Quarter, Qtr; Month, MonthName, Month Name, MonthNumber. Never guessed from data types or values |
| `editableWhen` | input | A condition over other grid columns, as `[Header]`; compare with `==` |
| `onChange` | input | Optional formula over other grid columns |
| `anchor` | input | `{"rows": [...]}`: the top row levels by header or `Table[Column]`, not the lowest level |

An input keeps its other keys (`min`, `max`, `default`, `total`, `format`,
`distribute`). Neither formula may use the input itself.

An anchored input needs row subtotals and the column grand total showing. If
`totals_config` hides either, run `format` first with all five `totals` keys
(Planning format in the SKILL.md index), then `add-column` on its body; one
update sends both.

## As-of (to-date) columns

A year-, quarter- or month-to-date total up to a date planners choose is a
formula column over a **date page parameter** (`parameters.md`), on a grid with
date columns:

```json
{"sheet": "Planning 2", "columns": [
  {"type": "formula", "name": "YTD as of", "formula": "SUM(YTD([Actuals], 0, DATE({As of})))"}]}
```

`YTD`, `QTD` or `MTD`; the second argument is a period offset (normally `0`).
Add the parameter with `format` first, then the column. On a probe Plan (Dec
2026) "As of" 2025-06-30 gave YTD = Q1 + Q2 2025 and QTD = Q2 2025 in every
column. A standalone "visual column" shown once beside the grid is not supported.

## Flow and readback

1. `getdef` once; for an empty grid, `add-grid` first (Planning grid reference).
2. `python3 <skill>/scripts/plan_planning.py add-column --definition getdef.json --spec
   columns.json --out body.json`. Never edit `body.json`.
3. Echo each column: for a Forecast, the actuals, closed day and horizon; for an
   editable-when input, the condition; for an anchor, the rows. Send once with
   `plan_chart.py update`; on exit `3`, rerun with `--operation <id>`.
4. `getdef` again to `readback.json`, then `python3 <skill>/scripts/plan_planning.py check
   --definition readback.json`. `check` confirms the Forecast links to a Values
   column, its dates are in order and the column fields are time levels; each
   formula's references exist; each anchor's hash matches the grid.

Report each column. For an editable-when input say the condition saved but
the lock was not checked. Don't quote values.

## Errors and troubleshooting

| Symptom | Fix |
|---|---|
| `a forecast needs a date hierarchy` | Ask which date fields go on Columns; add them with `add-grid` on a new grid |
| `not a recognised Year, Quarter or Month field` | If the field is a calendar level with another name (FY, Period), ask which level and pass `columnTimeLevels`; otherwise put real date fields on Columns |
| `'actuals' … is a DataInput column` / `must name one column` | Use a model value in Values; add it with `add-grid` first |
| `must be before the horizon starts` / `YYYY-MM-DD` | Ask for the last closed day and the horizon dates |
| `[X] is not a column of this grid` in `editableWhen` | Use another column's header; an input can't depend on itself |
| `anchor rows must be the top row levels` | Anchor to parents only, such as Region on a Region > Sub Region grid |
| `row_sub_total` / `column_grand_total` are off | Run `format` with those totals showing, then `add-column` on its body |
| `carry another dimension_hash` / `check`: hash is not … | The grid's fields changed after the anchor saved; report it, don't rewrite it |
| `'type' must be 'input', 'formula', 'forecast' or 'fromSheet'` | Text, date, select and other input types aren't supported yet |

## Must / Prefer / Avoid

### Must

- Build only with `add-column`, one update per request; run `check` on the readback.
- Echo the forecast's actuals, closed day and horizon, and every condition, before the write.

### Prefer

- One update for totals (`format`) and an anchored input (`add-column` on its body).
- A horizon that starts the day after `closedThrough`.

### Avoid

- Claiming the editable-when lock or the on-change formula works: it saved only.
- Trend or statistical forecasts or anchors on Year or Quarter: say they aren't
  supported yet. A growth forecast is an `openDefault` formula.

## Examples

### Example 1: a rolling forecast

**Prompt:** "On Planning 2 (Year and Quarter columns), add a Forecast from
Actuals, closed through December 2025, for 2026."

**Flow:** `getdef`; `forecast` with `actuals` Actuals, `closedThrough`
2025-12-31, horizon 2026-01-01 to 2026-12-31; `add-column`; echo; one update;
readback; `check`.

### Example 2: lock an input by a condition

**Prompt:** "Add an Adjustment input from 0 to 1,000,000 that's editable only
where Actuals is over 100."

**Flow:** `input` with `editableWhen` `[Actuals] > 100`; one update; readback;
`check`; report that the condition saved and its lock wasn't checked.

### Example 3: a target per region

**Prompt:** "Add a Region target input, 0 to 1,000,000, entered per Region
only." (rows Region > Sub Region, row subtotals off)

**Flow:** `format` with all five totals keys, `row_sub_total` `Top` and
`column_grand_total` `Right` → body1; `add-column` on body1 with `anchor`
`{"rows": ["Region"]}` → body2; one update; readback; `check`.

### Example 4: ask first

**Prompt:** "Add a forecast column to Planning 2."

**Flow:** no actuals, closed period or horizon. Send nothing; ask for them.

### Example 5: out of scope

**Prompt:** "Forecast 2026 with a trend line" or "anchor the target per Year".

**Flow:** trend forecasts and column-level anchors aren't supported. Send
nothing; say so, and offer a Forecast whose `openDefault` is a growth formula,
or a Region anchor.

### Example 6: monthly rolling forecast with a quarterly review

**Prompt:** "Build a rolling monthly sales forecast for 2026 that starts from
last month + 10%, and a quarterly review sheet with the variance and a comment."

**Flow:**
1. `fields`: pick the date table related to the fact table and its Year,
   Quarter and Month fields (separate fields, not YearMonth).
2. Monthly sheet: `add-grid` with rows from the request (ask if none is
   named), Columns Year > Quarter > Month, Values the actuals measure; then `add-column`:
   ```json
   {"type": "forecast", "name": "Forecast", "actuals": "Actuals",
    "closedThrough": "2025-12-31",
    "horizon": {"start": "2026-01-01", "end": "2026-12-31"},
    "openDefault": {"formula": "COLUMN.ADDMONTH(-1) * 1.1"}}
   ```
3. Review sheet: `add-grid` with the same rows and Columns Year > Quarter (the
   leading part of the monthly axis), a From Sheets column reading Forecast
   (the From Sheets roll-up in the Connected planning reference), a variance
   formula and a long-text comment input (no range). On its dashboard, link
   the variance formula; a Forecast or From Sheets column can't be linked.
4. Dashboards if asked; then `plan_period.py set` from 2025 to 2026 with
   `sheets` naming the monthly sheet, so January can read December 2025, and
   a second `set` from 2026 to 2026 naming the review sheet.
5. One update per stage set, readback, `check`, `check-values`, and report the
   closed and open months, the open default and the period.
