"""Forecast columns, anchored inputs and storage Context for a Planning grid (a module of plan_planning.py).

The shapes are those one public Update Definition saved byte-for-byte on a probe Plan with
Region > Sub Region rows and Year > Quarter columns (December 2026):

- a **Forecast** column (`measure_type.Forecast`): closed periods show a model value from the
  grid (`closed_period_config.method.LinkToMeasure` = that column's id), open periods take input
  and start blank (`open_period_config.method.DataInput` = "Blank"). `closed_period_till` is the
  last closed day; `forecast_period` is the horizon as UTC midnight strings plus epoch seconds
  (start of the first day to the last second of the last day). The grid's `columnDimensions`
  were saved as time levels (`isNative` dropped, `isTimeDimension` true, `timeIntervalUnit`
  Year/Quarter); the Forecast rendered with that. Period formulas computed without it, so it is
  written only with a Forecast. In the editor closed periods showed the actuals read-only and
  open periods were blank.
- an **anchored** input (`manage_measures[].anchor_config`): the input is entered only at the
  listed parent row levels, in the column grand total (`col_dimensions` []). `dimension_hash` is
  the lowercase hex (no leading zeros) XXH3-64 of every row dimension id joined by "-", "__",
  then every column dimension id joined by "-". It rendered only on Region rows of the Grand
  Total column, with Sub Region cells read-only.
- a storage **Context** (`superFilterAssignments[]` entry with `isContextDimension` true, bucket
  "Category", single select, one VALUES member), mirrored exactly in
  `visualState.embeddedSuperFilter.superFilterAssignments`, plus `visualState.filterContextSettings`.
  The grid's values were filtered to the selected member in the editor.

Conditional editing (`allow_input.BasedOnFormula`) and on-change formulas are written by
plan_grid_columns; they saved, but the lock was not checked in the editor.
Standard library only.
"""

from __future__ import annotations

import copy
import re
import uuid
from datetime import date, datetime, timezone
from typing import Any

from plan_chart import ChartSpecError

FORECAST_KEYS = {"type", "name", "actuals", "closedThrough", "horizon", "openDefault", "columnTimeLevels"}
# Column names recognised as calendar levels, compared without spaces, '_' or '-' and in lower case
# (the reference Plan saved DimMonth[MonthName] as a Month level, December 2026). Any other name needs
# an explicit `columnTimeLevels` entry; a level is never guessed from data types or values.
TIME_LEVELS = {name: level for level, names in {
    "Year": ("year", "yr", "calendaryear", "fiscalyear"),
    "Quarter": ("quarter", "qtr", "quartername", "quarterofyear"),
    "Month": ("month", "monthname", "monthnumber", "monthno", "monthofyear"),
}.items() for name in names}
TIME_PATTERNS = {("Year",), ("Year", "Quarter"), ("Year", "Month"), ("Year", "Quarter", "Month")}
CANONICAL_ID = re.compile(r"^(?:0|[1-9][0-9]{0,19})$")
CONTEXT_KEYS = {"table", "column", "values"}
CONTEXT_BUCKET = "Category"
CONTEXT_SETTINGS = {"filterContextStatus": True, "isCommentFilterContext": True, "isNoteFilterContext": True}
BOUND = 10  # boundToFilterContext of an input bound to the filter context
xxh3_64: Any = None  # seed-zero XXH3-64, set by plan_planning (which owns the implementation)


# ---------------------------------------------------------------- Forecast

def _iso_day(value: Any, key: str, where: str) -> date:
    try:
        if not isinstance(value, str) or len(value) != 10:
            raise ValueError
        return date.fromisoformat(value)
    except ValueError:
        raise ChartSpecError(f"{where}: '{key}' must be a date as YYYY-MM-DD; got {value!r}") from None


def _midnight(day: date) -> str:
    return f"{day.isoformat()}T00:00:00.000Z"


def _epoch(day: date, last_second: bool = False) -> int:
    moment = datetime(day.year, day.month, day.day, 23 if last_second else 0, 59 if last_second else 0,
                      59 if last_second else 0, tzinfo=timezone.utc)
    return int(moment.timestamp())


def _level_name(text: str) -> str:
    return re.sub(r"[\s_-]", "", str(text)).lower()


