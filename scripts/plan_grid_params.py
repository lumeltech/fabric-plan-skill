"""Page parameters of a Planning sheet (a module of plan_planning.py, `format` option `parameters`).

The shapes are those the Plan editor saved on a Planning sheet with number, text, date, date
range and static list parameters (December 2026). One parameter lives in three places:

- the sheet's `sheet.json` `properties.entityLevelVariables[]`: its definition (`id`
  `CALC_VARIABLE_<5 lowercase letters or digits>`, `technicalName`, `label`, `type`, `defaultValue`,
  `value` and type-specific fields; `scope` "entity");
- the sheet's grid `visualState.globalVariables[]`: a mirror the grid lists (`valueType` number,
  text, date, dateRange or singleSelect; `title` = the technical name);
- the grid's `visualState.calculatedVariables[id]` = `{id, value}`: the current value.

Formulas use a parameter as `VR_<id>` (a date range as `VR_<id>.START` / `.END`); plan_grid_columns
turns `{Label}` into that. A Planning sheet with no `sheet.json` gets the editor's default one
(assets/planning/planning-sheet.json). Existing parameters are never changed. Standard library only.
"""

from __future__ import annotations

import copy
import json
import random
import re
import string
from datetime import date
from pathlib import Path
from typing import Any, Callable

from plan_chart import ChartSpecError

ASSET = Path(__file__).resolve().parent.parent / "assets" / "planning" / "planning-sheet.json"
TYPES = {"number", "text", "date", "dateRange", "list"}
KEYS = {
    "number": {"name", "type", "value", "decimals", "percent"},
    "text": {"name", "type", "value", "maxLength"},
    "date": {"name", "type", "value", "min", "max"},
    "dateRange": {"name", "type", "start", "end", "min", "max"},
    "list": {"name", "type", "options", "value"},
}
PARAMETER_ID = re.compile(r"^CALC_VARIABLE_[a-z0-9]{5}$")


def new_parameter_id() -> str:
    return "CALC_VARIABLE_" + "".join(random.choices(string.ascii_lowercase + string.digits, k=5))


def load_sheet_asset(path: Path = ASSET) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))["sheet"]


def _day(value: Any, key: str, where: str) -> str:
    try:
        return date.fromisoformat(value).isoformat() if isinstance(value, str) else ""
    except ValueError:
        pass
    raise ChartSpecError(f"{where}: '{key}' must be a date as YYYY-MM-DD")


def _number(value: Any, key: str, where: str) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or value in (
            float("inf"), float("-inf")):
        raise ChartSpecError(f"{where}: '{key}' must be a number")
    return value


def _flag(spec: dict, key: str, where: str) -> bool:
    value = spec.get(key, False)
    if not isinstance(value, bool):
        raise ChartSpecError(f"{where}: '{key}' must be true or false")
    return value


def build(spec: dict, ident: str, technical: str, where: str) -> tuple[dict, dict, Any]:
    """(sheet entry, grid mirror, current value) of one parameter request."""
    kind, label = spec["type"], spec["name"].strip()
    base = {"allowDecimalValues": False, "description": "", "id": ident, "label": label, "scope": "entity",
            "showInViewMode": True, "technicalName": technical}
    mirror = {"description": "", "id": ident, "label": label, "showVariable": True, "title": technical}
    if kind == "number":
        value = _number(spec.get("value", 0), "value", where)
        decimals, percent = _flag(spec, "decimals", where), _flag(spec, "percent", where)
        if isinstance(value, float) and not value.is_integer() and not decimals:
            raise ChartSpecError(f"{where}: {value} has decimals; set \"decimals\": true")
        entry = {**base, "allowDecimalValues": decimals, "defaultValue": value, "interfaceType": "input-box",
                 "interval": 1, "showAsPercentage": percent, "showAsSlider": False, "type": "number",
                 "value": value}
        return entry, {**mirror, "isPercentage": percent, "scaling": "none", "showSlider": False,
                       "valueType": "number"}, value
    if kind == "text":
        value = spec.get("value", "")
        length = spec.get("maxLength", 50)
        if not isinstance(value, str):
            raise ChartSpecError(f"{where}: 'value' must be text")
        if isinstance(length, bool) or not isinstance(length, int) or not 1 <= length <= 4000 or len(value) > length:
            raise ChartSpecError(f"{where}: 'maxLength' must be a whole number from 1 to 4000, at least the value's "
                                 "length")
        entry = {**base, "defaultValue": value, "maxLength": length, "type": "text", "value": value}
        return entry, {**mirror, "valueType": "text"}, value
    if kind in ("date", "dateRange"):
        low = _day(spec["min"], "min", where) if "min" in spec else None
        high = _day(spec["max"], "max", where) if "max" in spec else None
        if kind == "date":
            value = _day(spec.get("value"), "value", where)
            days = [value]
        else:
            start, end = _day(spec.get("start"), "start", where), _day(spec.get("end"), "end", where)
            if start > end:
                raise ChartSpecError(f"{where}: 'start' {start} is after 'end' {end}")
            days = [start, end]
            # The editor's range slider needs both ends ("Slider requires minimum and maximum"
            # without them); like the editor, they default to the starting range.
            low, high = low or start, high or end
        if (low and min(days) < low) or (high and max(days) > high) or (low and high and low > high):
            raise ChartSpecError(f"{where}: the value must lie between 'min' and 'max'")
        entry = {**base, "dateMode": "scalar" if kind == "date" else "range", "enableDateRange": True,
                 "interfaceType": "date-picker" if kind == "date" else "slider", "type": "date"}
        if low:
            entry["minDate"] = low
        if high:
            entry["maxDate"] = high
        if kind == "date":
            entry.update(defaultValue=value, value=value)
            return entry, {**mirror, "format": "MM/DD/YYYY", "valueType": "date"}, value
        span = {"endDate": days[1], "startDate": days[0]}
        entry.update(defaultValue=span, value=dict(span))
        return entry, {**mirror, "dateRange": days, "dateRangeEnabled": True, "format": "MM/DD/YYYY",
                       "valueType": "dateRange"}, days
    options = spec.get("options")
    if (not isinstance(options, list) or not options or not all(isinstance(o, str) and o.strip() for o in options)
            or len({o.strip().lower() for o in options}) != len(options)):
        raise ChartSpecError(f"{where}: 'options' must list distinct, non-empty text values")
    options = [o.strip() for o in options]
    value = spec.get("value", options[0])
    if value not in options:
        raise ChartSpecError(f"{where}: 'value' {value!r} is not one of the options {options}")
    entry = {**base, "assignValues": False, "defaultValue": {"label": value, "value": value}, "displayMode": "tiles",
             "numericValue": False, "options": [{"label": o, "value": o} for o in options], "sourceType": "static",
             "type": "list", "value": {"label": value, "value": value}}
    return entry, {**mirror, "assignValues": False,
                   "options": [{"displayName": o, "numberValue": None, "value": o} for o in options],
                   "valueType": "singleSelect"}, value


