<!-- Mode reference for the `plan-cli` skill. Loaded on demand from `SKILL.md` when the request moves, resizes, re-places, retypes or retitles a visual already on an Intelligence sheet, changes a Super Filter's header, style or field, or adds charts or Super Filters beside existing visuals. -->

> **PRE-MUTATION REQUIREMENTS GATE (mandatory)**
> Before the write, the request must identify the workspace, the Plan, the
> Intelligence sheet and each visual to change, with its change (where it goes,
> its new size, its new chart type, its new title, or a Super Filter's new style or
> field). If the Plan or sheet is
> missing, or a visual name matches no visual or several (`plan_chart.py visuals`
> lists them), ask one clarifying question and stop before any write. A request
> that names them IS the confirmation: echo the Plan `displayName` + `id`, then
> each visual's before → after from `edit`'s report, then make the single write.

# plan-cli brownfield -- change visuals already on an Intelligence sheet

> **Scope**: moves, resizes and re-places visuals on an Intelligence (`REPORTING`)
> sheet, changes a chart's type, retitles a chart, card or Super Filter, changes a
> Super Filter's style or field, and adds charts or Super Filters beside them, all in
> one Update Definition. It never deletes a visual (see
> [Deleting a visual](#deleting-a-visual)), never changes a chart's fields,
> colours, labels or other formatting, never moves a visual to another sheet and
> never touches a Planning sheet.
>
> **Permissions**: as for the charts reference indexed in `SKILL.md`: read/write on the Plan,
> `Item.ReadWrite.All`; `fields` (only when charts or Super Filters are added, or a
> Super Filter's field changes) needs Read and Build
> on the model. Uses the existing `az`
> sign-in; if a token call fails, ask the user to sign in.

## Which guide handles the change

| The user wants to | Use |
|---|---|
| Move, resize or re-place a visual (an embedded Planning grid too: only its box, in `sheet.json`); change a chart's type; retitle a chart, card or Super Filter; change a Super Filter's style or field; add charts or Super Filters beside them | **This guide** (`plan_chart.py edit`) |
| Group visuals or change a group's members; change layer order or box membership; copy a Matrix, shape, image, navigator or box already on the sheet; switch a Super Filter's mode or edit its native settings; hide or reorder sheets (showing a hidden sheet is editor-only) | **Brownfield advanced** in the SKILL.md index (`plan_editor.py`) |
| Rename, hide or resize an existing group; edit canvas settings | **Sheet properties** in the SKILL.md index |
| Delete a visual | Not supported: see [Deleting a visual](#deleting-a-visual) |
| Change colours, labels or other formatting, themes, filters or variables | Not supported yet: send nothing |
| Embed a Planning grid on the sheet | **Embedded grid** in the SKILL.md index (`plan_chart.py add`) |

Do one guide's changes per update. When a request needs both, do this guide's
edits first, read back, then run the advanced flow on the new definition.

## Contents

- [Which guide handles the change](#which-guide-handles-the-change)
- [The flow](#the-flow)
- [The edit spec](#the-edit-spec)
- [What each change does](#what-each-change-does)
- [Deleting a visual](#deleting-a-visual)
- [Verify with a readback](#verify-with-a-readback)
- [Errors and troubleshooting](#errors-and-troubleshooting)
- [Must / Prefer / Avoid](#must--prefer--avoid)
- [Examples](#examples)

---

## The flow

1. **Resolve the Plan.** Echo the Plan `displayName` and `id`.
2. **Get the definition, once,** in a new folder (`cd "$(mktemp -d)"`):
   `python3 <skill>/scripts/plan_chart.py getdef --workspace <id> --plan <id> --out getdef.json`.
   On exit `3`, rerun with `--operation <id>`, never a new request.
3. **List the sheet's visuals:** `python3 <skill>/scripts/plan_chart.py visuals
   --definition getdef.json --sheet "<sheet>"`. Each line gives the visual id,
   its type, its title, its region on the 12x12 grid (`r1c1:r6c6`) and its
   fields. Match the user's words to one visual; when a name matches none or
   several, ask.
4. **Adding charts too?** Run `fields` as in the charts reference indexed in `SKILL.md` and put the
   charts in the spec's `charts` list.
5. **Write the spec and build the body:** `python3 <skill>/scripts/plan_chart.py edit
   --definition getdef.json --spec edit.json [--fields fields.json] --out body.json`.
   Fix any error it prints. Never edit `body.json`.
6. **Confirm and send once.** Echo the `changes` report (each visual's before →
   after), then `python3 <skill>/scripts/plan_chart.py update --workspace <id> --plan <id>
   --body body.json`. On exit `3`, rerun with `--operation <id>`.
7. **Read back** (below) and report each change.

## The edit spec

```json
{ "sheet": "Overview",
  "edits": [
    { "visual": "Revenue by region", "op": "place",  "region": [7, 4, 12, 8] },
    { "visual": "Margin",            "op": "move",   "region": [10, 2, 10, 2] },
    { "visual": "Trend",             "op": "resize", "size": { "height": 0.45 } },
    { "visual": "Mix",               "op": "type",   "type": "DONUT_CHART" },
    { "visual": "3f2c1e9a-0b7d-4c55-9a51-6f0e2d8c4b10",        "op": "title",  "title": "Actuals vs Plan by region" } ],
  "charts": [ { "type": "COLUMN_HORIZONTAL", "region": [1, 9, 6, 12],
                "fields": [ { "bucket": "axis", "table": "Region", "column": "Region" },
                            { "bucket": "AC", "table": "Measures", "measure": "Cost" } ] } ] }
```

- `visual` is a visual id or the visual's exact title from `visuals`.
- Edits apply in order, and one visual can take several.
- `charts` (optional) uses the charts spec, including `SLICER` entries
  (see the Super Filter reference indexed in `SKILL.md`). New charts are placed
  against the layout **after** the edits, so a moved visual frees its old space.

## What each change does

| `op` | Takes | Changes | Notes |
|---|---|---|---|
| `place` | `region` `[c1, r1, c2, r2]` | Position and size | The usual way to move a visual somewhere new |
| `move` | `region` (its top-left cell) or `position` `{x, y}` | Position; the size stays | |
| `resize` | `size` `{width, height}` (canvas fractions; either one) | Size; the top-left stays | |
| `type` | `type` (a chart type from `plan_chart.py types`), optional `reset: true` | `chartType` | Keeps the chart's formatting, as the editor's type switch does. `reset` rebuilds the new type's defaults. To or from `CARD` always rebuilds. The chart's fields must fit the new type's buckets |
| `title` | `title`, optional `subtitle` | A chart's own title and its layer name; a Super Filter's header (`toolbarSettings.customTitleText`) | Charts, cards and Super Filters (no subtitle on a Super Filter) |
| `style` | `style` (`dropdown`, `list`, `tile`, `radio`) and/or `multiSelect` | A Super Filter's look and single/multi-select | Super Filters only. `radio` is always single |
| `field` | `table`, `column` (needs `--fields`) | Points a Super Filter at another model column; every reference to the old field changes and any saved selection is cleared | Super Filters only. Never a measure or a date column. A header that was the old column name becomes the new one |

- A resized one-measure card re-lays out to its new size.
- No visual may overlap another once all edits are applied (background shapes
  excepted). Two visuals can swap places in the same spec.
- On a sheet saved with a fixed canvas in pixels (`sheet.json` `canvasStyle.dimension`
  `elementScalingUnit: "pixel"`, e.g. 1920x1080), positions are saved in pixels. The
  script converts regions and fractions to pixels by itself: give regions or 0-1
  fractions as usual, never pixel numbers (observed Nov 2026).
- Only a chart can change type. A table or text box is a different visual:
  offer to add the new chart beside it instead.
- Super Filters move, resize and re-place like any other visual. Their type can't
  change, and they can't be deleted here (see [Deleting a visual](#deleting-a-visual)).
  Adding one is covered by the Super Filter reference indexed in `SKILL.md`.
- Later edits in the same spec can name a visual by the header or title an
  earlier edit gave it.

> **Observed, not documented (Nov 2026).** Update Definition merges each visual
> it receives into the saved Plan. A changed `properties.json` is saved as sent,
> and parts that are not sent stay as they are. Moves, resizes, card re-layout,
> type changes (formatting kept or rebuilt) and retitles all rendered correctly
> in the editor. So did a Super Filter's new header, style and field.

## Deleting a visual

**Not supported.** A visual left out of an Update Definition stays in the Plan:
the service keeps its parts and puts back its sheet entry, even when the body has
exactly the shape the editor saves after a delete. The editor deletes visuals
through its own service call, which this skill cannot use. Say so and ask the
user to delete it in the Plan editor (select it, then Delete). Offer to do the
rest of the request (for example, add the replacement chart in a free region)
in the same update.

## Verify with a readback

Run `getdef` again (once, to `readback.json`), then `plan_chart.py visuals
--definition readback.json --sheet "<sheet>"`. Confirm each changed visual shows
its new region, type or title, and each added chart is listed. Report the
changes. Say a type change keeps the chart's formatting unless it was reset.

## Errors and troubleshooting

| Symptom | Fix |
|---|---|
| `matched 0 visuals` / `matched 2 visuals` | Run `visuals` and use the id, or ask which visual was meant |
| `overlaps … after the edits` | Pick a free region, or move the other visual in the same spec |
| `must stay within 0-1` | The new box runs off the canvas; use a region |
| `bucket 'PL', which PIE_CHART does not have` | The fields don't fit that type; suggest a type that takes them (`plan_chart.py types`). Changing fields is not supported |
| `needs a category field` | The new type needs an axis field the visual doesn't have (e.g. card → column) |
| `only a chart's type can change` | A table, text box or Super Filter: offer to add the new chart beside it |
| `'style' changes a Super Filter (slicer); this visual is not one` | `style` and `field` only apply to Super Filters |
| `deleting a visual is not supported` | Ask the user to delete it in the Plan editor; do the rest |
| `update` exit `3` or interrupted | Rerun with `--operation <id>`; never send the update again |
| Readback shows the old region or type | The write did not persist; report it, do not claim success |

## Must / Prefer / Avoid

### Must

- **Build the body only with `plan_chart.py edit`.** It changes only the named
  visuals' `properties.json`, and refuses if anything else would change.
- **Name each visual from `visuals`,** never by guess.
- **Echo before → after** for each visual, then send once and read back.

### Prefer

- **`place` with a grid region** over raw positions.
- **Keep formatting** on a type change; use `reset` only when the user asks for
  the default look.
- **One spec for the whole request:** edits and new charts in one update.

### Avoid

- **Deleting, hiding or rebuilding a sheet** to remove a visual.
- **Changing a chart's fields, colours, labels or formatting,** or moving a
  visual to another sheet: say they are not supported yet.
- **Hand-edited `position`, `dimension`, `chartType` or `visualState`.**

## Examples

### Example 1: move and resize

**Prompt:** "In `Budget 2027`, move the Revenue chart to the top right of
Overview and make it half the height."

**Flow:** `getdef`; `visuals --sheet Overview` finds `Revenue by region` at
`r4c1:r12c6`; spec `place` `[7, 2, 12, 6]`; `edit`; echo before → after; one
`update`; readback shows `r2c7:r6c12`.

### Example 2: change type

**Prompt:** "Make the Sales mix chart a donut."

**Flow:** `visuals` shows a `PIE_CHART` with `axis` + `AC`; spec `type`
`DONUT_CHART`; formatting kept; one update; readback shows `DONUT_CHART`.

### Example 3: remove and replace

**Prompt:** "Remove the pie and put a bar chart of Cost by Region there."

**Flow:** say a visual cannot be deleted through the API and ask the user to
delete the pie in the editor. Offer to add the bar chart now in a free region,
or in the pie's region once it is deleted. Send nothing until they choose.

### Example 4: refuse a restyle

**Prompt:** "Make the Revenue bars green."

**Flow:** colours are not supported. Send nothing, and say which changes are
supported (move, resize, type, title).

### Example 5: change a Super Filter

**Prompt:** "Rename the Region slicer to Market and make it a checkbox list."

**Flow:** `visuals` finds the `SUPER_FILTER` with header Region. The spec has
`title` "Market", then `style` "list". One update, then a readback showing
`facetViewType` `checkbox` and header "Market".