def explicit_levels(value: Any, where: str) -> dict[str, str]:
    """`columnTimeLevels`: {"Table[Column]": "Year" | "Quarter" | "Month"} for names the scripts don't know."""
    if value is None:
        return {}
    if (not isinstance(value, dict) or not value
            or any(not isinstance(k, str) or v not in ("Year", "Quarter", "Month") for k, v in value.items())):
        raise ChartSpecError(f"{where}: 'columnTimeLevels' maps a column field 'Table[Column]' to Year, Quarter "
                             "or Month")
    return dict(value)


def time_levels(dimensions: list[dict], where: str, explicit: dict | None = None) -> list[str]:
    """Year/Quarter/Month for each column field: from `explicit` (columnTimeLevels), else its label or
    column name, or a refusal."""
    if not dimensions:
        raise ChartSpecError(f"{where}: a forecast needs a date hierarchy (such as Year > Quarter) on the grid's "
                             "Columns, and this grid has no column fields. Build the grid on a new Planning sheet "
                             "with add-grid \"columns\": \"calendar\" (Year > Quarter > Month from the model's "
                             "calendar table), then add the Forecast")
    explicit = explicit or {}
    keys = [str(d.get("externalKey") or "") for d in dimensions]
    unknown = sorted(set(explicit) - set(keys))
    if unknown:
        raise ChartSpecError(f"{where}: 'columnTimeLevels' names {unknown}, which are not this grid's column "
                             f"fields {keys}")
    levels = []
    for d, key in zip(dimensions, keys):
        names = [str(d.get("label") or ""), key.rsplit("[", 1)[-1].rstrip("]")]
        saved = d.get("timeIntervalUnit")
        level = explicit.get(key) or next(
            (TIME_LEVELS[_level_name(n)] for n in names if _level_name(n) in TIME_LEVELS), None)
        if level is None and d.get("isTimeDimension") and saved in ("Year", "Quarter", "Month"):
            level = saved  # marked earlier (a columnTimeLevels map, or the editor)
        if level is None or (saved is not None and saved != level):
            raise ChartSpecError(f"{where}: column field {key!r} is not a recognised Year, Quarter or Month field "
                                 "(names like Year, Qtr, Quarter, Month, MonthName, MonthNumber). If it is one, "
                                 "say which with 'columnTimeLevels': {\"" + key + "\": \"Month\"}; a forecast "
                                 "needs Year, Year > Quarter, Year > Month or Year > Quarter > Month on Columns")
        levels.append(level)
    if tuple(levels) not in TIME_PATTERNS:
        raise ChartSpecError(f"{where}: Columns hold {' > '.join(levels)}; a forecast needs Year, Year > Quarter, "
                             "Year > Month or Year > Quarter > Month")
    return levels


def mark_time_axis(state: dict, levels: list[str]) -> list[dict]:
    """The column fields as time levels, as the probe saved them next to its Forecast."""
    for d, level in zip(state["columnDimensions"], levels):
        d.pop("isNative", None)
        d["isTimeDimension"] = True
        d["timeIntervalUnit"] = level
    return state["columnDimensions"]


# The Forecast's own value one or more months back, as `COLUMN.ADDMONTH(-n)`: saved as sent and computed in the
# editor on a Year > Quarter > Month grid (December 2026: January read December's closed actuals, then each
# month compounded). ADDQUARTER and ADDYEAR were not tried.
OWN_PREVIOUS_MONTH = re.compile(r"\bCOLUMN\.ADDMONTH\(\s*-[1-9][0-9]*\s*\)", re.I)
PLAIN_ARITHMETIC = re.compile(r"[0-9\s.+\-*/()]+")


def own_previous_month(text: Any, levels: list[str] | None, where: str) -> str | None:
    """The formula unchanged when it steps the Forecast back by months and is otherwise plain arithmetic."""
    if not isinstance(text, str) or not OWN_PREVIOUS_MONTH.search(text):
        return None
    if "Month" not in (levels or []):
        raise ChartSpecError(f"{where}: COLUMN.ADDMONTH needs a Month level on the grid's Columns "
                             "(Year > Month or Year > Quarter > Month)")
    if not PLAIN_ARITHMETIC.fullmatch(OWN_PREVIOUS_MONTH.sub("1", text)):
        return None  # column references too: resolved like any other formula
    return text.strip()


