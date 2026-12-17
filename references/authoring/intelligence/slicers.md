<!-- Mode reference for the `plan-cli` skill. Loaded on demand when adding or configuring a Super Filter on an Intelligence sheet. -->

> **PRE-MUTATION REQUIREMENTS GATE (mandatory)**
> Before the write, the request must identify the workspace, the Plan, the
> Intelligence sheet and, for each new slicer, its mode and verified model fields.
> Facet remains the default. For an existing slicer, resolve its visual ID and
> retain its fields unless the user requests rebinding. If a requested
> field is missing, has the wrong role, or matches nothing or several fields
> (`plan_chart.py fields --search`), ask one clarifying question and stop before
> any write. A request that names them IS the confirmation: echo the Plan
> `displayName` + `id`, the sheet and each slicer (column, style, place), then
> make the single write.

# Plan Super Filters: Creation, Modes and Native Settings

> **Scope**: creates Super Filters through `plan_chart.py add`, and configures,
> rebinds or switches existing filters through `plan_editor.py`. Both build one
> public Update Definition body. A requested mode switch clears the current
> selection; settings-only edits preserve it. This helper does not author new
> value selections, create Edit Interactions, or write sheet-level filters.
>
> **Permissions**: as for the charts reference indexed in `SKILL.md`.

## Contents

