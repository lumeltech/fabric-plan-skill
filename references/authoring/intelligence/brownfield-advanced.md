<!-- Mode reference for the `plan-cli` skill. Loaded on demand from `SKILL.md` (Brownfield advanced) when a change to an existing Intelligence sheet needs visual groups, layer order, a copy of a saved native visual, a Super Filter mode or native setting, or hiding or reordering sheets. Common edits (move, resize, type, title, Super Filter header/style/field) are in Brownfield edits. -->

> **PRE-MUTATION REQUIREMENTS GATE (mandatory)**
> Before the write, the request must identify the workspace, the Plan, the sheet
> and each visual, group or template by an exact name or id. If a name matches
> none or several, ask one clarifying question and stop before any write. A
> request that names them IS the confirmation: echo the Plan `displayName` +
> `id` and each change, then make the single write.

# plan-cli brownfield advanced -- groups, templates, Super Filter modes, sheet order

> **Scope**: the brownfield changes that `plan_chart.py edit` does not cover,
> built offline by `scripts/plan_editor.py` and sent with `plan_chart.py update`.
> Move, resize, re-place, chart type, title and a Super Filter's header, style or
> field stay in Brownfield edits (SKILL.md index). Deleting a visual is not
> supported anywhere.
>
> **Permissions**: as for Brownfield edits. `--fields` (only for field changes)
> needs Read and Build on the model.

## Contents