def open_default(value: Any, columns: list[dict], where: str, resolve: Any = None,
                 levels: list[str] | None = None) -> Any:
    """`open_period_config.method.DataInput` of a Forecast: "Blank", a number (StaticValue), another Number
    column of the grid (Measure = its id) or a grid formula (Formula, resolved like a formula column, or the
    Forecast's own earlier month, `COLUMN.ADDMONTH(-1) * 1.1`)."""
    if value is None:
        return "Blank"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if value != value or value in (float("inf"), float("-inf")):
            raise ChartSpecError(f"{where}: 'openDefault' must be a finite number")
        return {"StaticValue": value}
    if isinstance(value, dict) and set(value) == {"column"}:
        hits = [c for c in columns if isinstance(value["column"], str)
                and str(c["label"]).strip().lower() == value["column"].strip().lower()]
        if len(hits) != 1 or hits[0].get("valueType", "Number") != "Number":
            raise ChartSpecError(f"{where}: 'openDefault' column must name one Number column of this grid; columns "
                                 f"are {[c['label'] for c in columns]}")
        return {"Measure": hits[0]["id"]}
    if isinstance(value, dict) and set(value) == {"formula"} and resolve is not None:
        own = own_previous_month(value["formula"], levels, f"{where} openDefault")
        return {"Formula": own if own is not None else resolve(value["formula"], f"{where} openDefault")}
    raise ChartSpecError(f"{where}: 'openDefault' must be a number, {{\"column\": ...}} or {{\"formula\": ...}}; "
                         "leave it out for blank open periods")


def forecast_record(spec: dict, columns: list[dict], column_id: str, visual_id: str, state: dict,
                    where: str, resolve: Any = None) -> tuple[dict, dict]:
    """(dataInput.json record, report) of a Forecast column; marks the column fields as time levels."""
    extra = set(spec) - FORECAST_KEYS
    if extra:
        raise ChartSpecError(f"{where}: unknown keys {sorted(extra)} for a forecast column; allowed: "
                             f"{sorted(FORECAST_KEYS)}")
    levels = time_levels(state.get("columnDimensions") or [], where,
                         explicit_levels(spec.get("columnTimeLevels"), where))
    label = spec.get("actuals")
    hits = [c for c in columns if isinstance(label, str) and str(c["label"]).strip().lower() == label.strip().lower()]
    if len(hits) != 1:
        raise ChartSpecError(f"{where}: 'actuals' must name one column of this grid; columns are "
                             f"{[c['label'] for c in columns]}")
    if hits[0]["kind"] != "Native":
        raise ChartSpecError(f"{where}: 'actuals' {label!r} is a {hits[0]['kind']} column; closed periods must "
                             "show a model value in the grid's Values")
    horizon = spec.get("horizon")
    if not isinstance(horizon, dict) or set(horizon) != {"start", "end"}:
        raise ChartSpecError(f"{where}: 'horizon' must be {{\"start\": \"YYYY-MM-DD\", \"end\": \"YYYY-MM-DD\"}}")
    start = _iso_day(horizon["start"], "horizon.start", where)
    end = _iso_day(horizon["end"], "horizon.end", where)
    closed = _iso_day(spec.get("closedThrough"), "closedThrough", where)
    if start > end:
        raise ChartSpecError(f"{where}: the horizon starts after it ends ({start} > {end})")
    if closed >= start:
        raise ChartSpecError(f"{where}: 'closedThrough' {closed} must be before the horizon starts ({start})")
    name = spec["name"]
    opening = open_default(spec.get("openDefault"), columns, where, resolve, levels)
    payload = {
        "auto_close_forecast_settings": None,
        "bound_to_filter_context": True,
        "closed_period_config": {"method": {"LinkToMeasure": hits[0]["id"]}},
        "closed_period_till": _midnight(closed),
        "disable_write_access": False,
        "edit_config": {"aggregate_total": None, "allow_input": "ReadAndEdit",
                        "number_column_metadata": {"default_value": None, "distribute_parent_value_to_children": True,
                                                   "max_value": None, "min_value": None},
                        "on_change_formula": None},
        "forecast_allowed_user_permissions": True,
        "forecast_period": {"end": _midnight(end), "end_utc": _epoch(end, last_second=True),
                            "start": _midnight(start), "start_utc": _epoch(start)},
        "forecast_value_display": "Actual",
        "forecast_version": 1,
        "open_period_config": {"method": {"DataInput": opening}},
    }
    record = {
        "boundToFilterContext": BOUND,
        "columnMeta": {"data_type": "Number", "description": "", "id": column_id, "label": name,
                       "measure_type": {"Forecast": payload}},
        "dataInputType": 6, "description": None, "measureGuid": column_id, "name": name, "visualId": visual_id,
    }
    mark_time_axis(state, levels)
    report = {"actuals": hits[0]["label"], "closedThrough": closed.isoformat(), "openDefault": opening,
              "horizon": {"start": start.isoformat(), "end": end.isoformat()}, "timeLevels": levels,
              "verified": "saved and shown on a probe Plan (closed periods read-only actuals, open periods blank)"}
    return record, report


