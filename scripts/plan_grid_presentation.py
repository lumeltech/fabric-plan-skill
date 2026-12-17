"""Column order, names, hiding and percent display of a Planning grid (a module of plan_planning.py
``format``, option ``columns``; no CLI of its own).

Everything here is Planning grid state. The shapes are the ones the Planning editor and the
service already save on probe grids (December 2026):

- **order and hiding**: ``visualState.manage_measures[]`` entries ``{id, label, order, visible}``.
  Only ``label``, ``order`` and ``visible`` change; every other key of an entry (an anchor, for
  example) is kept. Orders are renumbered 0..n-1 when ``order`` is given; a hidden column keeps
  its slot. ``order`` may list only some visible columns: the rest follow them in their current
  order.
- **names**: ``manage_measures[].label``. An input, formula or Forecast column also repeats its
  name in its ``dataInput.json`` record (``name``, ``columnMeta.label`` and, for an input, the
  ``DataInput.title``), so those follow. A model value column (a Values pivot assignment with a
  Native record) shows its assignment's ``customName``: that is written too (a probe Plan showed
  the new header only after it changed, December 2026); its ``name``, ``columnName``, ids and the
  Native record keep the model's name.
  Conditional formatting rules repeat column names (``highlightedMeasureName``,
  ``basedOnMeasureName``); those follow too. Saved formulas use ``M_<id>``, so a rename never
  changes a formula.
- **percent**: one ``{"format": {"10": true, "11": <decimals>}, "order": n}`` operation appended to
  ``visualState.formatConfig.measure[<column id>]`` with the next free order (the shape add-column
  writes for a percent input).

Ids, ``aggregation_config``, existing ``formatConfig`` operations, ``measure_tree`` and saved views
are never changed. Standard library only.
"""

from __future__ import annotations

from typing import Any

from plan_chart import ChartSpecError
import plan_grid_columns
import plan_grid_display

COLUMN_KEYS = {"order", "rename", "hide", "show", "percent"}
PERCENT_KEYS = {"column", "decimals"}
PERCENT, DECIMALS, SCALING = "10", "11", plan_grid_display.SCALING
DEFAULT_DECIMALS = 1
MAX_DECIMALS = 6
NAME_REFUSED = set("[]{}")  # formulas refer to columns as [Name] and to parameters as {Name}
NUMBER_KINDS = {"Native", "DataInput", "Formula", "Forecast", "VisualColumn"}


def _records(data_input: dict | None) -> dict[str, dict]:
    return {str(c.get("measureGuid")): c for c in (data_input or {}).get("columns", []) if isinstance(c, dict)}


def _list(value: Any, key: str) -> list:
    kinds = (str, dict) if key == "percent" else (str,)
    if not isinstance(value, list) or not all(isinstance(v, kinds) for v in value):
        raise ChartSpecError(f"'columns' {key} must be a list of column headers ([] for none)")
    return value


class _Grid:
    """The grid's columns in order, findable by their current header or by the new one a rename gives."""

    def __init__(self, state: dict, props: dict, data_input: dict | None):
        managed = state.get("manage_measures")
        if not isinstance(managed, list) or not managed or not all(isinstance(m, dict) for m in managed):
            raise ChartSpecError("'columns': the grid's manage_measures is missing or not a list of columns; "
                                 "fill the grid with add-grid first")
        self.entries = sorted(managed, key=lambda m: m.get("order", 0) if type(m.get("order")) is int else 0)
        self.by_id = {str(m.get("id")): m for m in self.entries}
        if len(self.by_id) != len(self.entries):
            raise ChartSpecError("'columns': manage_measures lists a column id twice; fix the grid in the editor")
        self.kinds = {c["id"]: c for c in plan_grid_columns.grid_columns(props, data_input)}
        self.assignments = {str(a.get("measureGuid")): a for a in props.get("properties", {}).get("pivotAssignments")
                            or [] if isinstance(a, dict) and a.get("bucketId") == "ameasure"}
        self.renamed: dict[str, str] = {}

    def label(self, ident: str) -> str:
        return str(self.by_id[ident].get("label"))

    def headers(self) -> list[str]:
        return [self.label(str(m.get("id"))) for m in self.entries]

    def find(self, ref: Any, where: str) -> str:
        if isinstance(ref, dict) and set(ref) <= PERCENT_KEYS:
            ref = ref.get("column")
        if not isinstance(ref, str) or not ref.strip():
            raise ChartSpecError(f"{where}: give a column header of the grid; headers are {self.headers()}")
        key = ref.strip().lower()
        hits = [i for i in self.by_id if self.label(i).strip().lower() == key
                or self.renamed.get(i, "").strip().lower() == key]
        if not hits:
            raise ChartSpecError(f"{where}: {ref!r} is not a column of this grid; headers are {self.headers()}")
        if len(hits) > 1:
            raise ChartSpecError(f"{where}: {ref!r} names {len(hits)} columns; rename one first")
        return hits[0]


