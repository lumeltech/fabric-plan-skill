<!-- Mode reference for the `plan-cli` skill. Loaded on demand from `SKILL.md` when the request adds page tabs (a Page Navigator) or a decomposition tree to a Plan's Intelligence sheet, or changes the colours or font of existing tabs. -->

> **PRE-MUTATION REQUIREMENTS GATE (mandatory)**
> Before the write, the request must identify the workspace, the Plan and the
> Intelligence sheet; for a decomposition tree also the measure and at least one
> column to break it down by. If any is missing or ambiguous, ask one clarifying
> question and stop before any write. A request that names them IS the
> confirmation: echo the Plan `displayName` + `id`, the sheet, the visuals and
> their fields, then make the single write.

# Plan Page Navigators and Decomposition Trees

Add a Page Navigator (a row of tabs that opens each sheet) or a decomposition tree
(a measure broken down level by level) to an Intelligence sheet. Both go in the
same `charts` list as charts, tables and text boxes and are built by
`scripts/plan_chart.py add`, which uses `scripts/plan_navtree.py`. Read
`references/authoring/intelligence/charts.md` for the shared flow (`getdef`,
`fields`, `add`, one `update`, readback) and the 12x12 layout grid. A spec that
holds only a navigator needs no `--fields`; a tree reads model fields, so run
`fields` and pass `--fields`.

## Contents