EDIT_FORECAST_KEYS = {"sheet", "forecast", "closedThrough", "horizon", "columnTimeLevels"}
EDIT_STATUS = ("built from the saved Forecast shape; moving an existing Forecast's dates is not yet saved through "
               "the API or checked in the editor")


def _saved_day(value: Any) -> date | None:
    try:
        return date.fromisoformat(value[:10]) if isinstance(value, str) and len(value) >= 10 else None
    except ValueError:
        return None


def _offset(saved: Any, nominal: int) -> int:
    """The saved boundary's distance from UTC midnight (the editor stores the author's local midnight); 0 if none."""
    return saved - nominal if type(saved) is int and abs(saved - nominal) < 86400 else 0


def edit_forecast(state: dict, data_input: dict | None, spec: dict, where: str = "edit-forecast") -> dict:
    """Move an existing Forecast's last closed day and/or horizon (rolling the forecast on, or extending it
    into later years) and mark the grid's column fields as time levels if they are not yet. Only the
    Forecast's dates and the column fields' time-level flags change; every other setting is kept."""
    unknown = set(spec) - EDIT_FORECAST_KEYS
    if unknown:
        raise ChartSpecError(f"{where}: unknown keys {sorted(unknown)}; allowed: {sorted(EDIT_FORECAST_KEYS)}")
    name = spec.get("forecast")
    records = [r for r in (data_input or {}).get("columns", [])
               if "Forecast" in ((r.get("columnMeta") or {}).get("measure_type") or {})]
    hits = [r for r in records if isinstance(name, str) and str(r.get("name", "")).strip().lower() == name.strip().lower()]
    if len(hits) != 1:
        raise ChartSpecError(f"{where}: 'forecast' must name one Forecast column of the grid; Forecast columns are "
                             f"{[r.get('name') for r in records]}")
    payload = hits[0]["columnMeta"]["measure_type"]["Forecast"]
    period = payload.get("forecast_period") if isinstance(payload, dict) else None
    if not isinstance(payload, dict) or not isinstance(period, dict):
        raise ChartSpecError(f"{where}: the Forecast {name!r} has no saved forecast_period; it is not changed here")
    start, end = _saved_day(period.get("start")), _saved_day(period.get("end"))
    closed = _saved_day(payload.get("closed_period_till"))
    if start is None or end is None:
        raise ChartSpecError(f"{where}: the Forecast {name!r} horizon {period!r} is not in the saved date shape")
    before = {"closedThrough": closed.isoformat() if closed else None,
              "horizon": {"start": start.isoformat(), "end": end.isoformat()}}
    horizon = spec.get("horizon", {})
    if not isinstance(horizon, dict) or set(horizon) - {"start", "end"}:
        raise ChartSpecError(f"{where}: 'horizon' must be {{\"start\": \"YYYY-MM-DD\", \"end\": \"YYYY-MM-DD\"}} "
                             "(either or both)")
    new_start = _iso_day(horizon["start"], "horizon.start", where) if "start" in horizon else start
    new_end = _iso_day(horizon["end"], "horizon.end", where) if "end" in horizon else end
    new_closed = _iso_day(spec["closedThrough"], "closedThrough", where) if "closedThrough" in spec else closed
    if new_start > new_end:
        raise ChartSpecError(f"{where}: the horizon starts after it ends ({new_start} > {new_end})")
    if new_closed is not None and new_closed >= new_start:
        raise ChartSpecError(f"{where}: 'closedThrough' {new_closed} must be before the horizon starts ({new_start}); "
                             "to roll the forecast on, move horizon.start too")
    levels = time_levels(state.get("columnDimensions") or [], where, explicit_levels(spec.get("columnTimeLevels"), where))
    marked = all(d.get("isTimeDimension") is True and d.get("timeIntervalUnit") == level
                 for d, level in zip(state["columnDimensions"], levels))
    changed = (new_start, new_end, new_closed) != (start, end, closed)
    if not changed and marked:
        raise ChartSpecError(f"{where}: nothing to change: {name!r} already closes through {before['closedThrough']} "
                             f"with horizon {before['horizon']} and the column fields are time levels")
    if (new_start, new_end) != (start, end):
        start_shift = _offset(period.get("start_utc"), _epoch(start))
        end_shift = _offset(period.get("end_utc"), _epoch(end, last_second=True))
        period.update(start=_midnight(new_start), end=_midnight(new_end), start_utc=_epoch(new_start) + start_shift,
                      end_utc=_epoch(new_end, last_second=True) + end_shift)
    if new_closed != closed:
        payload["closed_period_till"] = _midnight(new_closed)
    if not marked:
        mark_time_axis(state, levels)
    return {"forecast": hits[0].get("name"), "from": before,
            "to": {"closedThrough": new_closed.isoformat() if new_closed else None,
                   "horizon": {"start": new_start.isoformat(), "end": new_end.isoformat()}},
            "timeAxis": levels if not marked else "already time levels",
            "note": "periods show only if the model's date table has members for them",
            "verified": EDIT_STATUS}