# ---------------------------------------------------------------- rename

def _rename_record(record: dict | None, name: str) -> list[str]:
    """Rename an input, formula or Forecast record; a Native (model value) record is left as saved."""
    if not isinstance(record, dict):
        return []
    meta = record.get("columnMeta") if isinstance(record.get("columnMeta"), dict) else {}
    measure_type = meta.get("measure_type") if isinstance(meta.get("measure_type"), dict) else {}
    if "Native" in measure_type or not measure_type:
        return []
    paths = []
    if "name" in record:
        record["name"] = name
        paths.append("dataInput.name")
    if "label" in meta:
        meta["label"] = name
        paths.append("dataInput.columnMeta.label")
    inner = measure_type.get("VisualColumn") if isinstance(measure_type.get("VisualColumn"), dict) else measure_type
    body = inner.get("DataInput")
    if isinstance(body, dict) and "title" in body:
        body["title"] = name
        paths.append("dataInput.columnMeta.measure_type.DataInput.title")
    return paths


def _rename_rules(value: Any, ident: str, name: str) -> int:
    """Conditional formatting rules repeat column names next to the ids; keep them in step."""
    count = 0
    if isinstance(value, dict):
        for id_key, name_key in (("highlightedMeasure", "highlightedMeasureName"), ("basedOn", "basedOnMeasureName")):
            if str(value.get(id_key)) == ident and name_key in value and value[name_key] != name:
                value[name_key] = name
                count += 1
        for item in value.values():
            count += _rename_rules(item, ident, name)
    elif isinstance(value, list):
        for item in value:
            count += _rename_rules(item, ident, name)
    return count


def _renames(grid: _Grid, value: Any, bound_elsewhere: dict[str, str]) -> list[tuple[str, str]]:
    if not isinstance(value, dict) or not value:
        raise ChartSpecError("'columns' rename must be {\"<current header>\": \"<new header>\", ...}")
    planned: list[tuple[str, str]] = []
    taken = {grid.label(i).strip().lower(): i for i in grid.by_id}
    for old, new in value.items():
        where = f"'columns' rename {old!r}"
        if not isinstance(new, str) or not new.strip():
            raise ChartSpecError(f"{where}: the new header must be a non-empty string")
        new = new.strip()
        if set(new) & NAME_REFUSED:
            raise ChartSpecError(f"{where}: a header can't contain [ ] {{ }} (formulas use them to name columns "
                                 "and parameters)")
        hits = [i for i in grid.by_id if grid.label(i).strip().lower() == str(old).strip().lower()]
        if not hits:
            done = [i for i in grid.by_id if grid.label(i) == new]
            if done:  # already renamed; only a model value's header (customName) may still lag behind
                planned += [(i, new) for i in done if _stale_header(grid, i, new)]
                continue
            raise ChartSpecError(f"{where}: not a column of this grid; headers are {grid.headers()}")
        if len(hits) > 1:
            raise ChartSpecError(f"{where}: names {len(hits)} columns; fix the grid in the editor first")
        ident = hits[0]
        other = taken.get(new.lower())
        if other is not None and other != ident:
            raise ChartSpecError(f"{where}: the grid already has a column named {grid.label(other)!r}; headers must "
                                 "be unique")
        if any(n.lower() == new.lower() and i != ident for i, n in planned):
            raise ChartSpecError(f"{where}: two columns would be named {new!r}; headers must be unique")
        if ident in bound_elsewhere:
            raise ChartSpecError(f"{where}: sheet {bound_elsewhere[ident]!r} shows this column as a From Sheets "
                                 "column, which saves its header; renaming it is not supported here")
        if grid.label(ident) != new or _stale_header(grid, ident, new):
            planned.append((ident, new))
    return planned


def _stale_header(grid: _Grid, ident: str, name: str) -> bool:
    assignment = grid.assignments.get(ident)
    return assignment is not None and assignment.get("customName") != name


# ---------------------------------------------------------------- percent

def _number_column(grid: _Grid, records: dict[str, dict], ident: str, where: str) -> None:
    record = records.get(ident) or {}
    meta = record.get("columnMeta") if isinstance(record.get("columnMeta"), dict) else {}
    column = grid.kinds.get(ident) or {}
    kind, value = column.get("kind"), column.get("valueType", "Number")
    if kind not in NUMBER_KINDS or meta.get("data_type") != "Number" or value != "Number":
        what = f"a {value} input" if value != "Number" else "not a Number column"
        raise ChartSpecError(f"{where}: {grid.label(ident)!r} is {what}; percent display is for Number columns "
                             "(model values, Number inputs, formulas and Forecasts)")


