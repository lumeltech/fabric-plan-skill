<!-- Mode reference for the `plan-cli` skill. Loaded on demand from `SKILL.md` when the request adds an editable input column or a formula column to a Planning grid. -->

> **PRE-MUTATION REQUIREMENTS GATE (mandatory)**
> Before the write, the request must identify the workspace, the Plan, the
> Planning sheet whose grid already has fields (or the grid you fill in the same
> request), and for each column its kind and name. A Number input column's range
> (min and max) is optional: none given = no limit, so don't ask; a percent
> input needs min, max and default as fractions from 0 to 1. A select input needs its options. A formula column needs a formula
> that uses only the grid's columns; a period formula (prior period, moving window,
> year to date, roll-forward) also needs date fields on the grid's Columns. A From
> Sheets column needs the source Planning sheet and the header of its column. If any
> of these is missing or ambiguous, such as a percent input with no range, a
> formula naming a column the grid doesn't have, or a year-to-date column on a grid
> with no date columns, ask one clarifying question and stop before any write. A request
> that names them IS the confirmation: echo the Plan `displayName` + `id`, the
> sheet, each column (kind, name, range or formula), then make the single write.

# plan-cli Planning columns -- add input and formula columns to a grid

> **Scope**: appends editable **input** columns (Number, text, select, date, person
> or checkbox), **formula** columns and
> **From Sheets** columns (another grid's column) to a Planning grid that already has
> fields (from the model or from `add-grid` in the same request). It never changes or
> removes an existing column, never takes select options from a model column, never writes blend mappings (input rules: `input-rules.md`), and
> never enters values into cells. Forecast
> columns, inputs editable only when a formula holds and inputs anchored to
> parent rows are in the Planning forecast reference; attribute formulas,
> opening/closing pairs, once-per-row columns and `repair-formulas` in formulas.md.
> Totals and conditional formatting are a separate step (Planning format); pass
> this body to it so all go in one update.
>
> **Permissions**: Update Definition needs read/write on the Plan and
> `Item.ReadWrite.All`. No model query; uses the `az`
> sign-in (ask the user to sign in if it fails).

## Contents

- [What a column is](#what-a-column-is)
- [The flow](#the-flow)
- [The column spec](#the-column-spec)
- [Formulas](#formulas)
- [Period formulas](#period-formulas)
- [From Sheets columns](#from-sheets-columns)
- [Verify with a readback](#verify-with-a-readback)
- [Errors and troubleshooting](#errors-and-troubleshooting)
- [Must / Prefer / Avoid](#must--prefer--avoid)
- [Examples](#examples)

---

## What a column is

Each column of a Planning grid is a record in the grid visual's `dataInput.json`:

- **Values from the model** are `Native` records (written by `add-grid`).
- **An input column** is a `DataInput` record that users type into. A Number input
  has a static default, minimum and maximum, and can spread a value typed on a
  parent row down to its children. Text, select, date, person and checkbox inputs
  hold that kind of value instead (`kind` in the spec).
- **A formula column** is a `Formula` record: the grid computes it from other
  columns.

`visualState.manage_measures` holds every column in grid order, and
`aggregation_config.measure_aggregation` holds how each one totals (`Sum` or
`AverageLeaf` for a Number input, `Formula` for a formula; nothing for other input
kinds). A percent input also gets
`visualState.formatConfig.measure[<id>]` = `[{"format":{"10":true,"11":1},"order":0}]`
(percent, one decimal). `pivotAssignments` don't change: new columns
aren't model fields.

> **Observed, not documented (Nov-Dec 2026).** On a probe Plan, input and formula
> columns saved as sent; input cells opened for editing and formulas computed. An
> `average` input averaged parent and total rows; a `percent` input (default 0.1,
> min 0, max 1) showed 10.0%: stored value times 100, so 10 shows 1,000.0%. The [Plan definition](https://learn.microsoft.com/rest/api/fabric/articles/item-management/definitions/plan-definition)
> reference lists `dataInput.json` but not these record shapes.

## The flow

1. **Resolve the Plan.** Echo the Plan `displayName` and `id`.
2. **Get the definition, once,** in a new folder: `python3 <skill>/scripts/plan_chart.py
   getdef --workspace <id> --plan <id> --out getdef.json`. On exit `3`, rerun with
   `--operation <id>`.
3. **Grid has no fields yet?** Fill it first with `plan_planning.py add-grid` (see
   the Planning grid reference in the SKILL.md index) and pass its body to the next
   step instead of `getdef.json`, so both go in one update.
4. **Build:** `python3 <skill>/scripts/plan_planning.py add-column --definition getdef.json
   --spec columns.json --out body.json`. Fix any error it prints. Never edit
   `body.json`.
5. **Confirm and send once:** echo each new column (kind, name, range or formula),
   then `python3 <skill>/scripts/plan_chart.py update --workspace <id> --plan <id> --body
   body.json`. On exit `3`, rerun with `--operation <id>`.
6. **Read back** (below).

## The column spec

```json
{ "sheet": "Planning 1",
  "columns": [
    { "type": "input", "name": "Target", "default": 0, "min": 0, "max": 1000000,
      "distribute": true },
    { "type": "input", "name": "Growth %", "default": 0.1, "min": 0, "max": 1,
      "total": "average", "format": "percent" },
    { "type": "formula", "name": "Variance", "formula": "[Actuals] - [Target]" },
    { "type": "input", "kind": "select", "name": "Status", "default": "Open",
      "options": [ { "label": "Open", "color": "#2E7D32" }, "Closed" ] } ] }
```

| Key | Kind | Takes |
|---|---|---|
| `type` | all | `input`, `formula` or `fromSheet` (`forecast`: Planning forecast reference) |
| `name` | all | The column header. Must differ from every column already in the grid |
| `kind` | input | `number` (default), `text`, `longtext`, `select`, `multiselect`, `date`, `person` or `checkbox`. Every key below except `options` and `default` is for `number` only |
| `options` | select, multiselect | **Required**: labels, or `{"label", "color": "#RRGGBB"}`; no repeats. Colours default to a fixed palette |
| `min`, `max` | input | Numbers, decimals allowed (fractions 0 to 1 for `percent`). Optional, each alone: left out = no limit (null; editor 2026-12-10). Required for `percent`. Never ask for a range the user didn't mention; say the column has no limit |
| `default` | input | Between `min` and `max`; left out = `0`; required for `percent`. `null` = cells start blank (editor 2026-12-10): use it when blank must differ from 0 ("blank until hours are entered"). select: one of its options (none if left out). checkbox: `true` or `false` (default `false`) |
| `total` | input | `sum` (default) or `average`: what parent rows and totals show |
| `format` | input | Optional `percent`: shows the value with a % sign and one decimal; 0.1 shows 10.0% |
| `distribute` | input | `true` (default): a value typed on a parent row is spread to its children |
| `formula` | formula | An expression over the grid's columns, written as `[Column header]`. Add `"returns": "text"` if it returns labels |
| `sheet`, `column` | fromSheet | The source Planning sheet and a column header on its grid (From Sheets columns) |

Columns are appended in the order given, after the existing ones. A later column
can use an earlier one from the same request.

> **Saved and used in the editor (Dec 2026).** Text, long text, select (coloured,
> default Open), multi-select (two values kept), date picker, person picker,
> checkbox and a Number input from 0 to 0.15 (0.2 rejected) were saved exactly as
> sent and typed into on a probe Plan; non-number kinds get no totals entry.
> Formulas, editable-when or on-change conditions using a non-number column,
> totals, spreading or anchors on one, and From Sheets binding of one are refused.

## Formulas

- Refer to columns by their header in brackets: `[Total Sales]`, `[Target]`. The
  script turns each into the column's `M_<id>` reference. A header that matches no
  column, or several, is refused.
- Compare with `==` (also `!=`, `>`, `<`, `>=`, `<=`). A single `=` only declares a
  variable: `var t = [Target]; t * 2`. `IF([Gap] = 0, …)` is refused; write
  `IF([Gap] == 0, …)`.
- Use the grid's columns only, not model fields that aren't in the grid. To use a
  model field, add it to Values first (`add-grid`); a row attribute: formulas.md.
- A column can't use itself, except its own previous period:
  `[Closing].RELATIVE(-1)` (see Period formulas). A bare `[Closing]` inside
  Closing is refused.
- The script checks references, `==` and self-references, not function names or
  arithmetic. The grid evaluates the formula when the sheet opens.

## Period formulas

These step through the periods on the grid's Columns. They need a date
hierarchy on Columns, such as Year then Quarter (put it there with `add-grid`);
`add-column` refuses them unless Columns hold only Year, Quarter or Month levels
(Year, Year > Quarter, Year > Month or Year > Quarter > Month). `"-1Q"` means one
quarter back; for month columns it would be `"-1M"` (only quarters were checked).

| Pattern | Formula (Actuals is a grid column) | Shows |
|---|---|---|
| Prior period | `VALUEAT([Actuals], "-1Q")` | Last quarter's value; blank in the first quarter |
| Moving window | `MOVINGSUM([Actuals], SHIFT(COLUMN.CURRENT_PERIOD, "-1Q"), COLUMN.CURRENT_PERIOD)` | This quarter plus the one before |
| Year to date | `SUM(SELECT.BYDATE([Actuals], DATE(YEAR(COLUMN.CURRENT_PERIOD), 1, 1), COLUMN.CURRENT_PERIOD))` | Running total that restarts each January |
| Roll-forward balance | `IFNA([Closing].RELATIVE(-1), 0) + [Actuals]` (in a column named Closing) | Last period's closing plus this period; carries across years |

Change the column by changing `[Actuals]`, and the window by the offset
(`"-2Q"` for three quarters; only `"-1Q"` was checked). A roll-forward can
subtract another column too: `IFNA([Closing].RELATIVE(-1), 0) + [Inflow] -
[Outflow]`.

**Totals:** in a Year "Total" column these formulas are worked out at year
level, not summed from the quarters: year to date shows a single
quarter's value, and prior period and closing show year amounts. For a
period-formula grid, recommend hiding the Year subtotal columns: `format` with
all five `totals` keys and `"column_sub_total": null` (Planning format in the
SKILL.md index), in the same update. Tell the user why.

> **Observed, not documented (Dec 2026).** On a probe Plan with Year > Quarter
> columns, the four formulas above were saved exactly as sent and computed in
> the editor, including at the 2024 to 2025 boundary (year to date restarted,
> closing carried over). `MOVINGAVERAGE`, `SELECT`, `FILTER`, `PERIOD_RANGE`,
> `COLUMN.ADDQUARTER`, `COLUMN.ADDYEAR`, `COLUMN.LEAFINDEX` and `ADDMONTHS`
> are not verified yet: don't offer them as tested. `COLUMN.ADDMONTH(-n)` works only as a Forecast
> open default.

## From Sheets columns

A From Sheets column shows a column of another Planning grid in this grid, for
example a plan typed on one Region sheet next to Actuals on another Region sheet.

```json
{ "sheet": "Planning 1",
  "columns": [ { "type": "fromSheet", "name": "Plan from regions",
                 "sheet": "Regional plan", "column": "Plan input" } ] }
```

- `column` is a header on the source grid: a model value, input, formula or
  Forecast column. The script reports which kind it bound.
- **Each axis must match the source's, or be a leading part of it, in the same
  order.** Rows Region > Sub Region and columns Year > Quarter on the source can
  feed rows Region and columns Year here: the service sums the finer values up
  (a roll-up). On probe grids that showed 40 / 80 / 120 per Year, and an
  editor-made reference Plan links this way. `add-column` refuses anything else:
  other fields, another order, a missing column axis, or a roll-up from a source
  with a leaf key or a storage Context. Those stopped the destination sheet from
  loading on a probe ("The blend dimension mapping could not be applied"); offer
  matching fields instead.
- Also refused: this grid as its own source, a missing sheet or column, a column
  that is itself a From Sheets column (bind its source instead), and a source column
  already bound here.
- The script writes a summed Values field with `sourceType` `Visual` (the source
  grid's `visualId`, the source column's id, the source sheet name as `tableName`),
  a Native record in `dataInput.json`, and the usual `manage_measures` and Sum
  totals. `connectedPlanning/blend.json` is not changed. The local column id is
  the XXH3 hash of `SUM__<source column id>`, so two grids that bind the same
  source column share it; editor-made Plans use a random id, and both load.

> **Observed, not documented (Dec 2026).** This is the shape editor-made Plans
> save. On a probe Plan it saved exactly as sent, and the destination grid showed
> the source's input values (5.00 per Region, 10.00 in total).

## Verify with a readback

Run `getdef` again (once, to `readback.json`), then `python3
<skill>/scripts/plan_planning.py check --definition readback.json`. Confirm:

- `check` prints `ok`: each column is in `manage_measures`, each formula's
  references exist (a self-reference only as `.RELATIVE(-n)`), each From Sheets
  column's source grid and column exist with the same rows and columns, totals are
  set, and default formatting and field names are consistent;
- the readback lists the new columns, in order.

Report each column. Say users can type into an input column's cells, and that
the formula column fills when the sheet opens; don't quote values.

## Errors and troubleshooting

| Symptom | Fix |
|---|---|
| `the grid has no fields yet` | Fill it with `add-grid` first, and pass its body as `--definition` |
| `already has a column named …` | Pick another header |
| `needs min <= default <= max` / `must be a number` | Fix the range |
| `fraction from 0 to 1` / `needs 'min', 'max' and 'default'` | A percent input stores fractions: 10% is 0.1. Ask for min, max and default |
| `'total' must be` / `'format' must be 'percent'` | Use `sum` or `average`; other number formats aren't supported yet |
| `[X] is not a column of this grid` | Use a header from the list it prints, or add the field to Values first |
| `is this column itself` / `only its own previous value` | Use `[Name].RELATIVE(-1)` with another column, as in the roll-forward pattern |
| `steps through periods, but the grid has no column fields` / `… not a date hierarchy` | Ask which date fields to put on Columns; add them with `add-grid` on a new grid |
| `'=' … compares; use '=='` | Ask the user to confirm the repaired formula the message ends with; saved formulas: `repair-formulas` |
| `'type' must be 'input', 'formula', 'forecast' or 'fromSheet'` | Use `type` `input` with `kind` |
| `needs 'options'` / `listed twice` / `is not one of the options` | Ask for the select's options (and default) |
| `apply to number inputs only` | Totals, ranges, percent, spreading, conditions and anchors are for Number inputs |
| `formulas can use Number columns only` | Formulas over non-number columns aren't supported yet |
| `needs the same row and column fields` | Bind a grid whose rows and columns match, or are a leading part of the source's; other grains need a Blend, only when asked |
| `has a leaf key` / `has a storage Context` | Roll up from a source without them, or give both grids the same fields |
| `is itself a From Sheets column` / `already bound` | Bind the original source sheet; bind each source column once |
| `update` exit `3` | Rerun with `--operation <id>`; never send it again |
| Readback misses a column | It did not save; report it, don't claim success |

## Must / Prefer / Avoid

### Must

- **Build only with `plan_planning.py add-column`,** one update per request, and
  run `check` on the readback before reporting.
- **Echo** each column (kind, name, range or formula) before the write.

### Prefer

- **One update** for a new grid and its columns: `add-grid`, then `add-column` on
  its body.
- **Short, clear headers** that formulas can refer to.
- **`total` `average` for rates and percents,** whose parents shouldn't add up.
- **Fractions for percents:** turn "0 to 100%" into min 0, max 1.

### Avoid

- **Changing or removing an existing column,** or typing values into cells.
- **Blend mappings on a From Sheets column**: not supported. Allocation rules:
  `input-rules.md`.
- **Hand-edited `dataInput.json`, `manage_measures` or `aggregation_config`.**

## Examples

### Example 1: an input and a variance

**Prompt:** "On `Planning 1` of Budget 2027, add an editable Target column from 0
to 1,000,000, and a Variance column = Actuals minus Target."

**Flow:** `getdef`; spec with an `input` (`min` 0, `max` 1000000) and a `formula`
`[Actuals] - [Target]`; `add-column`; echo both; one `update`; readback; `check`.

### Example 2: a new grid with an input column, in one update

**Prompt:** "Make a Planning sheet with Region rows and Actuals, plus a Forecast
input from 0 to 500,000."

**Flow:** `add-grid` (new sheet, Region, Actuals) → body1; `add-column` on body1
with the input → body2; one update with body2; readback; `check`.

### Example 3: no range given

**Prompt:** "Add a Budget input column to Planning 1."

**Flow:** don't ask: `{"type": "input", "name": "Budget"}` (no limit,
default 0); one update; readback; `check`. The answer says Budget has no limit.

### Example 4: a percent rate that averages

**Prompt:** "Add a Growth % input from 0 to 100%, default 10%, whose totals
average."

**Flow:** one `input` with `min` 0, `max` 1, `default` 0.1, `total` `average`,
`format` `percent`; `add-column`; echo "0% to 100%, default 10%"; one update;
readback; `check`.

### Example 5: out of scope

**Prompt:** "Add a long Comments column and copy the inputs into my warehouse."

**Flow:** add the Comments column (`kind` `longtext`); copying inputs to a
warehouse is not supported: say so and send nothing for it.

### Example 6: year to date and a closing balance

**Prompt:** "On Planning 2 (Year and Quarter columns), add YTD Actuals and a
Closing balance that rolls forward."

**Flow:** `getdef`; spec with `YTD` = the year-to-date pattern and `Closing` =
`IFNA([Closing].RELATIVE(-1), 0) + [Actuals]`; `add-column`; echo both and the
Totals note; offer `column_sub_total` `null`; one update; readback; `check`.

### Example 7: no date columns

**Prompt:** "Add a prior-quarter column to Planning 1." (its grid has Region rows
and no column fields)

**Flow:** a period formula needs dates on Columns. Send nothing; ask which date
fields (for example Year and Quarter) to put on the grid's Columns.

### Example 8: out of scope

**Prompt:** "Add a column that forecasts next quarter from the trend."

**Flow:** trend forecasts aren't supported. Send nothing; say so, and offer a
Forecast column (Planning forecast reference) or a moving-window column.

### Example 9: a column from another sheet

**Prompt:** "Show the Plan input from Regional plan next to Actuals on Planning 1."
(both grids have Region rows and no column fields)

**Flow:** `getdef`; a `fromSheet` column with `sheet` Regional plan and `column`
Plan input; `add-column`; echo the source sheet and column; one update; readback;
`check`.

### Example 10: a roll-up and different fields

**Prompt:** "Bring the Region by Quarter plan from Planning 2 into Planning 1." (Planning 2
has Region > Sub Region rows and Year > Quarter columns; Planning 1 has Region rows and
Year columns)

**Flow:** Planning 1's axes are leading parts of Planning 2's, so bind it as in Example 9
and say the values are summed up to Region and Year. If Planning 1 had Product rows
instead, send nothing: say the fields differ and offer a grid with matching fields.
