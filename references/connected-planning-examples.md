# Connect planning sheets with Blend dimension mapping

Start with one cell in the report you want to build. Which row members and column period identify it? Which source owns its value? For each source measure, choose how it reaches **each destination dimension**, including the dimensions on Columns. One measure can match Region, look up Product Family and land on a fixed Channel. Another measure on the same report can use different rules.

| When a planner says… | Choose this method on the destination dimension |
| --- | --- |
| “Keep the same region, fiscal year or month.” | **Match** the shared dimension at the same level. |
| “Everything from this sheet belongs to Online.” | **Constant** assigns one named member to the whole contribution. |
| “Base pay goes to Salaries and bonus goes to Incentives.” | **By Measure** uses the identity of each source measure to select a member. |
| “Each SKU already has a product family.” | **Attribute** takes the destination member from a property of each source member. |
| “Our partner uses its own item codes. Merchandising maintains the conversion sheet.” | **Mapping** uses the source key to find a row on the mapping sheet and returns the destination member from that row. |
| “Every channel should use the full price we set for this product.” | **Repeat** supplies the same value to each eligible member of the extra destination dimension. |

For a single source measure, add it from **From Sheets** to the receiving visual's **Values** and open **Map Dimensions**. When several Planning measures feed a single reported value, select the contributing measures in a reusable blend, add the blend to **Values** and configure the dimensions for each source. Keep quantities, rates and monetary amounts in distinct values when building calculations. The cases below use illustrative inputs and expected results. The worked examples and the scope of the available constructors are in the Blend dimension mapping guide and the blend definition construction guide.

## Retail demand planning — combine channel forecasts and price the demand

“Bring our online and partner demand plans together. Show units and revenue by family and channel, using the same family price across channels.”

The destination rows are Region → Product Family → Channel. Columns are Year → Month. Values are Planned Units, Unit Price and calculated Revenue. All three input sheets share Region, Year and Month, so use **Match** on those dimensions for each source.

| Source sheet and planning grain | Product Family rule | Channel rule | Contribution to the report |
| --- | --- | --- | --- |
| Web demand by Region × SKU × Year × Month | **Attribute** reads Family from SKU | **Constant** = Online | Web Units feeds Planned Units. |
| Partner demand by Region × Partner Item × Year × Month | **Mapping** matches Partner Item to the key on the partner catalog sheet and returns Family | **By Measure** sends Distributor Units to Distributor and Marketplace Units to Marketplace | Both measures feed Planned Units. |
| Price book by Region × Product Family × Year × Month | **Match** Product Family | **Repeat** across Channel | Unit Price feeds a separate From Sheets value. |

For North / Drinks in April 2027, the web plan has two SKUs with 60 and 40 units. The partner catalog maps item P17 to Drinks, and the partner plan has 80 distributor units and 20 marketplace units for P17. The April price book lists 12 per unit.

| Destination channel | Planned units | Unit price | Revenue |
| --- | ---: | ---: | ---: |
| Online | 100 | 12 | 1,200 |
| Distributor | 80 | 12 | 960 |
| Marketplace | 20 | 12 | 240 |
| **Family total** | **200** | | **2,400** |

Calculate revenue at the channel level and sum revenue. A Sum subtotal on the repeated price would display 36. Each channel uses 12 to price its units.

## Manufacturing S&OP — compare demand with quarterly capacity

“Can our plant cover the demand forecast for the quarter?” Use Plant → Product Family on rows, Fiscal Year → Fiscal Quarter on columns, and separate values for Demand Units and Capacity Units.

- On the **demand sheet**, Sales plans by Plant, SKU and fiscal month. **Match** Plant and Fiscal Year, use the SKU's **Attribute** for Product Family, and use the fiscal month's **Attribute** for Fiscal Quarter. Each dated fiscal month must resolve to one quarter in the planning calendar.
- On the **capacity sheet**, Operations plans available units by Plant, Product Family, Fiscal Year and Fiscal Quarter. **Match** all four dimensions.

At Plant A, the Pump family has monthly demand of 90, 110 and 100 units in FY2027 Q1. Capacity for the quarter is 280 units. The destination shows demand of **300**, capacity of **280** and a **20-unit shortfall**. Keep the quarterly capacity at its stated grain when comparing the two plans.

## Distribution inventory — reconcile receipts and shipments by fiscal month

“Bring purchase receipts and outbound shipments into the warehouse inventory plan. How many cases will be on hand at month end?” Use Warehouse → Item on rows and Fiscal Year → Fiscal Month on columns. Keep Receipts and Shipments as separate flows in cases.

| Source | Destination row rules | Destination column rules |
| --- | --- | --- |
| Procurement plans receipts by Warehouse, Vendor Item and supplier period | **Match** Warehouse. Use **Mapping** from Vendor Item through the item crosswalk to Item. | Use the calendar crosswalk to map the year-qualified supplier period to Fiscal Year and Fiscal Month, with one mapping per destination dimension. Select the corresponding return column for each destination dimension. |
| Logistics plans shipments by Warehouse, Item, Fiscal Year and Fiscal Month | **Match** both row dimensions. | **Match** Fiscal Year and Fiscal Month. |

Suppose the item crosswalk maps vendor item 42 to Filter A and supplier period FY27-P03 maps to FY2027 March. At East warehouse, March opens with 120 cases, procurement expects 45 cases and logistics expects to ship 30. Closing inventory is **120 + 45 − 30 = 135 cases**. Carry 135 into the next opening balance. A quarter-end balance comes from the last closing snapshot in the quarter.

## Professional services FP&A — bring payroll and a one-time fee into the P&L

“Show salary and bonus by quarter and include the audit fee in Q4.” The destination has Entity → Account on rows, Fiscal Year → Fiscal Quarter on columns and one expense forecast in currency. In this example expenses are displayed as positive amounts.

- On the **payroll sheet**, the team plans Base Pay and Bonus by Entity, Employee, Fiscal Year and Fiscal Quarter. **Match** Entity, Fiscal Year and Fiscal Quarter. Use **By Measure** on Account to send Base Pay to Salaries and Bonus to Incentives. Employee detail sums within each account.
- On the **audit sheet**, each Entity and Fiscal Year has one fee due in Q4. **Match** Entity and Fiscal Year. Set Account to **Constant** Professional Fees and the Fiscal Quarter **column** to **Constant** Q4.

If FY2027 payroll totals 120,000 base and 15,000 bonus each quarter, and the audit fee is 8,000, Q3 expenses are **135,000** and Q4 expenses are **143,000**. Of that Q4 figure, 8,000 appears once on Professional Fees.

## Choosing a method for time columns

| Destination column question | What to configure |
| --- | --- |
| Both sheets have Year, Quarter and Month | **Match** each shared, compatible calendar field. Preserve the year when month or quarter labels recur. |
| Monthly demand should land in its fiscal quarter | **Attribute** when the source fiscal month carries its quarter. Use **Mapping** when an owned calendar sheet translates the source period to the company's fiscal period. |
| An annual fee belongs entirely in December | **Match** Year and use **Constant** December on Month. |
| The source has separate Q1 Budget and Q2 Budget measures | **Match** Year and use **By Measure** on Quarter to send each measure to its named quarter. |
| An annual contract rate applies in every month of that year | **Match** contract and Year. **Repeat** the rate across Month. A 5% rate stays 5% in each month. Spreading an annual spending amount requires a distribution rule with the intended weights. |
