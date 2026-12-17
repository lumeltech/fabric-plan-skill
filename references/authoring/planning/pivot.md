<!-- Mode reference for the `plan-cli` skill. Loaded on demand from `SKILL.md` when the request adds, changes, hides, removes or lists saved views (pivots) of a Planning grid, or chooses the view a grid opens on. -->

> **PRE-MUTATION REQUIREMENTS GATE (mandatory)**
> Before the write, the request must identify the workspace, the Plan, the
> Planning sheet whose grid has fields, and for each view: its name and the
> grid's row and/or column fields it shows. For the opening view: its name (or
> All). For a change or removal of a saved view: which view, and the user's yes
> after you list it with `pivot read`. If the sheet, a view's name or its fields
> are missing or ambiguous, such as "add a summary view" with no fields, ask one
> clarifying question and stop before any write. A request that names them IS the
> confirmation for a new view: echo the Plan `displayName` + `id`, the sheet and
> each view, then make the single write.

# plan-cli Planning views -- saved pivots of a grid

> **Scope**: adds named **saved views** (pivots) of one Planning grid, such as
> "Region" (Region rows, Year columns) beside the grid's own "All" view; changes,
> hides or removes views; chooses the view the grid **opens on**; and lists the
> views in words. A view shows the same records and inputs grouped differently.
> It never moves a field to the other axis, never adds a field the grid doesn't
> have, never changes columns, inputs, totals or the model, and never grants or
> limits editing (a hidden view is not security).
>
> **Status**: saved state built from documented shapes; not yet saved through
> the API or checked in the editor. Report views as saved after the readback and
> say the editor display was not checked.
>
> **Permissions**: Update Definition needs read/write on the Plan and
> `Item.ReadWrite.All`. No model query is needed. Uses the existing `az`
> sign-in; if a token call fails, ask the user to sign in.

## Contents

