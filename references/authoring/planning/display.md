<!-- Mode reference for the `plan-cli` skill. Loaded on demand from `SKILL.md` when the request sets how a Planning grid displays: column order, names, hiding and percent display, header text and a fitted header height, a role legend and role colours, number scaling, measure cards back at All, the grid's font, sizes and colours, or Arial on a grid, text box or tab navigator. -->

> **PRE-MUTATION REQUIREMENTS GATE (mandatory)**
> Before the write, the request must identify the workspace, the Plan, the
> Planning sheet whose grid already has fields, and what to set: the header's
> title (and description) for header text; the columns and the new order,
> names, hidden columns or percent columns for `columns`; the columns, or
> "every number column", for scaling; the font or the sizes in pixels for typography and
> sizing. If any of these is missing, such as "make the header nicer" with no
> text, ask one clarifying question and stop before any write. A request that
> names them IS the confirmation: echo the Plan `displayName` + `id`, the sheet
> and each change, then make the single write.

# plan-cli Planning display -- columns, header, scaling, fonts and sizes of a grid

> **Scope**: writes Planning grid state only, through `plan_planning.py format`:
> column order, headers, hidden columns and percent display (`columns`), one text header (title, optional description and role legend) with a height
> fitted to the text, role text colours, per-column Auto scaling, measure cards
> back at All, the grid's font, size and colours, and its column widths, row
> heights, label width, wrap and indent. Arial (default in a new app) is for the grid, text boxes
> and tab navigators. It never writes `headerFooterConfig`, never puts an image,
> logo, chart or KPI card in the header, never changes the grid-wide
> `numberFormatting.scalingFactor` and never changes a chart's or KPI card's font.
>
> **Status** (probe Plan, December 2026): all saved and read back. Shown in
> the editor: auto scaling, Arial, header colour, header text, legend and the
> fitted height. Widths, row heights and the card reset saved but were not
> inspected there. The header height uses Arial character widths, so it is an
> estimate. `columns` (order, hide, rename, percent) was saved and shown in the
> editor on a probe Plan (2026-12-09).
>
> **Permissions**: Update Definition needs read/write on the Plan and
> `Item.ReadWrite.All`. No model query is needed.

## Contents

