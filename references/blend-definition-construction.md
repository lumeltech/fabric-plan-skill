# Construct a blend definition from Planning visuals

Use this guide once the mapping rule for every destination dimension of every source is chosen. It builds the reusable blend, its mapping on the receiving visual and its Values assignment, and composes them into the authored application. The Blend dimension mapping guide covers choosing the rules, and the blend use cases guide pairs planner requests with candidate rules.

## Worked P&L example

The employee sheet plans by EmployeeName and the product sheet by ProductName. The receiving P&L has AccountName on rows and Year and MonthName on columns. Its Values field contains one reusable blend, named `pandl`.

| Source measure | By Measure on DimAccount[AccountName] | Match on both sources | Blend value in the case |
|---|---|---|---|
| employee / employeeforecast | Professional Services | DimMonth[Year], DimMonth[MonthName] | 300 million |
| product / productforecast | Gross Revenue | DimMonth[Year], DimMonth[MonthName] | 500 million |

The case totals 800 million in All. The definition records the routing rules; the amounts come from the source plans.

## Construct the definition

Use `construct-native blend-from-visuals` with the `construction.json` the current build wrote. Get each owning Planning grid’s visual UUID from this build and key its contribution by that UUID. Measure keys such as `grossFc` refer to the measure declarations on that source sheet. The helper resolves them through that visual’s measure registry for both the blend definition and its By Measure rules. When rebuilding from a reference report, carry over the business rules and resolve the identities again.

In the Commercial Outlook example, the destination rows are Region and Account and its columns are Year, Quarter and Month. All three sources share Region and the three period dimensions. Account follows a different rule for each source.

```json
{"name": "Outlook contribution USD", "blend_id": "<blend ID>", "target_visual_id": "<outlook visual UUID>", "order": 4,
 "sources_by_visual": {
  "<sales visual UUID>": {"measures": ["grossFc", "discFc"], "rules": {
    "DimRegion[RegionName]": {"method": "match"}, "DimMonth[Year]": {"method": "match"},
    "DimMonth[Quarter]": {"method": "match"}, "DimMonth[MonthName]": {"method": "match"},
    "DimAccount[AccountName]": {"method": "byMeasure", "measureToMember": {"grossFc": "Gross Revenue", "discFc": "Discounts"}}}}}}
```

The cost and expense sources take the same four `match` rules. For Account, cost uses `{"method": "constant", "member": "Cost of Goods Sold"}` with `["costFc"]`, and expense uses `{"method": "match"}` with `["opexFc"]`. `order` is the next free position in the destination's Values.

```sh
python scripts/plan.py construct-native blend-from-visuals --input blend.request.json --authored draft/construction.json --out blend.json
```

The helper reads the destination grid’s `pivotAssignments`, in Rows order followed by Columns order. Each source must cover that exact set of dimensions. If the destination gains a dimension, choose its strategy for each source. A scenario used only as a filter contributes no axis rule. For a new blend, generate `blend_id` once as `"bm_" + uuid4().hex` and retain it across retries.

- **Define the blend.** In `connectedPlanning/blend.json`, `blendMeasures[].sources[]` lists each Planning visual’s record UUID and its stable measure IDs as strings. Both `measureOptions` and `measureToMember` are keyed by those same stable IDs, including numeric-looking GUIDs, so pass the build-spec keys in the request and let the command resolve them.
- **Map it on the target.** Each `dimensionMappings[]` group belongs to a `targetVisualId`. Its `mappings[].measureId` is the reusable blend ID. The nested source records carry the dimension rules. The same blend can have different mappings on other visuals.
- **Assign it to Values.** Use the returned assignment in the receiving visual’s `properties.pivotAssignments`. Its `id` and `sourceId` both equal the blend ID and its `sourceType` is `BlendMeasure`. Keep the destination’s other assignments and reconcile the grid’s dependent measure state through its normal authoring path. Assigning the blend alone leaves the visual asking for mappings.
- **Compose and verify.** `blend.json` holds the single-blend `part`, its Values `assignment` and the composed `construction`. Composition atomically merges the blend definition, target mapping and Values binding, rejects conflicting identities, refreshes the packed envelope and runs the local reference check. Do not merge these three surfaces manually. On an existing plan, preserve unrelated records and existing versions. Include the blend part independently of InfoBridge. For full Create requests keep the skill’s existing InfoBridge part last. After import, read back the definition, mappings and binding, then check the two member rows and the total against source values for the same period.

Publish the **composed** application with `runtime.workflow.publish_application(config, composed, run)`, not the original construction or its stale envelope. The spec-based `provision` command does not ingest component-helper output; it rejects uncomposed capabilities rather than deploying a reduced substitute.

The helpers above build the portable layout; the synthetic fixtures below
illustrate its configuration, not a live exported Plan. Both validation and the public client's create/update write guard reject a `BlendMeasure` binding without its definition and target mapping, including references in nested filter state. Saved-definition verification independently checks that graph; matching the authored fields alone is not acceptance. An explicit empty blend document is valid only without remaining blend consumers. Keep `bm_` blend IDs and the blend part's visual UUIDs intact: the numeric From Sheets create-time rewrite applies only to `sourceType: "Visual"`.

The constructors do not execute an import, and the plan importer resolves visual UUIDs only after the sheets exist. Read back the definition, mappings and binding from a plan you authorize, then verify rendering and source-edit propagation before relying on any figure above. These checks do not diagnose or repair the host's separate "Setting up your plan" provisioning gate.

## Synthetic ALM fixtures

[connected-planning-blend.json](../assets/fixtures/connected-planning-blend.json)
is a synthetic portable snapshot: reusable and unused definitions, a saved-invalid
standalone mapping owned by its source, all rule methods including JSON `null`,
nullable By Measure members, nested filters, optional versions and sign options.
Attribute examples retain absent, `Column` and `Hierarchy Level` types. Lookups
cover Planning, PowerTable and semantic-model identities; semantic lookups retain
exact table/column names without sheet, visual or source IDs. No `$schema` URL
is invented.

[blend-alm-context.json](../assets/fixtures/blend-alm-context.json) contains owners,
a Values binding, an empty snapshot, SQL/migrated-OneLake/native-OneLake identities,
and a separate cube example. It is test context, not a deployable Plan part.
The cube example needs `cube/cube.json` and partition/measure membership; the local
constructors and reference validator remain Planning-only. Portable source names
are `planning` and `cube`; schema-version-1 import accepts legacy `10` and `20`.
Resolve real identities before use.

ALM import treats a supplied snapshot as source-authoritative: omitted
definitions and mappings are removed. A missing file preserves existing Blend
configuration; an explicit versioned empty file clears it. Preserve unrelated
definitions and saved-invalid states when preparing a complete snapshot.
Configuration round trips do not materialize fills or prove live readiness.
Both deployments must support the ALM Blend rollout boundary; fixtures do not
establish that it is enabled.
