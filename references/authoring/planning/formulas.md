<!-- Mode reference for the `plan-cli` skill. Loaded on demand from `SKILL.md` when the request adds a formula that reads a row attribute (Brand of a Product, Country of a Region), an opening and closing balance pair (cash, inventory, receivables, headcount, deferred revenue), a column shown once per row, or repairs the formulas already saved in a Planning grid. -->

> **PRE-MUTATION REQUIREMENTS GATE (mandatory)**
> Before the write, the request must identify the workspace, the Plan and the
> Planning sheet whose grid already has fields, and:
> - **Attribute formula:** the row field that owns the attribute, the model
>   column (`Table[Column]`) and the formula.
> - **Opening/closing pair:** both column names, the seed for the first period
>   and the movements. The grid's Columns must hold a date hierarchy.
> - **Once per row:** the column, as for any input or formula column.
> - **Repair:** the sheet, or "every Planning sheet". Run the dry run first and
>   show the user each change; the write needs their yes to that list.
>
> If any is missing, such as "use the region's country in a formula" with no
> formula, ask one clarifying question and stop before any write. A request that
> names them IS the confirmation for adding columns: echo the Plan `displayName` +
> `id`, the sheet and each column, then make the single write.

# plan-cli Planning formulas: attributes, balances, once-per-row columns, repair

> **Scope**: extends `plan_planning.py add-column` with formulas that read a
> **row attribute**, an **opening and closing balance** pair added in one
> request, and columns shown **once per row** beside the grid; and adds
> `plan_planning.py repair-formulas`, which fixes the formulas already saved in
> a grid. Ordinary input, formula and period columns, ranges and formula syntax
> are in the Planning columns reference (data-input.md); read it first.
>
> **Status** (December 2026): an `Attr_<n>` formula token saved on a probe Plan
> but returned 0 on every row; the saved view this script now adds with it is
> the documented binding, **built from documented shapes; not yet saved through
> the API or checked in the editor**. The opening/closing pair and once-per-row
> columns are built from documented shapes, not yet saved through the API or
> checked in the editor. The `==` rule is the product's formula rule; the repair
> changes only the operator. Report each as such.
>
> **Permissions**: Update Definition needs read/write on the Plan and
> `Item.ReadWrite.All`. Uses the existing `az` sign-in; if a token call fails,
> ask the user to sign in.

## Contents

