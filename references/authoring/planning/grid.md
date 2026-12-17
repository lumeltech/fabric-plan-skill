<!-- Mode reference for the `plan-cli` skill. Loaded on demand from `SKILL.md` when the request puts model fields (rows, columns, values) in a Planning sheet's grid. -->

> **PRE-MUTATION REQUIREMENTS GATE (mandatory)**
> Before the write, the request must identify the workspace, the Plan, the
> Planning sheet (an existing empty one, or a new one), at least one field for the
> rows and at least one value (a model measure or a numeric column). Columns are
> optional. If the Plan, the sheet, the rows or the values are missing or
> ambiguous, such as "set up a planning grid in my plan" or a field name that
> matches nothing in the model, ask one clarifying question and stop before any
> write. A request that names them IS the confirmation: echo the Plan
> `displayName` + `id`, the sheet and the fields per bucket, then make the single
> write.

# plan-cli planning grid -- put model fields in a Planning sheet

> **Scope**: fills the **empty** grid of a Planning (`PLANNING`) sheet, or a new
> Planning sheet, with fields from the Plan's bound semantic model: Rows, Columns
> and Values. It never changes a grid that already has fields, never adds input,
> formula or Forecast columns itself (see Planning columns and Planning forecast
> in the SKILL.md index), never sets totals or conditional formatting
> itself (see Planning format in the SKILL.md index), never renames or relabels a field, and never changes the model.
>
> **Permissions**: Update Definition needs read/write on the Plan and
> `Item.ReadWrite.All`. `fields` uses Power BI Execute Queries: Read and Build on
> the model, tenant setting *Dataset Execute Queries REST API*, `Dataset.Read.All`.
> The scripts take their tokens from the existing `az` sign-in; if a token call
> fails, ask the user to sign in.

## Contents

