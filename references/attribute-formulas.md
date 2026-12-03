# Use dimension attributes in Planning Formula measures

When a planner says “use the product brand and the region’s country in my formula,” keep the sheet at its intended grain. Register Brand under Product and Country under Region. Each cell’s Formula measure can then read both attributes. The result can appear in the grid, drive the formatting of another measure, control input eligibility, or serve several of those purposes together.

## What the constructor writes

In the reference case, the sheet has ProductName and RegionName on Rows and Gross Revenue in Values. ProductName owns Brand, Category and Subcategory. RegionName owns Country, Continent and City. Its visible Formula measure, `refers to attribute`, reads four of the six attributes. In business terms, it returns 999 for Brand 1 products in the Home category and Essential subcategory in Canada or the USA. All other combinations take the 0 branch. For example, an otherwise identical product in Mexico takes the 0 branch.

`runtime.construct` writes the assignments to both `properties.attributeColumns.items` and `properties.visualState.attributes.items`. Each item has a registration UUID, an owner table and column, and an attribute table and column. In `dataInput.json`, `runtime.attribute_formulas.attribute_ref` renders each operand as `Attr_<unsigned decimal ID>`: seed-zero XXH3-64 of the **registration UUID string**, so repeated references to Country use the same token. `visualState.manage_measures` controls whether the Formula measure is visible.

## Build the binding

For a fresh sheet, allocate one UUID per attribute registration and retain it with the sheet spec for retries. For an existing sheet, reuse the registration matching the owning visual, owner field and attribute field. Separate registrations can point to the same semantic column.

A draft built with `plan.py build` carries the key through the sheet constructor and passes the structural checks. Resumable provisioning also supports the `planning.attributes` capability: scope analysis preserves the registrations, preflight accepts them, and a requested capability without matching attribute content remains incomplete.

```json
{"attributes": [
  {"id": "10000000-0000-4000-8000-000000000001", "owner": "DimProduct[ProductName]", "field": "DimProduct[Brand]"},
  {"id": "10000000-0000-4000-8000-000000000002", "owner": "DimProduct[ProductName]", "field": "DimProduct[Category]"},
  {"id": "10000000-0000-4000-8000-000000000003", "owner": "DimProduct[ProductName]", "field": "DimProduct[Subcategory]"},
  {"id": "10000000-0000-4000-8000-000000000004", "owner": "DimRegion[RegionName]", "field": "DimRegion[Country]"}]}
```

Put that list on the sheet spec as `attributes`; the IDs shown are illustrative, so allocate your own. A formula names a registration by its operand, not by its UUID. One command returns the operand of every registration, keyed by UUID, from a request of the form `{"item_ids": ["<registration UUID>", ...]}`:

```sh
python scripts/plan.py construct-native attribute-refs --input attribute-refs.request.json --out attribute-refs.json
```

Then add the Formula measure to the sheet's `measures`, writing each operand where `<brand>`, `<category>`, `<subcategory>` and `<country>` stand below:

```json
{"key": "campaign", "label": "Campaign eligibility", "kind": "Formula", "visible": true,
 "formula": "IF(AND(<brand> == \"Brand 1\", <category> == \"Home\", <subcategory> == \"Essential\", OR(<country> == \"Canada\", <country> == \"USA\")), 1, 0)"}
```

The reference case uses 999 as its positive result. This authoring example uses 1 so downstream rules can test a flag. Attribute references bind to the registration on the grid. References *to the Formula measure* use its measure key in the build spec, such as `${campaign}`, which resolves to `M_<measure ID>`.

## Use the same Formula measure three ways

- **Show the result.** With `visible: true`, a planner can see Campaign eligibility beside an override or use a visible calculated amount in another formula.
- **Format another measure.** Set the conditional formatting rule’s `test` to `campaign`, its `target` to the measure to style, and its predicate to `== 1`. Set the helper’s `visible` to false when the planner only needs the highlight. The conditional formatting guide covers the rule fields.
- **Control entry.** On the editable input or Forecast measure, set `"allow_input": {"BasedOnFormula": "${campaign} == 1"}`. True permits input subject to existing permissions and period rules. The helper can remain visible for explanation or hidden for staging. A rule can similarly compare a calculated amount with a threshold. The input editability guide covers the eligibility fields.

Choose the scope of the rule deliberately. For example, a single SKU in Canada has one product brand and one country. A regional subtotal can contain products from several brands. If eligibility applies to individual products, apply the rule at the leaf level and check a mixed subtotal and a missing attribute before relying on higher-level behavior. For a row-specific limit such as example 19, a second Formula measure can calculate `IF(${proposedDiscount} > ${discountCap}, 1, 0)`. Set the formatting test to that flag and the target to the proposed discount.

## Twenty business examples

