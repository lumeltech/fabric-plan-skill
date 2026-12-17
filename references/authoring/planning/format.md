<!-- plan-cli mode reference, loaded from SKILL.md: a Planning grid's totals, conditional formatting rules, column expansion, filter cards, keys, Context, header and icons. -->

> **PRE-MUTATION REQUIREMENTS GATE (mandatory)**
> Before the write, the request must name the workspace, the Plan, the Planning
> sheet whose grid has fields (or is filled in the same request) and what to
> set. Totals: which total and its position, or off. A rule: the column to
> colour, the condition (operator, number, tested column if different) and the
> colour; a rule change: which rule and the new values. A leaf key or `keys`:
> the leaf, the ancestors left out, and each key column **the user names**
> (never guess). A Context: a text field off the grid's rows and columns, and
> one member. A header: the height. If any is missing or ambiguous ("highlight
> the bad numbers", "make variance red", "key Sub Region by its ID" with no
> column), ask one clarifying question and stop before any write. A request
> that names them IS the confirmation: echo the Plan `displayName` + `id`, the
> sheet and each change, then make the single write.

# plan-cli Planning format -- totals, conditional formatting and presentation of a grid

> **Scope**: sets a Planning grid's row and column **totals** (grand, subtotal
> or off) and freezing; **appends conditional formatting rules** (text or
> background colour, bold, italic, up/down/flag icon when a model value column
> meets one numeric condition) and **changes, moves, deletes or re-syncs**
> existing ones; adds **column styles**. It also **expands every column level**,
> adds **measure filter cards** at All, sets a **leaf key** ("In key"), row ID
> **keys** or a storage **Context**, the **header height** and the **hierarchy
> icon** style. It never changes an existing Context, never re-keys a grid with
> key settings, never collapses levels or removes cards, never sets data bars,
> colour scales or icon sets, never formats Intelligence charts or tables, and
> never changes values or the model. Views, measures in rows, measure groups
> and total methods: Planning views and layout; `columns`, header text, fitted
> height, scaling, fonts and sizes: Planning display (SKILL.md index).
>
> **Status**: totals, new rules, expansion and cards rendered on a probe Plan;
> a Context filtered the values; leaf key and icons saved (render not
> distinguishable); a 30 px header fit one line.
>
> **Permissions**: read/write on the Plan and `Item.ReadWrite.All`; the
> existing `az` sign-in (if a token call fails, ask the user to sign in).

## Contents