def forecast_problems(state: dict, records: list[dict], where: str) -> list[str]:
    problems: list[str] = []
    native = {str(r.get("measureGuid")) for r in records
              if "Native" in ((r.get("columnMeta") or {}).get("measure_type") or {})}
    forecasts = [r for r in records if "Forecast" in ((r.get("columnMeta") or {}).get("measure_type") or {})]
    for r in forecasts:
        label = r.get("name")
        f = r["columnMeta"]["measure_type"]["Forecast"]
        if not isinstance(f, dict):
            problems.append(f"{where}: forecast {label!r} is not an object")
            continue
        link = (((f.get("closed_period_config") or {}).get("method")) or {}).get("LinkToMeasure")
        if link is not None and str(link) not in native:
            problems.append(f"{where}: forecast {label!r} closed periods link to {link!r}, which is not a Values "
                            "column of the grid")
        period = f.get("forecast_period") or {}
        utc = [period.get("start_utc"), period.get("end_utc")]
        if not all(type(v) is int for v in utc) or utc[0] > utc[1]:
            problems.append(f"{where}: forecast {label!r} forecast_period start_utc/end_utc must be whole epoch "
                            f"seconds in order; got {utc}")
        till, start = f.get("closed_period_till"), period.get("start")
        if isinstance(till, str) and isinstance(start, str) and till[:10] >= start[:10]:
            problems.append(f"{where}: forecast {label!r} closes through {till[:10]}, not before its horizon "
                            f"starts ({start[:10]})")
    if forecasts:
        dims = state.get("columnDimensions") or []
        untimed = [d.get("externalKey") for d in dims if not (d.get("isTimeDimension") and d.get("timeIntervalUnit"))]
        if not dims or untimed:
            problems.append(f"{where}: a forecast needs time-level column fields; not marked: {untimed or 'none'}")
    return problems


# ---------------------------------------------------------------- anchors

def dimension_hash(row_ids: list[str], column_ids: list[str]) -> str:
    """Lowercase hex XXH3-64 of every row id joined by '-', '__', then every column id joined by '-'."""
    if xxh3_64 is None:
        raise RuntimeError("load plan_grid_advanced through plan_planning, which provides XXH3-64")
    return format(xxh3_64("-".join(row_ids) + "__" + "-".join(column_ids)), "x")


def _axis_ids(state: dict) -> tuple[list[str], list[str]]:
    return ([str(d.get("id")) for d in state.get("rowDimensions") or []],
            [str(d.get("id")) for d in state.get("columnDimensions") or []])