These are illustrative policies and expected results at the indicated grain. Each expression uses readable aliases for registered attributes and current-sheet measures. Bind each attribute alias with `attribute_ref` and each measure alias with the sheet’s measure key. Text such as `"Cold"` denotes a model member. The percentages and thresholds are example business assumptions.

| # | Planning decision and grain | Formula measure in business terms | How the planner uses it |
|---|---|---|---|
| 1 | Retail promotion funding by SKU and market | `IF(AND(Brand == "Brand 1", Country == "Canada"), Sales * 0.04, 0)` | **Visible amount.** Eligible sales of 50,000 earn 2,000 in funding. |
| 2 | Freight cost by SKU and delivery zone | `IF(AND(Temperature == "Cold", Zone == "Remote"), Cases * 7, Cases * 3)` | **Visible cost.** Ten cold cases shipped to a remote zone cost 70. |
| 3 | Manufacturing yield by part and plant | `IF(ProcessClass == "Precision", InputUnits * 0.96, InputUnits * 0.99)` | **Visible output.** 1,000 precision input units yield 960 planned good units. |
| 4 | Safety stock by SKU and warehouse | `IF(ServiceClass == "Critical", DemandPerDay * 14, DemandPerDay * 5)` | **Visible buffer.** A critical item at 20 units per day needs 280 units. |
| 5 | Subscription renewals by customer and quarter | `IF(ContractTier == "Enterprise", ExpiringARR * 0.95, ExpiringARR * 0.80)` | **Visible outlook.** Enterprise ARR of 100,000 contributes 95,000 to expected renewals. |
| 6 | Workforce cost by employee and month | `IF(EmploymentClass == "Permanent", Salary * 0.12, 0)` | **Visible employer contribution.** A qualifying salary of 5,000 adds 600. |
| 7 | Spare parts by asset and service site | `IF(AssetClass == "Turbine", ServiceVisits * 3, ServiceVisits)` | **Visible demand.** Four turbine visits require 12 kits. |
| 8 | Margin exceptions by product and region | `IF(AND(Segment == "Premium", MarginPct < 0.30), 1, 0)` | **Formatting helper.** Highlight the margin cell when a premium item falls below 30%. |
| 9 | Waste exposure by SKU and depot | `IF(AND(ShelfLifeBand == "Short", DaysOfSupply > 10), 1, 0)` | **Formatting helper.** Flag 12 days of short-life stock on the inventory balance. |
| 10 | Supplier capacity by component and month | `IF(AND(SourcingClass == "Single source", Demand > Capacity), 1, 0)` | **Formatting helper.** Highlight demand where a single-source component exceeds capacity. |
| 11 | Capital projects by project and quarter | `IF(AND(ProjectStage == "Approved", Spend > Budget), 1, 0)` | **Formatting helper.** Mark an approved project’s spend when it exceeds budget. |
| 12 | Staffing by store and week | `IF(AND(StoreFormat == "Flagship", PlannedHours < MinimumHours), 1, 0)` | **Formatting helper.** Highlight the hours gap on the staffing forecast. |
| 13 | Receivables by customer and month | `IF(AND(RiskBand == "High", DaysPastDue > 30), 1, 0)` | **Formatting helper.** Color the outstanding balance for high-risk, overdue customers. |
| 14 | Markdown planning by style and selling market | `IF(AND(Lifecycle == "Clearance", MarketStatus == "Open"), 1, 0)` | **Input helper.** Allow markdown entry only for clearance styles in open markets. |
| 15 | Purchase orders by SKU and supplier | `IF(AND(ItemStatus == "Active", SupplierStatus == "Approved"), 1, 0)` | **Input helper.** Permit order quantity entry for an active item with an approved supplier. |
| 16 | Merit planning by employee and pay period | `IF(AND(ReviewStatus == "Eligible", PayPlan == "Salaried"), 1, 0)` | **Input helper.** Open the merit percentage for eligible salaried employees. |
| 17 | Maintenance spending by asset and site | `IF(AND(AssetStatus == "In service", MaintenanceOwner == "Internal"), 1, 0)` | **Input helper.** Permit internal labor overrides on in-service assets. |
| 18 | R&D funding by project and cost center | `IF(AND(FundingStage == "Released", CenterStatus == "Active"), 1, 0)` | **Input helper.** Permit funding adjustments only after release to an active center. |
| 19 | Discount authority by product and sales channel | `IF(AND(PriceTier == "Premium", ChannelType == "Distributor"), 0.08, 0.05)` | **Visible limit and rule driver.** Display the cap and highlight a proposed 9% discount against an 8% cap. |
| 20 | Launch demand by product and market | `IF(AND(Lifecycle == "Launch", MarketApproval == "Cleared"), 1, 0)` | **Shared helper.** Use one flag to highlight launch-ready rows and permit entry in the launch override. Show the flag if planners need to see why entry is available. |
