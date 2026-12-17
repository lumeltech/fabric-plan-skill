# Plan Dashboard Playbooks

What goes in the slots of a designed Intelligence sheet: the chart for each
question, the measures for each business subject, and playbooks for common
finance and operations requests. Read `references/authoring/intelligence/design.md` first; take the
regions from `references/authoring/intelligence/design/layouts.md`.

## Contents

- [Chart choice by question](#chart-choice-by-question)
- [What goes in the slots](#what-goes-in-the-slots)
- [Plan vs actual](#plan-vs-actual)
- [Profit and loss](#profit-and-loss)
- [Opex and cost centres](#opex-and-cost-centres)
- [Forecast](#forecast)
- [Revenue and margin](#revenue-and-margin)
- [Workforce](#workforce)
- [Sales pipeline](#sales-pipeline)
- [Operational KPIs](#operational-kpis)
- [Additional subjects](#additional-subjects)
- [Cross-cutting rules](#cross-cutting-rules)

## Chart choice by question

| Question | Chart | Use when | Otherwise |
|---|---|---|---|
| One number | `CARD` (with `PY` or `PL`) | A KPI | Never a chart of one value |
| Trend | `LINE` | One month-grain column, 7 or more points | 6 or fewer periods: `COLUMN_VERTICAL` or cards |
| Ranking | `COLUMN_HORIZONTAL` | About 20 entities or fewer | More: a `TABLE` of the top entities |
| Actual against a comparison | `COLUMN_HORIZONTAL` with AC + PY (+ PL) | The model has a `PY` measure | `COLUMN_HORIZONTAL` with AC + PL |
| Bridge (what moved the total) | `WATERFALL_HORIZONTAL` (variance), `WATERFALL_SINGLE_MEASURE_VERTICAL` (one measure) | 15 steps or fewer | Ranked variance bars |
| Part of a whole | `DONUT_CHART` | 5 slices or fewer | 6-20: `COLUMN_HORIZONTAL`; more: `TREE_MAP` |
| Mix over time | `STACKED_COLUMN_VERTICAL` | 5 stack members or fewer | One `LINE` with several measures |
| Relationship | `SCATTER_PLOT`, `BUBBLE_PLOT` | Two measures across 10 or more entities | Two bar charts side by side |
| Stages | `FUNNEL` | Each stage is a subset of the one before | `COLUMN_HORIZONTAL` by stage |
| Against target | `LINEAR_GAUGE_HORIZONTAL` (one value) or `COLUMN_HORIZONTAL` (by entity), target in `PL` | A target measure | Bullets (`IBCS_BULLET_HORIZONTAL`) only with a `PY` measure: they require one |
| Distribution | `HISTOGRAM` | A numeric category | `COLUMN_VERTICAL` by a banding column |
| Detail rows | `TABLE` | Exceptions or a finer category, 1-4 model measures (no aggregated columns) | Never the headline |

## What goes in the slots

Choose KPIs and the hero from the model by subject. Use the model's own measures
first; take a column with its default aggregation only when no measure fits.

| Subject | KPIs | Hero | Supports |
|---|---|---|---|
| Finance, plan vs actual | Revenue, cost, profit, margin %, each with PL or PY | Actual vs plan over time | Variance bridge (waterfall), actual vs plan by entity |
| Profit and loss | Revenue, cost, profit, margin % | Revenue and profit over time | Profit by category, revenue mix (5 or fewer) |
| Sales | Sales, profit, orders, margin % | Sales over time with PY | By region, by category, top products |
| Pipeline | Pipeline value, opportunities, win rate, deal size | Funnel by stage | By close month, by owner |
| Operations | Units, on-time %, lead time, defects | Volume over time with target | Actual vs target by site, exceptions by item |
| Workforce | Headcount, hires, attrition %, tenure | Headcount over time | By department, mix (5 or fewer) |
| Marketing | Spend, leads, conversions, cost per lead | Spend and leads over time | Conversion funnel, leads by channel |
| Other | The 3-4 most used measures | Main measure over time, or by the best category | Second and third category |

No time column: the hero becomes a `COLUMN_VERTICAL` by the main category.
No PY or plan measure: cards and bars show the actual alone; say so in the brief.
A playbook below applies when the model has the measures it needs (a summed
column counts); name the missing ones in the brief instead of filling a slot
with something else.

## Plan vs actual

For "are we on plan?". Needs an actual and a plan measure on the same grain.
Executive summary A when 3-4 metrics each have an actual and a plan (one card
per metric) and there is a date; with 1-2 metrics, or no date, Comparative
benchmark A. The variance types need a `PY` measure; with only actual and plan,
use the right column.

| Slot | With a PY measure | Actual and plan only |
|---|---|---|
| KPI cards | `CARD`: AC + PL (+ PY) | `CARD`: AC + PL |
| Hero, over months | `LINE_INTEGRATED`: AC + PY + PL | `LINE`: AC + PL |
| Bridge by entity | `WATERFALL_HORIZONTAL`: AC + PY + PL | `COLUMN_HORIZONTAL`: AC + PL |
| Variance by entity | `COLUMN_HORIZONTAL`: AC + PY + PL | `COLUMN_HORIZONTAL`: AC + PL |
| Exceptions | `TABLE`: entity with actual, plan and variance measures | same |

The integrated variance bar (`COLUMN_INTEGRATED_HORIZONTAL`) has no tested
template yet, so it is not recommended. The other integrated variance charts
draw the difference and the % difference beside each bar, anchored at zero.
They require `PY` and draw the difference against it by default; `PL` adds the
plan as a second reference. So for "are we on plan?"
alone, prefer the right column; use the left one when the user also asks about
growth. Never put the plan measure in the `PY` bucket: the chart labels it "PY".
Say in the brief which column you used. No date column: drop the trend and use
Comparative benchmark A (variance by entity, a total card, a comparison). Plans often cover
every month while actuals stop at the last closed month; say so when the trend
shows plan alone at the end.

## Profit and loss

Needs revenue and cost or profit measures (or an account dimension with an
amount) and a date. Executive summary A or B.

- KPIs: revenue, gross profit, profit, margin %, each against PY or PL.
- Hero: revenue and profit by month (`LINE`, both in `AC`).
- Supports: profit by account group or entity (`COLUMN_HORIZONTAL`); the largest
  movements as a `TABLE` with actual, comparison and variance measures.
- Margin % is a ratio: take it from a model measure, never a summed column.

## Opex and cost centres

Needs an expense measure, a cost centre or department, and a date. Lower is
better. Operational monitor C or Comparative benchmark A.

- KPIs: total spend against plan, the largest categories.
- Spend against plan by cost centre: `COLUMN_HORIZONTAL` with AC + PL. The
  integrated variance colours read higher as better and the script cannot
  invert them, so do not use them for costs; write "lower is better" in the
  subtitle.
- Spend trend by category: `STACKED_COLUMN_VERTICAL` (5 categories or fewer).
- Detail: `TABLE` of cost centre and category with actual, plan and variance.

## Forecast

Needs a forecast measure and an actual (optional plan, PY). Executive summary A.

- Hero: `LINE` with AC and FC (and PL when present); actuals and forecast stay
  separate series unless the model has a measure that combines them.
- KPIs: the full-year outlook against PL and PY only when an outlook measure
  exists; otherwise actual to date.
- Supports: forecast against plan by entity (`COLUMN_HORIZONTAL` with AC + FC,
  or AC + PL).
- Never invent an accuracy view; show one only when the model has an accuracy
  or error measure.

## Revenue and margin

Needs revenue with product, customer or region, and a date. Executive summary A
or Analytical canvas B.

- KPIs: revenue, margin %, volume, each against PY or PL.
- Hero: revenue by month against PY.
- Supports: contribution by product or region (`COLUMN_HORIZONTAL`; `TREE_MAP`
  only for part-to-whole with 20 tiles or fewer); a `TABLE` of the top customers
  or products.
- Average price and margin % are ratios: model measures only. Customer columns
  are often high-cardinality: rank, never a donut.

## Workforce

Needs a headcount or FTE measure, an organisation dimension and a date.
Executive summary A or B.

- KPIs: headcount against plan, hires, leavers, attrition %.
- Hero: period-end headcount by month (`LINE`).
- Supports: headcount by department against plan (`COLUMN_HORIZONTAL`); hires
  against leavers by month (`COLUMN_ADDITIONAL_MEASURE_COLUMN_VERTICAL`, both in
  `AC`).
- Keep it at department level; person-level detail may be sensitive.

## Sales pipeline

Needs a pipeline amount, a stage and a date. Executive summary A or Analytical
canvas B.

- KPIs: pipeline value, open opportunities, win rate, average deal size.
- Hero: pipeline by stage (`FUNNEL` only when each stage narrows the one
  before; otherwise `COLUMN_HORIZONTAL`).
- Supports: pipeline by close month; attainment by owner with the quota measure
  in `PL` (`COLUMN_HORIZONTAL`).

## Operational KPIs

Needs operational measures with a target or threshold measure. Operational
monitor A or C.

- Status: one `CARD` or `LINEAR_GAUGE_HORIZONTAL` per KPI with its target.
- Trend: the main KPI by month against target (`LINE`, AC + PL).
- Exceptions: a `TABLE` of the items past their threshold, only when the model
  has a threshold measure or column.

## Additional subjects

These extend the subject table, not the binding or layout rules. Choose only
slots the request needs; use the linked layout's regions, not another template.

| Subject / decision | Required model roles | Starting layout and useful views |
|---|---|---|
| Cash and liquidity | Cash-flow amount and line; period-end cash balance | Executive summary D: cash bridge, balance trend, inflow/outflow mix |
| Subscription revenue | MRR/ARR, month; native churn or retention measures when requested | Executive summary D: revenue trend, movement by category, customer mix |
| Customer experience / IT service | Tickets, response time, native satisfaction/SLA measures; verified exception criteria | Operational monitor C: backlog trend, response-time comparison, ticket detail |
| Manufacturing quality | Measurements or supplied model statistics, line/shift, native defect or yield measures | Analytical canvas B: `HISTOGRAM`, line comparisons, defect breakdown; box plots only with the statistics their buckets require |
| Sustainability and energy | Consumption/emissions, month, source; real targets if requested | Operational monitor D with targets, otherwise Executive summary D: consumption trend and source mix |
| Talent acquisition | Stage, candidates/hires, department/source, native time-to-fill measure | Analytical canvas D: stage funnel, hires by period, department/source comparison, role detail |
| Projects and portfolios | Program, status, budget/forecast, native health measure | Operational monitor C: status breakdown, budget comparison, project detail; no Gantt substitution claimed as a schedule |

## Cross-cutting rules

- **Comparison choice:** use what the model has, in this order for performance
  review: plan (are we on plan?), forecast (where will we land?), prior year
  (are we growing?). At most two comparisons in one visual.
- **Like for like:** compare the same periods; a full year only with an outlook
  measure.
- **Polarity:** revenue, profit and cash in read higher as better; costs,
  expenses, days outstanding and defects read lower as better. Say which in the
  subtitle when a sheet mixes them.
- **Ratios and balances:** margins, rates and averages come from model measures,
  never summed columns; balances and headcount are period-end, never summed
  across months.
- **Scale:** one currency and one scale per sheet; state it in the subtitle.