def _percent_requests(grid: _Grid, value: Any) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    for i, item in enumerate(_list(value, "percent")):
        where = f"'columns' percent {i + 1}"
        decimals = DEFAULT_DECIMALS
        if isinstance(item, dict):
            if set(item) - PERCENT_KEYS or "column" not in item:
                raise ChartSpecError(f"{where}: give a header, or {{\"column\": <header>, \"decimals\": 0-"
                                     f"{MAX_DECIMALS}}}")
            decimals = item.get("decimals", DEFAULT_DECIMALS)
            if type(decimals) is not int or not 0 <= decimals <= MAX_DECIMALS:
                raise ChartSpecError(f"{where}: decimals must be a whole number from 0 to {MAX_DECIMALS}")
        ident = grid.find(item, where)
        if any(ident == j for j, _ in out):
            raise ChartSpecError(f"{where}: {grid.label(ident)!r} is listed twice")
        out.append((ident, decimals))
    return out


# ---------------------------------------------------------------- the option

def _tree_ids(state: dict) -> list[str]:
    return [str(n.get("id")) for n in state.get("measure_tree") or [] if isinstance(n, dict)]


def _forecast_actuals(records: dict[str, dict]) -> dict[str, str]:
    """{actuals column id: forecast name} for every Forecast whose closed periods link to a column."""
    out = {}
    for record in records.values():
        forecast = ((record.get("columnMeta") or {}).get("measure_type") or {}).get("Forecast")
        method = (((forecast or {}).get("closed_period_config") or {}).get("method") or {}) \
            if isinstance(forecast, dict) else {}
        if isinstance(method, dict) and method.get("LinkToMeasure") is not None:
            out[str(method["LinkToMeasure"])] = str(record.get("name"))
    return out


