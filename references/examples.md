# Authoring examples

Worked request-to-path examples for `authoring` mode. Each one follows the
matching reference in the SKILL.md mode table; run scripts as
`python3 <skill>/scripts/...`, where `<skill>` is the plan-cli folder.

## Contents

- [Request to path](#request-to-path)
- [Worked recipe: monthly sales estimate by Market and SKU](#worked-recipe-monthly-sales-estimate-by-market-and-sku)
- [Business recipes](#business-recipes)
- [Recipe 1: regional sales targets](#recipe-1-regional-sales-targets)
- [Recipe 2: workforce merit planning](#recipe-2-workforce-merit-planning)
- [Recipe 3: department expense budget](#recipe-3-department-expense-budget)
- [Recipe 4: rolling forecast and quarterly review](#recipe-4-rolling-forecast-and-quarterly-review)
- [Recipe 5: risk-adjusted currency outlook](#recipe-5-risk-adjusted-currency-outlook)

## Request to path

| Request | Path |
|---|---|
| "Create a Plan named Budget 2027 in the Finance workspace." | Apply `authoring` mode: resolve the workspace, preflight the name, create, handle LRO if 202, readback. |
| "Connect the Sales Model semantic model to the Budget 2027 Plan in Finance." | Apply `authoring` mode with the semantic-model reference: resolve the Plan and model, check the Plan has no model, bind, readback. Refuse if one is already bound. |
| "Add an Intelligence sheet and a Planning sheet to the Budget 2027 Plan in Finance." | Apply `authoring` mode with the sheets reference: resolve the Plan, Get Definition once, append both empty entries (and the Planning visual parts), send every returned part back, readback. Grid fields are a separate step (Planning grid reference). |
| "Rename the Intelligence 1 sheet in Budget 2027 to Revenue Overview." / "Delete the Planning 1 sheet from Budget 2027." | Apply `authoring` mode with the sheets reference: Get Definition once, change one `displayName`, or drop the entry and its folder parts, send everything else back, readback. Refuse to delete the only sheet. |
| "Set the Overview sheet's canvas background to #F4F6F8 in Budget 2027, Finance workspace." | Apply `authoring` mode with Sheet properties: require its existing saved part, build with `plan_sheet.py edit`, send once and check the readback; never synthesize missing canvas settings. |
| "Add a column chart of Revenue by product category to the Overview sheet of Budget 2027." | Apply `authoring` mode with the charts reference: resolve the Plan, Get Definition once with `plan_chart.py getdef`, list the model's fields with `plan_chart.py fields`, run `plan_chart.py add --fields`, send its body in one update, readback. |
| "Add a Region dropdown Super Filter above the charts on the Overview sheet of Budget 2027." | Apply `authoring` mode with the Super Filters reference: Get Definition once, `plan_chart.py fields --search region`, `add --fields` with a `SLICER` entry in rows 1-2, one update, readback. Other modes, fields and saved selections follow the Super Filter capability matrix. |
| "Move the Revenue chart to the top right of Overview and make it a line chart." | Apply `authoring` mode with the brownfield reference: Get Definition once, `plan_chart.py visuals` to find the chart, `edit` with `place` and `type`, echo before and after, one update, readback. |
| "Put Category in rows, Year in columns and Total Sales as a value on Planning 1 of Budget 2027." | Apply `authoring` mode with the Planning grid reference: Get Definition once, list the model's fields, run `plan_planning.py add-grid` on the empty grid, send its body in one update, readback and `check`. |
| "Add an editable Target column from 0 to 1,000,000 and Variance = Actuals minus Target to Planning 1." | Apply `authoring` mode with the Planning columns reference: Get Definition once, `plan_planning.py add-column` with an `input` and a `formula` (`[Actuals] - [Target]`), echo both, one update, readback and `check`. |
| "Show row totals at the bottom and colour Actuals red when it's below 0 on Planning 1." | Apply the Planning format reference: Get Definition once, `plan_planning.py format` with `totals` and one rule, echo, one update, readback and `check`. |
| "Show dbo.employee from the HR database on a new sheet of Budget 2027." | Apply the PowerTable reference: `plan_powertable.py tables` and `connections` (ask which connection), `getdef`, `add` (rows read-only unless asked), one update, readback and `check`. Creating a table is out of scope. |
| "Delete the Budget 2026 Plan." | Apply `authoring` mode: resolve the exact item, echo `displayName` + `id` (the request already confirms), delete, readback. |

## Worked recipe: monthly sales estimate by Market and SKU

**Request:** one Planning sheet "Sales Estimate"; rows Market > SKU; 2026
months on Columns grouped by quarter; Brand, Category and Subcategory as
attributes of SKU; Market ID and Product ID identify saved entries; Estimated
Units (January-June locked actuals, July-December blank), Current Forecast
Units (read-only) and Variance % = (estimate - forecast) / |forecast|, blank
when either is missing or the forecast is zero; one dashboard showing the grid
and one Home card.

1. `getdef` once, `plan_chart.py fields`; add the Planning sheet if it is
   missing (sheets reference).
2. `add-grid`: rows Market, SKU; Columns Year, Quarter, Month; Values Actual
   Units and Forecast Units (the Forecast's actuals must be in Values).
3. `add-column --fields` on that body:
   ```json
   {"sheet": "Sales Estimate",
    "attributes": [{"owner": "SKU", "field": "Sales[Brand]"},
                   {"owner": "SKU", "field": "Sales[Category]"},
                   {"owner": "SKU", "field": "Sales[Subcategory]"}],
    "columns": [
     {"type": "forecast", "name": "Estimated Units", "actuals": "Actual Units",
      "closedThrough": "2026-06-30", "horizon": {"start": "2026-07-01", "end": "2026-12-31"}},
     {"type": "formula", "name": "Variance %", "formula": "IF(OR(ISBLANK([Estimated Units]), ISBLANK([Forecast Units]), [Forecast Units] == 0), BLANK, ([Estimated Units] - [Forecast Units]) / ABS([Forecast Units]))"}]}
   ```
   A value typed on a subtotal spreads to the open months (forecast.md).
4. `format --fields` on that body: `"keys": {"Market": "MarketID", "SKU":
   "ProductID"}`, `"expandColumns": true` and
   ```json
   "columns": {"rename": {"Forecast Units": "Current Forecast Units"},
               "hide": ["Actual Units"],
               "order": ["Estimated Units", "Current Forecast Units", "Variance %"],
               "percent": ["Variance %"]}
   ```
   Actual Units stays in the grid, hidden, because the Forecast's closed
   months read it. One update, readback, `check`; then `plan_period.py set`
   for 2026 only.
5. Dashboard: `plan_chart.py add` with `newSheet` and one `PLANNING_GRID` item
   for Sales Estimate; then `plan_sheet.py hide-owners` so the Home shows one
   card; then `plan_home.py set` with a cards block. One update per step.

Keys, Forecast and Variance % were saved and shown in the editor on a probe
Plan (2026-12-09), and so was the `columns` step: the new order and header,
Variance % as a percent, and closed months that still show actuals with Actual
Units hidden.

## Business recipes

Five common planning requests, each built only from commands that exist
today. **Status of every recipe: composed from shipped features; not run end
to end live.** Report it that way, and give each feature the status line of
its own reference.

Shared steps: `getdef` once in a new folder; `plan_chart.py fields`; take
table, column and measure names from that list (`EvalSales`, `EvalWorkforce`
and `EvalExpense` below are placeholders); `plan_sheet.py add` for missing
sheets. Chain each command's `--out` into the next `--definition`. Send one
update for the Planning sheets, read back, run `plan_planning.py check`; then
build dashboards on the readback, one more update, and `plan_sheet.py check`.
A linked chart is `COLUMN_VERTICAL`, its axis fields are the source grid's rows
then columns, and it can't read a Forecast or From Sheets column.

### Recipe 1: regional sales targets

**Request:** "Targets per region: last year's sales times a growth rate we
type, actual against target, and highlight the shortfall."

1. Sheet `{"sheets": [{"type": "planning", "name": "Regional Targets"}]}`.
   `add-grid`: rows `EvalSales[Region]`, Columns `Year` (or Year > Quarter >
   Month for monthly targets), Values `Sales Amount` and the model's prior-year
   measure `PY Sales Amount`.
2. `add-column`:
   ```json
   {"sheet": "Regional Targets", "columns": [
    {"type": "input", "name": "Growth %", "format": "percent", "default": 0.05, "min": 0, "max": 1, "total": "average"},
    {"type": "formula", "name": "Target", "formula": "[PY Sales Amount] * (1 + [Growth %])"},
    {"type": "formula", "name": "Shortfall", "formula": "IF([Sales Amount] < [Target], [Target] - [Sales Amount], 0)"},
    {"type": "formula", "name": "Status", "returns": "text", "formula": "IF([Sales Amount] < [Target], \"Below target\", \"On track\")"}]}
   ```
3. `format`: `"columnStyles": [{"column": "Shortfall", "bold": true, "color": "#A60000"}]`.
4. Dashboard: `plan_chart.py add` with `newSheet` "Targets Dashboard": a
   `TEXT` title, a `COLUMN_VERTICAL` with axis Region, Year and `{"sheet":
   "Regional Targets", "column": "Target", "bucket": "AC"}`, and a
   `PLANNING_GRID` of Regional Targets.

**Verify:** `check` ok; four new columns in order; Growth % shows as a percent;
the style is on Shortfall. **Not supported:** a rule that colours a cell when
actual is below *its target*. Rules test a model value column against a fixed
number, and rules on formula columns are refused. Say: "Conditional colouring
compares a model value with a fixed number, so I styled the Shortfall column
red and added a Status label instead." A negative growth rate needs a Number
input with a negative `min`, not `percent`. No prior-year measure in `fields`:
say so; adding one is semantic-model-authoring work.

### Recipe 2: workforce merit planning

**Request:** "Merit increases from 0% to 15% per employee, new salary and merit
cost converted to our reporting currency, and a department view."

1. Sheet "Merit Plan". `add-grid`: rows `EvalWorkforce[Department]`,
   `EvalWorkforce[Employee]`; Columns `Year`; Values `Base Salary`.
2. `format`: `"parameters": [{"name": "FX rate", "type": "number", "value": 1.08, "decimals": true}]`.
3. `add-column` on that body:
   ```json
   {"sheet": "Merit Plan", "columns": [
    {"type": "input", "name": "Merit %", "format": "percent", "default": 0.03, "min": 0, "max": 0.15, "total": "average"},
    {"type": "formula", "name": "New Salary", "formula": "[Base Salary] * (1 + [Merit %])"},
    {"type": "formula", "name": "Merit Cost (reporting)", "formula": "[Base Salary] * [Merit %] * {FX rate}"},
    {"type": "formula", "name": "New Salary (reporting)", "formula": "[New Salary] * {FX rate}"}]}
   ```
4. `format`: `"aggregation"` with `{"column": <each formula>, "rowTotals": "Sum"}`
   so a department adds up its employees.
5. `pivot set`: `{"sheet": "Merit Plan", "views": [{"name": "Department", "rows": ["Department"], "columns": ["Year"]}]}`.

**Verify:** Merit % min 0, max 0.15, default 0.03; the parameter is in
`entityLevelVariables`; the three formulas total `Sum` on rows; the Department
view is listed. A default outside the range is refused ("needs min <= default
<= max"). **Not supported:** a rate per employee currency from a lookup table
(use a model measure in Values if the model has one); the editor look of
parameters and views is not checked yet.

### Recipe 3: department expense budget

**Request:** "Budget = last year's spend plus inflation we can change,
remaining budget, an overspend flag and a comment per line."

1. Sheet "Expense Budget". `add-grid`: rows `EvalExpense[Department]`,
   `EvalExpense[Account]`; Columns `Year`; Values `Actual Spend`, `PY Spend`.
2. `format`: `"parameters": [{"name": "Inflation", "type": "number", "value": 0.03, "decimals": true, "percent": true}]`.
3. `add-column` on that body:
   ```json
   {"sheet": "Expense Budget", "columns": [
    {"type": "formula", "name": "Budget", "formula": "[PY Spend] * (1 + {Inflation})"},
    {"type": "formula", "name": "Remaining", "formula": "[Budget] - [Actual Spend]"},
    {"type": "formula", "name": "Overspend", "returns": "text", "formula": "IF([Actual Spend] > [Budget], \"Overspend\", \"Within budget\")"},
    {"type": "input", "kind": "longtext", "name": "Comments", "once": true}]}
   ```
4. Optional `format` rule on a model value with a number the user gives:
   `{"name": "Spend over 100K", "column": "Actual Spend", "operator": ">", "value": 100000, "background": "#FDE7E9"}`.

**Verify:** `check` ok; Budget reads `VR_<id>` for Inflation; Comments shows
once per row. **Not supported:** colouring Actual Spend when it exceeds Budget
(`test` must be a model value column, refused for a formula). Say so and point
to the Overspend label. A comment per month instead of per line is a long text
input without `once`.

### Recipe 4: rolling forecast and quarterly review

**Request:** "Closed months show actuals, open months start at last month plus
10%, and a quarterly review sheet that reuses that forecast."

1. Sheets "Monthly Forecast" and "Quarterly Review". `add-grid` Monthly
   Forecast: rows `Region`, Columns `Year`, `Quarter`, `MonthNo`, Values
   `Sales Amount`. Then `add-column`:
   ```json
   {"type": "forecast", "name": "Forecast", "actuals": "Sales Amount",
    "closedThrough": "2026-06-30", "horizon": {"start": "2026-07-01", "end": "2026-12-31"},
    "openDefault": {"formula": "COLUMN.ADDMONTH(-1) * 1.1"}}
   ```
2. `add-grid` Quarterly Review: same rows, Columns `Year`, `Quarter` (a leading
   part of the monthly axis), Values `Sales Amount`. `add-column`:
   ```json
   {"sheet": "Quarterly Review", "columns": [
    {"type": "fromSheet", "name": "Forecast (monthly)", "sheet": "Monthly Forecast", "column": "Forecast"},
    {"type": "formula", "name": "Forecast vs Actual", "formula": "[Forecast (monthly)] - [Sales Amount]"},
    {"type": "input", "kind": "longtext", "name": "Review comment"}]}
   ```
3. `plan_period.py set` with `{"year": {"table": "EvalSales", "column":
   "Year"}, "start": 2025, "end": 2026, "sheets": ["Monthly Forecast"]}` (so
   January reads December), then a second `set` 2026 to 2026 for Quarterly
   Review; `plan_period.py check` with each spec.

**Verify:** the Forecast report lists time levels Year, Quarter, Month; the
From Sheets column reports `sourceKind` Forecast; `check` ok. Later months:
`edit-forecast` moves `closedThrough` and the horizon. **Not supported:**
`COLUMN.ADDQUARTER`/`ADDYEAR` open defaults (refused) and trend forecasts; a
dashboard chart of the Forecast itself (link Forecast vs Actual instead).

### Recipe 5: risk-adjusted currency outlook

**Request:** "Local plans by market, converted with an FX rate and a
what-if FX shock, then risk-adjusted per region for an executive review page."

1. Sheets "Local Plan", "FX Outlook", "Risk Outlook", built in that order.
2. Local Plan: rows `Region`, `Market`; Columns `Year`, `Quarter`; Values
   `Sales Amount`. Columns: Number input `Local Adjustment` (min -1000000,
   max 1000000, default 0) and formula `Local Total` = `[Sales Amount] + [Local Adjustment]`.
3. FX Outlook: rows `Region`; Columns `Year`, `Quarter`. `format` parameter
   `{"name": "FX shock", "type": "number", "value": -0.05, "decimals": true, "percent": true}`, then:
   ```json
   {"sheet": "FX Outlook", "columns": [
    {"type": "fromSheet", "name": "Local Plan In", "sheet": "Local Plan", "column": "Local Total"},
    {"type": "input", "name": "FX Rate", "default": 1, "min": 0, "max": 10, "total": "average"},
    {"type": "formula", "name": "Plan (reporting)", "formula": "[Local Plan In] * [FX Rate]"},
    {"type": "formula", "name": "Plan (FX shocked)", "formula": "[Local Plan In] * [FX Rate] * (1 + {FX shock})"},
    {"type": "formula", "name": "FX Exposure", "formula": "[Plan (FX shocked)] - [Plan (reporting)]"}]}
   ```
4. Risk Outlook: rows `Region`; Columns `Year`. Columns: `fromSheet` "FX
   Shocked In" from FX Outlook's `Plan (FX shocked)`; percent input `Risk %`
   (0 to 1, default 0.1, `total` average); formula `Risk-Adjusted Outlook` =
   `[FX Shocked In] * (1 - [Risk %])`; long text `Executive note`, `once` true.
5. Dashboard `newSheet` "Executive Review": `TEXT` title; `CARD` of the model's
   `Sales Amount`; `COLUMN_VERTICAL` with axis Region, Year and Risk Outlook's
   `Risk-Adjusted Outlook`; `PLANNING_GRID` of Risk Outlook.

**Verify:** each From Sheets column reports its source kind; `check` ok on
all three grids; `plan_sheet.py check` verified. **Not supported:** a `CARD`
linked to a Planning column (linked values take `COLUMN_VERTICAL` only:
"Planning chart values currently require COLUMN_VERTICAL"); a feed from a
coarser sheet back to a finer one, or any loop between sheets; live currency
rates (FX Rate is typed or a model value).