def anchor_config(state: dict, managed: list[dict], anchor: Any, where: str) -> tuple[dict, dict]:
    """(anchor_config, report) for an input entered only at the listed parent row levels."""
    if not isinstance(anchor, dict) or set(anchor) != {"rows"}:
        raise ChartSpecError(f"{where}: 'anchor' must be {{\"rows\": [parent row fields]}}; anchoring to column "
                             "levels is not supported yet")
    rows = anchor["rows"]
    dims = state.get("rowDimensions") or []
    if not isinstance(rows, list) or not rows or not all(isinstance(r, str) and r.strip() for r in rows):
        raise ChartSpecError(f"{where}: 'anchor' rows must be a non-empty list of row fields")
    if (state.get("pivot") or {}).get("active_id") is not None:
        raise ChartSpecError(f"{where}: the grid shows a saved pivot view; anchors on it are not supported")
    chosen = []
    for ref in rows:
        hits = [i for i, d in enumerate(dims)
                if ref.strip().lower() in (str(d.get("externalKey")).lower(), str(d.get("label")).lower())]
        if len(hits) != 1:
            raise ChartSpecError(f"{where}: anchor row {ref!r} is not one of the grid's row fields "
                                 f"{[d.get('label') for d in dims]}")
        chosen.append(hits[0])
    if len(set(chosen)) != len(chosen):
        raise ChartSpecError(f"{where}: anchor rows repeat a field")
    if sorted(chosen) != list(range(len(chosen))) or len(chosen) >= len(dims):
        raise ChartSpecError(f"{where}: anchor rows must be the top row levels, without the lowest one "
                             f"(for example {[dims[0].get('label')] if dims else []}); other anchors are not "
                             "supported yet")
    row_ids, column_ids = _axis_ids(state)
    if not all(CANONICAL_ID.match(i) for i in row_ids + column_ids):
        raise ChartSpecError(f"{where}: the grid's dimension ids are not plain numbers; anchors are not supported")
    totals = state.get("totals_config") or {}
    hidden = [k for k in ("row_sub_total", "column_grand_total") if totals.get(k) is None]
    if hidden:
        raise ChartSpecError(f"{where}: an anchored input is entered in row subtotals and the column grand total, "
                             f"but {hidden} are off; run format with all five totals keys showing them, then "
                             "add-column on its body")
    digest = dimension_hash(row_ids, column_ids)
    stale = [m.get("label") for m in managed
             if _active_anchor(m) and m["anchor_config"].get("dimension_hash") != digest]
    if stale:
        raise ChartSpecError(f"{where}: saved anchors on {stale} carry another dimension_hash; they are not changed "
                             "here")
    config = {"col_dimensions": [], "dimension_hash": digest, "display_at_all_levels": False,
              "row_dimensions": [row_ids[i] for i in sorted(chosen)]}
    report = {"rows": [dims[i].get("label") for i in sorted(chosen)], "dimension_hash": digest,
              "verified": "saved and shown on a probe Plan (entered only at those rows, in the Grand Total column)"}
    return config, report


def _active_anchor(member: Any) -> bool:
    cfg = member.get("anchor_config") if isinstance(member, dict) else None
    return isinstance(cfg, dict) and bool(cfg.get("row_dimensions") or cfg.get("col_dimensions"))


def anchor_problems(state: dict, where: str) -> list[str]:
    problems: list[str] = []
    row_ids, column_ids = _axis_ids(state)
    pivot = (state.get("pivot") or {}).get("active_id") is not None
    digest = dimension_hash(row_ids, column_ids) if all(CANONICAL_ID.match(i) for i in row_ids + column_ids) else None
    for m in state.get("manage_measures") or []:
        if not _active_anchor(m):
            continue
        cfg, label = m["anchor_config"], m.get("label")
        rows, cols = cfg.get("row_dimensions"), cfg.get("col_dimensions")
        if not isinstance(rows, list) or not isinstance(cols, list):
            problems.append(f"{where}: anchor on {label!r} needs row_dimensions and col_dimensions lists")
            continue
        unknown = [str(i) for i in rows if str(i) not in row_ids] + [str(i) for i in cols if str(i) not in column_ids]
        if unknown:
            problems.append(f"{where}: anchor on {label!r} names {unknown}, not dimensions of the grid")
        if not isinstance(cfg.get("display_at_all_levels"), bool):
            problems.append(f"{where}: anchor on {label!r} display_at_all_levels must be true or false")
        if not pivot and digest is not None and cfg.get("dimension_hash") != digest:
            problems.append(f"{where}: anchor on {label!r} dimension_hash {cfg.get('dimension_hash')!r} is not "
                            f"{digest}, the hash of the grid's current row and column fields")
    return problems


# ---------------------------------------------------------------- storage Context

def _field(catalog: dict, table: Any, column: Any) -> dict:
    hits = [f for f in catalog.get("fields", []) if isinstance(table, str) and isinstance(column, str)
            and str(f.get("table")).lower() == table.strip().lower()
            and str(f.get("name")).lower() == column.strip().lower()]
    if len(hits) != 1:
        raise ChartSpecError(f"'context': {table}[{column}] is not a field of the bound model")
    return hits[0]