def set_columns(props: dict, data_input: dict | None, value: Any,
                bound_elsewhere: dict[str, str] | None = None) -> dict:
    """Rename, hide or show, reorder and show as percent the grid's columns; returns a per-column report.

    `bound_elsewhere` is {column id: sheet name} for columns another grid shows as From Sheets columns.
    """
    if not isinstance(value, dict) or not value or set(value) - COLUMN_KEYS:
        raise ChartSpecError(f"'columns' takes any of {sorted(COLUMN_KEYS)}, for example {{\"order\": [...], "
                             "\"rename\": {\"Old\": \"New\"}, \"hide\": [...], \"show\": [...], \"percent\": [...]}")
    state = props.setdefault("properties", {}).setdefault("visualState", {})
    grid = _Grid(state, props, data_input)
    records = _records(data_input)
    tree = _tree_ids(state)
    changes: dict[str, list] = {}
    notes: list[str] = []

    def note(ident: str, change: Any) -> None:
        changes.setdefault(ident, []).append(change)

    renames = _renames(grid, value["rename"], bound_elsewhere or {}) if "rename" in value else []
    grid.renamed = dict(renames)

    hide = [grid.find(r, "'columns' hide") for r in _list(value["hide"], "hide")] if "hide" in value else []
    show = [grid.find(r, "'columns' show") for r in _list(value["show"], "show")] if "show" in value else []
    both = set(hide) & set(show)
    if both:
        raise ChartSpecError(f"'columns': {[grid.label(i) for i in both]} is in both hide and show")
    visible = {i: grid.by_id[i].get("visible", True) is not False for i in grid.by_id}
    after = dict(visible)
    for ident in hide:
        if ident in tree and visible[ident]:
            raise ChartSpecError(f"'columns' hide: {grid.label(ident)!r} is in the grid's measure groups; hiding it "
                                 "would break the groups (change them with measureGroups and replace first)")
        after[ident] = False
    for ident in show:
        if tree and not visible[ident]:
            raise ChartSpecError(f"'columns' show: the grid has measure groups and {grid.label(ident)!r} is not in "
                                 "them; set the groups again with measureGroups and replace instead")
        after[ident] = True
    if not any(after.values()):
        raise ChartSpecError("'columns': every column would be hidden; keep at least one visible")

    current = [str(m.get("id")) for m in grid.entries]
    final = current
    ordering = bool(value.get("order") or [])
    if ordering:
        listed: list[str] = []
        for ref in _list(value["order"], "order"):
            ident = grid.find(ref, "'columns' order")
            if ident in listed:
                raise ChartSpecError(f"'columns' order: {grid.label(ident)!r} is listed twice")
            if not after[ident]:
                raise ChartSpecError(f"'columns' order: {grid.label(ident)!r} is hidden; add it to 'show' or "
                                     "leave it out of the order")
            listed.append(ident)
        shown = listed + [i for i in current if after[i] and i not in listed]
        queue = iter(shown)
        final = [next(queue) if after[i] else i for i in current]
        if tree:
            sequence = [i for i in final if i in set(tree)]
            if sequence != [i for i in tree if after.get(i)]:
                raise ChartSpecError("'columns' order: the grid has measure groups, which set the column order; "
                                     "change them with measureGroups and replace instead")

    percents = _percent_requests(grid, value["percent"]) if "percent" in value else []
    saved_formats = (state.get("formatConfig") or {}).get("measure") if isinstance(state.get("formatConfig"), dict) \
        else None
    for ident, _ in percents:
        _number_column(grid, records, ident, "'columns' percent")
        entries = (saved_formats or {}).get(ident) if isinstance(saved_formats, dict) else None
        scaling = plan_grid_display._has(entries, SCALING) if isinstance(entries, list) else None
        if scaling is not None:
            raise ChartSpecError(f"'columns' percent: {grid.label(ident)!r} already has number scaling "
                                 f"({scaling!r}); percent on a scaled column isn't supported")

    # every check passed: write
    for ident, name in renames:
        entry = grid.by_id[ident]
        paths = ["manage_measures.label"] if entry.get("label") != name else []
        paths += _rename_record(records.get(ident), name)
        assignment = grid.assignments.get(ident)
        if assignment is not None and assignment.get("customName") != name:
            assignment["customName"] = name
            paths.append("pivotAssignments[].customName")
        note(ident, {"label": {"from": entry.get("label"), "to": name}, "paths": paths})
        entry["label"] = name
        count = _rename_rules(state, ident, name)
        if count:
            changes[ident][-1]["paths"].append(f"conditional formatting names ({count})")
    for ident in grid.by_id:
        if after[ident] != visible[ident]:
            grid.by_id[ident]["visible"] = after[ident]
            note(ident, {"visible": {"from": visible[ident], "to": after[ident]}})
    actuals = _forecast_actuals(records)
    for ident in hide:
        if ident in actuals:
            notes.append(f"{grid.label(ident)!r} is hidden but Forecast {actuals[ident]!r} reads its closed periods "
                         "from it (by id); check the Forecast still shows actuals after the update")
    if ordering:
        for position, ident in enumerate(final):
            entry = grid.by_id[ident]
            if entry.get("order") != position:
                note(ident, {"order": {"from": entry.get("order"), "to": position}})
                entry["order"] = position
        state["manage_measures"] = [grid.by_id[i] for i in final]
    if percents:
        config, measures, order = plan_grid_display._operations(state)
        for ident, decimals in percents:
            entries = measures.setdefault(ident, [])
            if plan_grid_display._has(entries, PERCENT) is True and plan_grid_display._has(entries, DECIMALS) == decimals:
                if not entries:
                    del measures[ident]
                continue
            entries.append({"format": {PERCENT: True, DECIMALS: decimals}, "order": order})
            note(ident, {"percent": {"decimals": decimals, "order": order,
                                     "path": f"formatConfig.measure[{ident}]"}})
            order += 1
        config["formatSize"] = order
    report = [{"column": grid.label(i), "id": i, "changes": changes[i]} for i in final if i in changes]
    return {"columns": report, "order": [grid.label(i) for i in sorted(final, key=lambda i: grid.by_id[i].get(
        "order", 0))], "hidden": [grid.label(i) for i in final if not after[i]], "changed": bool(report),
            **({"notes": notes} if notes else {})}


# ---------------------------------------------------------------- check

def column_problems(state: dict, where: str) -> list[str]:
    """manage_measures orders 0..n-1 without repeats, unique headers and at least one visible column."""
    managed = state.get("manage_measures")
    if not isinstance(managed, list) or not managed:
        return []
    entries = [m for m in managed if isinstance(m, dict)]
    problems: list[str] = []
    orders = [m.get("order") for m in entries]
    if any(type(o) is not int for o in orders) or sorted(orders) != list(range(len(entries))):
        problems.append(f"{where}: manage_measures orders {orders} are not 0..{len(entries) - 1} without repeats")
    seen: dict[str, str] = {}
    for m in entries:
        label = str(m.get("label", "")).strip()
        if label.lower() in seen:
            problems.append(f"{where}: two columns are named {label!r} (manage_measures labels must be unique)")
        seen[label.lower()] = label
    if not any(m.get("visible", True) is not False for m in entries):
        problems.append(f"{where}: every column in manage_measures is hidden; keep at least one visible")
    return problems
