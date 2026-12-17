# Planning Blend

Use a Blend only when the user asks for one. A simple reference to another
sheet's column stays From Sheets. A Blend does not need an InfoBridge query.

## Contents

- [What a Blend does](#what-a-blend-does)
- [Rules for each destination field](#rules-for-each-destination-field)
- [Spec](#spec)
- [Authoring flow](#authoring-flow)
- [Edit, verify or remove a Blend](#edit-verify-or-remove-a-blend)
- [Refusals](#refusals)
- [Construction invariants](#construction-invariants)

## What a Blend does

A Blend adds one new column to a Planning grid (the destination). It sums one or
more numeric columns from other Planning grids (the sources). Each source gives
one rule for every row and column field of the destination. The rule says where
each source value lands. Aggregation is Sum.

Sources are Number input, numeric formula, Forecast or model value columns of a
Planning grid. The shorthand form takes only Number input and formula columns.
The helper never writes cell values or changes a source
column. It keeps every other part, Blend and mapping as returned.

**Observed (December 2026):** two matched Category x Year grids rendered inputs
10/10 and formulas 20/20. Editing one source input to 15 changed the destination
to 15/10 and 30/20, also after a full reload. The other rules below are the
documented portable shapes. constant, byMeasure, repeat, flipSign and two sources rendered live on one Plan
(December 2026). A destination stayed on "Processing Data" until each source sheet
had been opened once. An attribute rule (roll Sub Category up to Category) saved
but failed the grid twice with "Attribute mapping matches a source value to more
than one target member": the editor checks every value of the model column, and a
blank Sub Category had three parents. attribute is therefore refused.

## Rules for each destination field

| Rule | Use when | Spec value | Status |
|---|---|---|---|
| match | The source grid has the same field (Year on both) | `"match"` | Rendered live |
| constant | Every source value goes to one member (all costs to "Cost of Goods Sold") | `{"constant": "Cost of Goods Sold"}` | Rendered live |
| byMeasure | Each source column goes to its own member (Gross to "Gross Revenue") | `{"byMeasure": {"Gross": "Gross Revenue", "Discount": "Discounts"}}` | Rendered live, with flipSign and two sources |
| repeat | The source lacks the field; show the same value on every member (a price on every channel) | `"repeat"` | Rendered live |

- **match** needs the same field on the source grid. Source fields the destination
  lacks are summed up.
- **constant** and **byMeasure** members must be exact. The helper does not check
  them against the model. It lists each member in `members`. Show that list to the
  user and confirm each member exists, spelled exactly.
- **byMeasure** keys are the selected source column headers. Every selected column
  needs exactly one member.
- **repeat** works only on a field the source grid does not have. Repeated values
  add up in subtotals; say so.

## Spec

The shorthand matches every field. Its output has not changed:

```json
{"sheet": "Summary", "columns": [
  {"name": "Linked Target", "sheet": "Drivers", "column": "Target"}
]}
```

The long form gives rules per source:

```json
{"sheet": "P&L", "columns": [
  {"name": "P&L Forecast", "sources": [
    {"sheet": "Sales", "columns": ["Gross", "Discount"], "flipSign": ["Discount"],
     "rules": {"Account": {"byMeasure": {"Gross": "Gross Revenue", "Discount": "Discounts"}},
               "Year": "match", "Month": "match"}},
    {"sheet": "Costs", "columns": ["COGS"], "default": "match",
     "rules": {"Account": {"constant": "Cost of Goods Sold"}}}
  ]}
]}
```

- `rules` keys are destination field labels, or `Table[Column]` when two labels
  are the same. Give exactly one rule per destination field. An unknown or
  missing field is an error.
- `"default": "match"` fills every field the source does not list with match; `rules` may then be left out.
  Use it only when the user said the other fields line up.
- `flipSign` lists selected columns whose sign is reversed (returns, discounts).
- Source filters are refused: the editor fails the grid with "A filter in the
  blend dimension mapping is not supported".
- One source per sheet. Put all of a sheet's columns in one source.

## Authoring flow

1. Check that the request gives the Plan, the destination sheet, each source sheet
   and column, the new header and one rule per destination field. Ask when a rule
   is unclear.
2. Read the definition once with `plan_chart.py getdef`.
3. Write the spec in the request's own folder and run `add`. When the request
   names the source sheet and columns and every rule is `match` or `repeat`, it
   IS the confirmation: write without asking and report the rules in the answer.
   "Blend on Region and Month, summing routes" is `match` on Region and Month;
   Route, absent from the destination, is summed. With `constant` or `byMeasure`,
   show the `members` list and get a yes before writing (members are not checked
   against the model). Also ask, and end the turn, for a rule the user didn't
   give or two sources landing on the same cells.
4. Send one update, read it back and check it.

```bash
python3 <skill>/scripts/plan_blend.py add --definition getdef.json --spec blend.json --out body.json
python3 <skill>/scripts/plan_chart.py update --workspace <workspace-id> --plan <plan-id> --body body.json
python3 <skill>/scripts/plan_chart.py getdef --workspace <workspace-id> --plan <plan-id> --out readback.json
python3 <skill>/scripts/plan_blend.py check --definition readback.json
```

Use the skill's absolute path. `add` is offline. Keep `body.json` and its Blend
IDs if an update is interrupted, and resume that operation instead of rebuilding.
If the Plan changed meanwhile, stop and reconcile.

Report what the readback and `check` show, and the `status` line of the report.
Never ask the user to open and save sheets in the editor. If a consumer shows
"Source data is not ready", follow Links between sheets in the
connected-planning reference. The new column is a Native companion, not an
editable input. A destination formula can use its header.

## Edit, verify or remove a Blend

Change or remove one saved Blend only when the user names it (its header or
`bm_` id) and says what to change. Both commands are dry runs until `--out` is
given. Show the user the dry run's `before`/`after` (edit) or the removed records
(remove) and its `dependents`, then end the turn. Build with `--out` and send one
update only after the user's later yes; the original request is not that yes.

```bash
python3 <skill>/scripts/plan_blend.py edit --definition getdef.json --id "P&L Forecast" --spec edit.json
python3 <skill>/scripts/plan_blend.py remove --definition getdef.json --id "Units by region"
python3 <skill>/scripts/plan_blend.py edit --definition getdef.json --id "P&L Forecast" --spec edit.json --out body.json
python3 <skill>/scripts/plan_chart.py update --workspace <workspace-id> --plan <plan-id> --body body.json
python3 <skill>/scripts/plan_chart.py getdef --workspace <workspace-id> --plan <plan-id> --out readback.json
python3 <skill>/scripts/plan_blend.py verify --definition readback.json --body body.json
```

- **edit** takes the long form's `sources` list for that one column, or the
  shorthand `{"sheet", "column"}` (every field matched), plus an optional
  `"rename"` only when the user asked for a new header:
  `{"sources": [{"sheet": "Costs", "columns": ["COGS"], "default": "match",
  "rules": {"Account": {"constant": "Cost of Goods Sold"}}}]}`.
  It replaces every source and rule of that Blend and keeps its `bm_` id, name,
  grid column id and Values field, so formulas and charts that use it keep
  working. A saved source filter is dropped (the editor fails the grid on it).
  `configVersion` goes up by one and the service keeps it. Seen live (December
  2026): dropping a filter made the failing grid load again, and a rename showed
  the new header with the same values. Removing a Blend took its column off the
  grid, which then loaded; the remaining columns were renumbered without a gap.
- **remove** takes the definition, every mapping of the Blend, its Values field,
  Native record, column list entry and totals on every grid that shows it. It
  refuses, listing each one, while a formula, chart, Super Filter, view, measure
  group, another Blend or a From Sheets column still uses it. Remove or repoint
  those first. Removing the last Blend sends `blend.json` with empty lists, which
  clears the Plan's Blends; a missing `blend.json` would keep them, so it is
  always sent. From Sheets mappings in it stay.
- **verify** compares the readback's Blends with the body by id; the service
  returns both lists in another order. It reports each Blend as `equal`,
  `different` (with what), `missing` or `extra`, checks From Sheets mappings and
  runs `check`. It exits 1 when anything differs.
- Every other Blend, From Sheets mapping, unknown key, `infobridge.json` and
  unrelated part is sent back unchanged.

## Refusals

| Request | Answer |
|---|---|
| Map through a mapping table or lookup sheet | Not supported yet; set it in the editor's Map Dimensions |
| Group by a property of a source field (SKU to Family, attribute) | Not supported; set it in the editor's Map Dimensions, or put the parent field on the source grid and use match |
| Keep only some source rows (source filter) | Not supported; the editor fails the grid |
| A PowerTable or InfoBridge source | Only Planning grids are Blend sources |
| A different grain with no rule (a source field the user does not place) | Ask for a rule; never guess one |
| Two sources landing on the same cells, and the user has not chosen | Ask: add them in one Blend, or keep separate columns |
| Spread (allocate) a total down to members with no rule | Not supported; offer constant, byMeasure or repeat |
| Remove several or all Blends in one request | Remove one at a time, each after its own dry run and yes |
| Edit a Blend whose rules use attribute or a mapping table | Not supported; those rules stay as saved. Change them in the editor, or remove the Blend and add a new one |
| Edit a Blend shown on more than one grid | Not supported; add a new Blend for the other grid |
| Remove a Blend that a formula, chart or other Blend uses | Refused with the list of what uses it |

## Construction invariants

- Each `bm_...` definition lists every source's visual UUID and saved column
  `measureGuid` strings. Headers resolve to saved records, never to invented IDs.
- `blendMeasures`, the destination's `dimensionMappings` entry and its
  `sourceType: "BlendMeasure"` Values field are written together. `id` and
  `sourceId` equal the Blend ID. The grid `measureGuid` is XXH3-64 of
  `SUM__<blendId>`.
- The destination gets a Native record with visibility, order and Sum/Sum totals.
- `check` flags duplicate names or IDs, missing sources, measures or mappings, a
  field without exactly one rule, a constant without a member, a byMeasure that
  does not cover exactly the source's columns, a saved attribute without a table
  and column, a repeat on a field the source has, and dependency cycles. It accepts
  an exported empty (`null`) rule and an editor mapping-table rule as saved.
- `add` exits 2 with no body on a bad request. `check` exits 1 on problems, 2 on
  invalid files and 0 when valid.

**Must:** use saved source identities, one rule per destination field per source,
and the user's exact members.
**Prefer:** match where the fields line up, and the smallest probe before a
larger connected build.
**Avoid:** guessing or fuzzy-matching members, substituting InfoBridge for a
requested Blend, or claiming that a saved-only rule renders.
