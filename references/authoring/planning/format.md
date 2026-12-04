<!-- Mode reference for the `plan-cli` skill. Loaded on demand from `SKILL.md` when the request sets a Planning grid's totals, adds conditional formatting rules, expands its columns, adds measure filter cards, sets a leaf key or a storage Context, or sets its header height or hierarchy icons. -->

> **PRE-MUTATION REQUIREMENTS GATE (mandatory)**
> Before the write, the request must identify the workspace, the Plan, the
> Planning sheet whose grid already has fields (or the grid you fill in the same
> request), and what to set. For totals: which total (row or column, grand or
> subtotal) and its position, or that it is off. For a rule: the column to colour,
> the condition (operator and number, and the column it tests when that differs)
> and the colour. For a leaf key: the leaf row, the ancestors to leave out, and
> the key column **the user names** (never guess one). For a Context: the text
> field outside the grid's rows and columns, and the one member. For a header: the height.
> If any of these is missing or ambiguous, such as "highlight the bad numbers"
> with no column or threshold, "make variance red" with no condition, or "key
> Sub Region by its ID" with no column named, ask one clarifying question and
> stop before any write. A request that names them IS the confirmation: echo the
> Plan `displayName` + `id`, the sheet and each change, then make the single write.

# plan-cli Planning format -- totals, conditional formatting and presentation of a grid

> **Scope**: sets where a Planning grid shows its row and column **totals**
> (grand totals and subtotals, or off) and whether totals are frozen, and
> **appends conditional formatting rules** that colour a model value column's text
> and/or cell background (bold/italic too), adds **column styles** to any column, with an optional up, down or flag icon, when a column meets one numeric
> condition. It also **expands every column level**, adds **measure filter
> cards** at All, sets a **leaf key** ("In key") or a storage **Context**, and
> sets the **header height** and the **hierarchy icon** style. It never changes
> or deletes an existing rule or Context,
> never re-keys a grid that already has key settings, never collapses levels,
> removes cards or edits header text, never sets fonts, bold, data
> bars, colour scales or icon sets, never formats Intelligence charts or tables,
> and never changes columns, values or the model.
>
> **Status**: totals, rules, column expansion and measure cards are saved and
> rendered on a probe Plan, and a Context filtered the grid's values; the leaf key and icon style are saved (their render
> isn't distinguishable in the editor); a 30 px header fit one line.
>
> **Permissions**: Update Definition needs read/write on the Plan and
> `Item.ReadWrite.All`. No model query is needed. Uses the existing `az`
> sign-in; if a token call fails, ask the user to sign in.

## Contents

