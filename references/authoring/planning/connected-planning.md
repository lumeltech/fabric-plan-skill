# Connected-planning delivery

Use for a requested N-sheet artifact spanning drivers, operations, finance,
forecast and management summary. This is a staged playbook, not a bulk runtime
orchestrator. Use only the capabilities indexed in SKILL.md.

## Contents

- [Plan before construction](#plan-before-construction)
- [Application defaults (new apps)](#application-defaults-new-apps)
- [Default layout](#default-layout)
- [Links between sheets](#links-between-sheets)
- [Build and save](#build-and-save)
- [Folder placement](#folder-placement)
- [Planning-period enforcement](#planning-period-enforcement)
- [Acceptance, not just acknowledgement](#acceptance-not-just-acknowledgement)

## Plan before construction

Resolve the exact workspace, Plan/new name, model, folder and inclusive planning
years. Ask for missing/ambiguous targets. No documented item limit exists to compare a
count with: send Create before building, and on `WorkspaceItemsLimitExceeded` stop and
report a full workspace.
Discover the model fields first; do not invent measures, relationships, date tables
or data. `plan_chart.py fields` lists the model's relationships: take row and column
fields only from tables related to the fact table behind the values (add-grid warns
when two grid tables have no relationship path). If the user names no row field, ask;
if you can't, use the main dimension related to the fact table (for example Region)
and say so in the plan and the report. Check model coverage for the
requested period. Obtain input ranges/defaults, formulas and forecast closed/open
dates where missing. Name unsupported requirements rather than quietly omitting them.

Design exactly **N sheets**, merging stages when N is small and splitting only
when meaningful. Unless the user says otherwise, N counts **Planning sheets**
(stages); the dashboards in the default layout come on top. When you can ask,
ask once before building whether N includes the dashboards; otherwise state your
reading in the plan. For three stages, merge drivers with operations, keep the
financial plan, and merge forecast with the summary. Record sheet type, purpose, row/column grain,
model fields, inputs/formulas, period, upstream dependencies and expected
outputs. An embedded grid is a visual, not an extra sheet. Keep source sheets in
place once embedded. Give each linked grid the source's row and column fields,
or a leading part of them in the same order (a summary sheet with Region and
Year can read a Region > Sub Region by Year > Quarter stage). Allocation down to
finer fields and InfoBridge are outside the verified path.

Create a directed dependency graph and build sources before consumers:
drivers -> operational calculations -> financial summary -> forecast/management
views as appropriate to the model. A source input/formula may feed several
consumers. Do not add a cycle or disguise a copied value as a live connection.

## Application defaults (new apps)

A new app is a new Plan, or the first Planning grid added to a Plan that has
none. Unless the user opts out ("no Home", "no dashboards", "keep the default
font"), every new app gets, in the same build:

| Default | Built with |
|---|---|
| Home on, with a title block and sheet cards | `plan_home.py set` (Home reference; the words come from the request, or offer a draft) |
| One Intelligence "<sheet> Dashboard" per Planning grid, embedding it | `plan_chart.py add` with `newSheet` and a `PLANNING_GRID` item |
| A Page Navigator on every dashboard (the new ones and any existing Intelligence sheet) | `{"type": "PAGE_NAVIGATOR", "region": [1, 1, 12, 1]}` in the same `add` (its tabs are Arial already) |
| Arial | each grid: `format` `{"typography": {"font": "Arial"}}`; text boxes: `"font": "Arial"` in their `add` item. Charts and KPI cards keep their own font |

Echo these defaults in the plan before the write, with the opt-out. Hiding
the Planning sheets behind their dashboards (`plan_sheet.py hide-owners`) stays
an offer: ask first, since only the editor can show them again.

Then check with:

```bash
python3 <skill>/scripts/plan_acceptance.py defaults --definition readback.json [--skip home,dashboards,navigators,arial]
```

It reports Home (enabled, cards), each grid's dashboards, each dashboard's
navigators and every grid, text box or navigator not in Arial. Each `missing`
entry has the `fix` command; `--skip` names what the user opted out of. Exit 1
while anything is missing. `--defaults` on the full acceptance check adds the
same report.

**Existing apps (brownfield).** Defaults are not applied to a Plan that
already has Planning grids. Run `defaults` only to describe gaps, and offer
them; never add a Home, dashboard or sheet the user did not ask for, and say
so if a requested change needs a new sheet.

Wrong: adding a Home and three dashboards while the user asked for one column.
Right: add the column; "The Plan has no Home and Sales Plan has no dashboard.
Add them?"

## Default layout

Follow this pattern unless the user asks for another:

- **One Planning sheet per stage** (for example drivers, operations, finance,
  forecast, summary), each with one grid on the shared grain. Number inputs get
  a default and a min/max range; text inputs get neither. A rate that can go
  below zero (a discount, a decline) is a Number input with a negative `min`:
  a `percent` input takes fractions from 0 to 1 only.
- **Time columns follow the request**, from the model's own date fields of the
  table related to the fact (see Time grain below). Never add Quarter or Month
  just to match an example.
- **One Intelligence dashboard per stage**, named "<stage> Dashboard", that
  embeds that stage's grid (the Embedded grid reference) below a title text box,
  a Page Navigator, Super Filters on the grid's row fields and charts whose
  values link to that sheet's columns (the Linked charts reference). A linked
  chart can't read a Forecast or From Sheets column: link a formula column built
  on it (a variance), or add a native model chart of the actuals.
- **Forecast stage:** when the user asks to forecast a period ("forecast
  2026", open and closed months, "actuals for past months"), build a Forecast
  column: actuals, closed through, horizon and an open default, such as the
  previous month + 10% (the Planning forecast reference). Ask for the period or
  the actuals if they're missing. When they only want a forecast figure, use a
  formula such as `[Prior stage] * (1 + [Trend %]) + [Override]` over a trend
  input and an override input, and say in the report that it is a formula and
  a Forecast column is available.
- You may hide the Planning sheets with `plan_editor.py` (Brownfield advanced
  reference) once every check passes. Ask first: a hidden sheet can be shown
  again only in the Plan editor.

## Time grain

Choose the Columns from what the user asks, using fields that exist in the model:

| The user asks for | Columns, in this order |
|---|---|
| Monthly planning or a monthly forecast | Year > Quarter > Month (Year > Month when the model has no Quarter) |
| Quarterly | Year > Quarter |
| Yearly, or no time word for a non-forecast stage | Year |
| A forecast with no date fields or grain stated | `add-grid` `"columns": "calendar"`: Year > Quarter > Month from the related calendar table (several calendars: ask once which) |

Prefer separate fields (Year, Quarter, MonthName) over a combined YearMonth.
For Month, prefer a numeric month (1-12): a text month name sorts
alphabetically unless the model sorts it by month number, which `fields` does
not show. Use the name only if the user wants names, and check the order.
Stages may differ: a monthly stage can feed a quarterly review through a From
Sheets roll-up (the review's columns are a leading part of the source's). Names
such as Yr, Qtr, MonthName and MonthNumber are recognised as levels; for any
other name pass `columnTimeLevels` (the Planning forecast reference).

## Links between sheets

**From Sheets is the only cross-sheet link in a connected-planning build.**
Bind each upstream column with an `add-column` `fromSheet` entry (Planning
columns reference); formulas then reference the new local column header.

Wrong: connect Financial Plan to Operations with `plan_blend.py`.
Right: add a `fromSheet` column "Ops Revenue" on Financial Plan, then
`[Ops Revenue] - [Opex]`.

A chain is allowed: a formula over a From Sheets column can itself be read by
a later sheet (drivers -> operations -> finance).

**Links load without an editor save.** From Sheets columns, chained links and
charts linked to them rendered on first open with no editor save on three Plans
(observed December 2026). Never ask the user to open the Plan and save sheets to
make links work. If a reader shows "Source data is not ready for the requested
reports" or "Failed to execute semantic model request":

- Run `plan_period.py check`: a date-hierarchy Year filter on a sheet that
  reads another sheet breaks it (Planning period enforcement).
- Reload the sheet once; sheets can take up to a minute to load.
- If the error stays, report the exact text and the sheet. Do not rebuild.

Wrong: "Open and save Drivers, then Operational Plan, in the Plan editor."
Right: run `plan_period.py check`, replace the reader's date-hierarchy Year
filter with a plain Year column scope, update, reload.

Use `plan_blend.py` only when the user explicitly asks for a Blend or a reusable
blend measure. Otherwise leave
`connectedPlanning/blend.json` exactly as returned; never send an empty or
partial one.

Other grain differences are not supported yet: if two stages need fields that
are not a leading part of the source's, say so and offer a shared grain. A Blend
with per-field rules (match, constant, byMeasure, repeat) is possible only when
the user asks; see blend.md.

## Build and save

Bind the existing model, then construct grids and columns using their normal
helpers, sources before consumers. Follow the specific references in SKILL.md;
never clone unrelated connections or schedules.

**Build order** (each builder reads the previous one's body, so a full build is
two updates):

1. Planning sheets: `add-grid`, `add-column` and the Arial `format` for every
   stage, sources first. Update, then readback and `plan_planning.py check`.
2. Dashboards: `plan_chart.py add` for each (navigator, title, Super Filters,
   embedded grid, linked and native charts), chained body to body; then
   `plan_home.py set` on that body (Home cards list the new sheets).
3. `plan_period.py set` on that body (skips filters without Year).
4. One update, readback, then `plan_sheet.py check`, `plan_planning.py check`,
   `check-values`, `plan_period.py check` and `plan_acceptance.py defaults`.

Keep unknown parts unchanged. Before each update, reconcile the fresh definition
with the baseline used for construction; stop on conflicting user edits. A
comparison is not an atomic conditional write. Serialize definition operations,
retain operation IDs, and resume an uncertain LRO rather than resubmitting.

## Folder placement

Create Plan has no documented folder field. After creation succeeds, use public
[List Folders](https://learn.microsoft.com/rest/api/fabric/core/folders/list-folders)
and [Move Item](https://learn.microsoft.com/rest/api/fabric/core/items/move-item).
Folder listing is a preview API. Listing needs Workspace.Read.All or
Workspace.ReadWrite.All; moving needs Workspace.ReadWrite.All and Contributor.
The helper reuses normal Fabric authentication and attribution.

```bash
python3 <skill>/scripts/plan_location.py folders --workspace <workspace-id> --out folders.json
python3 <skill>/scripts/plan_location.py move --workspace <workspace-id> --plan <plan-id> --folder "Finance/Budget"
```

Resolve exact paths or IDs within that workspace, including pagination. Ask before
creating a missing folder; never silently place the Plan at root. `--root` means
an explicit move to workspace root. Only Plans are moved; an item GET must confirm
the requested folder afterward. If creation succeeded but placement failed,
report the created Plan and unresolved placement; do not create a duplicate.

## Planning-period enforcement

Use an existing integer calendar/fiscal Year column; don't infer one from captions.
Date axes and forecast horizons alone do not restrict every visual.

```json
{"year": {"table": "Calendar", "column": "Year"}, "start": 2026, "end": 2027}
```

```bash
python3 <skill>/scripts/plan_period.py set --definition getdef.json --fields fields.json --spec period.json --out body.json
```

A period with no stated end ("from 2023 on", "above 2022": start 2023) uses
`"endFrom": {"table": "Sales", "column": "OrderDate"}` in place of `end`: the fact
table's date column, never the calendar table (calendars often run past the data).
The end is the last year in that column's data range, which `fields` already read;
`set` reports it as `end` and `endFrom`, and the answer states it ("2023-2026, the
last year with sales data"). If `fields` has no range for that column, ask for the
end year.

One Update Definition, readback, then `plan_period.py check` with the same arguments
except `--out`. Run `set` once, after the dashboards are built, so native model
charts on them get the scope too. `set` and `check` skip a page navigator or a
Super Filter that has no Year field (reported as `skippedFilters`, left
unchanged); a Super Filter on Year is refused by `set` and flagged by `check`
(its scope is unverified). The helper scopes all configured Planning/Analytics Plus owners
through saved inclusive Year filters; embeds reuse their owner's scope. It
preserves other filters and stops if Year already has conflicting Context/filter
restrictions. **Sheets that read another sheet get the scope too**: a reader
does not inherit its source's scope, and a plain Year column filter on a
reader renders (observed December 2026). A date-hierarchy Year filter on a
reader failed with "Failed to execute semantic model request", so with a
hierarchy Year `set` skips readers (`skippedReaders`) and `check` flags one
that has it. `readerFallback` then offers a whole-number Year column of the same
model table: show the user `offer` and `wouldChange` (the reader visuals and the
range) and change nothing until they agree; then run `set` with its `spec`
(`readersOnly: true` scopes only readers), update and `check` (seen live:
the reader rendered with the plain Year scope). If that Year column is hidden in
the model, say Plan users cannot pick it, though the scope works. With several
candidates (`choices`) ask which. With none (`refused`) say those readers show
every source year; never put the hierarchy Year on them.
Optional `"sheets": ["Review"]` limits a scope to named sheets, so a review can
keep 2026 while its source keeps 2025-2026: run `set` once per scope and give
`plan_acceptance` the list of scopes as `period`. An open default that
reads an earlier period (`COLUMN.ADDMONTH(-1)`, `.RELATIVE(-1)`) needs that
period in scope: January 2026 starts from December 2025, so scope a 2026
forecast sheet from 2025. `set` adds a note when the scope hides it. Text is skipped; other visual types, string/date Year inference and
empty grids are refused. This is initial saved scope, not an immutable lock or a
guarantee that a DAX measure honors filters. Do not truncate the source model or
delete historical planning data.

## Acceptance, not just acknowledgement

Acceptance is a check of what Update Definition saved. After each update:

1. The update operation succeeded (`plan_chart.py update` waits for it).
2. Read back once with `getdef`, then `plan_sheet.py check --body body.json
   --definition readback.json`: every sent part was kept. It tolerates what the
   service adds or reorders on save (an empty `connectedPlanning/infobridge.json`
   and other empty Plan-level parts, Blend list order) and what the editor adds
   when a sheet is opened (a `commentSettings.json` per sheet, `datasetRelations`
   on the model reference).
3. `plan_planning.py check --definition readback.json`: grids, formulas and From
   Sheets references are consistent.
4. `plan_planning.py check-values --definition readback.json` (read-only model
   queries): it warns when a model value is the same on every row or column
   member, which means its table is not related to that axis. Fix the fields
   before reporting.
5. `plan_period.py check` when a period was set.
6. `plan_acceptance.py --definition readback.json --fields fields.json --spec
   acceptance.json --out acceptance-result.json`, where the spec is `sheetCount`
   (every sheet, dashboards included: 2N in the default layout) and `period`. It
   checks the sheet count, model field identities, From Sheets and Blend
   references, link filters and the saved Year scope, and lists `linkOrder` (the
   sheets that links read, upstream first). Exit 1 lists `problems`; exit 2 is
   invalid input.
7. New app: `plan_acceptance.py defaults` (Application defaults above).

Report the Plan, each sheet with its fields and columns, the period, and the
checks that passed. A failed check is reported with its exact message; don't
retry with invented keys.

**Must:** retain exact scope and report only what the checks show.
**Prefer:** the smallest coherent source-first design, not unnecessary infrastructure.
**Avoid:** claiming full connected-planning parity from a saved JSON body.
