"""Forecast helpers of plan_planning.py: the date columns from the model's calendar, and a review of saved
Forecast columns with a repair for the safe cases (no CLI of its own).

Calendar columns (`add-grid` `"columns": "calendar"` or `{"calendar": "<table>", "levels": [...]}`): when a
Forecast grid's request names no date fields, its Columns come from the field catalog (`plan_chart.py
fields`). A calendar table is a model table with a whole-number or text Year column whose name the Forecast
recognises (plan_grid_advanced.TIME_LEVELS); its Quarter and Month columns follow. The table related to the
grid's value tables (catalog `relationships`, active ones, any path) is taken first, then the value table's own
Year/Quarter/Month columns. Several candidates are never guessed: the error lists them so the agent asks once.
Date-typed columns are never used (add-grid refuses them on Columns); a numeric month is preferred to a month
name, which sorts alphabetically unless the model sorts it.

Forecast review (`review-forecast`): for every Forecast column, the actuals link (a Values model column, shown
or hidden), the closed day and horizon (in order, contiguous, on the grid's finest time level), the distribute
setting, the open default's column references, and From Sheets columns elsewhere that read the Forecast. The
only repair is re-pointing those From Sheets names after the Forecast or its sheet was renamed: the link is by
id and only its saved `columnName`/`tableName` text changes to the current header and sheet name, which is what
add-column writes for a new binding. Everything else is reported with the command or step that fixes it.
Standard library only.
"""

from __future__ import annotations

import calendar as _calendar
from datetime import date, timedelta
from typing import Any

import plan_grid_advanced
import plan_grid_columns
from plan_chart import ChartSpecError

LEVELS = ("Year", "Quarter", "Month")
# Preferred names per level, best first (compared like plan_grid_advanced._level_name)
PREFERRED = {
    "Year": ("year", "calendaryear", "yr", "fiscalyear"),
    "Quarter": ("quarter", "quarterofyear", "qtr", "quartername"),
    "Month": ("monthnumber", "monthno", "monthofyear", "month", "monthname"),
}
NUMERIC = {"int64", "integer", "decimal", "double", "number", "currency"}
DATE_TYPES = {"datetime", "date"}
CALENDAR_KEYS = {"calendar", "levels"}


# ---------------------------------------------------------------- calendar columns (Task: Forecast Columns)

def _level_columns(fields: list[dict], table: str) -> dict[str, list[dict]]:
    """{level: [catalog column, best first]} of one table's recognised Year/Quarter/Month columns."""
    out: dict[str, list[dict]] = {level: [] for level in LEVELS}
    for f in fields:
        if f.get("table") != table or f.get("kind") != "column":
            continue
        if str(f.get("dataType", "")).lower() in DATE_TYPES:
            continue
        key = plan_grid_advanced._level_name(f.get("name", ""))
        level = plan_grid_advanced.TIME_LEVELS.get(key)
        if level is not None:
            out[level].append(f)

    def rank(f: dict, level: str) -> tuple:
        key = plan_grid_advanced._level_name(f["name"])
        names = PREFERRED[level]
        numeric = str(f.get("dataType", "")).lower() in NUMERIC
        return (bool(f.get("hidden")), not numeric, names.index(key) if key in names else len(names))
    for level in LEVELS:
        out[level].sort(key=lambda f, lv=level: rank(f, lv))
    return out


def calendar_tables(catalog: dict) -> list[str]:
    """Every model table with a recognised Year column (never a date-typed one)."""
    fields = catalog.get("fields") or []
    tables = list(dict.fromkeys(f.get("table") for f in fields if f.get("kind") == "column"))
    return [t for t in tables if _level_columns(fields, t)["Year"]]


def _reachable(catalog: dict, start: str) -> set[str] | None:
    """Tables reachable from `start` over active relationships; None when relationships were not read."""
    rels = catalog.get("relationships")
    if not isinstance(rels, list):
        return None
    links: dict[str, set] = {}
    for r in rels:
        if r.get("active") is False or not r.get("from") or not r.get("to"):
            continue
        links.setdefault(r["from"], set()).add(r["to"])
        links.setdefault(r["to"], set()).add(r["from"])
    seen, todo = {start}, [start]
    while todo:
        for nxt in links.get(todo.pop(), ()):
            if nxt not in seen:
                seen.add(nxt)
                todo.append(nxt)
    return seen - {start}


def _describe(catalog: dict, table: str) -> str:
    found = _level_columns(catalog.get("fields") or [], table)
    names = [found[level][0]["name"] for level in LEVELS if found[level]]
    return f"{table!r} ({', '.join(names)})"


def _ambiguous(catalog: dict, tables: list[str], why: str) -> ChartSpecError:
    listed = "; ".join(_describe(catalog, t) for t in tables)
    return ChartSpecError(f"several calendar tables could give the Forecast's date columns ({why}): {listed}. "
                          "Ask the user once which one, then pass \"columns\": {\"calendar\": \"<table>\"}")