- [Row attributes in formulas](#row-attributes-in-formulas)
- [Opening and closing balances](#opening-and-closing-balances)
- [Columns shown once per row](#columns-shown-once-per-row)
- [Repair saved formulas](#repair-saved-formulas)
- [Ratios, percent display, names and order](#ratios-percent-display-names-and-order)
- [Text and leaf-only status columns](#text-and-leaf-only-status-columns)
- [Flow](#flow)
- [Errors](#errors)
- [Must / Prefer / Avoid](#must--prefer--avoid)
- [Examples](#examples)

## Row attributes in formulas

An attribute is a model column with one value per member of a row field (its
owner): Country of a Region, Brand of a Product. The grid keeps the row grain;
a formula reads the attribute of each row. Register it in the `add-column`
spec's `attributes` and refer to it as `[attr:<column name>]`. `--fields` (the
output of `plan_chart.py fields`) is required, so the column is checked against
the model.

```json
{"sheet": "Sales Plan",
 "attributes": [{"owner": "Region", "field": "Geo[Country]"}],
 "columns": [{"type": "formula", "name": "Canada flag",
              "formula": "IF([attr:Country] == \"Canada\", 1, 0)"}]}
```

| Key | Meaning |
|---|---|
| `owner` | A row field of the grid, as `Table[Column]` or its name. Attributes of column fields aren't supported |
| `field` | The model column, `Table[Column]`. Not a row or column field of the grid already |
| `[attr:Name]` | In `formula`, `editableWhen` or `onChange`: the registered attribute's column name. Two registrations with the same column name are refused as ambiguous |

What the script saves:

| Part | Saved |
|---|---|
| `properties.attributeColumns.items` and `visualState.attributes.items` (always equal) | `{id: <new UUID>, owner: {table, column}, attribute: {table, column}}`; a saved registration of the same owner and field is reused |
| The formula | `Attr_<n>`, where `n` is XXH3-64 of the UUID text (unsigned decimal) |
| `visualState.pivot.configs` | A saved view "`<Column>` View": `row_dimensions` `[n]` (no `Attr_`), `col_dimensions` the grid's column fields in order, `measures` null. The All view and the view the grid opens on are kept; the view list is shown |

**Attributes alone.** To show attributes beside a row field with no formula
(Brand, Category and Subcategory of SKU), give `attributes` and leave
`columns` out or `[]`. Only the two stores are written (no saved view, no
column). Built from the saved registration shape; an attributes-only body was
not yet saved through the API or checked in the editor.

A text attribute compares with text: `[attr:Country] == "Canada"`. Use the
result as a visible value, a flag for a conditional formatting rule, or an
`editableWhen` condition. At a parent row that mixes members (a Region
subtotal over several countries) the attribute has no single value: test leaf
rows.

## Opening and closing balances

Opening in a period is the previous period's closing; closing is opening plus
the movements. Add both columns in **one** request, opening first. An earlier
column may read a later one only as its previous period, `.RELATIVE(-1)`:

```json
{"sheet": "Cash", "columns": [
  {"type": "formula", "name": "Opening", "formula": "IFNA([Closing].RELATIVE(-1), [Opening seed])"},
  {"type": "formula", "name": "Closing", "formula": "[Opening] + [Receipts] - [Payments]"}]}
```

`IFNA` gives the first period its seed (a model value or input column). The
report marks Opening with `readsPrevious`. `check` flags formulas that read
each other in the same period (a loop). A single column that carries its own
balance, `IFNA([Closing].RELATIVE(-1), 0) + [Actuals]`, is in the Planning
columns reference.

### Roll-forward by domain

The same pair fits any balance that carries from period to period. Each row
is one `add-column` request: seed and movement columns first (model values in
Values, or Number inputs), then Opening, then Closing. Opening is always
`IFNA([<Closing>].RELATIVE(-1), [<seed>])`.

| Balance | Opening / Closing names | Closing formula |
|---|---|---|
| Cash | Opening cash / Closing cash | `[Opening cash] + [Receipts] - [Payments]` |
| Inventory (units) | Opening stock / Closing stock | `[Opening stock] + [Purchases] - [Units sold] - [Write-offs]` |
| Accounts receivable | Opening AR / Closing AR | `[Opening AR] + [Credit sales] - [Collections]` |
| Headcount | Opening HC / Closing HC | `[Opening HC] + [Hires] + [Transfers in] - [Leavers]` |
| Deferred revenue | Opening deferred / Closing deferred | `[Opening deferred] + [Billings] - [Recognized revenue]` |

Inventory as one request:

```json
{"sheet": "Stock Plan", "columns": [
  {"type": "input", "name": "Stock seed", "min": 0},
  {"type": "input", "name": "Purchases", "min": 0},
  {"type": "input", "name": "Units sold", "min": 0},
  {"type": "input", "name": "Write-offs", "min": 0},
  {"type": "formula", "name": "Opening stock", "formula": "IFNA([Closing stock].RELATIVE(-1), [Stock seed])"},
  {"type": "formula", "name": "Closing stock", "formula": "[Opening stock] + [Purchases] - [Units sold] - [Write-offs]"}]}
```

The seed is read only in the first period on the axis. For year totals, run
`format` with `"aggregation": [{"column": "Opening stock", "columnTotals":
"First"}, {"column": "Closing stock", "columnTotals": "Last"}]` (Planning
layout), or hide the Year subtotal columns. Each of the five built and passed
`check` offline; none was saved through the API or checked in the editor. A
headcount or stock balance that must not go below zero has no floor here:
`MAX` is not verified, so say so rather than promise one.

## Columns shown once per row

`"once": true` on a formula, Number input, text or long text input shows the
column once per row at the end of the grid, not under every period. The record's
`measure_type` is wrapped in `VisualColumn`, its column total is `None`, and a
formula gets `boundToFilterContext` 20.

| Want | Use |
|---|---|
| One comment per row for the whole plan | long text input with `"once": true` |
| A comment per quarter (repeats under each quarter) | long text input without `once` on a Year > Quarter grid |
| A quarterly comment beside a monthly grid | a separate Year > Quarter review sheet (Planning forecast reference, Example 6) |
| A year-to-date figure as of a date, once per row | as-of formula (Planning forecast reference) with `"once": true` |

Select, date, person, checkbox, Forecast and From Sheets columns don't take
`once`; a once-per-row input can't be anchored or take input rules.

## Repair saved formulas

A comparison written with a single `=` (older editor-made formulas) is not a
comparison in Planning formulas. `repair-formulas` rewrites each comparing `=`
as `==` in every formula a column holds (formula, editable-when, on-change,
Forecast open and closed period, Forecast edit), and keeps `var x = ...`
declarations, `==`, `!=`, `<=`, `>=`, quoted text, `[labels]` and comments as
they are. It also adds the missing saved view of each row attribute a formula
reads (see Row attributes). Nothing else changes; other parts are sent as
returned.

```bash
python3 <skill>/scripts/plan_planning.py repair-formulas --definition getdef.json [--sheet "Sales Plan"]
python3 <skill>/scripts/plan_planning.py repair-formulas --definition getdef.json [--sheet "Sales Plan"] --out body.json
```

Without `--out` it is a dry run: it prints each change (`sheet`, `column`,
`what`, `before`, `after`, `offsets`) and writes nothing. Show that list and
**end your turn**. Only when the user then replies yes, run it again with
`--out` and send `body.json`. The request itself ("fix them", "repair the
formulas") is never that yes: the user has not seen the list yet. No changes: no
body, nothing to send.

## Ratios, percent display, names and order

A ratio that must be blank when an input is missing or the divisor is zero
(saved and shown in the editor 2026-12-09: decimals such as -0.48, blank where
there is no estimate):

```json
{"type": "formula", "name": "Variance %", "formula": "IF(OR(ISBLANK([Estimate]), ISBLANK([Forecast]), [Forecast] == 0), BLANK, ([Estimate] - [Forecast]) / ABS([Forecast]))"}
```

- **Percent display, names, hiding and order:** use `plan_planning.py format`
  with `columns` (Planning display): `percent` shows the fraction as 12.5%,
  `rename` changes a header (a model value's too; saved formulas keep working
  because they use `M_<id>`), `hide` hides a helper column such as the actuals
  a Forecast reads, and `order` moves columns. `add-column` still appends new
  columns after the Values and takes no `format` key. Saved and shown in the
  editor 2026-12-09 (-48.6% with one decimal). Don't multiply by 100 for a
  percent.

## Text and leaf-only status columns

A formula that returns labels ("Understaffed", "Covered") needs `"returns":
"text"`: typed as a number it showed `#VALUE!` in every cell, typed as text it
showed its labels (editor 2026-12-10). `add-column` adds a `note` when an `IF`
branch is a text literal and `returns` is missing.

A status meant only for the lowest rows ("status at ward level only") must
stay blank on parent and total rows while those rows keep their other values.
Don't switch subtotals off for it: `totals` null removes the whole parent row,
hours included. A text formula ignores the `None` total method (it recomputes on
the parent row), so test the row's level with `ROW.LEVEL`: the grand total row
(All) is 1, the first row field 2, the next 3. Put the text branch first;
an `IF` whose first result is `""` or `BLANK` blanked every cell:

```json
{"type": "formula", "name": "Coverage Status", "returns": "text", "formula": "IF(ROW.LEVEL > 2, IF([Gap] > 0, \"Understaffed\", \"Covered\"), \"\")"}
```

On a Hospital > Ward grid with All shown, `> 2` keeps Ward rows only. Shown in
the editor 2026-12-10 on a one-level grid (`> 1`: All blank, every market
labelled, other All totals kept). A number formula can use `None` row totals
instead (Planning layout).

## Flow

1. In a new folder, `python3 <skill>/scripts/plan_chart.py getdef --workspace W --plan P --out getdef.json`, once.
2. Columns: `python3 <skill>/scripts/plan_planning.py add-column --definition getdef.json --spec columns.json [--fields fields.json] --out body.json`.
   Repair: the dry run, the user's yes, then the `--out` run.
3. Echo the Plan, sheet and each column or change, then one
   `python3 <skill>/scripts/plan_chart.py update --workspace W --plan P --body body.json`
   (it waits on a 202; never resend; on exit `3`, rerun with `--operation <id>`).
4. `getdef` again to `readback.json`; `python3 <skill>/scripts/plan_planning.py check --definition readback.json`.
   Report each column with the status line above; don't quote values.

## Errors

| Message | Fix |
|---|---|
| `'attributes' needs --fields` | Run `plan_chart.py fields` and pass `--fields` |
| `is not a row field of the grid` | The owner must be a row field; attributes of column fields aren't supported |
| `is already on the grid's rows` / `columns` | A field is a grid field or an attribute, not both |
| `[attr:X] is not a registered attribute` | Add `attributes` with its owner and `Table[Column]` in the same spec |
| `names 2 registered attributes` | Two attributes share a column name; this isn't supported |
| `is added later in this request` | Read the later column as `[Name].RELATIVE(-1)`, or list it first |
| `formulas read each other in the same period` (`check`) | One of them must read the other's previous period |
| `no saved view has it in row_dimensions` (`check`) | Run `repair-formulas` (dry run, yes, `--out`) |
| `unknown keys ['format'] for a formula column` | Percent display of a formula isn't supported yet; it shows the fraction |
| `'once' must be true or false` / unknown key `once` | `once` takes a boolean, on formula, Number, text or long text columns |

## Must / Prefer / Avoid

### Must

- Run `repair-formulas` without `--out` first, show the list and end the turn; write only after
  the user's next reply says yes. "Fix them" in the request is not the yes.
- Add an opening/closing pair in one request, opening first.

### Prefer

- Leaf-level attribute tests; a parent row can mix attribute values.
- One `add-column` request for the attributes and every formula that reads them.

### Avoid

- Wrong: `"formula": "IF([Country] == \"Canada\", 1, 0)"` with Country not in the grid.
  Right: register `{"owner": "Region", "field": "Geo[Country]"}` and use `[attr:Country]`.
- Wrong: `"formula": "[Closing] + 0"` in Opening.
  Right: `"formula": "IFNA([Closing].RELATIVE(-1), [Opening seed])"`.
- Wrong: dry run, then "Proceeding to apply" and `--out` in the same turn.
  Right: show the dry-run list, ask "Apply these changes?", and stop.
- Wrong: editing `=` to `==` by hand in `body.json` or across a whole export.
  Right: `repair-formulas`, which touches only Planning formula text.
- Claiming an attribute formula, once-per-row column or balance pair works in the
  editor: they are built from documented shapes until checked there.

## Examples

### Example 1: attribute flag

**User**: "On Sales Plan, flag rows whose region's country is Canada."
**Agent**: `add-column` with `attributes` `[{"owner": "Region", "field": "Geo[Country]"}]` and
a formula `IF([attr:Country] == "Canada", 1, 0)`, `--fields`; echo; one update;
readback and `check`; report the status line.

### Example 2: cash balance

**User**: "Add Opening and Closing cash: opening is last quarter's closing, starting from Opening seed; closing is opening plus Receipts minus Payments."
**Agent**: one `add-column` with Opening then Closing as above; echo; one update; readback and `check`.

### Example 3: fix old formulas

**User**: "The formulas on Budget use = for comparisons; fix them."
**Agent**: `repair-formulas --sheet Budget` without `--out`; shows each before and after;
on the user's yes, reruns with `--out`; one update; readback and `check`.

### Example 4: a note per row

**User**: "Add one Commentary note per row on Sales Plan, not one per quarter."
**Agent**: long text input with `"once": true`; echo; one update; readback; reports it as not yet checked in the editor.

### Example 5: ask first

**User**: "Use the product brand in a formula on Sales Plan."
**Agent**: no formula given; asks what the formula should compute; no write.