- [What this covers](#what-this-covers)
- [The flow](#the-flow)
- [Specs](#specs)
- [Group and layer order](#group-and-layer-order)
- [Must / Prefer / Avoid](#must--prefer--avoid)
- [Examples](#examples)

---

## What this covers

| Change | Spec key | Live status (Nov 2026) |
|---|---|---|
| Create a group and put existing visuals in it; change a group's members | `groups` | Saved; the editor shows it as a group (Ungroup offered) |
| Change layer order or box (hbox/vbox) membership | `visuals[].properties.layerProperties` | Layer order saved; boxes not probed |
| Add a Matrix, shape, image, navigator or box by copying one already on **this sheet** | `add` with `template` | Super Filter copy saved and renders; shape copy saved. **A Matrix can't be copied** (its data parts are refused); image, navigator and box not probed |
| Switch a Super Filter's mode (Hierarchy, Calendar, TreeMap, Numeric, Play Axis), or edit its search label, presets or formatting | `visuals[]` with `slicerMode` / `properties.visualState` | Hierarchy saved, renders and filters; other modes not probed. See the Super Filter reference |
| Hide a sheet; reorder sheets | `sheets`, `sheetOrder` | Saved; a hidden sheet leaves the Explorer list. **Showing a hidden sheet does not save** |

**Not supported yet** (say so; send nothing): deleting a visual, chart colours,
labels or other formatting, conditional formatting, themes, page, visual or
Plan filters, and variables. `plan_editor.py` has keys for some of these, but no
probe has shown they save. Rename, hide or resize an existing group through Sheet
properties (SKILL.md index).

"Saved" means the readback and `plan_sheet.py check` matched on probe Plans
(Nov 2026). Copies, modes, hidden sheets and the new group were also checked in
the editor. Layer order saved, but its stacking was not checked visually.

- Every change above except hiding and reordering sheets needs the sheet's saved
  `sheets/<id>/sheet.json`.
  Only sheets made in the Plan editor have one. On an API-created sheet the script
  stops with `saved sheet.json is missing; no defaults are invented`: say the change
  needs a sheet made in the editor. On an editor-made sheet, `sheet.json` (with
  its groups) is kept after an update.
- Hiding a sheet saves, but `"isHidden": false` does not: the service keeps the
  sheet hidden. Before you hide one, say it can only be shown again in the Plan
  editor. Asked to show a hidden sheet, send nothing and say so.
- A Planning grid embedded on an Intelligence sheet keeps its parts under its own
  Planning sheet; the script leaves it as saved, refuses a copy or move that would
  sit under it, and refuses a `sheetOrder` that moves its Planning sheet (the embed
  names that sheet by position). Move the grid itself with `plan_chart.py edit`.
- After an update the service can add `customSource: true` to pivot assignments of
  visuals you didn't change (seen on a Matrix and a Planning grid). If
  `plan_sheet.py check` reports a difference only there, the edit itself saved;
  say so rather than calling it lost.

## The flow

1. **Resolve the Plan** and echo its `displayName` and `id`.
2. **Get the definition once,** in a new folder: `python3 <skill>/scripts/plan_chart.py getdef
   --workspace <id> --plan <id> --out getdef.json`. On exit `3`, rerun with
   `--operation <id>`.
3. **Find the visuals:** `python3 <skill>/scripts/plan_chart.py visuals --definition
   getdef.json --sheet "<sheet>"`. Use ids when names collide.
4. **Write the spec** (below). For a field change, get `fields.json` with
   `plan_chart.py fields`.
5. **Build offline:** `python3 <skill>/scripts/plan_editor.py --definition getdef.json
   --spec edit.json [--fields fields.json] --out body.json`. To add new charts in
   the same update, run `plan_chart.py add` first and pass its body as
   `--definition`. For a sheet property in the same update (canvas size,
   background; Sheet properties in the SKILL.md index), run `python3
   <skill>/scripts/plan_sheet.py edit --definition body.json --spec sheet-edit.json
   --out body2.json` next and send `body2.json`. Never edit a body by hand.
6. **Confirm and send once:** echo each change, then `python3 <skill>/scripts/plan_chart.py
   update --workspace <id> --plan <id> --body body.json` (or `body2.json`).
7. **Read back once** with `getdef` to `readback.json`, then `python3
   <skill>/scripts/plan_sheet.py check --body <the body you sent> --definition readback.json`.
   A missing or changed part means it did not save: report that, and don't retry
   with invented keys.

## Specs

Create a group from existing visuals (use the user's group name):

```json
{"sheet": "Sales", "groups": [{"name": "Sales Overview", "members": ["Sales by category", "Margin"]}]}
```

For an existing group, `{"id": "<group-id>", "members": [...]}` is its complete
direct-member list; visuals left out go back to the parent. All members of a new
group must share the same parent.

Copy a saved native visual of the same type on this sheet:

```json
{"sheet": "Sales", "add": [{"template": "<saved-shape-id>", "name": "Header band copy",
  "properties": {"position": {"x": 0.05, "y": 0.5}, "dimension": {"width": 0.9, "height": 0.1}}}]}
```

Positions use the sheet's saved unit (0-1 on a percentage canvas, pixels on a
pixel one). An optional `fields` list uses the charts field spec (`bucket`,
`table`, one of `column` or `measure`). The script refuses a template with extra
data parts (a Matrix has `dataInput.json`) or configured destination settings. With no
matching visual on the sheet, the copy is not possible: say so, and offer a
`TABLE` or chart through the charts reference.

Switch a Super Filter's mode (conditions in the Super Filter reference):

```json
{"sheet": "Sales", "visuals": [{"id": "<super-filter-id>", "slicerMode": "HIERARCHY"}]}
```

Hide a sheet, or reorder sheets (list every sheet id exactly once):

```json
{"sheets": [{"id": "Scratch", "isHidden": true}]}
{"sheetOrder": ["<id-1>", "<id-2>", "<id-3>"]}
```

At least one sheet must stay visible. Hiding can't be undone through the API.

## Group and layer order

- `properties.layerProperties.order` runs `0` to `N-1` across **all** visuals on
  the sheet, not per group. Send order patches for every visual whose order shifts.
- An hbox or vbox (`visualType: 206`) comes immediately before its children.
- Group ancestry is `layerProperties.layerProperties.groupIds`: a full chain whose
  last id is the direct parent. A `visualGroupMap` entry is not a visual and has
  no order.
- The script does not renumber orders for you. Check the sequence before the
  update and again in the readback.

## Must / Prefer / Avoid

- **Must:** build bodies only with `plan_editor.py`; send one update; run
  `plan_sheet.py check` on the readback before reporting.
- **Prefer:** Brownfield edits for move, resize, type, title and Super Filter
  header, style or field; the charts and Super Filter builders for new visuals.
- **Avoid:** deletion, hand-edited bodies, keys missing from the saved visual,
  runtime `aiState`, theme or state calls, and calling a change verified before
  the readback check passes.

## Examples

1. "Group the Revenue and Margin charts on Sales as Sales Overview." `visuals`
   finds both ids; one `groups` spec with layer-order patches; one update; check.
2. "Add a Matrix like the one on Overview below the charts." A Matrix can't be
   copied yet: send nothing, and offer a `TABLE` or chart from the charts reference.
3. "Hide the Scratch sheet." Say it can only be shown again in the editor; one
   `sheets` spec; one update; check. "Show the Scratch sheet": send nothing, and
   say to show it in the Plan editor.
4. "Make the Revenue bars green." Not supported yet: send nothing.
