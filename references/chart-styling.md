# Chart styling

`runtime.chart_styling` gives an Analytics+ visual its own data-label formatting. It applies to any
`visualType` 50 visual: a recipe chart, a plain chart, a KPI card, or every visual on a page through a
page-level style. A chart's IBCS colors come from the chart spec's `"theme": "ibcs"`, not from a style.

## Contents

- [Where labels are saved](#where-labels-are-saved)
- [What a style takes](#what-a-style-takes)
- [Check and report](#check-and-report)

## Where labels are saved

**Data labels go to the chart store**, as the stringified `hiddenProperties_!!!_dataLabel` member of
`visualState`; no feature switch is on that path and `data_labels` reads it back. Key entries by the
measure's **field name** plus `default`: the product drops a key its built defaults lack, without a
message. Each measure also lands under its bucket and `<…>_TOTAL` spellings, which builds that key by
role and total rows read, and are inert otherwise. Bold and italic write to `commonFontStyle` as well
as `fontStyle`: series labels only read the former; `fontStyle` serves totals. A theme change then
strips `color`, `background`, `fontSize` and `fontStyle.isBold` from the slice and persists the
stripped version, so those four are saved rather than proven.

Chart background, global font and variance labels have no switch-free saved channel and are not
written. A style that names them fails the build.

## What a style takes

- A chart spec takes `"style"`: `{"dataLabels": {"all": {...}, "measures": {<measure label>: {...}}}}`.
  Label options are `show`, `display`, `position`, `fontSize`, `color`, `bold`, `italic`,
  `underline`, `background` and `showBackground`. `runtime.intelligence.card` takes the same key, and
  so does a page, where it is the page default. A visual's own style overrides only the options it
  names.
- Address a data label by the label the chart shows: the spec's `label`, or an export's `customName`.
  The writer resolves that to the field name verbatim, so a model column named ` Sales` keeps its
  leading space. An unbound name, or an option the product's validator rejects, **fails the build**
  instead of quietly doing nothing.
- `color` clears `contrastColor`, or the theme's auto-contrast color wins; `background` sets
  `showBackground`, or it reads as transparent; a `fontSize` is marked user-changed, or the
  bar-width-based size replaces it at render; `show` alone toggles labels.
- Only an ANALYTICS_PLUS chart carries a style, and `apply_chart_style` merges with what an export
  already holds.

## Check and report

1. After building, `construct-native chart-describe` with `{"properties": <the chart's properties>}`
   reports the data-label store slice under `dataLabels`, plus the styled fields a theme change strips,
   under `labelThemeFields`.
2. After an authorized update, export the Plan and compare the chart's `hiddenProperties_!!!_dataLabel`
   entry by entry (`default` and each measure's field name).
3. Report:
   - `show`, `display` and `position` as saved to the chart store;
   - `color`, `background`, `fontSize` and `bold` as saved but stripped by the next theme change;
   - rendering as not tested.
