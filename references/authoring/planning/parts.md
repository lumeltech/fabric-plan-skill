<!-- Mode reference for the `plan-cli` skill. Loaded on demand from `SKILL.md` when the request lists or removes inserted rows of a Planning grid (a manual or calculated row; adding one is declined), adds a row template, or lists rows, templates or scenarios. -->

> **PRE-MUTATION REQUIREMENTS GATE (mandatory)**
> Before the write, the request must identify the workspace, the Plan and the
> Planning sheet whose grid has fields, and:
> - a **row to remove**: its name as `read` lists it (adding rows is declined);
> - a **template**: its title, and for each row its title, whether it counts in
>   the total and whether a value typed on a parent spreads to its children.
>
> If any of these is missing or ambiguous ("add a template", "add a
> total row"), ask one clarifying question and stop before any write. Removing a row needs the user's yes after you list it with
> `read`. A request that names everything IS the confirmation for an addition:
> echo the Plan `displayName` + `id`, the sheet and each item, then write once.

# plan-cli Planning rows and templates

> **Scope**: lists and removes a Planning grid's inserted rows; adds row
> templates planners add rows from; and lists both, plus saved scenarios,
> in words. It never creates or looks for a SQL table, never creates a
> connection, never adds inserted rows or scenarios, and never
> changes the grid's fields, columns or the model.
>
> **Status** (live test Plan, 2026-12-07): an inserted row saved through the
> definition is kept but the editor does not show it, so adding rows is
> declined. Row templates are not yet saved live. Report each change as saved after the
> readback and say the editor display was not checked.
>
> **Permissions**: Update Definition needs read/write on the Plan and
> `Item.ReadWrite.All`. Uses the existing `az` sign-in.

## Contents

- [Where each part lives](#where-each-part-lives)
- [The flow](#the-flow)
- [Rows](#rows)
- [Row templates](#row-templates)
- [Scenarios](#scenarios)
- [Wrong and right](#wrong-and-right)
- [Verify with a readback](#verify-with-a-readback)
- [Errors and troubleshooting](#errors-and-troubleshooting)
- [Examples](#examples)

---

## Where each part lives

| Part | Path | What plan-cli writes |
|---|---|---|
| Inserted rows | `sheets/<sheet>/visuals/<grid>/insertRows.json` | Removal by name only; adding is declined |
| Row templates | `.../modelTemplate.json` (`properties.dynamicRowTemplates`) | New templates of static rows |
| Scenarios | `.../scenarios.json` | Nothing: read only (`scenarios`) |

`scripts/plan_planning_parts.py` changes exactly one of these parts per
command and sends every other part back unchanged. It keeps every key it does
not set, including keys the service adds.
Never write these parts by hand.

## The flow

1. **Resolve the Plan:** `python3 <skill>/scripts/plan_chart.py find
   --workspace-name <name> --plan-name <name>`. Echo `displayName` and `id`.
2. **Get the definition, once,** in a new folder: `plan_chart.py getdef
   --workspace <id> --plan <id> --out getdef.json`.
3. **List what is there:** `python3 <skill>/scripts/plan_planning_parts.py read
   --definition getdef.json --sheet "<sheet>"`.
4. **Build:** `plan_planning_parts.py <rows|templates>
   --definition getdef.json --spec spec.json --out body.json`. Fix any error it
   prints. Never edit `body.json`.
5. **Confirm and send once:** `plan_chart.py update --workspace <id> --plan <id>
   --body body.json`. On exit `3`, rerun with `--operation <id>`.
6. **Read back** (below).

Several changes to one Plan in one request: pass each command's body as the
next command's `--definition`, then send one update.

## Rows

```json
{ "sheet": "Opex Plan", "remove": ["Old line"] }
```

`read` lists inserted rows (name, field, static or calculated, whether it
counts in the total, formula). `rows` only removes them by name, after the
user's yes; removing the last one is refused, because an empty list is skipped
on some Plans.

**Adding a row is declined.** A row saved through the definition is kept, but
the service leaves its row path empty and the editor does not show it; the row
path is not documented. This holds for manual rows (Other under Category) and
calculated rows (Total Opex = Rent + Salaries). Send nothing. Say the row is
added in the editor (right-click a row of that field, Insert row). If planners
only need a number to type, a Planning input column (`data-input.md`) is the
supported alternative.

## Row templates

```json
{ "sheet": "Opex Plan",
  "templates": [ { "title": "Contingency",
    "rows": [ { "title": "Contingency", "includeInTotal": true,
                "distribute": false, "default": "" } ] } ] }
```

Each template row is a static row at the top level, in the order given.
`includeInTotal` and `distribute` (spread a parent's value to its children)
are required; `default` is the starting text (`""` when left out). The value a
top-level row saves as its parent and previous row is not documented: the
command copies it from a template already saved in the Plan and refuses when
there is none or they disagree. Then the first template must be made in the
editor (Model > Row Model). Saving a template does not add rows to the grid
and does not apply it to a row field; planners add rows from it.

## Scenarios

`plan_planning_parts.py scenarios --definition getdef.json [--sheet "<sheet>"]`
lists saved scenarios (name, status, order); `read` lists them too. Adding,
renaming, reordering or deleting them is declined: the Plan definition import
is documented to ignore `scenarios.json`, so a written scenario would not
appear. Say so and point to the editor (Model > Scenario). For versions such
as Base/Best/Worst kept as model data, a storage Context (Planning format) or
a model field is the alternative.

## Wrong and right

- Wrong: writing an Other or Total Opex row through the definition. Right:
  decline; the editor does not show it. Point to Insert row in the editor, or
  offer an input column.
- Wrong: writing a scenarios.json for Best/Worst. Right: refuse; the import
  ignores it.

## Verify with a readback

Run `getdef` again (once, to `readback.json`), then `plan_planning_parts.py
check --definition readback.json` and `read --definition readback.json --sheet
"<sheet>"`. Confirm `check` prints `ok` and `read` lists each removed row's
absence or new template. If an item is missing, it did not save: report it.
Say the editor display was not checked.

## Errors and troubleshooting

| Symptom | Fix |
|---|---|
| `editor does not show it` | Send nothing; point to Insert row in the editor, or offer an input column |
| `matched 0 inserted rows` | Use a name `read` lists |
| `removing every inserted row` | Remove the last row in the editor |
| `no saved row template in this Plan` | The first template is made in the editor |
| `the change failed its own check` | Send nothing; report it |
| `update` exit `3` | Rerun with `--operation <id>`; never send again |

## Examples

### Example 1: a manual row

**Prompt:** "Add an Other row under Account on Opex Plan that counts in the total."

**Flow:** send nothing. Say a row added through the definition does not show
in the grid; add it in the editor (right-click an Account row, Insert row), or
offer an input column for the values.

### Example 2: remove an inserted row

**Prompt:** "Remove the Old line row from Opex Plan."

**Flow:** `read`, list the rows and ask; on a yes, `rows` with `{"remove":
["Old line"]}`. One update, readback, `check`, `read`.

### Example 3: scenarios

**Prompt:** "Add Best and Worst scenarios to the Opex grid."

**Flow:** `scenarios` to list what is saved; send nothing. Say scenarios added
through the definition are ignored by the import; point to Model > Scenario in
the editor.
