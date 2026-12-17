<!-- Mode reference for the `plan-cli` skill. Loaded on demand from `SKILL.md` when the request shows a Planning grid's measures down the rows, groups its columns under header columns (Revenue and Cost under Margin), or sets how a column's totals are computed (sum, average, last, min, max, a ratio recomputed at the totals). -->

> **PRE-MUTATION REQUIREMENTS GATE (mandatory)**
> Before the write, the request must identify the workspace, the Plan, the
> Planning sheet whose grid has fields, and: for measures in rows, that they go
> down the rows (or back across); for groups, each group's **header column** and
> the columns under it; for a total method, the column and the method per axis
> (row totals, column totals or both). If any of these is missing or ambiguous,
> such as "group the costs" with no header column, or "fix the totals" with no
> method, ask one clarifying question and stop before any write. Replacing saved
> groups needs the user's yes after you list them. A request that names them IS
> the confirmation: echo the Plan `displayName` + `id`, the sheet and each change,
> then make the single write.

# plan-cli Planning layout -- measures in rows, measure groups and total methods

> **Scope**: shows a Planning grid's columns (its measures: model values, inputs,
> formulas) **down the rows** instead of across; **groups** columns under a
> header column, expandable in the grid (Revenue and Cost under Margin); and sets
> each column's **total method**: how its parent rows, parent columns and grand
> totals are computed (Sum, Average, Last for a closing balance, a ratio
> recomputed from its parts). Where totals sit (Top, Bottom, Left, Right, off) is
> set with `format` `totals` (Planning format in the SKILL.md index). It never
> changes a formula, an input's values or the model, never creates folder
> groups, never sets a weighted average, and never sets other layouts (Table,
> Outline, Tree).
>
> **Status**: saved state built from documented shapes; not yet saved through
> the API or checked in the editor. Report changes as saved after the readback
> and say the editor display was not checked.
>
> **Permissions**: Update Definition needs read/write on the Plan and
> `Item.ReadWrite.All`. Uses the existing `az` sign-in; if a token call fails,
> ask the user to sign in.

## Contents

