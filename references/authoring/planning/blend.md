# Matched-grain Planning Blend

Use a Blend when explicitly requested; a simple reference to another sheet remains
From Sheets. A Blend does not require an InfoBridge query.

## Supported scope

Create one reusable Blend per selected **Number DataInput or numeric Formula**
column, then bind it to another Planning grid. Both grids must have identical
ordered row and column fields. Every destination axis receives an explicit
`match` rule; aggregation is Sum. Create source columns first with the Planning
columns flow, using the input range/default and formula the user confirms.

Different-grain mapping, multiple sources within one Blend, Native/Forecast
sources, nonnumeric inputs, allocation, repeat, mapping tables, changing an
existing Blend, and InfoBridge are not supported by this helper. It never writes
cell values, enables writeback, or modifies a source column. Existing unknown
parts and other Blend definitions/mappings are preserved.

**Observed, not documented (December 2026):** public Update Definition retained
the shapes below. Two matched Category x Year grids rendered inputs 10/10 and
formulas 20/20. Editing one source input to 15 updated the destination to 15/10
and 30/20, with totals 25/50, including after a full reload. Saved JSON alone
would not establish calculation or propagation. Broader Blend schema support
has not been verified.

## Authoring flow

Confirm the workspace/Plan, destination sheet, source sheet/column and new header.
Read the current definition once with `plan_chart.py getdef`; echo those resolved
targets. In the request's isolated folder, write:

```json
{
  "sheet": "Summary",
  "columns": [
    {"name": "Linked Target", "sheet": "Drivers", "column": "Target"},
    {"name": "Linked Projection", "sheet": "Drivers", "column": "Projection"}
  ]
}
```

```bash
python3 <skill>/scripts/plan_blend.py add --definition getdef.json --spec blend.json --out body.json
python3 <skill>/scripts/plan_chart.py update --workspace <workspace-id> --plan <plan-id> --body body.json
python3 <skill>/scripts/plan_chart.py getdef --workspace <workspace-id> --plan <plan-id> --out readback.json
python3 <skill>/scripts/plan_blend.py check --definition readback.json
```

Use the skill's absolute path, not a copied script. `add` is offline and only
builds the body; authoring ends with one public Update Definition and readback.
Use existing transport/authentication and LRO guidance. Retain `body.json` and its
generated Blend IDs on an interrupted update; resume its operation rather than
rebuilding/replaying. If the baseline changed meanwhile, stop and reconcile.

Verify the saved definitions, per-target mappings, bindings and grid companions.
Report what the readback and checks show; never guess a runtime API. Never ask the user to
open and save sheets in the editor; if a consumer shows "Source data is not ready",
follow the steps under Links between sheets in the connected-planning reference. A consuming column
is a Native companion, **not** a new editable DataInput. A destination formula can
reference its header through the ordinary formula flow.

## Construction invariants

- Each `bm_...` definition selects the source visual UUID and its saved source
  `measureGuid` strings. Labels resolve to records, never to invented IDs.
- Compose `blendMeasures`, target `dimensionMappings` and the target's
  `sourceType: "BlendMeasure"` Values assignment together. `id` and `sourceId`
  equal the Blend ID; its distinct grid `measureGuid` is XXH3-64 of `SUM__<blendId>`.
- Register the destination Native record, visibility/order and Sum/Sum totals.
  Keep the source DataInput/Formula records unchanged.
- Reject duplicate names/IDs, missing sources/mappings/axes and dependency cycles.
  `check` validates these and the usual Planning grid invariants offline.
- `add` exits 2 without producing a body on invalid requests. `check` exits 1 on
  reported dependency/grid problems, 2 on invalid files/contracts, 0 when valid.

**Must:** use saved source identities and preserve unrelated parts.
**Prefer:** the smallest same-grain probe before a larger connected solution.
**Avoid:** substituting InfoBridge for a requested Blend or claiming different-grain
support from this match-only proof.