- [Where views live](#where-views-live)
- [The flow](#the-flow)
- [The view spec](#the-view-spec)
- [Wrong and right](#wrong-and-right)
- [Verify with a readback](#verify-with-a-readback)
- [Errors and troubleshooting](#errors-and-troubleshooting)
- [Must / Prefer / Avoid](#must--prefer--avoid)
- [Examples](#examples)

---

## Where views live

In the grid visual's `properties.json`, under `visualState`:

- **`pivot.configs`**: one entry per view, `{id, name, row_dimensions,
  col_dimensions, measures, hidden}`. The first is always **All**: its id is the
  XXH3-64 of `default_pivot`, and its axes and measures are `null`.
- An axis is a list of the grid's own dimension ids (`rowDimensions[].id`,
  `columnDimensions[].id`). `null` means the grid's own axis; `[]` means
  nothing on that axis (only its totals).
- `measures` is `null` (every column) or a list of `{id, aggregation_type,
  column_aggregation_type}`. An empty list is never written.
- **`pivot.active_id`**: the view the grid opens on; `null` is All.
- **`pivotExplorer`**: `showPivotExplorer` (the view list planners switch
  with) and `activePivot` (mirrors `active_id`). Other keys are kept.

`scripts/plan_planning.py pivot` builds all of this from field names and
column headers; never write these keys by hand.

## The flow

1. **Resolve the Plan.** `python3 <skill>/scripts/plan_chart.py find
   --workspace-name <name> --plan-name <name>` prints the ids. Echo the Plan
   `displayName` and `id`.
2. **Get the definition, once,** in a new folder: `python3 <skill>/scripts/plan_chart.py
   getdef --workspace <id> --plan <id> --out getdef.json`. On exit `3`, rerun with
   `--operation <id>`.
3. **List what is there:** `python3 <skill>/scripts/plan_planning.py pivot read
   --definition getdef.json --sheet "<sheet>"`. It names each view's rows,
   columns, columns shown, hidden flag and which one opens.
4. **Build:** `python3 <skill>/scripts/plan_planning.py pivot set --definition
   getdef.json --spec views.json --out body.json`. To change only the opening
   view: `pivot select --definition getdef.json --sheet "<sheet>" --view "<name or
   All>" --out body.json`. Fix any error it prints. Never edit `body.json`.
5. **Confirm and send once:** echo each view and the opening view, then
   `python3 <skill>/scripts/plan_chart.py update --workspace <id> --plan <id>
   --body body.json`. On exit `3`, rerun with `--operation <id>`.
6. **Read back** (below).

A grid filled in the same request: run `add-grid` (and `add-column`, `format`)
first and pass the last body as `--definition`, so everything goes in one update.

## The view spec

```json
{ "sheet": "Sales Plan",
  "views": [
    { "name": "Region", "rows": ["Region"], "columns": ["Year"] },
    { "name": "Category totals", "rows": ["Product[Category]"], "columns": [],
      "measures": [ { "column": "Revenue", "aggregation": "Sum" }, "Margin %" ] },
    { "name": "Years only", "columns": ["Year"], "hidden": true } ],
  "active": "Region" }
```

| Key | Takes |
|---|---|
| `sheet` | The Planning sheet whose grid has fields |
| `views[].name` | A new name, unique ignoring case; `All` is reserved |
| `views[].rows` | The grid's **row** fields to show, in order: a column name, its label or `Table[Column]`. `[]` = no row fields; leave out or `null` = the grid's own rows |
| `views[].columns` | The grid's **column** fields, the same way |
| `views[].measures` | Leave out or `null` for every column. Otherwise a non-empty list of column headers, or `{column, aggregation, columnAggregation}` |
| `measures[].aggregation` | `Sum`, `Min`, `Max`, `Average`, `AverageLeaf`, `AverageExclusiveZero`, `StandardDeviation`, `First`, `Last` or `None`. Default: the column's saved row method, else `Sum`. A formula column always uses `Formula` (recomputed, right for ratios) |
| `measures[].columnAggregation` | The same list; default: `aggregation` |
| `views[].hidden` | `true` keeps the view out of the view list; default `false` |
| `active` | The view the grid opens on: a view name, or `All` / `null` |
| `remove` | View names to remove (never All). Removing the opening view opens All |
| `replace` | `true` changes views whose names already exist (after the user's yes); their ids are kept |

A view needs `rows` or `columns` (or both); with neither it would be All.
Each field stays on its own axis. Moving one across (Year into rows) depends on
tenant switches this skill can't read, so it is refused. Text, select, date,
person and checkbox inputs can't be listed in `measures` (their roll-ups need a
tenant switch); leave `measures` out to show every column.

## Wrong and right

- Wrong: rebuild the grid with fewer fields to make a summary. Right: keep the
  grid and add a view with the summary's fields; All keeps the detail.
- Wrong: `"rows": ["Year"]` in a view when Year is a column field. Right: refuse
  and offer a view with Year in `columns`.
- Wrong: `"columns": []` for "a view with only Vendor on the rows". Right:
  leave `columns` out so the grid's own column fields stay; `[]` removes them
  and is only for a user who asks for no column fields (`pivot set` warns).
- Wrong: `"measures": []` to hide every value. Right: leave `measures` out, or
  list the columns to show.
- Wrong: telling the user a hidden view stops people seeing data. Right: say
  hidden only keeps it out of the view list; it is not security.
- Wrong: adding a view with an existing name to "update" it. Right: list it with
  `pivot read`, get the user's yes, then send it with `"replace": true`.

## Verify with a readback

Run `getdef` again (once, to `readback.json`), then `python3
<skill>/scripts/plan_planning.py check --definition readback.json` and
`pivot read --definition readback.json --sheet "<sheet>"`. Confirm:

- `check` prints `ok`: All is there, every view's fields are the grid's, no
  field is on both axes, names and ids are unique, and the opening view exists
  and is not hidden;
- `pivot read` lists each requested view with its fields and the opening view.

Report the views as saved. Say the editor display and switching were not
checked; don't describe what the grouped grid shows.

## Errors and troubleshooting

| Symptom | Fix |
|---|---|
| `is a column field of the grid; a view keeps each field on its own axis` | Moving a field across axes is refused; offer it on its own axis |
| `is not one of the grid's rows fields` | Use a field from the list it prints; a view never adds a field |
| `needs 'rows' or 'columns'` | Give at least one axis |
| `'All' is the grid's own view` | Pick another name |
| `a view with this name exists` | List it, ask, then use `"replace": true` |
| `an empty list is not allowed` | Leave `measures` out, or list columns |
| `is a formula column; a view recomputes it` | Drop the method for that column; it uses `Formula` |
| `roll-ups need a tenant switch` / `Text input` | Leave that column out of `measures` |
| `can't open on a hidden view` | Open on a visible view, or unhide it |
| `anchored inputs` | A grid with anchored inputs opens on All; the view can still be added |
| `have no All view` / `not in the expected shape` | Saved views are unusual; send nothing and report them |
| `dimension ids are not plain numbers` | Views aren't supported on this grid; send nothing |
| `update` exit `3` | Rerun with `--operation <id>`; never send it again |
| Readback lacks a view | It did not save; report it, don't claim success |

## Must / Prefer / Avoid

### Must

- **Build only with `plan_planning.py pivot`,** one update per request, and run
  `check` and `pivot read` on the readback before reporting.
- **List saved views first** (`pivot read`) and get a yes before `replace` or
  `remove`.
- **Keep All.** Every other grid writer keeps saved views; never drop them.

### Prefer

- **Leave `measures` out** unless the user names the columns a view shows.
- **Open on All** unless the user asks for another opening view.

### Avoid

- Moving fields across axes, adding fields the grid doesn't have, or empty
  `measures`.
- Treating a hidden view as access control.
- Writing `pivot`, `pivotExplorer` or ids by hand.

## Examples

### Example 1: add two views

**Prompt:** "Add a Region view and a Product view to the Sales Plan grid; keep All."

**Flow:** `pivot read` shows only All. Spec: views `Region` (`rows`:
`["Region"]`) and `Product` (`rows`: `["Category"]`); no `active`. One update,
readback, `check`. Report both views and All as saved; display not checked.

### Example 2: open on a view

**Prompt:** "Open the Sales Plan grid on the Region view by default."

**Flow:** `pivot select --sheet "Sales Plan" --view Region`. One update and readback.

### Example 3: refuse a cross-axis view

**Prompt:** "Add a view with Year in the rows." (Year is a column field.)

**Flow:** send nothing. Say a view keeps each field on its own axis and offer a
view with Year in `columns`.

### Example 4: out of scope

**Prompt:** "Hide the Region view from the sales team."

**Flow:** say a hidden view only leaves the view list for everyone and is not
security; per-person access isn't set by this skill. Offer to hide it for all.
