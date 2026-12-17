<!-- Mode reference for the `plan-cli` skill. Loaded on demand from `SKILL.md` when the request checks or repairs the filter cards of Intelligence charts and KPI cards, or asks for a chart or KPI card that follows the storage Context of the Planning grid shown on a dashboard (declined). -->

> **PRE-MUTATION REQUIREMENTS GATE (mandatory)**
> Before a repair, the request must identify the workspace, the Plan and, when
> only one sheet should change, the Intelligence sheet. Run `filters` without
> `--out` first and show what it found. A request to repair the cards IS the
> confirmation: echo the Plan `displayName` + `id` and the charts that change,
> then make the single write.

# plan-cli dashboard filters -- chart filter cards and the grid's Context

> **Scope**: every chart and KPI card (`visualType` 50) on an Intelligence
> sheet gets one visible filter card per field in `superFilterAssignments`,
> written by `plan_chart.py add` and checked or repaired by `plan_chart.py
> filters`. It never removes a card that holds a selection, a Context card or a
> hand-made card, never copies a grid's storage Context to a chart, and never adds
> the Context field as an ordinary Super Filter. Tables, trees, navigators and
> text boxes are not charts.
>
> **Status**: filter cards are saved and shown in the editor (probe Plan,
> December 2026).
>
> **Permissions**: Update Definition needs read/write on the Plan and
> `Item.ReadWrite.All`. No model query is needed.

## Contents

- [Filter cards on every chart](#filter-cards-on-every-chart)
- [Check and repair](#check-and-repair)
- [Charts and the grid's Context](#charts-and-the-grids-context)
- [Refusals and errors](#refusals-and-errors)

## Filter cards on every chart

Each field of a chart or KPI card has exactly one card, as the editor saves it:

- `isDefault: true`, `position: "RIGHT"`, `filterLevel: "visual"`,
  `configuration.hide: false`, `filter: []` (no selection, shown as All).
- A grouping field's card holds that one field (`isDefaultMeasure: false`):
  text is a basic FACET card, a numeric field a NUMERIC card.
- A measure's card (`isDefaultMeasure: true`, outer `bucketId: "AC"`) holds the
  chart's grouping fields first, then the measure: the groupings are its grain,
  not cards of their own. `isDaxMeasure` is true only for a model measure.
- A card is matched to its field by source, query, field id, bucket, role,
  column type and aggregation, **never by name**: a renamed field keeps its card,
  and the same column summed and counted needs two.

`plan_chart.py add` writes the cards for every new chart and KPI card. Charts
built before this, and charts whose fields changed in the editor, can be missing
cards or keep stale ones.

## Check and repair

```bash
python3 <skill>/scripts/plan_chart.py filters --definition getdef.json [--sheet Overview]
python3 <skill>/scripts/plan_chart.py filters --definition getdef.json [--sheet Overview] --out body.json
```

Without `--out` it only checks: one entry per chart with its `problems`, exit 1
when any chart has one. With `--out` it repairs every chart that has a problem,
writes the body (only those charts' `properties.json` change) and reports per
chart:

| Report key | Meaning |
|---|---|
| `added` | A field had no card; one was added |
| `updated` | A card's copy of its field or grain was refreshed (its id, settings and selection kept) |
| `shown` | A card for a chart field was hidden; it is visible again |
| `dropped` | A generated card for a field no longer on the chart, with no selection, was removed |
| `keptWithSelection` | A stale card holds a selection, so it was kept; tell the user |
| `remaining` | Problems left after the repair (empty when repaired) |

Context cards (`isContextDimension`) and cards the user made (`isDefault` not
true) are never changed, and no Context or slicer selection is added. Send the body with one `plan_chart.py update`, read
back with `getdef`, and run `filters` again on the readback (exit 0).
`plan_acceptance.py` checks every chart's cards too.

## Charts and the grid's Context

A chart or KPI card on a dashboard that shows a Planning grid with a storage
Context (set with `plan_planning.py format` `context`) gets only its own filter
cards: it shows every member of the Context field, not the grid's member. On a
probe Plan (December 2026) a KPI card that carried the grid's Context as a
hidden filter still showed the total of every member in the editor, so this
skill writes no such filter and copies no slicer selections to charts.

- Never say a card or chart follows the grid's Context or a slicer.
- A request for a card scoped to the grid's Context is declined: say the card
  would show every member, and point to building that card in the editor. An
  `add` item with `context`, `scope`, `embeddedSuperFilter` or `followContext`
  is refused with that answer.
- `filters` also lists, under `contextSlicers`, any Super Filter on the sheet
  that filters or holds a saved selection on the Context field (exit 1); change
  that slicer in the editor. `--out` never changes slicers.

## Refusals and errors

| Request or message | Answer |
|---|---|
| A Super Filter on the grid's Context field | Refused: the Context is set on the grid (`format` `context`); offer a Super Filter on another field |
| A card or chart scoped to the grid's Context, or "make the KPI follow the scenario" | Declined: the editor showed such a card unscoped; build it in the editor, or say the card shows every member |
| `contextSlicers` not empty | A slicer filters the Context field; change it in the editor |
| `is not exactly one Intelligence sheet` | Use the sheet name `visuals` prints |
