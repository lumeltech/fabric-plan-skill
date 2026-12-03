# Roll up forecasts from different Planning sheets

Use Blend dimension mapping to place forecasts from one or more source sheets on the receiving visual’s rows and columns. Each source can use different mapping methods across the destination dimensions. Typical prompts say “bring payroll and sales into the monthly P&L” or “put each team’s forecast on its own budget line.” Read the destination rows, columns and values before choosing rules. A simple reference to another sheet’s value uses From Sheets. A request for a joined or transformed query uses InfoBridge.

For a multi-sheet report, see the industry examples guide. The retail example combines all six methods in one destination. The manufacturing, inventory and finance examples show how to map fiscal columns.

## Contents

- [Choose the rules](#choose-the-rules)
- [Repeat a product price across channels](#repeat-a-product-price-across-channels)
- [Look up a destination member on a mapping sheet](#look-up-a-destination-member-on-a-mapping-sheet)
- [Standalone From Sheets constant mapping](#standalone-from-sheets-constant-mapping)
- [Standalone From Sheets attribute rollups](#standalone-from-sheets-attribute-rollups)
- [Worked P&L example](#worked-pl-example)
- [Construct the definition](#construct-the-definition)
- [Synthetic ALM fixtures](#synthetic-alm-fixtures)

## Choose the rules

| Planner’s intent | Portable rule | Resolve before authoring |
|---|---|---|
| Show a product price or rate on every member of an extra destination dimension | `repeat` on that dimension | Match the dimensions that identify the source price. Check the price on individual destination rows and inspect its subtotal aggregation separately. |
| Translate a source key through a mapping sheet, such as ProductID to ProductName | Mapping (`mappingTable`) on the destination dimension | Identify the source key, the matching key on the lookup sheet, and the lookup column that supplies the target member. |
| Post every contributing source row to one fixed destination member | `constant` on that dimension | Select the exact target member and store it in `member`. |
| Choose the destination account or category according to the contributing measure | `byMeasure` on the destination dimension | Map the source measure’s stable ID to the exact target member in `measureToMember`. Use the source visual as owner. |
| Keep the same year, month or other shared grouping on both sides | `match` on that destination dimension | Confirm the source carries the same semantic dimension and compatible grain. Emit one rule per dimension per source. |
| Group one forecast by a property of each source member, such as product family for each SKU | `attribute` on the target grouping | Resolve the selected semantic table and qualified attribute column. Each member's property supplies its destination. |

If a fixed destination member is ambiguous, resolve that business choice. For attribute rollups, resolve the classification column. Check units and sign conventions before combining sources. A missing shared dimension requires a different rule or a clarified mapping.

The figures in the cases below come from the imported worked examples. The
bundled synthetic ALM fixtures do not establish those amounts; re-check each
expectation against your own plan.

## Repeat a product price across channels

On **repeat source**, each ProductName has one **price**. On **repeat destination**, the rows are ProductName followed by ChannelName. Add **repeat source → price** from **From Sheets** to the destination's **Values**. Open **Map Dimensions** for the price, set ProductName to **Match** and ChannelName to **Repeat**, then apply. Each existing channel row receives the full price of its matched product.

| Product | Source price | Online | Stores | Destination subtotal (Sum of price) |
| --- | ---: | ---: | ---: | ---: |
| Product 0001 | 30.00 | 30.00 | 30.00 | 60.00 |
| Product 0002 | 30.60 | 30.60 | 30.60 | 61.20 |

Repeat controls the channel values. The destination's Sum aggregation adds those copies at the product subtotal. Use the channel rows to verify the unit price. For a revenue calculation, multiply each channel's volume by its repeated product price before totaling revenue.

The standalone Planning mapping for this case uses these rules in the source's `dimensions` array:

```json
[
  {"targetDimensionId": "DimProduct[ProductName]", "method": "match"},
  {"targetDimensionId": "DimChannel[ChannelName]", "method": "repeat"}
]
```

Use `runtime.blend.planning_repeat_mapping(target_visual_id, source_visual_id, price_measure_id, target_dimensions, repeat_dimension="DimChannel[ChannelName]")`, or `construct-native repeat-mapping` with the same fields in a request file, for this combination. The source price's stable ID is the target mapping's `measureId`. The destination Values assignment has `sourceType: "Visual"`, points to the source visual and uses that same ID as its `sourceId`.

## Look up a destination member on a mapping sheet

A planner forecasts by RegionName and ProductID and wants to show that forecast by RegionName and ProductName. A third sheet has one row per ProductID and its corresponding ProductName. Those two row fields supply the lookup. Gross Revenue and any other measures on that sheet play no part in the mapping.

1. On the destination visual, drag the source visual's **FORECAST** from **From Sheets** into **Values**. Open **Map Dimensions** for that forecast.
2. Set RegionName to **Match**. For ProductName, select **Mapping** and choose the sheet that contains the ID-to-name pairs.
3. Under **Match source to mapping sheet**, choose ProductID for **Mapping Sheet Column** and the forecasting visual's ProductID for **Source Columns**. Leave **Separator** blank for this single-key example. Use **+** to add another column pairing when the lookup requires it.
4. Under **Match mapping sheet to target**, set **Target Column** to the destination's ProductName and **Mapping Sheet Column** to the lookup sheet's ProductName. Apply.

For example, the mapping sheet pairs ID 1 with Product 0001. The source shows 2.10k on Canada East / 1. Check the destination forecast on Canada East / Product 0001 using the same display units. This one-to-one lookup changes the member label while preserving the source value and its region.

The planning mapping in this case has one source visual and uses its FORECAST measure ID. RegionName has a separate `match` rule. The following ProductName rule shows the portable fields with a placeholder for the lookup sheet's record UUID.

```json
{
  "targetDimensionId": "DimProduct[ProductName]",
  "method": "mappingTable",
  "mapping": {
    "sheetId": "<mapping-sheet-uuid>",
    "separator": "",
    "sourceMatch": [
      {"mappingColumn": "DimProduct[ProductID]", "sourceDimensionIds": ["DimProduct[ProductID]"]}
    ],
    "memberColumn": "DimProduct[ProductName]",
    "targetColumn": "DimProduct[ProductName]"
  }
}
```

Use `runtime.blend.planning_mapping_table`, or `construct-native mapping-table`, with the source and destination visual IDs, the source measure ID, and the target dimensions in visual order. Pass the lookup **sheet** ID as `mapping_sheet_id`, the shared output column identity as `member_dimension`, and the ordered input pairs as `source_match`. The helper covers the documented Planning-sheet case where the returned column and destination use the same qualified field, and it pins `memberColumn` and `targetColumn` to that one field, so a crosswalk feeding two destination dimensions needs one call per dimension. Merge the returned target group into `dimensionMappings[]` and bind the source forecast through From Sheets as in the attribute example below.

## Standalone From Sheets constant mapping

The source plans quantity by RegionName and product Category. The receiving sheet has RegionName and AccountName on rows. Both use Year and MonthName on columns. Drag `quantityforecast` from **From Sheets** into **Values**, open **Map Dimensions**, set AccountName to **Constant**, and select **Gross Revenue** as the member. Use **Match** for RegionName, Year and MonthName, then apply.

The standalone mapping in this case uses the source forecast's stable measure ID with `measureType: "planning"`. Its account rule is:

```json
{"targetDimensionId":"DimAccount[AccountName]","method":"constant","member":"Gross Revenue"}
```

Build this target mapping with `runtime.blend.planning_constant_mapping` or `construct-native constant-mapping`. Supply the target visual ID, source visual ID, source measure ID and ordered target dimensions, then `constant_dimension="DimAccount[AccountName]"` and `member="Gross Revenue"`. Each remaining target dimension uses the shared semantic field. Merge and bind the result as for the standalone attribute example below.

In the 2026 grid, Canada East’s four category forecasts sum to 233.90 thousand units on Gross Revenue. Canada West shows 244.84 thousand on the same account. The other displayed account leaves have blank forecast cells. The grand total is 2.00 million units. The account controls where the quantity lands. The separate **Units Sold** Power BI measure has its own values.

## Standalone From Sheets attribute rollups

For “bring my account forecast into the summary by account type,” drag the forecast from **From Sheets** into the receiving visual's **Values**. Open the forecast's menu, choose **Map Dimensions**, set AccountType to **Attribute**, select **DimAccount → AccountType**, and match Year and MonthName. If both sheets break forecasts out by region, also match RegionName. Apply the mapping.

| Source rows and forecast | Receiving rows | Rules in the portable definition | Result in the 2026 grid |
| --- | --- | --- | --- |
| AccountName, `accforecast` | AccountType | AccountType by attribute, Year and MonthName by match | Expense holds all 20.00 million because every contributing account has that type. |
| RegionName × AccountName, `expforecast` | RegionName × AccountType | Same rules plus RegionName by match | Canada East Expense is 2.39 million, Canada West Expense is 2.46 million and the overall forecast is 20.00 million. |

Both target mappings in the worked case use the following rule.

```json
{"targetDimensionId":"DimAccount[AccountType]","method":"attribute","attribute":{"table":"DimAccount","column":"DimAccount[AccountType]"}}
```

Under `connectedPlanning/blend.json`, merge the group returned by `runtime.blend.planning_attribute_mapping`, or `construct-native attribute-mapping`, into `dimensionMappings[]` by target visual and then by `(measureType, measureId)`. Preserve other entries, including existing `blendMeasures[]`. The mapping helpers take **visual record UUIDs**, use `measureType: "planning"` and the **source** measure's stable ID, and omit optional `configVersion`. The ordinary From Sheets Values binding is a different identity domain: `runtime.forecast_review.from_sheet_assignment` requires the **runtime** decimal visual ID, so its `sourceType` is `Visual`, its `visualId` is that runtime ID and its `sourceId` is the source column's own key. The receiving column also has its own distinct `measureGuid`. Passing a UUID to the binder, or a runtime ID to a mapping helper, is rejected rather than coerced.

For example, given an existing regional SKU forecast and a summary sheet with Region, Family and Month, pass the target dimensions in visual order. Resolve the identifiers from the actual model and the source visual:

```json
{"target_visual_id": "<summary visual UUID>", "source_visual_id": "<SKU visual UUID>", "measure_id": "<forecast measure GUID>",
 "target_dimensions": ["Geography[Region]", "Product[Family]", "Calendar[Month]"],
 "attribute_dimension": "Product[Family]", "attribute_table": "Product", "attribute_column": "Product[Family]"}
```

```sh
python scripts/plan.py construct-native attribute-mapping --input attribute-mapping-request.json --out attribute-mapping.json
```

The remaining target dimensions must be shared at compatible grain for this helper. Check that each family total reconciles with the source SKUs within the same region and month. For other combinations, consult the worked business cases and open review questions in the planning sheet rollup use cases guide.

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
