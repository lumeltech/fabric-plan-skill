# Planning date formula business use cases, part 3: period keys, conditions, and helpers

Each row pairs a planner's request with a formula they can adapt. Bracketed names represent measures, dimension fields or inputs to bind in the target sheet. Dates, thresholds and units in individual prompts are example assumptions. Use the period grain and business calendar specified for the report. This part continues the prompt table and closes with the shared formula notes.

## Contents

- [Business prompts: period keys, conditions, and eligibility](#business-prompts-period-keys-conditions-and-eligibility)
- [Formula notes](#formula-notes)

## Business prompts: period keys, conditions, and eligibility

| Formula group | Prompt wording | Formula pattern | How to choose the arguments |
|---|---|---|---|
| SHIFT and COLUMN.CURRENT_PERIOD | Procurement — for each delivery month show the order-release month two months earlier. | `SHIFT(COLUMN.CURRENT_PERIOD, "-2M")` | Anchor the shift on each delivery month. A negative two-month offset returns the corresponding order-release month. |
| SHIFT and COLUMN.CURRENT_PERIOD | Credit control — set the follow-up date one quarter after each review date. | `SHIFT([Review Date], "1Q")` | Anchor on each individual review date and shift forward one quarter to get its follow-up date. |
| SHIFT and COLUMN.CURRENT_PERIOD | Payroll — include wages only from the employee's start month onward on a monthly grid. | `IF(COLUMN.CURRENT_PERIOD >= DATE(YEAR([Start Date]), MONTH([Start Date]), 1), [Monthly Wages], 0)` | Use the hire year and month with day 1. An inclusive comparison starts the monthly wage in the hire-month column. |
| SHIFT and COLUMN.CURRENT_PERIOD | Purchasing — total demand for the next N periods in the planner's chosen unit, beginning one full period ahead. N is a positive integer and the chosen unit matches the grid. | `MOVINGSUM([Demand], SHIFT(COLUMN.CURRENT_PERIOD, CONCATENATE("1", [Period Unit])), SHIFT(COLUMN.CURRENT_PERIOD, CONCATENATE([N], [Period Unit])))` | Choose a positive whole count and use the same unit at both endpoints. On a quarterly grid, N equal to three selects the next three quarters. |
| SHIFT and COLUMN.CURRENT_PERIOD | Schedule a quality follow-up exactly 14 calendar days after each audit. | `SHIFT([Audit Date], "14D")` | Anchor on the individual audit date so the follow-up stays fixed as the grid column changes. |
| DATE and period keys | Retrieve the baseline forecast for a selected month, or the steel index for a tender-close month, using a YYYYMM text key. | `VALUEAT([Measure], DATE(VALUE(LEFT([Month Key], 4)), VALUE(RIGHT([Month Key], 2)), 1))` | Pair the baseline forecast with the selected month, or the steel index with the tender-close key. For 202602 use year 2026, month 02 and day 1 on a monthly grid. |
| DATE and period keys | Revenue planning — aggregate bookings from a campaign start month supplied as YYYYMM through its final month supplied in the same format. | `SUM(SELECT.BYDATE([Bookings], DATE(VALUE(LEFT([Start Key], 4)), VALUE(RIGHT([Start Key], 2)), 1), DATE(VALUE(LEFT([End Key], 4)), VALUE(RIGHT([End Key], 2)), 1)))` | Parse both YYYYMM keys into month-start dates and use them as inclusive bounds for summing bookings. |
| DATE and period keys | Procurement — match a delivery date to the ERP's six-character month key, including the leading zero for January through September. | `CONCATENATE(YEAR([Delivery Date]), RIGHT(CONCATENATE("0", MONTH([Delivery Date])), 2))` | Build a text key from the delivery year and a two-character month. January 2026 must retain its zero and produce 202601. |
| DATE and period keys | Finance — create the numeric YYYYMM reconciliation key from the posting date. | `YEAR([Posting Date]) * 100 + MONTH([Posting Date])` | Use the posting date’s year and month. Multiplying the year by 100 reserves two places for the numeric month. |
| DATE and period keys | Allocation — produce a numeric YYYYPPP key for a model that encodes calendar months as 001 through 012. | `YEAR([Allocation Date]) * 1000 + MONTH([Allocation Date])` | Multiply the year by 1000 when the key has a three-place period. January 2026 becomes 2026001 when period 001 represents January. |
| DATE and period keys | HR — align employees hired on different days of the same month to one monthly hiring cohort. | `DATE(YEAR([Hire Date]), MONTH([Hire Date]), 1)` | Keep the hire year and month and set day to 1 so everyone hired in the same month shares a cohort date. |
| DATE and period keys | When does service begin if the schedule starts three months after the installation month encoded as YYYYMM? | `ADDMONTHS(DATE(VALUE(LEFT([Install Key], 4)), VALUE(RIGHT([Install Key], 2)), 1), 3)` | Parse the key before adding months. An October installation rolls into January of the following year. |
| DATE and period keys | Give each invoice the six-character text key for the following posting month. | `CONCATENATE(YEAR(SHIFT([Invoice Date], "1M")), RIGHT(CONCATENATE("0", MONTH(SHIFT([Invoice Date], "1M"))), 2))` | Shift first, then extract the year and zero-pad the month. A December 2026 invoice yields the text key 202701. |
| DATE and period keys | Convert a legacy YYYYPPP period key to its month-start date, where 001–012 mean January–December. | `DATE(VALUE(LEFT([Legacy Period], 4)), VALUE(RIGHT([Legacy Period], 2)), 1)` | For 2026009, period 009 represents September. A 13-period fiscal calendar requires its own mapping. |
| DATE and period keys | Create a numeric reconciliation key for the month before the reporting month. | `YEAR(SHIFT(COLUMN.CURRENT_PERIOD, "-1M")) * 100 + MONTH(SHIFT(COLUMN.CURRENT_PERIOD, "-1M"))` | Shift the date before constructing the numeric YYYYMM key. January 2027 yields 202612. |
| ADDMONTHS and ROUND | Subscriptions — schedule the renewal review after the contracted number of months. | `ADDMONTHS([Contract Start], [Term Months])` | Use contract start as the anchor and the term in whole months. A positive term places the review after the start date. |
| ADDMONTHS and ROUND | Inventory — set the first replenishment month after production and transit. This plan explicitly treats 30 days as one month and rounds to the nearest whole month. | `ADDMONTHS([Order Month Start], ROUND(([Production Days] + [Transit Days]) / 30, 0))` | Add production and transit days before rounding. Choose 30 days per month and nearest-month rounding only when the plan specifies that convention. |
| ADDMONTHS and ROUND | When must a training cohort start to meet the required staffing month, or tooling be ordered to meet the first production month? | `ADDMONTHS([Required Month], 0 - [Lead Months])` | For staffing, subtract whole onboarding months from the required staffing month. For tooling, subtract the supplier’s whole-month lead time from the first production month. |
| ADDMONTHS and ROUND | Portfolio planning — move the planned investment month by the scenario's timing adjustment, which can advance or delay investment. | `ADDMONTHS([Investment Month], [Timing Adjustment Months])` | Use the baseline investment month and the scenario’s signed adjustment. A negative month count advances the investment and a positive count delays it. |
| ADDMONTHS and ROUND | When should project benefits begin if policy converts four estimated weeks to one month and rounds to the nearest month? | `ADDMONTHS([Project Start Month], ROUND([Estimated Weeks] / 4, 0))` | Use the divisor and rounding convention specified by the project policy before adding months. |
| IF, AND, OR and SWITCH | Contracts — recognize the monthly fee only during the contract's active months, including the first and last. | `IF(AND(COLUMN.CURRENT_PERIOD >= [First Billable Month], COLUMN.CURRENT_PERIOD <= [Last Billable Month]), [Monthly Fee], 0)` | Align both contract boundaries to the monthly grid. Inclusive comparisons recognize the fee in the first and last billable months. |
| IF, AND, OR and SWITCH | Payroll — start the allowance as soon as either certification route qualifies an employee. Both eligibility months are populated. | `IF(OR(COLUMN.CURRENT_PERIOD >= [Internal Qualification Month], COLUMN.CURRENT_PERIOD >= [External Qualification Month]), [Allowance], 0)` | Use the two populated qualification months. OR activates the allowance as soon as the current month reaches either one. |
| IF, AND, OR and SWITCH | Distribution — apply transit lead time for distributors and resellers. Direct channels can release in the order month. | `IF(OR([Channel] == "Distributor", [Channel] == "Reseller"), ADDMONTHS([Order Month], [Transit Months]), [Order Month])` | Use the channel labels from the model. Shift the order month by whole transit months for either indirect channel and use the order month for direct channels. |
| IF, AND, OR and SWITCH | Program funding — fund the test phase from pilot start, then switch to the operating budget starting in the launch month. Earlier months receive zero. | `SWITCH(TRUE, COLUMN.CURRENT_PERIOD >= [Launch Month], [Operating Budget], COLUMN.CURRENT_PERIOD >= [Pilot Month], [Pilot Budget], 0)` | Test launch first because launch months also satisfy the earlier pilot cutoff. Use the budget for the first phase condition that matches. |
| IF, AND, OR and SWITCH | Start the supplier fee in the month after qualification, with zero in the qualification month. | `IF(COLUMN.CURRENT_PERIOD >= SHIFT([Qualification Month], "1M"), [Supplier Fee], 0)` | Use a month-start qualification date. Move the inclusive eligibility cutoff one month forward. |
| IF, AND, OR and SWITCH | Pay the commissioning bonus once, in the commissioning month. | `IF(COLUMN.CURRENT_PERIOD == DATE(YEAR([Commissioning Date]), MONTH([Commissioning Date]), 1), [Bonus Amount], 0)` | Normalize the event date to month start. Equality limits payment to that single monthly column. |
| IF, AND, OR and SWITCH | Use actual warranty claims through the selected close month and forecast claims thereafter. | `IF(COLUMN.CURRENT_PERIOD <= [Closed Through Month], [Actual Claims], [Forecast Claims])` | Include the selected close month in actuals because it is already finalized. |
| IF, AND, OR and SWITCH | Charge rent from handover through the month before exit. The exit month is rent-free. | `IF(AND(COLUMN.CURRENT_PERIOD >= [Handover Month], COLUMN.CURRENT_PERIOD < [Exit Month]), [Monthly Rent], 0)` | Align the dates to month start. Include handover and exclude the exit month. |
| IF, AND, OR and SWITCH | Apply the introductory, standard and renewal equipment tariffs from their respective start months. | `SWITCH(TRUE, COLUMN.CURRENT_PERIOD >= [Renewal Month], [Renewal Rate], COLUMN.CURRENT_PERIOD >= [Standard Start Month], [Standard Rate], COLUMN.CURRENT_PERIOD >= [Launch Month], [Intro Rate], 0)` | Test the latest milestone first because all three date conditions are true by renewal. |
| Eligibility and hidden helpers | Pricing — show both revenue at last month's price and the value of the price change. | **Prior Price** = `VALUEAT([Price], "-1M")` → **Revenue at Prior Price** = `[Units] * [Prior Price]` and **Price Impact** = `[Units] * ([Price] - [Prior Price])` | Bind one prior-price helper to both outputs. Use the same current units when calculating prior-price revenue and the impact of the price change. |
| Eligibility and hidden helpers | Fulfillment — release units only after the later of approval and availability. All three dates use month-start grain. | **Eligible From** = `IF([Approval Month] >= [Available Month], [Approval Month], [Available Month])` → **Releasable Units** = `IF(COLUMN.CURRENT_PERIOD >= [Eligible From], [Planned Units], 0)` | Use approval and availability dates at month-start grain. The later date sets eligibility, and the inclusive cutoff allows release that month. |
| Eligibility and hidden helpers | Seasonal allocation — split a budget in proportion to eligible monthly demand. Use the fixed season dates and display zero for an empty season. Evaluate the output in the season's columns. | **Eligible Weight** = `IF(COLUMN.CURRENT_PERIOD >= [Eligible From], [Demand Weight], 0)` → **Season Weight** = `SUM(SELECT.BYDATE([Eligible Weight], [Season Start], [Season End]))` → **Allocated Budget** = `IF([Season Weight] == 0, 0, [Season Budget] * [Eligible Weight] / [Season Weight])` | Use one budget per allocation group. Keep season boundaries fixed for every column’s denominator and choose the requested result for zero total weight. |
| Eligibility and hidden helpers | Commercial finance — show a three-month realized price weighted by units. The requested result is zero when total units are zero. | **Window Revenue** = `MOVINGSUM([Revenue], SHIFT(COLUMN.CURRENT_PERIOD, "-2M"), COLUMN.CURRENT_PERIOD)` and **Window Units** = `MOVINGSUM([Units], SHIFT(COLUMN.CURRENT_PERIOD, "-2M"), COLUMN.CURRENT_PERIOD)` → **Realized Price** = `IF([Window Units] == 0, 0, [Window Revenue] / [Window Units])` | Use identical three-month windows for revenue and units. Dividing their totals weights price by units sold. Return zero when total units are zero. |
| Eligibility and hidden helpers | What was the unit-weighted defect rate over the last three completed months? Return zero when nothing was inspected. | **Defects in Window** = `MOVINGSUM([Defects], SHIFT(COLUMN.CURRENT_PERIOD, "-3M"), SHIFT(COLUMN.CURRENT_PERIOD, "-1M"))` and **Inspected in Window** = `MOVINGSUM([Units Inspected], SHIFT(COLUMN.CURRENT_PERIOD, "-3M"), SHIFT(COLUMN.CURRENT_PERIOD, "-1M"))` → **Defect Rate** = `IF([Inspected in Window] == 0, 0, [Defects in Window] / [Inspected in Window])` | Hide the two totals. Sum defects and inspections over identical completed months before dividing so each inspected unit receives equal weight. |
| Eligibility and hidden helpers | How much electricity did we use above a fixed per-day allowance during the heatwave? | **Per-Day Excess** = `IF([kWh per Day] > [Per-Day Allowance], [kWh per Day] - [Per-Day Allowance], 0)` → **Heatwave Excess** = `SUM(SELECT.BYDATE([Per-Day Excess], [Heatwave Start], [Heatwave End]))` | Subtract the allowance separately each day, floor the result at zero, then sum. Summing all kWh on breach days would overstate the excess. |
| Eligibility and hidden helpers | Spread a co-marketing fund by planned impressions over the approved campaign months. Show zero outside those months. | **Eligible Impressions** = `IF(AND(COLUMN.CURRENT_PERIOD >= [Approval Month], AND(COLUMN.CURRENT_PERIOD >= [Campaign Start], COLUMN.CURRENT_PERIOD <= [Campaign End])), [Planned Impressions], 0)` → **Campaign Impressions** = `SUM(SELECT.BYDATE([Eligible Impressions], [Campaign Start], [Campaign End]))` → **Monthly Funding** = `IF([Campaign Impressions] == 0, 0, [Campaign Fund] * [Eligible Impressions] / [Campaign Impressions])` | Use a fixed campaign denominator and enforce approval and both campaign bounds in the numerator. Here zero eligible impressions means zero funding. |
| Eligibility and hidden helpers | Estimate warranty costs two months after sale using the sale-month claim rate and the claim-month repair cost. | **Expected Claims** = `VALUEAT([Units Sold], "-2M") * VALUEAT([Agreed Claim Rate], "-2M")` → **Warranty Cost** = `[Expected Claims] * [Repair Cost per Claim]` | Shift units and rate together to the sale cohort. Apply repair cost in the current claim month. |
| Eligibility and hidden helpers | Show a depot’s first eligible month for overflow orders and its available capacity once both permit and fit-out are complete. | **Fit-out Complete** = `ADDMONTHS([Fit-out Start Month], [Fit-out Months])` → **First Eligible Month** = `IF([Permit Month] >= [Fit-out Complete], [Permit Month], [Fit-out Complete])` → **Available Overflow Capacity** = `IF(COLUMN.CURRENT_PERIOD >= [First Eligible Month], [Overflow Capacity], 0)` | Take the later milestone. Hide Fit-out Complete and expose both the eligibility date and available capacity because the planner needs both outputs. |

## Formula notes

### VALUEAT

Use a date for a fixed baseline and an offset for a comparison that moves with the evaluated column. On a monthly grid, day 1 identifies the month.

### SELECT.BYDATE

The selected cells include both endpoints. `MINDATE` starts at the first date on the grid. Use the calendar or fiscal start when the business wants the accumulation to reset. Start and end inputs below are dates at the grid grain.

### MOVINGSUM

Use for quantities that add across periods. State whether the current period belongs in the window. Monthly windows from −2M through the current month contain three months.

### MOVINGAVERAGE

Each selected period contributes one observation. If the requested rate is weighted, aggregate its numerator and denominator over the same window first.

### PERIOD_RANGE and FILTER

`PERIOD_RANGE(startDate, endDate)` provides the dates. `FILTER([Measure], dates, predicate)` evaluates `THIS` for each measure cell in that window at the current row grain. The outer function determines what to do with the qualifying values. Confirm how an empty result should appear. `NOT(ISBLANK(THIS))` retains submitted zeros.

### SHIFT and COLUMN.CURRENT_PERIOD

Use a date-valued expression for a cutoff or window boundary. `COLUMN.CURRENT_PERIOD` follows the grid column. The count and unit in an offset come from the business request.

### DATE and period keys

`LEFT` and `RIGHT` extract year and month text. `VALUE` converts the pieces to numbers for `DATE`. In the other direction, `YEAR` and `MONTH` extract components and `CONCATENATE` can preserve a fixed-width text key. A month encoded as 001–012 can use the calendar month only when the model defines that mapping. Resolve fiscal calendars and adjustment periods from the model.

### ADDMONTHS and ROUND

Use `ADDMONTHS` for a date plus a variable number of whole months. Apply the business's rounding rule when the source lead time is in a different unit.

### IF, AND, OR and SWITCH

Compare dates at the same grain. When several branches can match in `SWITCH(TRUE, ...)`, put the business's highest-priority condition first.

### Eligibility and hidden helpers

In the table, bold measure names identify helpers and outputs to create. Each arrow means the next formula consumes the preceding helper. Keep a single-use expression inline when that reads clearly. For a reusable intermediate, declare it on the owning sheet and hide it in **Show Columns** with `"visible": false`. Bind downstream formulas to the helper's declared key, as the planning date formulas guide describes for composing formulas and hiding intermediate measures.