- [Spec](#spec)
- [Column order, names, hiding and percent](#column-order-names-hiding-and-percent)
- [Header text and its height](#header-text-and-its-height)
- [Number scaling](#number-scaling)
- [Measure cards at All](#measure-cards-at-all)
- [Typography and Arial](#typography-and-arial)
- [Sizing](#sizing)
- [Refusals](#refusals)
- [Errors](#errors)

## Spec

All keys are optional; give at least one, with `sheet`. They chain with every
other `format` key and with other scripts' bodies (pass a body as
`--definition`), then one `plan_chart.py update`, one `getdef` readback and
`plan_planning.py check`.

```json
{
  "sheet": "Sales Plan",
  "headerText": { "title": "Sales targets 2027",
                  "description": "Type a target per category; Gap shows the distance to this year's sales.",
                  "legend": true },
  "scaling": "auto",
  "measureCards": "reset",
  "typography": { "font": "Arial", "size": 13, "headerSize": 14, "headerColor": "#1F4E79" },
  "sizing": { "measureWidths": { "Target": 120 }, "labelWidth": 180, "rowHeight": 28,
              "subtotalHeight": 30, "wrap": true, "indent": 12 }
}
```

```bash
python3 <skill>/scripts/plan_planning.py format --definition getdef.json --spec display.json --out body.json
```

## Column order, names, hiding and percent

```json
{"sheet": "Sales Estimate",
 "columns": {"rename": {"Forecast Units": "Current Forecast Units"},
             "hide": ["Actual Units"], "show": [],
             "order": ["Estimated Units", "Current Forecast Units", "Variance %"],
             "percent": ["Variance %", {"column": "Share", "decimals": 2}]}}
```

Headers match case-insensitively, by the current header or the new one a
`rename` gives in the same request. `columns` runs first, so other `format`
keys in that request use the new headers. Applying the same request again
changes nothing.

| Key | Writes |
|---|---|
| `rename` | `visualState.manage_measures[].label`. An input, formula or Forecast column also renames its `dataInput.json` record (`name`, `columnMeta.label`, an input's `title`); a model value's header is its Values assignment's `customName`, which is written too (`name`, `columnName`, ids and its record keep the model's name). Rule names (`highlightedMeasureName`, `basedOnMeasureName`) follow. Saved formulas use `M_<id>`, so they keep working; new formulas use the new header |
| `hide` / `show` | `manage_measures[].visible` false / true |
| `order` | `manage_measures[].order`, renumbered 0..n-1. List visible columns; unlisted visible columns follow in their current order and hidden columns keep their slots |
| `percent` | One `{"format": {"10": true, "11": <decimals>}, "order": <next>}` in `formatConfig.measure[<column id>]`; decimals 0-6, default 1. Number columns only (model values, Number inputs, formulas, Forecasts) |

Ids, totals (`aggregation_config`), other format operations, measure groups and
saved views are kept. Hiding a column a Forecast reads its actuals from is
safe: it links by id, and the closed periods still showed actuals in the editor
(2026-12-09); the report notes it. A percent column is skipped by a later `"scaling": "auto"`.

Refused: a header used twice or containing `[ ] { }`; renaming a column
another sheet shows as a From Sheets column; hiding every column; a column in
both `hide` and `show`; ordering a hidden column; hiding, showing or
reordering on a grid with measure groups (set them again with `measureGroups`
and `replace`), or `columns` with `measureGroups` in one request; percent on a
text, date, select, person or checkbox column, or on a column that already has
scaling.

## Header text and its height

`headerText` writes **one TEXT element** in
`visualState.chartCustomTitle.customTitle.elements` (it replaces the editor's
default title, which shows field names) and sets `visualState.showHeaderFooter`
to true. Keys: `title` (required, up to 120 characters), `description` (up to
400), `legend` (true adds a line naming the column roles present and colours
each column's text by role), `width` (pixels, when the grid is narrower than the
saved header) and `font` (`"Arial"`, else the grid's own font).

| Role | Columns | Text colour (operation `"3"`) |
|---|---|---|
| Input | Number and other inputs, Forecast | `#9A5B00` |
| Formula | Formula columns | `#6A3D9A` |
| Model value | Model measures and summed columns | `#1F4E79` |
| From another sheet | From Sheets and Blend columns | `#00695C` |

A role colour is one `{"format": {"3": "<hex>"}, "order": n}` operation in
`visualState.formatConfig.measure[<column id>]`, after every existing operation.
A column that already has a text colour keeps it (reported as `kept`).

The height is fitted to the text and written in **all four places** (`check`
flags a header whose outer and container heights differ, or whose text box is
taller than the header):

| Place under `visualState.chartCustomTitle` | Value |
|---|---|
| `customTitleHeight` | the height, a number |
| `customTitle.containerMeta.height` | the same number |
| `customTitle.elements[0].dimension.height` | the same height as a string |
| `customTitle.elements[0].layout.h` | the height divided by 10 |

How the height is found: the header width (the saved header width, or `width`)
less 32 pixels; each paragraph's words wrapped with Arial character widths
(bold runs use bold widths; a font size comes from the innermost `font-size`,
else 13 px); each paragraph adds its lines x its largest font size x 1.15; then
`max(8, 8%)` more, rounded up to the next 10 pixels (30 to 400). The widths come
from `assets/planning/arial-metrics.json`. A grid shown in another font gets an
estimate; check the rendered header.

`header` also works on a saved header: `{"fit": true, "width": 1200}` refits a
TEXT header to its text, and `{"height": 80}` sets a height without measuring.
Both write all four places (a header of several editor-made elements keeps its
elements' own heights). Fitting the editor's default title is refused: it shows
field names that are only known when the grid loads.

## Number scaling

`"scaling": "auto"` gives every numeric column (model values, Number inputs and
numeric formulas) the editor's per-column **Auto** scaling: one
`{"format": {"13": "auto"}, "order": n}` operation in
`visualState.formatConfig.measure[<column id>]`. A list of headers
(`["Revenue", "Target"]`) limits it to those columns. Columns that already have a
scaling operation, or a percent one (`"10"`), keep it. `autoFixed` is the
grid-wide `numberFormatting.scalingFactor`; it is refused here and never
changed. Values, inputs and formulas are not rescaled.

## Measure cards at All

`"measureCards": "reset"` adds a filter card for any model measure in Values
that has none (as `"measureCards": true` does), then clears every measure card's
selection: `filter: []` and null `alphaNumericValues`, shown as "is (All)".
Dimension cards and the storage Context keep their selections.

## Typography and Arial

`typography` keys: `font` (`"Arial"` or `"Segoe UI"`, the editor's default),
`size` (8 to 32), `headerSize` (8 to 32), `headerColor` and `textColor` (hex).
They are merged into a **complete** `visualState.globalStyles`: missing keys come
from the editor's defaults and saved keys are kept, so the grid never gets a
fragment. A column with its own font (operation `"4"`) keeps it; the report
names it.

Arial is the default in a new app (Connected delivery reference, Application defaults; the user can opt out); on an existing grid write it only when the user asks.

| Visual | How |
|---|---|
| Planning grid | `typography.font: "Arial"`; the header with `headerText.font: "Arial"` |
| Text box | `plan_chart.py edit` with `{"op": "font", "visual": "<title>", "font": "Arial"}`; a new one with `"font": "Arial"` in its `add` item |
| Tab navigator | `plan_navtree.py style` with `"font": "Arial"` (Navigation and trees reference) |
| Chart or KPI card | Refused: its font lives in the chart's style settings, which the chart rebuilds when it loads |

Chain the three commands (each takes the previous body as `--definition`) and
send one update.

## Sizing

| Key | Writes | Range |
|---|---|---|
| `measureWidths` | `visualState.measureAttributes[<column id>].width`, per column header | 20-1000 px |
| `columnWidth` | `layoutSizes.tableWidth` (every value column) | 20-1000 px |
| `labelWidth` | `layoutSizes.labelWidth` (the row label column) | 20-1000 px |
| `widthPreference` | `layoutSizes.preferedWidthSelection`: `measure` or `column` | |
| `rowHeight` | `globalStyles.rowHeight` and `row_height_config.default_row_height` | 16-200 px |
| `subtotalHeight` | `row_height_config.sub_total_row_height` | 16-200 px |
| `wrap` | `auto_fit_options.wrapCols` | true or false |
| `indent` | `gridStyles.indentSpacing` | 0-60 px |

`layoutSizes`, `globalStyles` and `gridStyles` are merged with the editor's
defaults, like typography. Whole pixels only.

> **Observed, not documented.** These keys come from editor-saved grids; a
> probe Plan saved them as sent (December 2026); their look was not inspected.

## Refusals

| Request | Answer |
|---|---|
| An image, logo, chart or KPI card in the header, or a footer | Not supported: the header holds one text element here |
| A saved header with several elements (an image beside text) | Changed in the editor only |
| `autoFixed` scaling, a fixed divisor such as millions by default | Not written; per-column Auto only |
| Arial or another font on a chart or KPI card | Refused: chart style settings are rebuilt when the chart loads |
| A font other than Arial or Segoe UI | Not supported yet |
| Writing `headerFooterConfig` | Never written |

## Errors

| Message contains | Do this |
|---|---|
| `has no saved header` | Fill the grid with `add-grid` first |
| `default title` | Write the header with `headerText` instead of `fit` |
| `needs ... px, more than 400` | Shorten the description |
| `change this one in the editor` | The saved header has several elements; leave it |
| `drop 'header'` | `headerText` fits the height itself; send one of the two |
| `is not a Number column` / `is not one column of this grid` | Use a header from the grid's column list |
| `already has a column named` / `two columns would be named` | Pick a header no other column has |
| `measure groups` (with `columns`) | Change the order through `measureGroups` with `replace` |
