<!-- Mode reference for the `plan-cli` skill. Loaded on demand from `SKILL.md` when the request shows, embeds or places a Planning grid on an Intelligence sheet, or moves or resizes a grid already embedded there. -->

> **PRE-MUTATION REQUIREMENTS GATE (mandatory)**
> Before the write, the request must identify the workspace, the Plan, the
> Planning sheet whose grid is shown, the Intelligence sheet it goes on (an
> existing one or a new one's name) and where on that sheet it goes. If any is
> missing or ambiguous (for example the Plan has several Planning sheets and the
> request names none), ask one clarifying question and stop before any write. A
> request that names them IS the confirmation: echo the Plan `displayName` + `id`,
> the owner sheet, the target sheet and the region, then make the single write.

# Plan embedded Planning grids

Show a Planning grid that already has fields on an Intelligence sheet, beside charts
and Super Filters. The grid is not copied: it stays on its Planning sheet, and the
Intelligence sheet shows the same grid with the same values and inputs. The item goes
in the same `charts` list as charts and is built by `scripts/plan_chart.py add`; read
`references/authoring/intelligence/charts.md` for the shared flow (`getdef`, `add`,
one `update`, readback). A spec that holds only text boxes and embedded grids needs
no `--fields`; add `fields` as usual when it also holds a chart, table or Super Filter.

## Contents

- [What an embedded grid is](#what-an-embedded-grid-is)
- [Spec](#spec)
- [The flow](#the-flow)
- [Move or resize an embedded grid](#move-or-resize-an-embedded-grid)
- [Readback and check](#readback-and-check)
- [Hide the Planning sheet behind a dashboard](#hide-the-planning-sheet-behind-a-dashboard)
- [Refusals](#refusals)
- [Must / Avoid](#must--avoid)
- [Examples](#examples)

## What an embedded grid is

Observed, not documented (Plan editor ground truth and a live Update Definition,
December 2026; the published schema does not describe it). The embedded grid
rendered with the owner's exact values in Reading mode.

- The **owner** Planning sheet keeps the grid and every part of it (`properties.json`,
  `dataInput.json` and the rest) and its entry
  `{"isEmbedded": false, "visualId": "<grid id>", "visualType": "PLANNING"}`.
- The **Intelligence** sheet registers the same id as
  `{"isEmbedded": true, "visualId": "<grid id>", "visualType": "PLANNING"}` and has no
  `visuals/<grid id>/` folder.
- The Intelligence sheet's `sheet.json` lists the grid's box in
  `properties.reactiveVisualProperties`: `{visualId, properties: {position, dimension,
  originEntityId, lockAspectRatio, visualInteractions, visualStyles}}`, in 0-1 canvas
  fractions. `originEntityId` is the owner sheet's 1-based position in the Plan's sheet
  list. The script computes it and `check` verifies it.
- The service keeps this `sheet.json`, even on a sheet the API created. When the
  sheet has none, the script writes the editor's defaults; when it has one, the
  script adds the entry and keeps everything else.

## Spec

```json
{ "sheet": "Overview",
  "charts": [
    { "type": "PLANNING_GRID", "sheet": "Planning 1", "region": [1, 7, 12, 12] } ] }
```

- Top-level `sheet` is the target Intelligence sheet. Use `"newSheet": "Budget view"`
  instead to add a new Intelligence sheet with the items in the same update.
- The item's `sheet` is the owner Planning sheet (name or id). Its grid must have
  fields; fill an empty grid first (Planning grid reference in the `SKILL.md` index).
- `region` is `[c1, r1, c2, r2]` on the 12x12 grid, as for charts (or
  `position` + `size` in fractions). It may not overlap another visual. Charts and Super
  Filters in the same list are checked against it, and charts without a region are
  placed below it.
- No other keys: the grid's title, columns and formatting belong to the owner.

## The flow

1. Resolve the Plan; `getdef` once into a new folder.
2. Write the spec; `python3 <skill>/scripts/plan_chart.py add --definition getdef.json --spec
   embed.json --out body.json` (with `--fields` only when charts, tables or Super
   Filters are added too). Its report gives the owner, `originEntityId` and whether
   `sheet.json` was created or merged.
3. Echo the report, then send once: `plan_chart.py update --body body.json`.
4. Read back and check (below).

## Move or resize an embedded grid

Use the brownfield flow: `plan_chart.py visuals` lists the grid as `PLANNING` with
its owner (`embedded from: Planning 1`); name it by its id or the owner sheet's
name. `edit` ops `move`, `resize` and `place` change only that grid's box in
`sheet.json`, and the overlap check covers it. Other ops are refused: the grid's
columns, rules and formatting change on its Planning sheet (Planning columns and
format references).

## Readback and check

Run `getdef` again, then `python3 <skill>/scripts/plan_planning.py check --definition
readback.json`. It checks that each embedded id resolves to a Planning grid whose
parts live under another sheet, that the sheet's `sheet.json` has one entry for it
with geometry inside the canvas and `originEntityId` equal to the owner's position,
and that no owner part was copied. Also run `python3 <skill>/scripts/plan_sheet.py check
--body body.json --definition readback.json` to confirm every sent part was kept
(the service may list the embedded grid first in the sheet's visuals; the check
ignores that order). Report the Plan, the owner and target sheets and the region.

## Hide the Planning sheet behind a dashboard

When planners should work on the dashboard only, hide the owner Planning sheet:
its grid keeps working on the dashboard, and hidden sheets drop off the tabs and
the Home cards.

```bash
python3 <skill>/scripts/plan_sheet.py hide-owners --definition getdef.json --spec hide.json --out body.json
```

The spec is `{"dashboard": "Overview"}` (every Planning sheet whose grid that
sheet shows) or `{"sheets": ["Sales Plan"]}`. Only `definition.json` changes
(`isHidden: true`). It refuses a sheet that is not a Planning sheet and one whose
grid is on no visible dashboard, and reports sheets already hidden and any tab
navigator that would list hidden sheets (`destinationType.hidden` not false). The
API cannot show a hidden sheet again (only the editor can): say so in the echo.
Send one `plan_chart.py update`, read back with `getdef`, then `plan_sheet.py
check --body body.json --definition readback.json`.

## Refusals

| Request | The script says | Reply |
|---|---|---|
| Target is a Planning sheet | `... is PLANNING; charts go on an Intelligence ...` | Ask for an Intelligence sheet or offer a new one |
| Owner sheet missing, not a Planning sheet, or its grid has no fields | `matched 0 sheets` / `is a REPORTING sheet` / `has no fields yet` | Name the Planning sheets; offer to fill the grid first |
| Grid already on that sheet | `already on this sheet` | Offer to move or resize it |
| Overlap or region outside 1-12 | `overlaps ...` / `must have 1 <= c1 ...` | Pick a free region |
| Pixel canvas | `canvas is in pixels` | Not verified there: send nothing |

## Must / Avoid

- Must build the body with `plan_chart.py add` (or `edit` to move); never write the
  registry entry or `sheet.json` by hand.
- Must keep the owner Planning sheet where it is: `plan_editor.py` refuses a sheet
  order that moves it, and deleting or reordering sheets before it would break the
  placement.
- Avoid copying the grid's parts, embedding a grid twice on one sheet, or treating the
  embedded grid as a chart (no title, type or field edits).

## Examples

- "Show the Planning 1 grid on the Overview sheet, bottom half." -> `add` with
  `{"type": "PLANNING_GRID", "sheet": "Planning 1", "region": [1, 7, 12, 12]}`, one
  update, readback and `check`.
- "Make a new Intelligence sheet called Budget view with the Planning 2 grid on the
  left and a column chart of Revenue by Region on the right." -> one `add` with
  `"newSheet": "Budget view"`, the grid at `[1, 1, 6, 12]` and the chart at
  `[7, 1, 12, 12]` (`--fields` for the chart).
- "Move the embedded grid on Overview to the top." -> brownfield `edit` with
  `{"op": "place", "visual": "Planning 1", "region": [1, 1, 12, 6]}`.
- "Embed the grid on Planning 1." (target not named) -> ask which Intelligence sheet,
  or whether to add a new one; send nothing.
- "Put the Planning 1 grid on the Planning 2 sheet." -> refuse: a grid is embedded on
  an Intelligence sheet; offer one. Send nothing.
