<!-- Mode reference for the `plan-cli` skill. Loaded on demand from `SKILL.md` when the request adds a page parameter (number, text, date, date range or list) to a Planning sheet, or uses one in a formula column. -->

> **PRE-MUTATION REQUIREMENTS GATE (mandatory)**
> Before the write, the request must identify the workspace, the Plan, the
> Planning sheet whose grid already has fields, and per parameter its name,
> type and starting value (for a list: its options). If one is missing, such as
> "add a growth parameter" with no value, ask one clarifying question and stop
> before any write. A request that names them IS the confirmation: echo the Plan
> `displayName` + `id`, the sheet and each parameter, then make the single write.

# plan-cli Planning page parameters

> **Scope**: adds **page parameters** to a Planning sheet: a number (optionally
> shown as a percent), a text, a date, a date range or a static list. Planners
> change them in the sheet; formula columns read them as `{Name}`. It never
> changes or deletes an existing parameter, and never adds list parameters
> filled from a model column or from bookmarks.
>
> **Status**: all five types and a formula using one saved through one public
> Update Definition and read back unchanged on a probe Plan (December 2026),
> including the new `sheet.json`. Their look in the editor and the formula's
> value were not checked yet; say so when you report.
>
> **Permissions**: Update Definition needs read/write on the Plan and
> `Item.ReadWrite.All`. Uses the existing `az`
> sign-in; if a token call fails, ask the user to sign in.

## Contents

- [Where parameters live](#where-parameters-live)
- [The spec](#the-spec)
- [Use in formulas](#use-in-formulas)
- [The flow](#the-flow)
- [Errors](#errors)
- [Must / Prefer / Avoid](#must--prefer--avoid)
- [Examples](#examples)

## Where parameters live

One parameter is written three times, as the editor does:

| Part | Key | Holds |
|---|---|---|
| `sheets/<sheet>/sheet.json` | `properties.entityLevelVariables[]` | The definition: `id` `CALC_VARIABLE_<5 chars>`, `technicalName`, `label`, `type` (`number`, `text`, `date`, `list`), default and value |
| the grid's `properties.json` | `visualState.globalVariables[]` | A mirror (`valueType` `number`, `text`, `date`, `dateRange`, `singleSelect`) |
| the grid's `properties.json` | `visualState.calculatedVariables[<id>]` | `{id, value}`: the current value |

A Planning sheet without `sheet.json` gets the editor's default one
(`assets/planning/planning-sheet.json`); the service keeps it.

## The spec

`format` option `parameters`; it can share one write with other `format` options.

```json
{"sheet": "Planning 2", "parameters": [
  {"name": "Growth rate", "type": "number", "value": 0.05, "decimals": true, "percent": true},
  {"name": "Note", "type": "text", "value": "Base", "maxLength": 50},
  {"name": "Plan date", "type": "date", "value": "2026-01-01", "min": "2025-01-01", "max": "2027-12-31"},
  {"name": "Plan window", "type": "dateRange", "start": "2026-01-01", "end": "2026-12-31"},
  {"name": "Version", "type": "list", "options": ["Budget", "Forecast"], "value": "Budget"}]}
```

| Key | Meaning |
|---|---|
| `name` | The label planners see; unique on the sheet |
| `type` | `number`, `text`, `date`, `dateRange` or `list` |
| `value` | Starting value (number, text, `YYYY-MM-DD`, or one of the list `options`) |
| `decimals`, `percent` | number: allow decimals; show as a percent (store a fraction: 5% is `0.05`) |
| `maxLength` | text: 1 to 4000, default 50 |
| `min`, `max` | date and dateRange: allowed days. A range defaults them to `start`/`end` (the editor slider needs both) |
| `start`, `end` | dateRange: the starting range |
| `options` | list: distinct text values |

## Use in formulas

In `add-column` formulas write the parameter's name in braces: `[Actuals] * (1 + {Growth rate})`.
The script writes `VR_<id>`. A date range is `{Plan window}.START` or `{Plan window}.END`.
Add the parameters first (`format`), then the column (`add-column` on that body); one update.

## The flow

1. In a new folder (SKILL.md Must), `python3 <skill>/scripts/plan_chart.py getdef --workspace W --plan P --out def.json`, once.
2. `python <skill>/scripts/plan_planning.py format --definition def.json --spec spec.json --out body.json`
3. Optional: `python <skill>/scripts/plan_planning.py add-column --definition body.json --spec cols.json --out body.json`
4. Echo the Plan, sheet and parameters; `python3 <skill>/scripts/plan_chart.py update --workspace W --plan P --body body.json`
   (never raw `az rest`; it waits on a 202, never resend); `getdef --out readback.json` and
   `python <skill>/scripts/plan_planning.py check --definition readback.json`.
5. Before reporting success, verify the service retained the requested changes:
   `python <skill>/scripts/plan_sheet.py check --body body.json --definition readback.json`.

## Errors

| Message | Fix |
|---|---|
| `already has a parameter named` | Pick another name; existing parameters are never changed |
| `has decimals; set "decimals": true` | Allow decimals for a fractional number |
| `is not one of the options` | Use one of the list's options as `value` |
| `{X} is not a parameter of this grid` | Add the parameter first, or fix its name |

## Must / Prefer / Avoid

### Must

- Store percents as fractions; report that the editor display was not checked.

### Prefer

- One write for the parameters and the formula columns that use them.

### Avoid

- Lists from a model column or bookmarks, multi-select lists, sliders, or
  editing/removing parameters: refuse as unsupported.

## Examples

### Example 1: growth parameter in a formula

**User**: "On Planning 2, add a Growth rate parameter at 5% and a column Actuals grown = Actuals × (1 + growth)."
**Agent**: `format` with a percent number parameter, then `add-column` with `[Actuals] * (1 + {Growth rate})`; one update, readback, and both checks.

### Example 2: missing value

**User**: "Add a version selector to Planning 2."
**Agent**: Asks for the list's options and which one is selected first; no write.

### Example 3: out of scope

**User**: "Make the Region parameter list every region from the model."
**Agent**: Refuses: lists filled from a model column are not supported yet; offers a static list.