def context_entry(field: dict, value: str) -> dict:
    """The Context registration, in the shape the probe saved (its filter id is fresh)."""
    table, column = field["table"], field["name"]
    ident = f"{table}[{column}]"
    configuration = {
        "filterMode": "basic", "filterOperator": "is", "hide": False, "isExpanded": True,
        "isSliderAndChartsEnabled": True, "locked": False, "measureFilter": {"maxValue": None, "minValue": None},
        "measureSearch": True, "name": column, "paneWidth": 200, "selectAll": False,
        "selectAllState": "UNSELECTED", "sheetDataItemAggregationType": "sum", "singleSelect": True,
        "sort": [{"columnId": ident, "columnName": column, "direction": "ASC", "id": ident}],
        "toolBarTrigger": False,
        "topN": {"displayOthers": True, "otherLabel": "Others", "rankMeasure": "", "rankMeasureLabel": "",
                 "rankMode": "TOP", "rankType": "value", "rankValue": 5},
        "visualType": "FACET"}
    selection = {"columnDataType": ["String"], "columnIds": [ident], "columnNames": [column],
                 "columnType": ["Column"], "dataType": ["string"], "filterType": "VALUES",
                 "sourceType": ["PowerBI"], "tableNames": [table],
                 "valuesFilter": [{"id": [value], "label": [value]}], "valuesFilterApplicationType": "include"}
    assignment = {"bucketId": CONTEXT_BUCKET, "columnName": column, "columnType": "Column", "contents": "",
                  "dataRoleType": "Grouping", "dataType": "String", "distinctValueCount": 0,
                  "formatString": field.get("formatString") or "", "id": ident, "isFlatHierarchy": False,
                  "isHierarchyItemInMeasure": False, "name": column, "order": 0, "sourceId": ident,
                  "sourceType": "PowerBI", "tableName": table}
    return {"configuration": configuration, "filter": [selection], "filterLevel": "visual",
            "id": f"filter_{uuid.uuid4()}", "isContextDimension": True, "pivotAssignments": [assignment],
            "position": "RIGHT"}


def _unbound_inputs(data_input: dict | None) -> list[str]:
    out = []
    for r in (data_input or {}).get("columns", []):
        kind = (r.get("columnMeta") or {}).get("measure_type") or {}
        body = kind.get("DataInput", kind.get("Forecast"))
        if isinstance(body, dict) and (body.get("bound_to_filter_context") is not True
                                       or r.get("boundToFilterContext") != BOUND):
            out.append(r.get("name"))
    return out


def add_context(props: dict, data_input: dict | None, request: Any, catalog: dict | None) -> dict:
    """Add one storage Context (an outside field with one selected member) to a grid."""
    if catalog is None:
        raise ChartSpecError("'context' needs --fields (the output of plan_chart.py fields) to check the field")
    if not isinstance(request, dict) or set(request) != CONTEXT_KEYS:
        raise ChartSpecError("'context' must be {\"table\": ..., \"column\": ..., \"values\": [one member]}")
    field = _field(catalog, request["table"], request["column"])
    ident = f"{field['table']}[{field['name']}]"
    if field.get("kind") != "column" or str(field.get("dataType")).lower() != "string":
        raise ChartSpecError(f"'context': {ident} is a {field.get('dataType')} {field.get('kind')}; only text "
                             "columns are supported as Context")
    values = request["values"]
    if not isinstance(values, list) or len(values) != 1 or not isinstance(values[0], str) or not values[0].strip():
        raise ChartSpecError("'context' 'values' must hold exactly one member as text: Context is single select")
    p = props.setdefault("properties", {})
    state = p.setdefault("visualState", {})
    axes = {str(a.get("id")) for a in p.get("pivotAssignments") or [] if a.get("bucketId") in ("rows", "columns")}
    if ident in axes:
        raise ChartSpecError(f"'context': {ident} is already on the grid's rows or columns, which already set "
                             "where inputs are stored; pick a field outside the grid")
    cards = p.get("superFilterAssignments")
    embedded = state.get("embeddedSuperFilter")
    if (cards is not None and not isinstance(cards, list)) or (embedded is not None and not isinstance(embedded, dict)):
        raise ChartSpecError("'context': the grid's saved filters are not in the expected shape; nothing is changed")
    if any(isinstance(c, dict) and c.get("isContextDimension") for c in (cards or [])):
        raise ChartSpecError("'context': the grid already has a Context; changing it or adding a second one is not "
                             "supported")
    unbound = _unbound_inputs(data_input)
    if unbound:
        raise ChartSpecError(f"'context': input columns {unbound} are not bound to the filter context")
    entry = context_entry(field, values[0])
    p["superFilterAssignments"] = list(cards or []) + [entry]
    embedded = state["embeddedSuperFilter"] = dict(embedded or {})
    mirrored = embedded.get("superFilterAssignments")
    embedded["superFilterAssignments"] = list(mirrored if isinstance(mirrored, list) else []) + [copy.deepcopy(entry)]
    before = state.get("filterContextSettings")
    settings = state["filterContextSettings"] = dict(before) if isinstance(before, dict) else {}
    settings.update(CONTEXT_SETTINGS)
    return {"field": ident, "value": values[0], "filterContextSettings": settings,
            "note": "the member is not checked against the model's data; confirm it exists",
            "verified": "saved and applied on a probe Plan (values filtered to the member)"}


