# InfoBridge: read and check

InfoBridge is the Plan's query layer (`connectedPlanning/infobridge.json`). It
extracts values from Planning grids and files, appends, merges or joins them,
and Planning grids or charts read a query's output as From Queries values. This
skill reads and checks it. It never writes it.

## Contents

- [Commands](#commands)
- [What read shows](#what-read-shows)
- [What check validates](#what-check-validates)
- [Refusals](#refusals)

## Commands

Read the definition once with `plan_chart.py getdef`, then run either command on
the file. Both are offline and write nothing.

```bash
python3 <skill>/scripts/plan_bridge.py read --definition getdef.json
python3 <skill>/scripts/plan_bridge.py check --definition getdef.json
python3 <skill>/scripts/plan_bridge.py check --definition readback.json --base getdef.json
```

Use `check --base` after any other update to prove the InfoBridge was left as
it was. It fails when `infobridge.json`, any other InfoBridge part under
`connectedPlanning/` (not `blend.json`) or any From Queries value differs from
the earlier definition. A Plan without the part reads as the empty document the
service returns on readback (`sources`, `linkedQueries` and `queryGroups` empty).

## What read shows

- **sources:** name, type (PLANNING, APPEND, MERGE, JOIN, SQL_SOURCE, PARQUET,
  CSV, JSON, XLSX, EDITABLE; saved number codes are named) and the sheet a
  Planning source extracts from.
- **queries:** name, type, owning source, inputs (other queries it appends,
  merges, joins or selects), steps in order (load, pivot, rename, filter rows,
  append, merge, join, remove columns...) and output fields by kind.
- **readBy:** each grid or chart value with `sourceType: "InfoBridge"`, its
  query and output field. Values whose query this file does not hold are listed
  under `unresolvedConsumers`.
- **summary:** one line per query. Answer from it; quote names as saved.

## What check validates

- Source and query ids are present and unique; each query's `sourceId` is its
  own source; steps are numbered 1..n.
- Each link (`linkedQueries`) names an existing query and source; each group
  names existing queries; each derived source's inputs exist.
- No query depends on itself through its inputs (a cycle is listed).
- Each query's destination settings are null or absent (an empty object failed an import).
- Each From Queries value names an existing query. A numeric query key is a
  storage key that this file does not hold, so it is noted, not failed. An
  output field missing from the query's saved field list is noted: the service
  resolves fields, so it is not proven offline.

It exits 0 when valid, 1 on problems and 2 on an unreadable file. Configuration
is not freshness: a valid InfoBridge says nothing about when a query last ran.

## Refusals

| Request | Answer |
|---|---|
| Create, run or refresh a query or source | Not supported; use the editor's InfoBridge |
| Add an append, merge or join, or change steps | Not supported; joins and merges can change grain or duplicate rows, so they stay in the editor |
| Create or change a SQL table for a query | Not supported; this skill never changes SQL tables |
| Bind a new From Queries value to a grid or chart | Not supported; use From Sheets for a Planning column, or the editor |
| Delete or empty the InfoBridge | Not supported; an update replaces every source, so the part is always sent back as returned |

**Must:** send `infobridge.json` back unchanged in every update and prove it with
`check --base`.
**Avoid:** substituting InfoBridge for a requested Blend or From Sheets link,
or claiming a query's values are current from its configuration.