def add_parameters(sheet_json: dict | None, props: dict, requests: Any, taken_ids: set[str],
                   new_id: Callable[[], str] | None = None) -> tuple[dict, list[dict]]:
    """Return (sheet.json, report); the grid's props are updated in place."""
    new_id = new_id or (lambda: new_parameter_id())
    if not isinstance(requests, list) or not requests:
        raise ChartSpecError("'parameters' must be a non-empty list of parameters")
    sheet = copy.deepcopy(sheet_json) if sheet_json is not None else load_sheet_asset()
    entries = sheet.setdefault("properties", {}).setdefault("entityLevelVariables", [])
    if not isinstance(entries, list):
        raise ChartSpecError("the sheet's entityLevelVariables is not a list; it is not changed by this script")
    state = props.setdefault("properties", {}).setdefault("visualState", {})
    mirror = state.setdefault("globalVariables", [])
    values = state.setdefault("calculatedVariables", {})
    if not isinstance(mirror, list) or not isinstance(values, dict):
        raise ChartSpecError("the grid's globalVariables/calculatedVariables are not the expected list/object")
    labels = {str(v.get("label", "")).strip().lower() for v in entries + mirror if isinstance(v, dict)}
    technical = {str(v.get(k, "")) for v in entries + mirror if isinstance(v, dict) for k in ("technicalName", "title")}
    report = []
    for i, request in enumerate(requests):
        where = f"parameter {i + 1}"
        if not isinstance(request, dict) or request.get("type") not in TYPES:
            raise ChartSpecError(f"{where}: 'type' must be one of {sorted(TYPES)}")
        unknown = set(request) - KEYS[request["type"]]
        if unknown:
            raise ChartSpecError(f"{where}: unknown keys {sorted(unknown)} for a {request['type']} parameter")
        name = request.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ChartSpecError(f"{where}: give the parameter a 'name'")
        if name.strip().lower() in labels:
            raise ChartSpecError(f"{where}: the sheet already has a parameter named {name.strip()!r}; existing "
                                 "parameters are never changed")
        labels.add(name.strip().lower())
        ident = new_id()
        while ident in taken_ids:
            ident = new_id()
        taken_ids.add(ident)
        prefix = {"dateRange": "date", "list": "list"}.get(request["type"], request["type"])
        n = 1
        while f"{prefix}{n}" in technical:
            n += 1
        technical.add(f"{prefix}{n}")
        entry, copy_entry, value = build(request, ident, f"{prefix}{n}", where)
        entries.append(entry)
        mirror.append(copy_entry)
        values[ident] = {"id": ident, "value": copy.deepcopy(value)}
        report.append({"name": name.strip(), "id": ident, "type": request["type"], "value": value,
                       "formula": f"{{{name.strip()}}}"})
    return sheet, report


def parameter_ids(texts: list[str]) -> set[str]:
    """Every CALC_VARIABLE_ id already used in the given decoded part texts."""
    return {m for text in texts for m in re.findall(r"CALC_VARIABLE_[a-z0-9]{5}", text)}


def parameter_problems(sheet_json: dict | None, state: dict, where: str) -> list[str]:
    entries = ((sheet_json or {}).get("properties") or {}).get("entityLevelVariables") or []
    mirror = state.get("globalVariables") or []
    values = state.get("calculatedVariables") or {}
    problems: list[str] = []
    sheet_ids = {str(e.get("id")) for e in entries if isinstance(e, dict)}
    for item in mirror:
        if not isinstance(item, dict):
            continue
        ident = str(item.get("id"))
        if PARAMETER_ID.match(ident) and sheet_json is not None and entries and ident not in sheet_ids \
                and ident not in values:
            problems.append(f"{where}: parameter {ident} is in globalVariables but neither on the sheet nor valued")
    for ident in sheet_ids:
        if ident in {str(m.get("id")) for m in mirror if isinstance(m, dict)} and ident not in values:
            problems.append(f"{where}: parameter {ident} has no calculatedVariables entry")
    return problems