def context_problems(props: dict, data_input: dict | None, where: str) -> list[str]:
    problems: list[str] = []
    p = props.get("properties", {})
    state = p.get("visualState") or {}
    contexts = [c for c in p.get("superFilterAssignments") or [] if isinstance(c, dict) and c.get("isContextDimension")]
    mirror = ((state.get("embeddedSuperFilter") or {}).get("superFilterAssignments")) or []
    mirrored = [c for c in mirror if isinstance(c, dict) and c.get("isContextDimension")]
    axes = {str(a.get("id")) for a in p.get("pivotAssignments") or [] if a.get("bucketId") in ("rows", "columns")}
    for c in contexts:
        assignments = c.get("pivotAssignments") or []
        ident = str(assignments[0].get("id")) if len(assignments) == 1 else None
        if ident is None or assignments[0].get("bucketId") != CONTEXT_BUCKET:
            problems.append(f"{where}: Context {c.get('id')!r} needs one field in bucket {CONTEXT_BUCKET!r}")
            continue
        if ident in axes:
            problems.append(f"{where}: Context field {ident!r} is also on the grid's rows or columns")
        filters = c.get("filter") or []
        one = (len(filters) == 1 and filters[0].get("filterType") == "VALUES"
               and filters[0].get("columnIds") == [ident]
               and len(filters[0].get("valuesFilter") or []) == 1
               and len((filters[0]["valuesFilter"][0] or {}).get("id") or []) == 1)
        if (c.get("configuration") or {}).get("singleSelect") is not True or not one:
            problems.append(f"{where}: Context {ident!r} must be single select with exactly one VALUES member")
        if c not in mirrored:
            problems.append(f"{where}: Context {ident!r} has no identical copy in "
                            "visualState.embeddedSuperFilter.superFilterAssignments")
    for c in mirrored:
        if c not in contexts:
            problems.append(f"{where}: embeddedSuperFilter has a Context {c.get('id')!r} that superFilterAssignments "
                            "lacks")
    if contexts:
        if (state.get("filterContextSettings") or {}).get("filterContextStatus") is not True:
            problems.append(f"{where}: the grid has a Context but filterContextSettings.filterContextStatus "
                            "is not true")
        unbound = _unbound_inputs(data_input)
        if unbound:
            problems.append(f"{where}: input columns {unbound} are not bound to the filter context")
    return problems


# ---------------------------------------------------------------- Context fields of the grids on a dashboard

def dashboard_context_fields(definition: dict, by_path: dict, sheet: dict) -> set[str]:
    """Field ids (Table[Column]) of the storage Contexts of the Planning grids embedded on an Intelligence sheet."""
    import base64
    import json

    owners = {str(v.get("visualId")).lower(): s for s in definition.get("sheets") or []
              for v in s.get("workloadItemEntityVisuals") or [] if not v.get("isEmbedded")}
    fields: set[str] = set()
    for entry in sheet.get("workloadItemEntityVisuals") or []:
        owner = owners.get(str(entry.get("visualId")).lower()) if entry.get("isEmbedded") else None
        path = f"sheets/{owner['recordGuid']}/visuals/{entry['visualId']}/properties.json" if owner else None
        if path not in by_path:
            continue
        props = json.loads(base64.b64decode(by_path[path]["payload"]).decode("utf-8")).get("properties") or {}
        for reg in props.get("superFilterAssignments") or []:
            if isinstance(reg, dict) and reg.get("isContextDimension") and reg.get("pivotAssignments"):
                fields.add(str(reg["pivotAssignments"][0].get("id")))
    return fields