- [What a Super Filter is](#what-a-super-filter-is)
- [Native template coverage](#native-template-coverage)
- [Modes and Field Conditions](#modes-and-field-conditions)
- [Historical Capability Coverage](#historical-capability-coverage)
- [Remaining Limitations](#remaining-limitations)
- [Add a slicer](#add-a-slicer)
- [Configure native settings](#configure-native-settings)
- [Placement](#placement)
- [Verify with a readback](#verify-with-a-readback)

## What a Super Filter is

[Use Super Filter](https://learn.microsoft.com/fabric/iq/plan/intelligence-how-to-start-with-super-filters)
describes the visual. It has 8 filter types: Calendar, Facet, Hierarchy,
Measure, TreeMap, Numeric, Alphanumeric and Play Axis. The editor suggests one
from the field, and the user can change it in the Format pane. **This flow builds
the Facet type by default**. Explicit native modes and their binding conditions
are listed below. Mode appearance is not the mode switch itself.

A Super Filter is its own visual (`visualType: 60`, registered as
`SUPER_FILTER`). Its `properties.json` holds:
- verified fields in `category` and, with a matching native template, `measure`;
- native `superFilterAssignments` with their filter IDs, nested field metadata,
  mode configuration and selection separately;
- the look in `visualState`.

[Plan definition](https://learn.microsoft.com/rest/api/fabric/articles/item-management/definitions/plan-definition)
names the `superFilterAssignments` and `configuration` fields but not their
values. With no Edit Interactions, a Super Filter filters every visual on the
sheet, and those visuals react to the selection in their titles and labels
([filter context](https://learn.microsoft.com/fabric/iq/plan/intelligence-how-to-configure-filter-context)).
`scripts/plan_chart.py` builds it from a bundled template captured from the
editor. Never write these parts by hand.

> **Observed, not documented (Nov 2026).** These keys are not in Learn, and were
> confirmed on probe Plans:
> - **Style:** `visualState.facetSettings.facetViewType` (`dropdown`, `checkbox`,
>   `tile`, `radio`).
> - **Single or multi-select:** `facetSettings.singleSelect`.
>   `configuration.singleSelect` alone does not change it.
> - **Header:** `visualState.toolbarSettings.customTitleText`, else the field
>   name. `configuration.name` is not shown.
>
> Slicers built this way saved as sent, rendered, filtered the charts on their
> sheet, and narrowed each other's values (cascade).

## Native template coverage

The [native template](../../../assets/charts/slicer-base.json) contains the
persisted visual-store configuration containers, not an `ISuperFiltersSchema`
object. Its original editor-saved Facet settings retain the probe evidence above.
Additional native default containers are source-checked and builder-tested only;
their live persistence and rendered behavior have not been verified.

The capability matrix below lists native paths relative to `properties.visualState`.
Empty maps and lists are intentional; do not invent presets, rules or selections.
`categoryStyles` is keyed by assigned field ID, never `all`. Native `sortAs`
values are lowercase `ascending` / `descending`; `sortBy:"none"` selects the
default field. Numeric active bounds live separately in `measureFilter` and
`alphaNumericFilter`; those and `facetTextArea` are not appearance inputs.

The helper accepts native `visualState` patches at creation and through the
Brownfield advanced (SKILL.md index) for existing or copied Super Filters.
It can add known native settings missing from older definitions without filling
unrequested defaults or removing saved siblings. Unknown keys and AI aliases are
rejected. The additional modes are source-checked and locally tested, not newly
live-verified or proof every AI-schema field is API-supported. Verify with Get Definition.

## Modes and Field Conditions

Use `mode` on a new `SLICER`, or `slicerMode` on a `plan_editor.py` visual edit
or template copy. These are helper inputs, not fields to save in `visualState`.
The helper coordinates native flags and `configuration.visualType`; never send
`generalSettings.visualType`, `aiState` or a Planning state API command.

| Mode | Required bindings and initialization |
|---|---|
| `FACET` | One or more non-date category columns; dropdown, list, tile and radio are Facet styles |
| `HIERARCHY` | Ordered non-date category columns; provide every requested level in `fields`. A single level is valid |
| `TREEMAP` | Non-date category columns; native map view, not a Facet tile style |
| `PLAYAXIS` | Non-date category columns; the first category is the animation category; no presets |
| `DATE` | Exactly one DateTime category and no other categories |
| `DATE_FACET` | At least one DateTime category; Facet flags plus date configuration |
| `DATE_HIERARCHY`, `DATE_TREEMAP` | DateTime and non-date categories; date-only bindings otherwise resolve to `DATE` |
| `MEASURE` | A numeric category or an already initialized numeric measure. A numeric-column slider can be created from the bundled template |
| `MEASURE_TREEMAP` | Categories and an initialized numeric measure; requires a native measure-filter assignment template |

All field changes require `--fields` from the Plan's bound model. Every category
is a column without aggregation; measure fields must be numeric. New categories
use a saved single-category assignment template. New measure-filter assignment
initialization and measure-only creation are not implemented. Existing measure
templates can be copied or rebound without inventing their configuration.

Creation with explicit fields:

```json
{"sheet":"Sales","charts":[{"type":"SLICER","mode":"HIERARCHY",
  "fields":[{"bucket":"category","table":"Orders","column":"Region"},
            {"bucket":"category","table":"Orders","column":"Country"}],
  "region":[1,1,4,3]}]}
```

Switch an existing filter and add a verified level atomically:

```json
{"sheet":"Sales","visuals":[{"id":"<resolved-slicer-id>","slicerMode":"HIERARCHY",
  "fields":[{"bucket":"category","table":"Orders","column":"Region"},
            {"bucket":"category","table":"Orders","column":"Country"}]}]}
```

Omit `fields` when the saved bindings already fit the requested mode. Keep the
visual and retained filter IDs, registration, position, size, groups and unrelated
settings. A real mode change clears executable assignments and native selection
carriers but retains preset definitions. Repeating the current mode does not
clear selection; a no-change edit is not sent. Do not switch mode as a side
effect of styling or selecting values. Explain selection clearing before writing.

## Historical Capability Coverage

The earlier runtime guide's conditions translate to native saved fields as follows.
An absent known configuration field is not an API-capability refusal.

| Earlier capability | Native support and condition |
|---|---|
| General mode and custom labels | `mode` / `slicerMode`; `filterHiddenSettings.customCategoryLabels` keyed by verified category/value IDs |
| Facet appearance and selection behavior | `facetSettings`; radio requires single-select. Other modes use their own appearance sections |
| Hierarchy/tree and treemap appearance | `hierarchySettings`; tree versus map is set by the mode operation |
| Calendar/date appearance | `dateSettings`, date modes only; never infer or query current business date ranges from a definition |
| Numeric appearance | `measureFilterSettings`, `MEASURE` / `MEASURE_TREEMAP` only. Active bounds are not authored |
| Play Axis interval, looping and controls | `playAxisSettings`, `PLAYAXIS` only |
| Category progress bars | Native `showProgressBar`, `progressBarColor` and `enableCategoryProgressbar` settings; do not substitute a runtime command |
| Toolbar/title/search/clear/rename/saved-filter UI | `toolbarSettings`; UI enablement is not authoring a saved selection |
| Bulk copy/paste UI | Native toolbar settings. Height 200-700, width 300-1200; x 0-1000 and y 0-500 only with `massFilterCenterAligned:false` |
| Title and preset text sizes | `toolbarSettings.titleFontSize` 5-20; `presetSettings.presetsFontSize` 5-15 |
| Sort, Top N and variance | `sortSettings`, `rankSettings`, `varianceSettings`; use real assigned fields/measures, not fabricated names or values |
| Number formatting | `numberFormatting`; retained native format settings, not business-value changes |
| Shared/category styling, interaction colors and compact popup | `categoryCustomizeSettings`, `categoryStyles`, `interactionStateSettings`, `minModeSettings`; category and node customization cannot both be enabled |
| Conditional formatting | `cfSettings.rules`: native `cfTitle` and `cfFormatBy`, unique IDs and complete retained arrays. Classification bounds are numeric or null; supply native color and icon |
| Preset appearance, definitions and grouping | `presetSettings`, `filterHiddenSettings.customPresets` / `groupedPresets`; no presets for Play Axis, date presets only in date modes, no rank/measure presets in date modes |
| Formatting presets | Native `type:"alert"`; `cfPresetRules` must identify saved formatting rules. Grouping must identify unique saved preset keys |
| Data handling/select-all/detail mapping | Native `displaySettings`, including `hideBlank`, formats, image-data enablement and select-all label. Detail mapping does not apply to `DATE`, `MEASURE` or `MEASURE_TREEMAP`; structured detail arrays still require a supported item schema |
| Forced selection, no-data filtering and RTL | `displaySettings.forcedSelection`, `filterNoData`, `rtlEnable`; configuration, not proof of executed filtering |
| Localization | `localizeKeywords`; ignored by treemap modes, so edits there are refused. Search text is `searchLocalize`, not `toolbarSettings.titleLabel` |
| Current values, include/exclude, hierarchy paths and numeric/date selections | Not ported to this definition helper. Never invent business values or infer a selection from appearance; use a separately authorized reader for values |
| Performance optimization | The old runtime option has no validated native helper mapping; do not invent a saved field for it |

Public definition bodies replace complete native arrays. The old runtime
protocol's index-merged, fixed-length settings arrays and temporary visual IDs
do not apply here. Preserve every retained native entry, order and ID.

## Remaining Limitations

- No authored `ALPHANUMERIC` mode or holiday date/measure styling, matching the
  old guide's explicit exclusions. Existing native state is preserved.
- A missing measure-only or measure-filter initializer is a helper/template
  gap, not proof that Fabric Get/Update Definition cannot represent it.
- Nonempty structured arrays without supported native item definitions, such
  as custom-image catalogs or some detail mappings, are refused. Theme presets
  and runtime custom-theme/catalog commands are not implemented.
- Clear saved selections before replacing a bound field; otherwise old values
  could be applied to an unrelated column. Complex removed-field references,
  field parameters and filter-pane-specific assignment initializers require
  matching native templates rather than guessed configuration.
- No new current-value, numeric-bound, date-range, preset-selection or hierarchy
  path selection writes. Selected preset IDs must never be invented from labels.
- No new per-chart Edit Interactions, value queries, model authoring or runtime
  state/proxy API fallback. Ordinary sheet-wide filtering is separate.
- New modes and settings need a live Update Definition and readback before
  claiming they work end to end. Local tests establish body
  structure and guards only; HTTP acceptance is not executed filtering.

## Add a slicer

Follow the charts flow indexed in `SKILL.md` (`getdef` → `fields` → `add` → `update` →
readback) and put each slicer in the `charts` list:

```json
{ "sheet": "Overview", "charts": [
  { "type": "SLICER", "table": "Region", "column": "Region", "style": "dropdown",
    "region": [1, 1, 3, 2] },
  { "type": "SLICER", "table": "Product", "column": "Category", "style": "list",
    "title": "Product group", "region": [4, 1, 6, 2] },
  { "type": "COLUMN_VERTICAL", "fields": [ ... ], "region": [1, 3, 12, 12] } ] }
```

| Key | Takes |
|---|---|
| `table`, `column` | One model column; default Facet takes text or number. Date columns require an explicit date mode |
| `mode`, `fields` | Explicit mode plus a complete verified field list, instead of `table`/`column`; see the mode matrix |
| `style` | `dropdown` (default), `list` (checkbox list), `radio` (one value), `tile` |
| `multiSelect` | `true` by default. `radio` is always single |
| `title` | The header the slicer shows (default: the column name) |
| `region` | Required. A filter strip: rows 1–2, 3–4 columns wide, above the charts |
| `visualState` | Optional native settings patch; see below. Applied after `style`, `title` and `multiSelect` |

## Configure native settings

For example, enable search and change its label at creation:

```json
{"sheet":"Overview","charts":[{
  "type":"SLICER","table":"Product","column":"Category","region":[1,1,4,2],
  "visualState":{
    "toolbarSettings":{"enableSearch":true},
    "localizeKeywords":{"searchLocalize":"Find items"},
    "sortSettings":{"sortAs":"descending"},
    "displaySettings":{"rtlEnable":false}
  }
}]}
```

For an existing slicer, resolve its ID from Get Definition and use this
`plan_editor.py` spec instead:

```json
{"sheet":"Overview","visuals":[{
  "id":"<resolved-slicer-id>","properties":{"visualState":{
    "toolbarSettings":{"enableSearch":true},
    "localizeKeywords":{"searchLocalize":"Find items"},
    "sortSettings":{"sortAs":"descending"}
  }}
}]}
```

Changing `searchLocalize` alone does not enable search. Do not refuse a known
localization setting merely because an older definition lacks it. The editor
adds only the requested known fields. Build offline, send one final Update
Definition body, then confirm each changed path with Get Definition.

- Per-field `categoryStyles` and `filterHiddenSettings.customCategoryLabels` must
  use assigned category IDs from `pivotAssignments`, not display labels or `all`.
  Styles merge by field; labels merge by field and value ID. Shared appearance
  belongs in `categoryCustomizeSettings`.
- `hierarchySettings.enableCategoryCustomize` and `enableNodeCustomize` cannot
  both be true. Set the other false when switching customization modes.
- `cfSettings.rules` uses native `cfFormatBy`: `rules`, `colorScheme`, or
  `classification`, not the AI discriminator `colorScale`. Rule IDs must be unique.
- Native presets use `type`, `key`, `label` and optional native detail fields,
  not AI `measureRule`, `rank` or `comparison` objects. Keep `isDefault` and
  `isHidden` explicit. A conditional-formatting preset uses `type: "alert"`
  and `cfPresetRules`. Theme presets are not supported.
- `customPresets`, `groupedPresets` and `cfSettings.rules` replace complete
  arrays. Retain every entry the user did not ask to remove. Other nonempty
  arrays without a supported native item definition are refused.
- Browser selections and runtime fields remain unsupported, including
  `selectedPreset`, `selectedDatePreset`, `savedFilters` and active text/numeric
  selections. Configuration is not proof that a different filter mode can be
  initialized, nor does it provide model queries or new field bindings.
  Use the explicit mode/field operations above for initialization and rebinding.

## Placement

- Put slicers in **a strip above the charts** (rows 1–2), or in a left rail
  (columns 1–2) on a busy sheet. Keep the KPI band below them. On a designed
  dashboard, use the Executive summary S regions in the design layouts reference.
- At most 4 slicers in a strip. More belong on another sheet.
- On a pixel canvas, regions are converted for you (see
  the brownfield reference indexed in `SKILL.md`).

## Verify with a readback

Run `getdef` again, then `plan_chart.py visuals --definition readback.json
--sheet "<sheet>"`. Each slicer is listed as `SUPER_FILTER` with
`category: <column>` and its region. Say a slicer filters the whole sheet when a
value is picked. Don't say a value is selected.

## Errors and troubleshooting

| Symptom | Fix |
|---|---|
| `is a model measure` | A slicer filters on a column. Pick the column the user means, or ask |
| `date slicers require an explicit date mode` | Verify the DateTime column and use `mode:"DATE"` or a compatible composite date mode |
| `requires a matching native measure assignment template` | Reuse an initialized measure filter; do not invent its saved configuration or call a runtime state API |
| `native mode flags conflict` | Use `mode` / `slicerMode`, not independent appearance flags that bypass assignment updates |
| `a slicer needs a 'region'` | Give a region in the filter strip |
| `radio slicer picks one value` | Use `list` for several values |
| `overlaps` | Pick a free cell in the strip, or move a visual first using the brownfield reference indexed in `SKILL.md` |

## Must / Prefer / Avoid

- **Must:** create with `plan_chart.py add`; edit, rebind or switch with
  `plan_editor.py`. Use `--fields` for creation/rebinding. Read back before
  reporting success.
- **Prefer:** a dropdown for long value lists, `list` or `tile` for 2–8 values,
  and the strip above the charts.
- **Avoid:**
  - a pre-selected value, an uninitialized measure filter, or one that skips
    some charts; state the specific helper gap, not a blanket API impossibility;
  - more than 4 slicers in one strip.

## Examples

1. "Add a Region dropdown and a Category list above the charts on Overview."
   Run `fields --search region` and `--search category`. One `add` with two
   `SLICER` entries at `[1,1,3,2]` and `[4,1,6,2]`, one `update`, then a readback.
2. "Add a slicer on Revenue." Revenue is a measure. Send nothing, and ask which
   column to filter on.
3. "Add a date range slicer." Resolve a DateTime category and use explicit
  `mode:"DATE"`. Do not invent range values or claim live verification from
  an offline build.