def pick_calendar(catalog: dict, value_tables: list[str], table: Any = None) -> tuple[str, str]:
    """(calendar table, why it was chosen); refuses with the candidates when it is not clear-cut."""
    candidates = calendar_tables(catalog)
    if table is not None:
        if not isinstance(table, str) or not table.strip():
            raise ChartSpecError("'calendar' must be true or the name of a calendar table")
        hits = [t for t in candidates if t.lower() == table.strip().lower()]
        if len(hits) != 1:
            raise ChartSpecError(f"{table!r} has no Year column the Forecast recognises; calendar tables are "
                                 f"{candidates or 'none'}")
        return hits[0], "named in the request"
    if not candidates:
        raise ChartSpecError("the model has no table with a Year column (Year, Yr, Calendar Year, Fiscal Year); "
                             "ask which fields go on Columns. A date column alone is not supported on Columns")
    values = [t for t in dict.fromkeys(value_tables) if t]
    reach = [_reachable(catalog, t) for t in values]
    if any(r is None for r in reach) or not values:
        if len(candidates) == 1:
            return candidates[0], "the only calendar table (relationships were not read)"
        raise _ambiguous(catalog, candidates, "relationships were not read")
    related = sorted({t for r in reach for t in r if t in candidates and t not in values},
                     key=candidates.index)
    if len(related) == 1:
        return related[0], f"related to {', '.join(values)}"
    if len(related) > 1:
        raise _ambiguous(catalog, related, f"all related to {', '.join(values)}")
    own = [t for t in candidates if t in values]
    if len(own) == 1:
        return own[0], "the value table's own Year/Quarter/Month columns"
    if len(own) > 1:
        raise _ambiguous(catalog, own, "several value tables have their own")
    isolated = [t for t, r in zip(values, reach) if not r]
    if isolated and len(isolated) == len(values) and len(candidates) == 1:
        return candidates[0], (f"the only calendar table; {', '.join(isolated)} has no relationships "
                               "(a measure table)")
    raise ChartSpecError(f"no calendar table is related to {', '.join(values)}; unrelated ones: "
                         f"{'; '.join(_describe(catalog, t) for t in candidates)}. Ask which date fields go on "
                         "Columns: an unrelated calendar shows the same value in every period")


def calendar_columns(request: Any, catalog: dict, value_tables: list[str]) -> tuple[list[dict], dict]:
    """(add-grid column fields, report) for `"calendar"`/`{"calendar": ..., "levels": [...]}`."""
    if request == "calendar":
        request = {"calendar": True}
    if not isinstance(request, dict) or not set(request) <= CALENDAR_KEYS or "calendar" not in request:
        raise ChartSpecError("'columns' takes a list of fields, \"calendar\", or {\"calendar\": true | \"<table>\", "
                             "\"levels\": [\"Year\", \"Quarter\", \"Month\"]}")
    levels = request.get("levels", list(LEVELS))
    if (not isinstance(levels, list) or not levels or levels[0] != "Year" or len(set(levels)) != len(levels)
            or any(lv not in LEVELS for lv in levels) or levels != sorted(levels, key=LEVELS.index)):
        raise ChartSpecError("'levels' must start with Year and keep the order Year, Quarter, Month "
                             "(for example [\"Year\", \"Quarter\"])")
    if not isinstance(catalog, dict) or not isinstance(catalog.get("fields"), list):
        raise ChartSpecError("\"columns\": \"calendar\" needs the model's field list (--fields)")
    named = request["calendar"]
    table, why = pick_calendar(catalog, value_tables, None if named is True else named)
    found = _level_columns(catalog["fields"], table)
    columns, picked, notes = [], [], []
    for level in levels:
        if not found[level]:
            notes.append(f"{table} has no {level} column, so the Columns are {' > '.join(picked) or 'Year'} only")
            continue
        best = found[level][0]
        columns.append({"table": table, "column": best["name"]})
        picked.append(level)
        if level == "Month" and str(best.get("dataType", "")).lower() not in NUMERIC:
            notes.append(f"{table}[{best['name']}] is text: it sorts alphabetically unless the model sorts it by "
                         "month number, so check the month order in the editor")
        if best.get("hidden"):
            notes.append(f"{table}[{best['name']}] is hidden in the model; it works, but readers can't pick it")
        if level == "Year" and plan_grid_advanced._level_name(best["name"]) == "fiscalyear":
            notes.append(f"{table}[{best['name']}] is a fiscal year; say so in the report")
    report = {"table": table, "why": why, "levels": picked,
              "columns": [f"{c['table']}[{c['column']}]" for c in columns]}
    if notes:
        report["notes"] = notes
    return columns, report