- [Where totals and rules live](#where-totals-and-rules-live)
- [Presentation keys](#presentation-keys)
- [Storage Context](#storage-context)
- [The flow](#the-flow)
- [The format spec](#the-format-spec)
- [Verify with a readback](#verify-with-a-readback)
- [Errors and troubleshooting](#errors-and-troubleshooting)
- [Must / Prefer / Avoid](#must--prefer--avoid)
- [Examples](#examples)

---

## Where totals and rules live

Both sit in the grid visual's `properties.json`, under `visualState`:

- **`totals_config`** has five keys. `row_grand_total` is `Top` or `Bottom`;
  `row_sub_total` is `Top`, `Bottom` or `Split`; `column_grand_total` and
  `column_sub_total` are `Left` or `Right`. A total that is off is JSON `null`,
  never `false`. `freeze_total` is `true` or `false`.
- **Conditional formatting rules** are one list kept twice: `cfProps.rules` and
  `jet_cfProps.rules` hold the same rules. A rule names the column it colours
  (`highlightedMeasure`) and the column its condition tests (`basedOn`), each by
  the plain `manage_measures` id (not `M_<id>` as in formulas), plus an
  operator, a number, a text colour and an optional icon. `ruleFor` and
  `columnRuleFor` say which rows and columns it applies to: `parent`, `child`
  or `both`.

`scripts/plan_planning.py format` builds both from the column headers you give;
never write these keys by hand.

> **Observed, not documented (Dec 2026).** On a probe Plan, one Update
> Definition with a `totals_config` and one rule (text colour and a down icon
> on a formula column below 0) came back exactly as sent, in both rule lists,
> with `null` kept for an off total. In the editor's Reading mode a grid on Year
> and Quarter columns showed the grand total row at the bottom, Region subtotals
> on top, Year totals and the Grand Total column on the right, and a green up
> arrow on each cell that met an `Actuals > 0` rule. Frozen totals weren't
> confirmed. The
> [Plan definition](https://learn.microsoft.com/rest/api/fabric/articles/item-management/definitions/plan-definition)
> reference types `visualState` only as an object and doesn't describe these
> keys.

## Presentation keys

All in the grid visual's `properties.json`, built by `format` (never by hand):

- **`expandColumns`** writes `visualState.columnExpandCollapse` and
  `tableState.columnHierarchyLevel`, one `Expanded` entry per
  `columnDimensions[].id` of this grid. Other `tableState` keys are kept.
- **`measureCards`** appends one `superFilterAssignments` card per model measure
  in Values that has none yet: a NUMERIC card at All (no filter, null bounds)
  that carries the grid's row and column fields. Summed model columns, input and
  formula columns get no card (not verified). Existing cards are kept.
- **`leafKey`** writes `visualState.dimension_id_mapping`: the leaf row gets
  `{"ID": "<Table>[<key>]"}`, each ancestor gets `{"Skip": {}}` (left out of the
  key), and `pivot` holds one lookup descriptor per grid field plus the key. The
  key column must be in the leaf's table and not already in the grid. A grid that
  already has different key settings is refused: changing them would re-key
  values users typed. `check` doesn't prove the key is unique; ask the user.
- **`header`** sets `chartCustomTitle.customTitleHeight` and
  `customTitle.containerMeta.height` to the same height. The text isn't measured:
  a height shorter than the text clips the second line, a taller one leaves a gap.
- **`icons`** sets `tableState.expandCollapseIcon` and
  `columnExpandCollapseIcon` (rows and columns) to `gmate`.

> **Observed, not documented (Dec 2026).** On a probe Plan each key came back
> exactly as sent. In Reading mode the Year columns opened to Quarters, the
> Actuals card read "is (All)", and a one-line header fit at 30 px.

## Storage Context

A **Context** is a field outside the grid's rows and columns, such as Scenario
or Version, with one selected member. It filters the grid and is part of where
typed inputs are stored, unlike a page filter. `context` writes:

- one `superFilterAssignments` entry: `isContextDimension` true, the field in
  bucket `Category`, `singleSelect` true, one `VALUES` filter on the member;
- an identical copy in `visualState.embeddedSuperFilter.superFilterAssignments`;
- `visualState.filterContextSettings` with `filterContextStatus`,
  `isCommentFilterContext` and `isNoteFilterContext` true.

Only a text column of the bound model, not on the grid's rows or columns,
with one member is accepted, and only when the grid has no Context yet. Every
input and Forecast column must be bound to the filter context (`add-column`
binds them). The member isn't checked against the data: confirm it with the
user. Changing or removing a Context later would move which saved inputs show,
so it isn't supported.

> **Observed, not documented (Dec 2026).** On a probe Plan a Category =
> Beverages Context saved exactly, with its copy and settings, and the grid's
> totals dropped to Beverages only. Several Contexts and number or date
> fields were not tried.

## The flow

1. **Resolve the Plan.** Echo the Plan `displayName` and `id`.
2. **Get the definition, once,** in a new folder: `python3 <skill>/scripts/plan_chart.py
   getdef --workspace <id> --plan <id> --out getdef.json`. On exit `3`, rerun with
   `--operation <id>`.
3. **Grid has no fields, or the rule needs a new column?** Build those first
   with `plan_planning.py add-grid` and `add-column` (Planning grid and Planning
   columns in the SKILL.md index) and pass the last body as `--definition` to the
   next step instead of `getdef.json`, so everything goes in one update.
4. **Build:** `python3 <skill>/scripts/plan_planning.py format --definition getdef.json
   --spec format.json --out body.json`. For `leafKey`, first list the model's
   fields (`plan_chart.py fields`, as in the Planning grid flow) and add
   `--fields fields.json`; `context` needs it too. Fix any error it prints. Never edit `body.json`.
5. **Confirm and send once:** echo each totals change and each rule, then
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
| `totals.<position key>` | The values listed above, or `null` for off. Only the keys you give change; the grid's other totals keys are kept |
| `totals.freeze_total` | `true` or `false` |
| `rules[].name` | The rule's name in the editor's rule list. Must differ from every rule the grid has |
| `rules[].column` | The header of the column to colour: a model **value** column of the grid. Rules on input or formula columns saved but never showed in the editor, so they are refused; offer a column style |
| `rules[].test` | Optional: the header of the model value column the condition tests. Defaults to `column` |
| `rules[].operator` | `>`, `<`, `>=`, `<=`, `==` or `!=` |
| `rules[].value` | A number |
| `rules[].color` | Hex text colour, `#RRGGBB`. The icon, if any, gets the same colour |
| `rules[].background` | Hex cell background colour. Give `color`, `background`, `bold` or `italic` (an icon needs `color`). Background rendered on a probe Plan |
| `rules[].bold`, `rules[].italic` | Optional `true`. Saved; not seen in the editor yet (the probe column had other rules) |
| `columnStyles[]` | Static style for a whole column, any column: `column` plus any of `bold`, `italic` (`true`/`false`), `color`, `background` (hex). Appended to `formatConfig.measure[<id>]`; rendered on a probe Plan |
| `rules[].icon` | Optional: `up`, `down` or `flag`, shown left of the value |
| `rules[].rows`, `rules[].columns` | Optional: `parent`, `child` or `both` (default) |
| `expandColumns` | `true`. Needs at least one column field |
| `measureCards` | `true` |
| `leafKey.leaf`, `leafKey.ancestors` | Row fields, as a column name or `Table[Column]`. Ancestors: a non-empty list of rows above the leaf, from its table |
| `leafKey.key` | The key column the user named: a column name of the leaf's table, or `Table[Column]` |
| `context.table`, `context.column` | A text column of the bound model, not on the grid's rows or columns |
| `context.values` | Exactly one member, as text |
| `header.height` | Pixels, 30 to 400 in steps of 10 (30 fits one line) |
| `icons` | `gmate` |

Rules are appended in the order given, after the grid's existing rules, and
apply to every row and column member in scope.

## Verify with a readback

Run `getdef` again (once, to `readback.json`), then `python3
<skill>/scripts/plan_planning.py check --definition readback.json`. Confirm:

- `check` prints `ok`: totals values are valid, every rule's columns are in
  `manage_measures`, and both rule lists hold the same rules;
- the readback's `totals_config` has the values you set, each new rule is
  listed by name, and each presentation key is as built.

Report each totals change and each rule as saved. Say the editor shows them when
the sheet opens; don't quote cell values or say which cells turned red.

## Errors and troubleshooting

| Symptom | Fix |
|---|---|
| `the grid has no fields yet` | Fill it with `add-grid` first and pass its body as `--definition` |
| `is not a column of this grid` | Use a header from the list it prints, or add the column first (`add-column`) |
| `names 2 columns` | Two columns share that header; ask which one is meant |
| `is not a Number column` | Rules here take Number columns only |
| `must be one of ... or null` / `use null to turn a total off` | Use a listed position, or `null` for off |
| `'operator' must be one of` | `<>` (between) and blank tests aren't supported; use one comparison |
| `must be a hex colour` | Give `#RRGGBB`, for example `#A60000` |
| `already has a rule named` | Pick another name; existing rules are never changed |
| `two rule stores disagree` | The saved rule lists differ; send nothing and report it |
| `unknown keys ... not supported yet` | Fonts, bold and other styles aren't supported; say so |
| `no column fields, so there is nothing to expand` | The grid has rows only; send nothing |
| `takes only true` | Collapsing levels and removing cards aren't supported |
| `needs --fields` | Run `plan_chart.py fields` and pass `--fields` |
| `is not in the grid's rows` / `not above the leaf` / `not in the leaf's table` | Use row fields of one table, ancestors above the leaf; ask the user for a key column of that table |
| `already a field of the grid` | The key must be a column that isn't shown; ask for another |
| `would re-key values` | The grid already has key settings; send nothing and report them |
| `already on the grid's rows or columns` | Rows and columns already set where inputs are stored; pick another field |
| `exactly one member` / `only text columns` / `already has a Context` | Context is one text member, once per grid; ask for one value |
| `steps of 10` / `from 30 to 400` | Pick a height such as 30, 40 or 60 |
| `update` exit `3` | Rerun with `--operation <id>`; never send it again |
| Readback misses a value or rule | It did not save; report it, don't claim success |

## Must / Prefer / Avoid

### Must

- **Build only with `plan_planning.py format`,** one update per request, and run
  `check` on the readback before reporting.
- **Echo** each totals change (from and to), each rule and each presentation
  change before the write.
- **Use only the key column the user names** for `leafKey`; ask when they don't.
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

- **Changing, reordering or deleting existing rules,** or editing a rule by
  adding a second one with the same name.
- **Fonts, bold, data bars, colour scales, icon sets, between and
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

**Flow:** `getdef`; spec with all five `totals` keys (`column_sub_total`
`null`); `format`; echo each change; one `update`; readback; `check`.

### Example 2: flag an unfavourable variance

**Prompt:** "Colour Actuals dark red with a down arrow when it's below zero on
`Planning 1`."

**Flow:** `getdef`; one rule `column` `Actuals`, `<` `0`, `#A60000`, icon
`down`; `format`; echo; one `update`; readback; `check`. If the column is an
input or formula column (such as a Variance formula), say rules are supported on
model values only and offer a column style.

### Example 3: colour one column by another

**Prompt:** "Make Actuals green when Budget is at least 0" (both model values).

**Flow:** one rule with `column` `Actuals`, `test` `Budget`, `>=` `0` and a
green such as `#107C10`.

### Example 4: ask for the condition

**Prompt:** "Highlight the bad numbers on Planning 1."

**Flow:** no column, condition or colour. Send nothing; ask which column, what
counts as bad (operator and number) and which colour.

### Example 5: out of scope

**Prompt:** "Give the Target column data bars, and change the existing
Variance rule to orange."

**Flow:** data bars and changes to an existing rule aren't supported. Send
nothing; say so, and offer a new text or background colour rule instead.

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
