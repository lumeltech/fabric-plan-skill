# Saved Sheet and Visual Configuration

Read saved sheet and visual configuration only from decoded Get Plan Definition parts.

## Contents

- [Sheet inspection](#sheet-inspection)
- [Edit saved sheet properties](#edit-saved-sheet-properties)
- [Visual inspection](#visual-inspection)
- [Saved versus effective state](#saved-versus-effective-state)
- [Source handling](#source-handling)

## Sheet inspection

Resolve the requested sheet uniquely in `definition.json`, then inspect `sheets/{sheetId}/sheet.json`. Preserve the returned object rather than projecting unknown fields away. Relevant configuration can include canvas style, variables, filter pane state, assignments, groups, and source-visual metadata.

An absent matching part is missing configuration, not an empty sheet. Do not call a runtime properties endpoint to fill the gap.

## Edit saved sheet properties

In authoring mode, use `scripts/plan_sheet.py` to prepare an edit to an **existing**
`sheet.json`. This guide owns the property conditions; sheet creation, chart
styles, model bindings and narrative writes remain separate operations. Group
creation and membership use Brownfield advanced in the SKILL.md index, not this
narrower helper. Themes, filters and variables are not supported yet.
The [published Sheet schema](https://developer.microsoft.com/json-schemas/fabric/item/plan/definition/Sheets/Sheet/1.0.0/schema.json)
describes the stored document, not a sparse REST patch or proof of persistence.

### Property conditions

Only existing fields are edited; absent sections are not synthesized. The
helper validates types and accepted enum values, including their casing.

For a visible solid page fill, use `background.type: color`, `isEnabled: true`
and `color`; image fills use `imageUrl`. Keep inactive settings and legacy
`background.value` unchanged. Wallpaper is behind the page, not its fill.
Disabling an effect retains its stored settings. Desktop and mobile dimensions
are independent. A populated sheet cannot switch element coordinate units:
that would require converting existing visuals, which this editor does not do.

| Property | Supported change and conditions |
|---|---|
| `canvasStyle` | Dimensions and scaling unit, background, wallpaper, border, shadow, corners, lock, grid/guides, alignment, zoom and mobile dimensions. Keep background/wallpaper opacity in 0-1; shadow opacity in 0-100. Dimension sizes and non-null grid counts must be positive. Changing canvas dimensions does not resize or reposition existing visuals. |
| `visualGroupMap` | This helper edits an existing group's name, visibility, expansion, sizing configuration or rotation. Resolve display names against this map; ambiguous names need an ID. Brownfield advanced creates UUID-keyed groups and edits visual membership atomically. `shallowDelete` is preserved here, not edited. |
| `filterPanePosition` | `LEFT`, `RIGHT` or `TOP`; independent of the control pane. |
| `topPositionFilterExpandConfig` | Existing collapsed flag and expanded height; editing it alone does not move the pane. |
| `controlPanePosition` | `left`, `right`, `left-closed` or `right-closed`; no top position. |
| `commentary` | Existing note enable/hide/marker-mode flags and annotation hide flag only. Preserve note text, threads, drawings, bookmarks and other settings. |
| `assignmentColumnMap` | Edit existing assignment labels under existing visual and assignment keys. Preserve column/source identity and hierarchy; metadata does not create columns or pivot assignments. |
| `sourceVisualsMeta` | Under an existing source key, supply the complete retained list plus any added existing visuals from this sheet. Never remove entries, invent IDs or create visuals through metadata. |
| `pageLevelFilterAssignments`, `entityLevelVariables` | Preserve unchanged in this helper; list editing is not supported yet. Retain unfamiliar saved fields without treating them as editable. |

### Build, write and verify

1. Resolve the workspace, Plan and exact sheet; obtain the requested property
   values. Use the existing `plan_chart.py getdef` flow once, in a fresh request
   folder. If `sheet.json` is missing, stop: the service has dropped such parts
   for some newly created sheets and Planning grids. Never invent defaults.
2. Write a local spec with `sheet` (exact name or ID) and `properties`. For example:

   ```json
   {"sheet":"Overview","properties":{"canvasStyle":{"background":{"color":"#F4F6F8"}},"filterPanePosition":"TOP"}}
   ```

3. Build the complete definition body offline:

   ```bash
   python3 <skill>/scripts/plan_sheet.py edit --definition getdef.json --spec sheet-edit.json --out body.json
   ```

   This input merges locally into the saved document; it is **not** a server-side
   merge patch. Omitted siblings, false/zero values, unknown fields, all arrays
   and unrelated definition parts are retained. Empty object patches, deletion,
   unknown property paths and new metadata IDs are refused. No `aiState` layer,
   runtime endpoint or alternate authentication is used.
4. Echo the resolved Plan name/ID, sheet and requested changes. Send `body.json`
   once with `plan_chart.py update`, then read back once with `plan_chart.py getdef`
   using the existing transport/LRO rules. If charts are also requested, pass the
   prepared body as the chart builder's `--definition` and send only its final
   body; the chart flow remains in `references/authoring/intelligence/charts.md`
   (SKILL.md index).
5. Verify the final body against the readback:

   ```bash
   python3 <skill>/scripts/plan_sheet.py check --body body.json --definition readback.json
   ```

   A missing part or changed value is a failed persistence check, even after a
   successful update operation. Report it; do not retry with invented state or
   claim the style applied.

## Visual inspection

Resolve each visual through the selected sheet's `workloadItemEntityVisuals`, then inspect matching parts under:

`sheets/{sheetId}/visuals/{visualId}/`

Every visual has `properties.json`. Planning visuals add `dataInput.json`; PowerTable visuals add `columnConfigs.json`, `source.json` and `sourceSettings.json` (see the path table in the Plan definition parts reference). Preserve unsupported or unfamiliar parts and state that their interpretation is unknown.

A Planning `properties.json` can expose a direct `properties` bag, a `visuals`
map keyed by visual UUID, or both. Resolve only the exact selected UUID. If
direct and mapped bags conflict, or the selected key/configuration is absent,
inventory may report the saved absence but a data query must stop.

### Chart type for narrative headings

Retain the selected visual's chart-type provenance with its title and fields.
For a supported chart, inspect its resolved `properties.chartType` and, when
present, `properties.visualState.chartType`. They must agree before claiming
that type. `COLUMN_VERTICAL` can be described as "Vertical column chart";
other labels require their verified saved type, not a guess from the data.
Do not infer stacked/overlapped/combo variants from a generic family alone.

`ANALYTICS_PLUS` is a visual family, and a numeric `visualType` is not a
human-readable chart type. A Year field does not imply a line chart.
If chart metadata is absent, unrecognized or contradictory, retain the visual's
field/title label and state "Chart type unavailable." Do not query an unrelated
runtime inventory or relabel another visual to fill the gap. Missing display
metadata alone need not block a query whose required data context is complete.

## Saved versus effective state

Definition properties are saved configuration. They are not:

- measured semantic values,
- proof of current model freshness,
- guaranteed browser-only selections or drill state,
- unsaved edits,
- proof that a filter is currently effective in the user's open browser session.

For a configuration request, report from the decoded definition and stop. For current values, use only a suitable registered read capability whose actual contract can supply the required data context and query-affecting inputs. Follow the Data fetcher procedure; if no suitable capability is available, ask for the data or report the missing capability.

Narrating supplied data or completed authorized read results does not require
a saved-definition projection. Retain the evidence's own source attribution,
filters and coverage. Saved properties cannot fill gaps in effective read
context or authorize an independent query. Configuration-only inspection may
still report other requested saved properties.

## Source handling

Classify a selected visual from its complete saved source/assignment data. Mixed, PowerTable, Infobridge, blend, unknown, or partially bound sources remain visible in the answer but are not silently removed to make a semantic-only query appear eligible.

Never infer a runtime numeric visual ID from a definition GUID.