- [Where totals and rules live](#where-totals-and-rules-live)
- [Presentation keys](#presentation-keys)
- [Keys for several row fields](#keys-for-several-row-fields)
- [Storage Context](#storage-context)
- [The flow](#the-flow)
- [The format spec](#the-format-spec)
- [Change, move, delete or repair rules](#change-move-delete-or-repair-rules)
- [Verify with a readback](#verify-with-a-readback)
- [Errors and troubleshooting](#errors-and-troubleshooting)
- [Must / Prefer / Avoid](#must--prefer--avoid)
- [Examples](#examples)

---

## Where totals and rules live

Both sit in the grid visual's `properties.json`, under `visualState`:

- **`totals_config`**: `row_grand_total` `Top`/`Bottom`; `row_sub_total`
  `Top`/`Bottom`/`Split`; `column_grand_total`, `column_sub_total` `Left`/`Right`;
  off is JSON `null`, never `false`; `freeze_total` `true`/`false`.
- **Conditional formatting rules** are one list kept twice, in the same order:
  `cfProps.rules` and `jet_cfProps.rules`. A rule's id is its `name`, its label
  `displayName`; its order is its list position. It names the column it colours
  (`highlightedMeasure`) and the column it tests (`basedOn`) by the plain
  `manage_measures` id (not `M_<id>`), plus an operator, a number, colours and
  an optional icon; `ruleFor`/`columnRuleFor` (rows, columns) are `parent`,
  `child` or `both`.

`scripts/plan_planning.py format` builds both from the column headers you give;
never write these keys by hand.

> **Observed, not documented (Dec 2026).** A `totals_config` and a rule came
> back exactly as sent; the editor showed the totals and the rule's icon.
> Frozen totals weren't confirmed. The
> [Plan definition](https://learn.microsoft.com/rest/api/fabric/articles/item-management/definitions/plan-definition)
> reference doesn't describe these keys.

## Presentation keys

All in the grid visual's `properties.json`, built by `format` (never by hand):

- **`expandColumns`** writes `visualState.columnExpandCollapse` and
  `tableState.columnHierarchyLevel`, one `Expanded` entry per
  `columnDimensions[].id` of this grid. Other `tableState` keys are kept.
- **`measureCards`** appends a NUMERIC `superFilterAssignments` card at All (no
  filter, null bounds, the grid's row and column fields) per model measure in
  Values without one. Summed columns, inputs and formulas get none (not
  verified); existing cards are kept.
- **`leafKey`** writes `visualState.dimension_id_mapping`: the leaf gets
  `{"ID": "<Table>[<key>]"}`, each ancestor `{"Skip": {}}`, and `pivot` a lookup
  descriptor per grid field plus the key (a leaf-table column not in the grid).
  Different saved key settings are refused (re-keying moves typed values).
  `check` doesn't prove the key is unique; ask the user.
- **`header`** sets one height in all four header places (Planning display
  lists them). `{"height": n}` doesn't measure the text: a height shorter than
  the text clips it, a taller one leaves a gap; `{"fit": true}` measures it.
- **`icons`** sets `tableState.expandCollapseIcon` and
  `columnExpandCollapseIcon` (rows and columns) to `gmate`.

> **Observed, not documented (Dec 2026).** Each key came back as sent; Years
> opened to Quarters, the card read "is (All)", one line fit at 30 px.

## Keys for several row fields

Typed values are stored by the row's key. For key columns the user names on
several row fields (Market by MarketID, SKU by ProductID), use `keys`:

```json
{ "sheet": "Sales Estimate",
  "keys": { "Market": "MarketID", "SKU": "EvalRetail[ProductID]" } }
```

Each entry: a row field and a column of its own table not on the grid.
`"skip": ["Field"]` leaves row fields out of the key (each needs a keyed field
of its table below it). `leafKey` is `keys` with one field plus `skip`; give
one. Written: `dimension_id_mapping` `ID`/`Skip` entries and a descriptor per
grid field and key column.

> **Saved and shown in the editor (2026-12-09)**: Dimension ID Mapping showed
> Market and SKU as "ID Column". A row field left out of `keys` stays in the
> key by its label; only `skip` drops it.

- Wrong: `leafKey` with `ancestors` `["Market"]` when one SKU sells in several
  markets (its entries collide). Right: `keys` for Market and SKU.

## Storage Context

A **Context** is a field off the grid's rows and columns (Scenario, Version)
with one member. It filters the grid and is part of where typed inputs are
stored, unlike a page filter. `context` writes:

- one `superFilterAssignments` entry: `isContextDimension` true, the field in
  bucket `Category`, `singleSelect` true, one `VALUES` filter on the member;
- an identical copy in `visualState.embeddedSuperFilter.superFilterAssignments`;
- `visualState.filterContextSettings` with `filterContextStatus`,
  `isCommentFilterContext` and `isNoteFilterContext` true.

Only a text column of the bound model, off the rows and columns, with one
member, on a grid with no Context. Every input and Forecast column must be
bound to the filter context (`add-column` binds them). Confirm the member with
the user (not checked against data). Changing or removing a Context would move
which saved inputs show, so it isn't supported.

> **Observed, not documented (Dec 2026).** A Category = Beverages Context saved
> exactly and the totals dropped to Beverages. Several Contexts and number or
> date fields were not tried.

## The flow

1. **Resolve the Plan.** Echo the Plan `displayName` and `id`.
2. **Get the definition, once,** in a new folder: `python3 <skill>/scripts/plan_chart.py
   getdef --workspace <id> --plan <id> --out getdef.json`. On exit `3`, rerun with
   `--operation <id>`.
3. **Grid has no fields, or the rule needs a new column?** Build them first
   (`plan_planning.py add-grid`, `add-column`) and pass the last body as
   `--definition` instead of `getdef.json`, for one update.
4. **Build:** `python3 <skill>/scripts/plan_planning.py format --definition getdef.json
   --spec format.json --out body.json`. `leafKey`, `keys` and `context` need
   `--fields fields.json` (`plan_chart.py fields`). Fix any error. Never edit `body.json`.
5. **Confirm and send once:** echo each totals change and each rule (new or changed), then
   `python3 <skill>/scripts/plan_chart.py update --workspace <id> --plan <id> --body
   body.json`. On exit `3`, rerun with `--operation <id>`.
6. **Read back** (below).

## The format spec

```json
{ "sheet": "Planning 1",
  "totals": { "row_grand_total": "Bottom", "row_sub_total": "Top",
              "column_grand_total": "Right", "column_sub_total": null,
              "freeze_total": true },
  "rules": [
    { "name": "Low actuals", "column": "Actuals", "operator": "<",
      "value": 0, "color": "#A60000", "icon": "down", "bold": true } ],
  "columnStyles": [ { "column": "Actuals grown", "bold": true, "color": "#1F4E79" } ] }
```

Give any of `totals`, `rules`, `columnStyles`, `expandColumns`, `measureCards`, `leafKey`,
`context`, `header` and `icons`:

```json
{ "sheet": "Planning 2", "expandColumns": true, "measureCards": true,
  "leafKey": { "ancestors": ["Region"], "leaf": "Sub Region", "key": "ID" },
  "context": { "table": "Scenario", "column": "Name", "values": ["Base"] },
  "header": { "height": 30 }, "icons": "gmate" }
```

| Key | Takes |
|---|---|
| `totals.<position key>` | A value above, or `null` (off). Only the keys given change |
| `totals.freeze_total` | `true` or `false` |
| `rules[].name` | The label in the editor's rule list; unique on the grid |
| `rules[].column` | Header of the column to colour: a model **value** column. Rules on input or formula columns saved but never showed, so they are refused; offer a column style |
| `rules[].test` | Optional: header of the model value column tested. Defaults to `column` |
| `rules[].operator`, `rules[].value` | `>`, `<`, `>=`, `<=`, `==` or `!=`; a number |
| `rules[].color` | Hex text colour, `#RRGGBB`; the icon gets it too |
| `rules[].background` | Hex cell background (rendered). Give `color`, `background`, `bold` or `italic`; an icon needs `color` |
| `rules[].bold`, `rules[].italic` | Optional `true`. Saved; not seen in the editor yet |
| `columnStyles[]` | Static style for any whole column: `column` plus `bold`, `italic` (`true`/`false`), `color`, `background` (hex). Appended to `formatConfig.measure[<id>]`; rendered |
| `rules[].icon` | Optional: `up`, `down` or `flag`, shown left of the value |
| `rules[].rows`, `rules[].columns` | Optional: `parent`, `child` or `both` (default) |
| `expandColumns` | `true`. Needs at least one column field |
| `measureCards` | `true` |
| `leafKey.leaf`, `leafKey.ancestors` | Row fields (name or `Table[Column]`); ancestors: rows above the leaf, from its table |
| `leafKey.key` | The key column the user named, of the leaf's table |
| `context.table`, `context.column` | A text column of the bound model, not on the grid's rows or columns |
| `context.values` | Exactly one member, as text |
| `header.height` | Pixels, 30 to 400 in steps of 10 (30 fits one line) |
| `icons` | `gmate` |

Rules are appended in the order given, after the grid's existing rules, and
apply to every row and column member in scope.

## Change, move, delete or repair rules

`python3 <skill>/scripts/plan_grid_cf.py list --definition getdef.json` prints
each rule's position, id, label and test, and whether both lists agree. Then
`format` with `ruleEdits` and/or `ruleRepair`:

```json
{ "sheet": "Planning 1", "ruleRepair": true,
  "ruleEdits": [
    { "rule": "Low actuals", "set": { "value": -100, "color": "#C00000" } },
    { "rule": 2, "moveTo": 1 },
    { "rule": 3, "delete": true } ] }
```

| Key | Takes |
|---|---|
| `rule` | Position (1 = first), id or label from `list`, resolved before any edit; one entry per rule |
| `set` | `rules[]` keys (`name`, `column`, `test`, `operator`, `value`, `color`, `background`, `bold`, `italic`, `icon`, `rows`, `columns`); `null` removes `color`, `background` or `icon`; others refused. Only one-number-test rules change; any rule can move or go |
| `moveTo` / `delete` | New position (after deletes) / `true`, alone |
| `ruleRepair` | `true`: copies the list that is ahead into the missing, empty or behind one, keeping ids, order and keys. `{"from": "cfProps"}` or `jet_cfProps`: copies that list once the user chose it; reports `dropped`, `replaced` |

Order: `ruleRepair`, `ruleEdits`, new `rules`; both lists get the same result.
Echo the report (rules before, each change, final list), then send once. Lists
that disagree otherwise (each with own rules, order, content) are refused.

- Wrong: a second rule "Low actuals 2" to change a threshold. Right: `ruleEdits` `set`.
- Wrong: `"from"` picked by you when each list has its own rules. Right: show both and ask.

> **Status: built offline from saved shapes; not yet checked in the editor.**
> Which list Manage Rules reads isn't confirmed: after a repair, ask the user
> to open Manage Rules.

## Verify with a readback

Run `getdef` again (once, to `readback.json`), then `python3
<skill>/scripts/plan_planning.py check --definition readback.json`. Confirm:

- `check` prints `ok`: totals are valid, every rule has a target column in
  `manage_measures`, and both rule lists hold the same rules (unique ids, same
  order and content);
- the readback's `totals_config` has the values you set, each new rule is
  listed by name, and each presentation key is as built.

Report each change as saved; never quote cell values or say which cells
turned red.

## Errors and troubleshooting

| Symptom | Fix |
|---|---|
| `the grid has no fields yet` | `add-grid` first; pass its body as `--definition` |
| `is not a column of this grid` | Use a listed header, or `add-column` first |
| `names 2 columns` | Two columns share that header; ask which one is meant |
| `is not a Number column` | Rules here take Number columns only |
| `must be one of ... or null` / `use null to turn a total off` | A listed position, or `null` |
| `'operator' must be one of` | `<>` (between) and blank tests aren't supported; use one comparison |
| `must be a hex colour` | Give `#RRGGBB`, for example `#A60000` |
| `already has a rule named` | Pick another name, or change that rule with `ruleEdits` |
| `two rule stores disagree` / `not in step` | Add `"ruleRepair": true` |
| `can't be reconciled safely` | Send nothing; show both lists (`list`), ask which is right |
| `unknown keys` / `not a single number test` | Fonts, data bars and other styles aren't supported; say so |
| `no column fields, so there is nothing to expand` | The grid has rows only; send nothing |
| `takes only true` | Collapsing levels and removing cards aren't supported |
| `needs --fields` | Run `plan_chart.py fields` and pass `--fields` |
| `not in the grid's rows` / `not above the leaf` / `not in the leaf's table` | Row fields of one table, ancestors above the leaf; ask for a key column of it |
| `already a field of the grid` | The key must be a column that isn't shown; ask for another |
| `is a column field` / `own key column` / `no keyed row field` | `keys`: row fields, one key column each; a `skip` field needs a keyed field below it |
| `would re-key values` | The grid already has key settings; send nothing and report them |
| `already on the grid's rows or columns` | Pick a field off the rows and columns |
| `exactly one member` / `only text columns` / `already has a Context` | One text member, once per grid; ask for one value |
| `steps of 10` / `from 30 to 400` | Pick a height such as 30, 40 or 60 |
| `update` exit `3` | Rerun with `--operation <id>`; never send it again |
| Readback misses a value or rule | It did not save; report it, don't claim success |

## Must / Prefer / Avoid

### Must

- **Build only with `plan_planning.py format`,** one update per request, and run
  `check` on the readback before reporting.
- **Echo** each totals change (from, to), each rule and presentation change
  before the write.
- **Use only the key columns the user names** (`leafKey`, `keys`); ask when they don't.
- **Report from the readback,** not from what you expect the editor to show.

### Prefer

- **All four totals positions** when the grid has no saved totals yet (the shape
  the probe saved); otherwise only the positions the user asked to change.
- **Business direction from the user:** a fall in revenue may be unfavourable
  while a fall in cost is favourable. Ask when the request doesn't say.
- **One update** for a new grid, its columns and its format.
- **A header height that fits the text:** 30 for one line; repeat the header
  warning `format` prints when you report it.

### Avoid

- **A second rule instead of `ruleEdits`.**
- **Fonts, data bars, colour scales, icon sets, between and
  blank tests:** say they aren't supported yet.
- **Hand-edited `totals_config`, `cfProps`, `jet_cfProps`, `tableState`,
  `superFilterAssignments` or `dimension_id_mapping`,** and `M_<id>` in a rule.
- **Guessing a key column** or claiming it is unique without the user's word.
- **A page filter instead of Context,** or Context on a row or column field.

## Examples

### Example 1: totals at the bottom and right

**Prompt:** "On `Planning 1` of Budget 2027, show the row grand total at the
bottom, subtotals on top, the column grand total on the right, no column
subtotals, and freeze totals."
**Flow:** all five `totals` keys (`column_sub_total` `null`); `format`;
echo; one `update`; readback; `check`.

### Example 2: flag an unfavourable variance

**Prompt:** "Colour Actuals dark red with a down arrow when it's below zero on
`Planning 1`."
**Flow:** `getdef`; one rule `column` `Actuals`, `<` `0`, `#A60000`, icon
`down`; `format`; echo; one `update`; readback; `check`. If the column is an
input or formula column (such as a Variance formula), say rules are supported on
model values only and offer a column style.

### Example 3: colour one column by another

**Prompt:** "Make Actuals green when Budget is at least 0" (both model values).
**Flow:** one rule: `column` Actuals, `test` Budget, `>=` `0`, `#107C10`.

### Example 4: ask for the condition

**Prompt:** "Highlight the bad numbers on Planning 1."
**Flow:** send nothing; ask for the column, the condition and the colour.

### Example 5: change a rule, refuse data bars

**Prompt:** "Give Target data bars, and make the Low actuals rule orange."
**Flow:** data bars aren't supported; say so. `list`, then `ruleEdits`
`{"rule": "Low actuals", "set": {"color": "#ED7D31"}}`; echo; one update.

### Example 6: expand columns, cards, icons

**Prompt:** "On Planning 2, open the Year columns down to quarters, show the
Actuals filter card and use the gmate icons."
**Flow:** `getdef`; spec `expandColumns` `true`, `measureCards` `true`, `icons`
`gmate`; `format`; echo; one `update`; readback; `check`.

### Example 7: leaf key, ask for the column

**Prompt:** "Store Planning 2 inputs by Sub Region only, not Region."
**Flow:** no key column named. Send nothing; ask which column of the Sub Region
table uniquely identifies each Sub Region (for example an ID column). Once named,
run `plan_chart.py fields`, then `format --fields` with `leafKey`.

### Example 8: a scenario Context

**Prompt:** "Store Planning 2 inputs for the Base scenario only." / "Add Region
as a Context too." (Region is on the rows)
**Flow:** `plan_chart.py fields`; `format --fields` with `context`
`{"table": "Scenario", "column": "Name", "values": ["Base"]}`; echo the field
and member; one update; readback; `check`. Region is refused: it is already a
row field.