- [Where these settings live](#where-these-settings-live)
- [Totals that stay right (non-additive)](#totals-that-stay-right-non-additive)
- [The flow](#the-flow)
- [The spec](#the-spec)
- [Wrong and right](#wrong-and-right)
- [Verify with a readback](#verify-with-a-readback)
- [Errors and troubleshooting](#errors-and-troubleshooting)
- [Must / Prefer / Avoid](#must--prefer--avoid)
- [Examples](#examples)

---

## Where these settings live

All in the grid visual's `properties.json`, under `visualState`:

- **`layout`**: `{"layout_type": "Hierarchy", "measure_layout": "Rows"}` shows
  the columns down the rows; `measure_layout: null` is the default (across).
  Only the default Hierarchy layout is changed here.
- **`measure_tree`**: every visible column once, in display order, each with a
  `level` (0 at the top) and `meta`. A column directly followed by deeper
  columns is a **group header**. `measure_tree_node_expand_state.expanded` opens
  each header by default. `manage_measures` is put in the same order. Groups
  show with measures in rows, so building them sets `layout` too.
- **`aggregation_config.measure_aggregation[<column id>]`**: `{"row": <method>,
  "column": <method>}`. `row` computes parent rows and the row grand total;
  `column` computes parent columns (a Year from its Quarters) and the column
  grand total.
- **`measureModelConfig`**, if the grid has one, is kept exactly as saved.

`scripts/plan_planning.py format` builds these from column headers; never write
them by hand. Every other writer keeps them.

## Totals that stay right (non-additive)

| Column holds | Method | Why |
|---|---|---|
| Amounts, units, hires (flows) | `Sum` | Children add up |
| A rate or ratio from other columns (margin %, price) | A **formula** column: `Formula` | Recomputed from the summed parts: revenue 100 and 50 with profit 30 and 10 give 40 / 150 = 26.7%, not 50% or 25% |
| A closing balance, headcount at period end | `Last` on `columnTotals`, `Sum` on `rowTotals` | A year shows its last quarter's balance |
| An opening balance | `First` on `columnTotals` | |
| A typed rate that should average | `AverageLeaf` (or `Average`, `AverageExclusiveZero`) | Choose the denominator on purpose |
| A cap or floor | `Max` / `Min` | |
| No total wanted | `None` | Leaves the total cell empty |

Formula columns get `Formula` when they are added: the totals recompute the
formula, right for ratios and margins. When each line's result should be
added up instead, such as overtime `IF([Hours] > [Capacity], [Hours] -
[Capacity], 0)` where a Plant total must not net one line's spare hours against
another's overtime, set `Sum` on that formula column (`rowTotals` and
`columnTotals`) in the same request. Shown in the editor 2026-12-10: the All row
summed the lines' overtime instead of recomputing to 0. For a ratio that is a typed input or a summed model value, add a
formula column for it instead (Planning columns in the SKILL.md index). A model
measure in a grid with no other columns is computed by the model at every level;
the first added column registers Sum for it, as the editor does.

**Blank on parent rows only.** For a value meant only for the lowest rows, keep
subtotals on and set `None` on that column's `rowTotals`: shown in the editor
2026-12-10, a number formula's All cell was blank while the other columns kept
their totals. Switching subtotals off (`totals` null) removes the whole parent
row instead. A text formula ignores `None`; use `ROW.LEVEL` (formulas.md, text
and leaf-only status columns).

When the user asks for totals with no positions, these are the usual Planning
positions: row grand total `Top`, row subtotal `Top`, column grand total `Left`,
column subtotal `null` (off), `freeze_total: false`. New grids are not given
them automatically.

## The flow

1. **Resolve the Plan** with `python3 <skill>/scripts/plan_chart.py find
   --workspace-name <name> --plan-name <name>`; echo its `displayName` and `id`.
2. **Get the definition, once,** in a new folder: `plan_chart.py getdef
   --workspace <id> --plan <id> --out getdef.json` (exit `3`: rerun with
   `--operation <id>`).
3. **See what is saved:** `python3 <skill>/scripts/plan_planning.py pivot read
   --definition getdef.json --sheet "<sheet>"` lists `measuresIn` and
   `measureGroups`.
4. **Build:** `python3 <skill>/scripts/plan_planning.py format --definition
   getdef.json --spec layout.json --out body.json`. A grid or columns added in
   the same request: build them first and pass that body as `--definition`.
5. **Confirm and send once** with `plan_chart.py update --workspace <id> --plan
   <id> --body body.json` (exit `3`: rerun with `--operation <id>`).
6. **Read back** (below).

## The spec

```json
{ "sheet": "P&L",
  "measureGroups": [
    { "header": "Margin", "columns": ["Revenue", "Cost"] },
    { "header": "Margin %", "columns": ["Discount rate"] } ],
  "aggregation": [
    { "column": "Closing stock", "rowTotals": "Sum", "columnTotals": "Last" },
    { "column": "Discount rate", "rowTotals": "AverageLeaf" } ] }
```

| Key | Takes |
|---|---|
| `measuresIn` | `"rows"` or `"default"` (across the columns). Not with saved groups |
| `measureGroups` | A list of `{header, columns}`, or `{"groups": [...], "replace": true}` to replace saved groups after the user's yes |
| `measureGroups[].header` | A visible column of the grid that heads the group (often its total, as a formula) |
| `measureGroups[].columns` | Visible columns under it, in order; each in one group only. A header may sit in another group (nested) |
| `aggregation[].column` | A Number column header: a model value, a Number input or a formula |
| `aggregation[].rowTotals`, `columnTotals` | `Sum`, `Min`, `Max`, `Average`, `AverageLeaf`, `AverageExclusiveZero`, `StandardDeviation`, `First`, `Last` or `None` (any case). Formulas default to `Formula`. Give one or both; a missing one keeps its saved method (or copies the other for a new entry) |

Columns not in any group stay at the top level in their current order; a group
appears where its header column was. `format` also takes `totals` and its other
keys in the same spec.

## Wrong and right

- Wrong: `"rows": [{"table": "Values", "measure": "Revenue"}]` in `add-grid` to
  get measures down the rows. Right: keep measures in `values`, then
  `"measuresIn": "rows"`.
- Wrong: a group named "Costs" that is not a column. Right: ask for the header
  column, or add a formula column that sums the group and use it as the header.
- Wrong: `Average` on a margin % input to "fix" its total. Right: a formula
  column `([Revenue] - [Cost]) / [Revenue]`, which recomputes at every total.
- Wrong: `Sum` across the year for a closing balance. Right: `columnTotals: "Last"`.
- Wrong: replacing saved groups without asking. Right: list them with `pivot
  read`, ask, then `{"groups": [...], "replace": true}`.

## Verify with a readback

Run `getdef` again (once, to `readback.json`), then `plan_planning.py check
--definition readback.json` and `pivot read --definition readback.json --sheet
"<sheet>"`. Confirm `check` prints `ok` (layout values, a tree with valid levels
over the grid's columns), `measuresIn` and `measureGroups` are as built, and
`aggregation_config` holds each method. Report them as saved; say the editor
display was not checked and don't quote totals.

## Errors and troubleshooting

| Symptom | Fix |
|---|---|
| `uses the Tree layout` (or Table, Outline...) | Only the default layout is changed here; send nothing |
| `measures-in-columns level is not supported` | Use `"rows"` or `"default"` |
| `has measure groups, which show only with measures in rows` | Keep measures in rows, or remove the groups in the editor |
| `is not a column of this grid` | Use a header from the list it prints |
| `A group header that is not a column (a folder)` | Ask for a header column, or add a formula column for it |
| `already in another group` / `already heads a group` / `loop` | Each column in one group; list a header's columns once |
| `already has measure groups` | List them, ask, then send with `"replace": true` |
| `hidden columns` | Group visible columns only |
| `ragged hierarchy` | Groups aren't set on that grid; send nothing |
| `weighted average` / `tenant switch` / `not a total method` | Pick a listed method |
| `the model's own total` | A model value can't be put back to model totals here |
| `shows a column of another grid` | A From Sheets column follows its source; change the source grid |
| `Text input` (or Date, Select...) | Only Number columns have total methods |
| `update` exit `3` | Rerun with `--operation <id>`; never send it again |

## Must / Prefer / Avoid

### Must

- **Build only with `plan_planning.py format`,** one update per request, then
  `check` and `pivot read` on the readback.
- **Echo** each method (from and to) and the groups before the write.
- **Keep ratios as formula columns** so totals recompute.

### Prefer

- **A header column that is the group's total** (Margin over Revenue and Cost).
- **`Last`/`First` only on `columnTotals`** for balances over time.

### Avoid

- Putting a measure in rows or columns of the grid's fields.
- Folder groups, weighted averages, other layouts or `measureModelConfig` edits.
- Claiming the grid looks a certain way; the display was not checked.

## Examples

### Example 1: measures down the rows

**Prompt:** "Show the measures of the Sales Plan grid down the rows."

**Flow:** spec `{"sheet": "Sales Plan", "measuresIn": "rows"}`; one update,
readback, `check`. Report measures in rows as saved; display not checked.

### Example 2: Revenue/Cost/Margin groups

**Prompt:** "Group Revenue and Cost under Margin in the P&L grid."

**Flow:** `pivot read` shows no groups. Spec `measureGroups: [{"header":
"Margin", "columns": ["Revenue", "Cost"]}]` (this also sets measures in rows).
One update and readback.

### Example 3: a closing balance and a margin %

**Prompt:** "Make Closing stock show the last quarter in the year totals, and
make Margin % right at the totals." (Margin % is a formula column.)

**Flow:** `aggregation: [{"column": "Closing stock", "columnTotals": "Last"}]`;
say Margin % is a formula, which already recomputes at every total.

### Example 4: ask for the group header

**Prompt:** "Group my cost lines."

**Flow:** ask which column heads the group (or whether to add a formula column
that adds them up) and which columns go under it; send nothing yet.
