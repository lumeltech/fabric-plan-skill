<!-- Mode reference for the `plan-cli` skill. Loaded on demand from `SKILL.md` when the request adds a data input rule to a Planning grid: spread (allocate) an input by another measure, lock an input, or limit an input to a range. -->

> **PRE-MUTATION REQUIREMENTS GATE (mandatory)**
> Before the write, the request must identify the workspace, the Plan, the
> Planning sheet whose grid already has the input columns, and per rule: the
> input column(s) it applies to and the rule. For a spread: the column whose
> values are the weights and whether it spreads across **columns** or **rows**.
> For a range: the minimum, the maximum or both. If any is missing, such as
> "allocate the budget sensibly" with no weight column, ask one clarifying
> question and stop before any write. A request that names them IS the
> confirmation: echo the Plan `displayName` + `id`, the sheet and each rule,
> then make the single write.

# plan-cli Planning input rules -- spread by a measure, lock, min/max

> **Scope**: appends **data input rules** to a Planning grid that already has
> input columns: **distribute** (a value typed on a parent is spread to its
> children in proportion to another column of the grid), **lock** (inputs can't
> be edited) and **minMax** (inputs only accept a range whose bounds are numbers,
> another column or a number page parameter). It never changes,
> disables or deletes an existing rule, and never adds columns.
>
> **Status**: saved through public Update Definition and read back unchanged,
> then exercised in the editor (December 2026): 100 typed on a parent split
> 29.76/70.24 by current-year Actuals across rows (50/50 without the rule) and
> 19.66/24.23/27.94/28.17 by quarterly Actuals across columns (all in the first
> quarter without it); a value above a parameter cap was rejected with
> "violates '<rule name>'". A spread needs an input added with `"distribute": true`.
>
> **A Forecast column spreads without a rule**: a value typed on its subtotal
> goes to the open children through the Forecast's own saved setting (Planning
> forecast reference, forecast.md). Don't refuse that request or add a rule for
> it; a weighted rule here takes Number inputs, not a Forecast.
>
> **Permissions**: Update Definition needs read/write on the Plan and
> `Item.ReadWrite.All`. Uses the existing `az`
> sign-in; if a token call fails, ask the user to sign in.

## Contents

- [Where rules live](#where-rules-live)
- [The spec](#the-spec)
- [The flow](#the-flow)
- [Errors](#errors)
- [Must / Prefer / Avoid](#must--prefer--avoid)
- [Examples](#examples)

## Where rules live

Rules are the list `visualState.data_input_rules` in the grid's
`properties.json`. Each record is `{id, rule_id, name, rule_type, rows, columns,
measures, is_disabled}`; `id` equals `rule_id`, a decimal string one above the
grid's highest. `measures` is `{"SelectedMeasures": [<input column ids>]}`;
`rows` and `columns` are `"All"`. The editor also records who created the rule;
the script never writes user identities.

| Type | `rule_type` |
|---|---|
| distribute, across columns | `Distribute.operation.Column` = `{apply_to_dimensions: "All", reference: {MeasureIdWithReference: {measure: {Measure: <weight id>}}}}` |
| distribute, across rows | `Distribute.operation.Row`, same plus `weights_from: {Period: "CurrentYear"}` |
| lock | `Lock: {all_children: false}` |
| minMax | `MinMax: {min: <bound>, max: <bound>}`; a bound is `{Static: {is_exclusive: false, value}}` (`value` null = none), `{Measure: {is_exclusive: false, measure: <column id>}}` or `{Variable: {is_exclusive: false, value: <current value>, variable: <parameter id>}}` |

## The spec

`format` option `inputRules` (separate from the conditional formatting
`rules`). It can share one write with any other `format` option.

```json
{"sheet": "Planning 2", "inputRules": [
  {"name": "Spread target by Actuals", "type": "distribute",
   "measures": ["Region target"], "by": "Actuals", "across": "columns"},
  {"name": "Growth 0 to 100%", "type": "minMax", "measures": ["Growth %"], "min": 0, "max": 1},
  {"name": "Freeze Adjustment", "type": "lock", "measures": ["Adjustment"]}]}
```

| Key | Meaning |
|---|---|
| `name` | The rule's name in the editor. Must differ from every rule of the grid |
| `type` | `distribute`, `lock` or `minMax` |
| `measures` | Headers of the **input** columns the rule applies to; Number inputs for distribute and minMax |
| `by` | distribute: the header of the Number column whose values are the weights (a value, input or formula column, not a target) |
| `across` | distribute: `columns` (spread over the column members) or `rows` (spread over child rows, weighted by the current year) |
| `min`, `max` | minMax: at least one; a number, `{"column": "<Number column>"}` or `{"parameter": "<number parameter>"}` (add it in the same `format` spec's `parameters`). Percent inputs store fractions: 100% is `1` |
| `allChildren` | lock: optional, default `false` |

## The flow

1. In a new folder (SKILL.md Must), `python3 <skill>/scripts/plan_chart.py getdef --workspace W --plan P --out def.json`, once.
2. `python <skill>/scripts/plan_planning.py format --definition def.json --spec spec.json --out body.json`
3. Echo the Plan, sheet and each rule; then `python3 <skill>/scripts/plan_chart.py update --workspace W --plan P --body body.json`
   (never raw `az rest`; it waits on a 202, never resend).
4. `plan_chart.py getdef --out readback.json` and run `python <skill>/scripts/plan_planning.py check --definition readback.json`.
   The grid's `data_input_rules` must equal what was sent.

## Errors

| Message | Fix |
|---|---|
| `rules apply to input columns only` | Pick input columns; value and formula columns aren't editable |
| `apply to Number inputs only` | distribute and minMax need Number inputs |
| `'across' must be "columns" or "rows"` | Other weight sources (previous periods, a column, manual weights) are unsupported |
| `cannot weight itself` | Weight by a different column |
| `does not take a value on parent rows` | Add a new input with `"distribute": true`; the editor never spreads one without it |
| `already has a rule named` | Pick another name; existing rules are never changed |

## Must / Prefer / Avoid

### Must

- Name weights and targets by their column header on the same grid; never use
  another sheet's ids.
- Spread only inputs added with `"distribute": true`; report the rules as
  saved and read back (the editor behaviour above was checked on a probe Plan).

### Prefer

- One write for all rules of a grid, together with other `format` options.

### Avoid

- Editing, disabling, reordering or deleting existing rules, or weighting by a
  previous period, a column member or manual weights: refuse as unsupported.

## Examples

### Example 1: allocate by a measure

**User**: "On Planning 2 of Sales Plan, spread Region target across the quarters in proportion to Actuals."
**Agent**: `inputRules` distribute, `measures` ["Region target"], `by` "Actuals", `across` "columns"; echo, one update, readback and `check`.

### Example 2: limit an input

**User**: "Growth % must stay between 0 and 50% on Planning 2."
**Agent**: minMax with `min` 0 and `max` 0.5.

### Example 3: missing weight

**User**: "Allocate the budget on Planning 2."
**Agent**: Asks which input column and which column's values are the weights; no write.

### Example 4: out of scope

**User**: "Weight the spread by last year's Actuals."
**Agent**: Refuses: only current-year weights across rows, or a measure across columns, are supported.