def expand_calendar(spec: Any, catalog: dict) -> tuple[Any, dict | None]:
    """The grid spec with `"columns": "calendar"` replaced by real fields, plus the calendar report."""
    if not isinstance(spec, dict) or isinstance(spec.get("columns"), list) or "columns" not in spec:
        return spec, None
    values = spec.get("values") if isinstance(spec.get("values"), list) else []
    value_tables = [v.get("table") for v in values if isinstance(v, dict) and isinstance(v.get("table"), str)]
    columns, report = calendar_columns(spec["columns"], catalog, value_tables)
    return {**spec, "columns": columns}, report


# ---------------------------------------------------------------- Forecast review and repair

def _day(value: Any) -> date | None:
    try:
        return date.fromisoformat(value[:10]) if isinstance(value, str) and len(value) >= 10 else None
    except ValueError:
        return None


def _period_start(day: date, level: str) -> date:
    if level == "Year":
        return date(day.year, 1, 1)
    if level == "Quarter":
        return date(day.year, 3 * ((day.month - 1) // 3) + 1, 1)
    return date(day.year, day.month, 1)


def _period_end(day: date, level: str) -> date:
    if level == "Year":
        return date(day.year, 12, 31)
    month = 3 * ((day.month - 1) // 3) + 3 if level == "Quarter" else day.month
    return date(day.year, month, _calendar.monthrange(day.year, month)[1])


def _forecast_records(data_input: dict | None) -> list[dict]:
    return [r for r in (data_input or {}).get("columns", [])
            if "Forecast" in ((r.get("columnMeta") or {}).get("measure_type") or {})]


def _issue(out: list, problem: str, fix: str) -> None:
    out.append({"problem": problem, "fix": fix})


REBUILD = ("a saved Forecast's actuals link is not edited by plan-cli: put the actuals back in Values on a new "
           "grid (add-grid on a new Planning sheet) and add the Forecast there, or relink it in the Plan editor")
OPEN_FIX = ("plan-cli does not edit a saved open default: change it in the Plan editor's Forecast settings, or "
            "add a new Forecast column with a valid openDefault")
DATES_FIX = "plan_planning.py edit-forecast with closedThrough and horizon (forecast.md, Move a Forecast's dates)"


def review_grid(grid: dict, grids: list[dict]) -> tuple[list[dict], list[dict]]:
    """([one report per Forecast column], [safe repairs applied to the in-memory grids])."""
    props, data_input = grid["props"], grid["dataInput"]
    sheet = grid["sheet"].get("displayName")
    state = (props.get("properties") or {}).get("visualState") or {}
    assignments = (props.get("properties") or {}).get("pivotAssignments") or []
    columns = {c["id"]: c for c in plan_grid_columns.grid_columns(props, data_input)}
    records = {str(r.get("measureGuid")): r for r in (data_input or {}).get("columns", [])}
    value_ids = {str(a.get("measureGuid")) for a in assignments if a.get("bucketId") == "ameasure"}
    visible = {str(m.get("id")): m.get("visible", True) is not False for m in state.get("manage_measures") or []}
    dims = state.get("columnDimensions") or []
    try:
        levels = plan_grid_advanced.time_levels(dims, repr(sheet))
        axis_problem = None
    except ChartSpecError as exc:
        levels, axis_problem = [], str(exc)
    reports, repairs = [], []
    for record in _forecast_records(data_input):
        fid = str(record.get("measureGuid"))
        name = (columns.get(fid) or {}).get("label") or record.get("name")
        f = record["columnMeta"]["measure_type"]["Forecast"]
        problems: list[dict] = []
        warnings: list[dict] = []
        report: dict[str, Any] = {"sheet": sheet, "forecast": name, "id": fid}
        if not isinstance(f, dict):
            _issue(problems, "the Forecast settings are not an object", REBUILD)
            reports.append({**report, "problems": problems, "warnings": warnings})
            continue
        # actuals
        link = (((f.get("closed_period_config") or {}).get("method")) or {}).get("LinkToMeasure")
        link = None if link is None else str(link)
        actual = columns.get(link) if link else None
        report["actuals"] = {"id": link, "header": actual["label"] if actual else None,
                             "inValues": link in value_ids, "visible": visible.get(link) if link else None}
        if link is None:
            _issue(problems, "closed periods link to no column", REBUILD)
        elif actual is None and link not in records:
            _issue(problems, f"the actuals column {link} was removed from the grid, so closed periods show nothing",
                   REBUILD)
        elif (records.get(link, {}).get("columnMeta") or {}).get("measure_type", {}).get("Native") is None \
                or link not in value_ids:
            _issue(problems, f"closed periods link to {report['actuals']['header'] or link}, which is not a model "
                   "value in the grid's Values", REBUILD)
        # dates and time axis
        period = f.get("forecast_period") if isinstance(f.get("forecast_period"), dict) else {}
        start, end, closed = _day(period.get("start")), _day(period.get("end")), _day(f.get("closed_period_till"))
        report["closedThrough"] = closed.isoformat() if closed else None
        report["horizon"] = ({"start": start.isoformat(), "end": end.isoformat()} if start and end else None)
        report["timeLevels"] = levels
        if axis_problem:
            _issue(problems, f"the grid's Columns are not a time axis: {axis_problem}",
                   "edit-forecast with only sheet and forecast (plus columnTimeLevels for an unknown name) marks "
                   "them; a grid with no date columns needs a new grid (add-grid \"columns\": \"calendar\")")
        elif any(not (d.get("isTimeDimension") and d.get("timeIntervalUnit")) for d in dims):
            _issue(problems, "the column fields are not marked as time levels",
                   "edit-forecast with only sheet and forecast marks them")
        if start is None or end is None:
            _issue(problems, "the Forecast has no horizon (forecast_period start and end)", DATES_FIX)
        if closed is None:
            _issue(problems, "the Forecast has no last closed day (closed_period_till)", DATES_FIX)
        if start and end and start > end:
            _issue(problems, f"the horizon starts after it ends ({start} > {end})", DATES_FIX)
        if closed and start and closed >= start:
            _issue(problems, f"closes through {closed}, not before the horizon starts ({start})", DATES_FIX)
        elif closed and start and closed + timedelta(days=1) != start:
            _issue(warnings, f"{closed + timedelta(days=1)} to {start - timedelta(days=1)} is neither closed nor "
                   "in the horizon", DATES_FIX + "; start the horizon the day after closedThrough")
        if levels and not axis_problem:
            grain = levels[-1]
            off = [f"{label} {day}" for label, day, edge in (("closedThrough", closed, _period_end),
                                                               ("horizon start", start, _period_start),
                                                               ("horizon end", end, _period_end))
                   if day is not None and edge(day, grain) != day]
            if off:
                _issue(warnings, f"{', '.join(off)} falls inside a {grain}; the grid closes and opens whole "
                       f"{grain} periods", DATES_FIX)
        # distribute
        meta = ((f.get("edit_config") or {}).get("number_column_metadata") or {})
        report["distribute"] = meta.get("distribute_parent_value_to_children")
        if report["distribute"] is None:
            _issue(warnings, "distribute_parent_value_to_children is not set, so a subtotal entry may not spread to "
                   "open children", "add-column writes true; set it in the editor's Forecast General tab")
        # open default
        opening = (((f.get("open_period_config") or {}).get("method")) or {}).get("DataInput")
        report["openDefault"] = opening
        refs: list[str] = []
        if isinstance(opening, dict) and "Measure" in opening:
            refs = [str(opening["Measure"])]
        elif isinstance(opening, dict) and isinstance(opening.get("Formula"), str):
            refs = plan_grid_columns.formula_references(opening["Formula"])
            if plan_grid_advanced.OWN_PREVIOUS_MONTH.search(opening["Formula"]) and "Month" not in levels:
                _issue(problems, "the open default steps back by months (COLUMN.ADDMONTH) but Columns have no Month",
                       OPEN_FIX)
        elif opening != "Blank" and not (isinstance(opening, dict) and "StaticValue" in opening):
            _issue(problems, f"open default {opening!r} is not Blank, a number, a column or a formula", OPEN_FIX)
        missing = [r for r in refs if r not in columns and r not in records]
        if missing:
            _issue(problems, f"the open default refers to columns that are gone: {missing}", OPEN_FIX)
        if fid in refs and isinstance(opening, dict) and "Measure" in opening:
            _issue(problems, "the open default is the Forecast itself", OPEN_FIX)
        # From Sheets columns elsewhere that read this Forecast
        readers = []
        for other in grids:
            if other is grid:
                continue
            for a in (other["props"].get("properties") or {}).get("pivotAssignments") or []:
                if a.get("sourceType") != "Visual" or str(a.get("visualId")).lower() != str(grid["visualId"]).lower() \
                        or str(a.get("sourceId")) != fid:
                    continue
                where = {"sheet": other["sheet"].get("displayName"), "column": a.get("name")}
                readers.append(where)
                stale = {k: (a.get(k), want) for k, want in (("columnName", name), ("tableName", sheet))
                         if a.get(k) != want}
                if stale:
                    for k, (_, want) in stale.items():
                        a[k] = want
                    repairs.append({**where, "reads": name, "what": "From Sheets link names",
                                    "changes": {k: {"from": old, "to": new} for k, (old, new) in stale.items()},
                                    "other": other})
        report["readBy"] = readers
        report["problems"], report["warnings"] = problems, warnings
        reports.append(report)
    return reports, repairs