- [Scope](#scope)
- [Observed, not documented (December 2026)](#observed-not-documented-december-2026)
- [Spec](#spec)
- [Placement](#placement)
- [Brownfield](#brownfield)
- [Restyle a tab navigator](#restyle-a-tab-navigator)
- [Readback](#readback)
- [Errors](#errors)
- [Must / Prefer / Avoid](#must--prefer--avoid)
- [Examples](#examples)

## Scope

| Request | Supported |
|---|---|
| Tabs for every sheet of the Plan (Page Navigator) | Yes: `{"type": "PAGE_NAVIGATOR"}` |
| Tabs for chosen sheets only | No. The navigator needs page ids the public API does not expose; sheet ids leave it showing "No destination selected". Offer the all-sheets navigator |
| Button-style navigator, bookmark navigator, a single "go to sheet" button | No, not supported yet. Offer the tab navigator |
| Decomposition tree: one measure, 1-6 column levels in drill order | Yes: `{"type": "DECOMPOSITION_TREE"}` |
| Organization tree (parent-child hierarchy) | No, not supported yet: it saves but shows a flat list, without its parent links. Offer a decomposition tree or a table |
| Move, resize or re-place an existing navigator or tree | Yes, with `plan_chart.py edit` |
| New colours (normal and current-sheet tabs) or Arial on an existing tab navigator | Yes, with `plan_navtree.py style` (below) |
| Rename tabs, hover/pressed looks, change a navigator's pages or a tree's levels or measure | No. Offer to add a new one beside it |

## Observed, not documented (December 2026)

The public Plan definition schema does not describe these visuals. The shapes below
were saved by the Plan editor, sent back through the public Update Definition,
saved exactly as sent and rendered in Reading mode.

- **Page Navigator:** registered in the sheet's `workloadItemEntityVisuals` as
  `BI_RUNTIME_INPUT`; its `properties.json` has `visualType: 203` and
  `visualState.navigatorState` of type `PAGE_NAVIGATOR_TABS` with no
  `selectedPages`. It shows a tab for every sheet, highlights the current sheet,
  and a click opens that sheet. A new sheet added later also gets a tab.
- **Decomposition tree:** registered as `TREE`; `visualType: 25` and `chartType:
  DECOMPOSITION_TREE`, both at the top level and in `visualState.chartType`. The
  levels are pivot assignments in bucket `rows` (in drill order) and the measure
  is one assignment in bucket `ameasure`; each field also has a filter card in
  `superFilterAssignments`, as the editor writes. The tree shows the measure's
  total at the root and splits it by the first level, then the next.
- **Tenant setting:** a decomposition tree shows only when the tenant's
  decomposition tree setting is on; when it is off, the tree is not shown.
  Report the tree as saved and say it appears only when that setting is on;
  do not promise that it renders.

Never write these visuals' `visualState`, ids or `selectedPages` by hand. The
script copies the saved shapes.

## Spec

```json
{"sheet": "Overview", "charts": [
  {"type": "PAGE_NAVIGATOR", "region": [1, 1, 12, 1]},
  {"type": "DECOMPOSITION_TREE", "title": "Trips breakdown", "region": [1, 2, 12, 12],
   "levels": [{"table": "Trips", "column": "Payment Type"},
              {"table": "Trips", "column": "Vendor"}],
   "measure": {"table": "Trips", "measure": "Total Trips"}}
]}
```

Page Navigator keys:

| Key | Required | Notes |
|---|---|---|
| `type` | yes | `"PAGE_NAVIGATOR"` |
| `region` | yes, or `position` + `size` | Never placed automatically; a strip such as `[1, 1, 12, 1]` |
| `title` | no | Name in the editor's layer list; default `Page Navigator`. Not shown on the tabs |

`pages`, `selectedPages`, `sheets`, `destinations`, `buttons` and `style` are
refused (see Scope). Any other key is an error: a navigator has no model fields.

Decomposition tree keys:

| Key | Required | Notes |
|---|---|---|
| `type` | yes | `"DECOMPOSITION_TREE"` |
| `levels` | yes | 1-6 `{table, column}`, in the order the user drills down. Each a different model column; no measure; no date column |
| `measure` | yes | `{table, measure}` for a model measure, or `{table, column}` for a number column (summed: `"aggregation": "sum"` is the default and the only value) |
| `region` | no | Or `position` + `size`; without either the tree is placed in the free space below the other visuals |
| `title` | no | Name in the editor's layer list; default `Decomposition tree` |

A summed column is saved as the editor saves it: `aggregationType: sum`,
`customName` "Sum of <column>" and its `measureGuid`. A field hidden in the model
is allowed and reported in `notes`, like on a chart. The tree is not a chart type:
an existing chart cannot be retyped into a tree, and a tree cannot be retyped.

## Placement

Both visuals take part in the overlap and canvas checks like any chart. A
navigator usually sits in row 1 across the sheet (`[1, 1, 12, 1]`) or down the
left edge (`[1, 1, 2, 12]`); a tree needs room to open sideways, at least half the
sheet's width (for example `[1, 3, 12, 12]`). If the sheet already has visuals
and the user names no place, ask where it goes.

## Brownfield

`plan_chart.py visuals` lists a navigator as `PAGE_NAVIGATOR` and a tree as
`DECOMPOSITION_TREE` (an organization tree made in the editor as
`ORGANIZATION_TREE`), with the tree's fields. `plan_chart.py edit` with `move`,
`resize` or `place` changes only that visual's position and size; `title`, `type`,
`style` and `field` are refused for both (a navigator's look changes below).

## Restyle a tab navigator

`plan_navtree.py style` changes only `navigatorState.style` of an existing tab
navigator (one the editor or this skill made): `default` sets the normal tabs and
`active` the current sheet's tab, each with any of `fill`, `text`, `border` and
`icon` as hex colours, merged into the saved `DEFAULT` and `ACTIVE` `shapeState`
(`fill.fillColor`, `text.fontColor`, `border.color`, `icon.color`). `font:
"Arial"` sets the tab text font (a navigator added by this skill is already Arial). Name the navigator with
`navigator` (its id or layer title) when the sheet has several.

```json
{ "sheet": "Overview", "default": { "fill": "#F3F6FA", "text": "#1F2937", "border": "#C9D3E0" },
  "active": { "fill": "#1F4E79", "text": "#FFFFFF" } }
```

```bash
python3 <skill>/scripts/plan_navtree.py style --definition getdef.json --spec style.json --out body.json
```

One `plan_chart.py update`, a `getdef` readback and `plan_sheet.py check --body
body.json --definition readback.json`. Status: saved; the tab renderer is the one
already seen working. Refused: renaming tabs (`labels`, `rename`; a tab shows its
sheet's name), button or bookmark types, pages, hover and pressed looks, and
other fonts.

## Readback

Run `plan_chart.py getdef` once more (to `readback.json`) and confirm:

- the sheet's registry lists the navigator as `BI_RUNTIME_INPUT` and the tree as
  `TREE`, with the `visualId`s `add` reported;
- the navigator's `navigatorState.type` is `PAGE_NAVIGATOR_TABS` with no
  `selectedPages`;
- the tree's `chartType` and `visualState.chartType` are `DECOMPOSITION_TREE`,
  with the `rows` levels and the `ameasure` field `add` reported;
- `python3 <skill>/scripts/plan_planning.py check --definition readback.json` reports no
  navigator or tree problem.

## Errors

| Message | Fix |
|---|---|
| `a Page Navigator needs a 'region'` | Add a `region` (or `position` and `size`) |
| `a navigator over chosen sheets is not supported` | Offer the all-sheets navigator; send nothing until the user agrees |
| `a button-style navigator is not supported yet` | Offer the tab navigator |
| `an organization tree is not supported yet` | Offer a decomposition tree or a table |
| `'levels' must list ...` / `at most 6` | Give 1-6 columns in drill order |
| `... is already a level` | Each level is a different column |
| `a level is a column, not a measure` | Put the measure in `measure` |
| `needs a 'measure'` | Ask which measure to break down |
| `... is a date column` | Date levels are not verified; use a text or number column |
| `only a summed column was verified` | Use `"aggregation": "sum"` or a model measure |
| `... number column or a model measure` | A summed `measure` column must be numeric |
| `... can only be moved, resized or re-placed here` | Offer a new visual beside it |
| `... overlaps ...` | Choose a free region |

## Must / Prefer / Avoid

### Must

- Build both with `scripts/plan_chart.py add` in the same update as any other
  visuals for the sheet; never write their parts by hand.
- Give a navigator a `region` (or `position` and `size`).
- Say that a decomposition tree shows only when the tenant's decomposition tree
  setting is on.
- Refuse chosen-sheet navigators, button navigators and organization trees in
  plain words, and send nothing for them.

### Prefer

- One navigator per sheet, across the top.
- Two or three tree levels, coarse to fine, unless the user asks for more.

### Avoid

- Do NOT pass sheet ids, names or `selectedPages` to a navigator.
- Do NOT claim a tree renders, or that chosen sheets were added as tabs.

## Examples

### Example 1 -- Tabs and a tree

**Prompt:** "On Overview, add tabs to move between sheets and a decomposition tree
of Revenue by Region then Product."

**Flow:** `getdef` once, `fields`, `add --fields` with a `PAGE_NAVIGATOR` at
`[1, 1, 12, 1]` and a `DECOMPOSITION_TREE` with levels Region, Product and measure
Revenue below it. One update, readback, `plan_planning.py check`. Report that the
tabs list every sheet and that the tree shows when the tenant's decomposition tree
setting is on.

### Example 2 -- Chosen sheets (refuse)

**Prompt:** "Add tabs on Overview that go only to Budget and Forecast."

**Flow:** send nothing. Say a navigator over chosen sheets is not supported (it
needs page ids the public API does not expose) and offer tabs for every sheet.

### Example 3 -- Organization tree (refuse)

**Prompt:** "Add an org chart of employees by manager to the People sheet."

**Flow:** send nothing. Say an organization tree is not supported yet (it shows as
a flat list, without its parent links) and offer a decomposition tree or a table.

### Example 4 -- Move a tree

**Prompt:** "Move the decomposition tree on Overview to the right half."

**Flow:** `getdef`, `visuals` to find it, `edit` with `place` and region
`[7, 2, 12, 12]` (checked for overlap), one update, readback.