- [What a grid is](#what-a-grid-is)
- [The script](#the-script)
- [Fill a grid](#fill-a-grid)
- [Assign the fields](#assign-the-fields)
- [Verify with a readback](#verify-with-a-readback)
- [Errors and troubleshooting](#errors-and-troubleshooting)
- [Must / Prefer / Avoid](#must--prefer--avoid)
- [Examples](#examples)

---

## What a grid is

A Planning sheet holds one Planning visual (`visualType: 80`, registered as
`PLANNING`). Its parts sit under `sheets/<sheetId>/visuals/<visualId>/`:

| Part | Holds | Written by this flow |
|---|---|---|
| `properties.json` | `pivotAssignments` (which field is in Rows, Columns, Values) and `visualState` (the grid's settings) | Yes |
| `dataInput.json` | One `Native` record per value (`dataInputType: 6`) | Yes, once the grid has values |
| An empty settings part | Nothing for this flow | Kept as returned (a new sheet gets the empty part) |

The grid ties each field to an id in three places: its pivot assignment, a
`visualState` entry (`rowDimensions`, `columnDimensions` or `manage_measures`)
and, for a value, its `dataInput.json` record. The ids are XXH3-64 hashes of the
field id; the editor recomputes them, so a wrong id breaks the grid.

| Field | Hashed text | Example |
|---|---|---|
| Row or column field | `Table[Column]` | `Retail - Orders[Category]` -> `5169230961823356883` |
| Model measure in Values | `Table[Measure]` | `Retail - Orders[Price]` -> `5048412550063079427` |
| Numeric column in Values (Sum) | `SUM__Table[Column]` | `SUM__Retail - Orders[Sales]` -> `18178266565471149970` |

Never write these parts by hand: `scripts/plan_planning.py` builds them from the
model's field list and from assets captured from editor-built grids.

> **Observed, not documented (Nov 2026).** The published Planning schemas type
> `visualState` only as an object and do not describe the ids. What this flow
> writes matches grids built in the Planning editor and read back with Get
> Definition. On save the service adds `customSource: true` to each value and
> adds `connectedPlanning/infobridge.json` to the Plan; it
> drops any `sheet.json` or `commentSettings.json` sent in an Update Definition,
> so this flow never sends them.

## The script

`scripts/plan_planning.py` (standard library only) works offline on files; the
network calls are `scripts/plan_chart.py getdef`, `fields` and `update`.

| Command | Does |
|---|---|
| `add-grid --definition getdef.json --fields fields.json --spec grid.json --out body.json` | Checks every field against the model, fills the grid, writes the Update Definition body (every returned part, plus the grid's parts) and checks the result |
| `check --definition <file>` | Checks every Planning grid in a Get Definition result or a body: ids, `manage_measures`, `dataInput.json` records, no measure in rows or columns. Exit `1` on a problem |
| `hash "Table[Column]" [--sum]` | Prints a field's grid id |

### Check a supplied grid before upload

For a user-supplied or hand-edited definition that they want checked before
upload, run `python3 <skill>/scripts/plan_planning.py check --definition <supplied-path>`
once. This is an offline read-only check: do not fetch a fresh definition, edit
the file, or send Update Definition. Report the checker result and its findings.

### Repair a saved grid (authoring)

When the user asks to fix what `check` reports on a saved Plan, Get Definition and
run `python3 <skill>/scripts/plan_planning.py repair --definition def.json [--sheet <name>] --out body.json`.
It only fills missing `globalStyles` defaults (the editor's values) and rewrites
stale saved names of a model field (`tableName`/`columnName`, dimension labels,
leaf-key descriptors, filter cards and filter arrays) to match its id; hierarchy
ids `[T[H]]~||~T[C]` name `T`/`C`. It keeps renames, ids, values, rules and
columns, and reports invalid values it will not replace. No body means nothing to
repair. Echo the change list, one Update Definition, readback and `check`
(verified on a probe Plan, Dec 2026: the repaired grid loaded normally).

The spec, `grid.json`:

```json
{ "sheet": "Planning 1",
  "rows":    [ { "table": "Product", "column": "Category" },
               { "table": "Product", "column": "Subcategory" } ],
  "columns": [ { "table": "Date", "column": "Year" } ],
  "values":  [ { "table": "Sales Measures", "measure": "Total Sales Amount" },
               { "table": "Sales", "column": "Order Quantity" } ] }
```

Give exactly one of `sheet` (the name or id of an existing empty Planning sheet)
or `newSheet` (a new sheet's name, or `true` for the lowest free `Planning N`).
Each field takes `table` and exactly one of `column` or `measure`; a numeric
column in `values` may say `"aggregation": "sum"` (the default and the only one
supported).

## Fill a grid

When creating a new Plan for a grid, bind the known semantic model in the Create
Plan definition (`plan_chart.py create --definition ...`). Then read that bound
definition once, build the grid, and send one Update Definition. Do not create
the Plan unbound and bind it in a separate update before adding the grid.
A new app also gets its application defaults (Home, a dashboard per grid with
a Page Navigator, Arial): see the Connected delivery reference.

1. **Resolve the Plan.** Find the workspace and Plan by name or id; echo the
   Plan `displayName` and `id`.
2. **Get the definition, once,** in a new folder (`cd "$(mktemp -d)"`): `python3 <skill>/scripts/plan_chart.py getdef
   --workspace <id> --plan <id> --out getdef.json`. It reports the bound model and
   the sheets. No model bound: stop and offer to connect one (the semantic-model
   flow). If it exits `3` or is stopped, rerun it with `--operation <id>`, never a
   new request.
3. **Read the model's fields.** `python3 <skill>/scripts/plan_chart.py fields
   --definition getdef.json --out fields.json --search <text>` (read-only DAX).
   Pick the fields the request names; when a name matches nothing or more than
   one field, ask.
4. **Pick the sheet.** An existing Planning sheet must have an empty grid
   (`getdef` lists it; `add-grid` refuses a grid with fields). If the request asks
   for a new sheet, or the Plan has no Planning sheet, use `newSheet`.
5. **Write the spec and build the body.** `python3 <skill>/scripts/plan_planning.py
   add-grid --definition getdef.json --fields fields.json --spec grid.json --out
   body.json`. Fix any error it prints; never edit `body.json`.
6. **Send it once.** `python3 <skill>/scripts/plan_chart.py update --workspace <id>
   --plan <id> --body body.json`. On exit `3`, rerun with `--operation <id>`.
7. **Read back** (next section) and report the sheet and the fields per bucket.

## Assign the fields

| Bucket | Takes | Saved as |
|---|---|---|
| `rows` (at least one) | Text, number or boolean columns | `columnType: "Column"`, `dataRoleType: "Grouping"`, a `rowDimensions` entry |
| `columns` (optional) | The same, e.g. `Region` or a date table's `Year` column; `"calendar"` for a Forecast's Year > Quarter > Month (forecast.md) | `columnType: "Column"`, a `columnDimensions` entry |
| `values` (at least one) | Model measures, or numeric columns summed | `dataRoleType: "Measure"`, a `manage_measures` entry, a `Native` record |

- **A measure goes only in values.** It is never re-aggregated: no
  `aggregation`.
- **A numeric column in values is summed** and shown as `Sum of <column>`, as
  the editor does. Averages, counts and other aggregations are not supported:
  use a model measure instead.
- **A text column cannot be a value.** Put it in rows or columns.
- **A date column (`DateTime`) goes in rows or columns only as a level of its
  date hierarchy:** `{"table": "Date", "column": "Date", "level": "Year",
  "localTable": "LocalDateTable_<guid>"}` (levels Year, Quarter, Month, Day).
  This is the field the editor ticks under Date > Date; a plain hidden
  `Date[Year]` column is not shown there. Leave out `localTable`: the scripts
  take it from the `fields` catalog (`dateHierarchies`, read from the model's
  relationships). Give it only when `fields` could not read relationships. Grids, From Sheets
  columns and linked charts built on these levels rendered without an editor
  save (observed December 2026). Plain Year/Quarter columns (even hidden ones)
  rendered through the same chain too, so levels are optional; what broke
  readers was a Year period filter on them (see connected-planning.md).
- **Keep the model's names.** Labels and renames are not supported; the grid
  shows the field name (or `Sum of <column>`).
- **Order follows the spec** within each bucket: the first row field is the
  outer level.

## Verify with a readback

Run `getdef` again (once, to `readback.json`), then `python3
<skill>/scripts/plan_planning.py check --definition readback.json`. Confirm:

- the sheet exists with one `PLANNING` visual;
- its `pivotAssignments` list the requested fields in the requested buckets, in
  order;
- `check` prints `ok`, so the ids, `manage_measures` and `dataInput.json` agree.

Report the sheet and the fields per bucket. Say the grid fills with model data
when the sheet opens; do not quote values.

## Errors and troubleshooting

| Symptom | Fix |
|---|---|
| `is not in model ...; did you mean` | Use the suggested name, or ask which field was meant |
| `is a measure; a measure goes in 'values'` | Move it to values, or use a column in rows; for values down the rows, use measures in rows (Planning layout) |
| `must be numeric` | Use a model measure for that value, or move the column to rows or columns |
| `only 'sum' is supported` | Use a model measure that does the other aggregation |
| `is a date column` | Use a plain column of a date table, or say the model has none |
| `the grid already has fields` | Changing a grid is not supported; offer a new Planning sheet |
| `matched 0 sheets` / `is REPORTING` | Name an existing Planning sheet, or use `newSheet` |
| `labels and renames are not supported` | Drop the label; the grid shows the model's name |
| `the Plan has no semantic model bound` | Offer to connect a model first |
| `update` exit `3` or interrupted | Rerun with `--operation <id>`; never send the update again |
| `the body was built from Plan ..., not Plan ...` | The body came from another Plan's `getdef.json` (a shared folder). Nothing was sent: run `getdef` for this Plan in a new folder and rebuild |
| Readback has no `pivotAssignments` on the visual | The write did not persist; report it, do not claim success |
| `check` reports a problem on the readback | Report it as is; do not patch the grid by hand |

## Must / Prefer / Avoid

### Must

- **Build the body only with `plan_planning.py add-grid`** and check every field
  against `fields.json`.
- **Send every part Get Definition returned**, unchanged, plus the grid's parts.
- **Fill only an empty grid**, or a new Planning sheet.
- **Read back and run `check`** before reporting success.

### Prefer

- **Put the business dimensions in rows** (outer to inner) and time in columns.
- **Model measures for values** when the model has one for that figure.
- **The existing empty Planning sheet** when the request does not ask for a new
  one; a new sheet named `Planning N` otherwise.

### Avoid

- **Hand-written `properties.json`, `visualState`, ids or `dataInput.json`.**
- **Labels** or a change to a grid that has fields: say they are not supported
  yet and stop. Columns (`add-column`) are a separate step.
- **Sending `sheet.json` or `commentSettings.json`.** The service drops them.
- **Quoting grid values.** This flow writes the layout, not data.

## Examples

### Example 1: fill the empty Planning sheet

**Prompt:** "In `Budget 2027` (Finance), put Category and Subcategory in rows,
Year in columns, and Total Sales Amount and Order Quantity as values on
`Planning 1`."

**Flow:** resolve the Plan; `getdef` (model bound, `Planning 1` empty);
`fields --search` to resolve the five fields; spec with `"sheet": "Planning 1"`;
`add-grid`; one `update`; readback and `check`. Report: rows
`Product[Category]`, `Product[Subcategory]`; columns `Date[Year]`; values `Total
Sales Amount`, `Sum of Order Quantity`.

### Example 2: a new Planning sheet

**Prompt:** "Add a planning sheet to `Budget 2027` with Segment in rows and
Profit and Cost as values."

**Flow:** as above with `"newSheet": true`; the Plan already has `Planning 1`,
so the new sheet is `Planning 2`. No columns. `Profit` is a numeric column, so it
shows as `Sum of Profit`; `Cost` is a measure.

### Example 3: refuse a measure in rows

**Prompt:** "Put Total Sales Amount in the rows of `Planning 1`."

**Flow:** `fields` shows it is a measure. Do not put it in rows. Say a measure
is a value; if the user wants the values listed down the rows, fill the grid
with it in values, then show measures in rows (Planning layout in the SKILL.md
index). Otherwise ask which column should be in rows.

### Example 4: out of scope

**Prompt:** "Add a Budget input column to `Planning 1` and copy it into my
warehouse."

**Flow:** add the Budget input column (Planning columns in the SKILL.md index).
Copying inputs into a warehouse is not supported: say so; never create a
connection or table.
