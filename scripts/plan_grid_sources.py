"""From Sheets columns for a Planning grid (a module of plan_planning.py; no CLI of its own).

A From Sheets column shows another Planning grid's column in this grid. The editor saves it as
(Get Definition of editor-made Plans, and a probe Plan saved and rendered, December 2026):

- a Values pivot assignment in bucket `ameasure` with `sourceType: "Visual"`, `visualId` = the
  source grid's visual id, `id` = `sourceId` = the source column's id, `tableName` = the source
  SHEET name, `columnName` = the source column's header, `customSource: true`, `aggregationType:
  "sum"` and `measureGuid` = XXH3-64 of `SUM__<source column id>`;
- a Native `ACMeasure` record in this grid's `dataInput.json` (id = that measureGuid);
- the usual `manage_measures` and `aggregation_config` (Sum/Sum) registration.

`connectedPlanning/blend.json` is not touched. The destination's rows and columns must each be
the source's fields or a leading part of them, in the same order (rows Region > Sub Region ->
Region, columns Year > Quarter -> Year): the service sums the finer source up. That roll-up
rendered on clean probe grids and in an editor-made reference Plan (December 2026). Other
differences broke the destination sheet ("The blend dimension mapping could not be applied ...
DataStoreValueError"), as did a roll-up from a source with a leaf key or a storage Context, so
those are refused. Other roll-ups need a blend dimension mapping, which is not supported.
Standard library only.
"""

from __future__ import annotations

from typing import Any, Callable

from plan_chart import ChartSpecError

FROM_SHEET_KEYS = {"type", "name", "sheet", "column"}
SOURCE_KINDS = ("Native", "DataInput", "Formula", "Forecast")  # source column kinds that may be bound
field_hash: Callable[[str, str | None], str] | None = None  # set by plan_planning (owns XXH3)


def _hash(source_id: str) -> str:
    if field_hash is None:
        raise RuntimeError("plan_grid_sources.field_hash is not set; import plan_planning first")
    return field_hash(source_id, "sum")


def dimensions(props: dict) -> tuple[list[str], list[str]]:
    """(row field ids, column field ids) of a grid, in grid order."""
    assignments = (props.get("properties") or {}).get("pivotAssignments") or []

    def ids(bucket: str) -> list[str]:
        found = [a for a in assignments if a.get("bucketId") == bucket]
        return [str(a.get("id")) for a in sorted(found, key=lambda a: a.get("order", 0))]
    return ids("rows"), ids("columns")


def _kinds(data_input: dict | None) -> dict[str, str]:
    """measureGuid -> kind; a DataInput that is not a Number input reads `DataInput:<column_type>`."""
    out = {}
    for record in (data_input or {}).get("columns", []):
        measure_type = (record.get("columnMeta") or {}).get("measure_type") or {}
        kind = next(iter(measure_type), "Unknown")
        column_type = (measure_type.get("DataInput") or {}).get("column_type") if kind == "DataInput" else None
        value = next(iter(column_type), "Number") if isinstance(column_type, dict) and column_type else "Number"
        out[str(record.get("measureGuid"))] = kind if value == "Number" else f"{kind}:{value}"
    return out


def grid_columns(grid: dict) -> list[dict]:
    """[{id, label}] of a grid: manage_measures in order, then dataInput records it lacks (editor grids
    may keep a column only in dataInput.json)."""
    managed = (grid["props"].get("properties", {}).get("visualState") or {}).get("manage_measures") or []
    out = [{"id": str(m.get("id")), "label": str(m.get("label", ""))}
           for m in sorted(managed, key=lambda m: m.get("order", 0))]
    seen = {c["id"] for c in out}
    for record in (grid.get("dataInput") or {}).get("columns", []):
        ident = str(record.get("measureGuid"))
        if ident not in seen:
            seen.add(ident)
            out.append({"id": ident, "label": str((record.get("columnMeta") or {}).get("label") or record.get("name"))})
    return out


def _bound_ids(props: dict) -> set[str]:
    """measureGuids of a grid's columns that are themselves From Sheets bindings."""
    return {str(a.get("measureGuid")) for a in (props.get("properties") or {}).get("pivotAssignments") or []
            if a.get("sourceType") == "Visual"}


def _leading(part: list[str], whole: list[str]) -> bool:
    """`part` is `whole` or a leading part of it; an empty axis matches only an empty axis."""
    return bool(part) == bool(whole) and whole[:len(part)] == part


def grain_problem(dest_props: dict, source_props: dict, rollup: bool = True) -> str | None:
    """Why a From Sheets link from `source_props` into `dest_props` cannot load, or None.

    Same fields load; so does a roll-up whose rows and columns are each a leading part of the
    source's, when the source has no leaf key and no storage Context.
    """
    rows, cols = dimensions(dest_props)
    src_rows, src_cols = dimensions(source_props)
    if (rows, cols) == (src_rows, src_cols):
        return None
    if not rollup or not (_leading(rows, src_rows) and _leading(cols, src_cols)):
        return (f"the source has rows {src_rows} and columns {src_cols}, but this grid has rows {rows} and columns "
                f"{cols}. It needs the same row and column fields in the same order"
                + ("" if not rollup else ", or on each axis a leading part of the source's (a roll-up)"))
    state = (source_props.get("properties") or {}).get("visualState") or {}
    cards = (source_props.get("properties") or {}).get("superFilterAssignments") or []
    if state.get("dimension_id_mapping"):
        return "the source grid has a leaf key; a roll-up from it broke the destination on a probe"
    if any(isinstance(c, dict) and c.get("isContextDimension") for c in cards):
        return "the source grid has a storage Context; a roll-up from it broke the destination on a probe"
    return None


def resolve_source(grids: list[dict], dest_visual: str, dest_props: dict, request: dict, where: str,
                   rollup: bool = True, grain: bool = True) -> dict:
    """Find the source grid and column of a fromSheet request and check that it can be bound.

    `grain=False` skips the row/column check (a Blend's per-axis rules decide the grain instead).

    `grids` is every Planning grid of the definition: [{sheet, visualId, props, dataInput}].
    """
    sheet_ref, label = request.get("sheet"), request.get("column")
    if not isinstance(sheet_ref, str) or not sheet_ref.strip():
        raise ChartSpecError(f"{where}: 'sheet' must name the source Planning sheet")
    if not isinstance(label, str) or not label.strip():
        raise ChartSpecError(f"{where}: 'column' must be the header of a column on the source grid")
    matches = [g for g in grids if sheet_ref in (g["sheet"].get("displayName"), g["sheet"].get("recordGuid"))]
    if len(matches) != 1:
        names = [g["sheet"].get("displayName") for g in grids]
        raise ChartSpecError(f"{where}: source sheet {sheet_ref!r} matched {len(matches)} Planning grids with "
                             f"fields; they are {names}")
    source = matches[0]
    if source["visualId"] == dest_visual:
        raise ChartSpecError(f"{where}: the source is this grid itself; pick another Planning sheet, or add a "
                             "formula column for a value of this grid")
    managed = grid_columns(source)
    hits = [m for m in managed if m["label"].strip().lower() == label.strip().lower()]
    headers = [m["label"] for m in managed]
    if len(hits) != 1:
        raise ChartSpecError(f"{where}: {label!r} names {len(hits)} columns of {source['sheet'].get('displayName')!r}; "
                             f"its columns are {headers}")
    column = hits[0]
    column_id = str(column.get("id"))
    kind = _kinds(source["dataInput"]).get(column_id, "Unknown")
    if column_id in _bound_ids(source["props"]):
        raise ChartSpecError(f"{where}: {label!r} is itself a From Sheets column of "
                             f"{source['sheet'].get('displayName')!r}; bind its own source sheet instead "
                             "(chained bindings are not verified)")
    if kind not in SOURCE_KINDS:
        raise ChartSpecError(f"{where}: {label!r} is a {kind} column; only model values, Number input, formula and "
                             "Forecast columns can be bound")
    problem = grain_problem(dest_props, source["props"], rollup) if grain else None
    if problem:
        raise ChartSpecError(f"{where}: {source['sheet'].get('displayName')!r}: {problem}. Other roll-ups "
                             "(blend mapping) are not supported")
    return {"sheet": source["sheet"].get("displayName"), "visualId": source["visualId"], "id": column_id,
            "label": str(column.get("label")), "kind": kind}


def assignment(source: dict, name: str, order: int) -> dict:
    """The Values pivot assignment of a From Sheets column, as the editor saves it."""
    return {
        "aggregationType": "sum",
        "bucketId": "ameasure",
        "columnName": source["label"],
        "columnType": "Column",
        "contents": None,
        "customName": name,
        "customSource": True,
        "dataRoleType": "Measure",
        "dataType": "Double",
        "distinctValueCount": None,
        "formatString": None,
        "id": source["id"],
        "isFlatHierarchy": False,
        "measureGuid": _hash(source["id"]),
        "name": name,
        "order": order,
        "sourceId": source["id"],
        "sourceType": "Visual",
        "tableName": source["sheet"],
        "visualId": source["visualId"],
    }


def native_record(column_id: str, name: str, visual_id: str) -> dict:
    """The Native record a From Sheets column gets in the destination dataInput.json."""
    return {
        "boundToFilterContext": 10,
        "columnMeta": {"data_type": "Number", "description": None, "id": column_id, "label": name,
                       "measure_type": {"Native": {"measure_role": "ACMeasure"}}, "name": name},
        "dataInputType": 6,
        "description": None,
        "measureGuid": column_id,
        "name": name,
        "visualId": visual_id,
    }


def add_from_sheet(props: dict, data_input: dict, source: dict, name: str, visual_id: str, known: set[str],
                   where: str) -> str:
    """Append the assignment and Native record; return the new column's id (its measureGuid)."""
    column_id = _hash(source["id"])
    if column_id in known:
        raise ChartSpecError(f"{where}: {source['label']!r} of {source['sheet']!r} is already bound in this grid")
    assignments = props.setdefault("properties", {}).setdefault("pivotAssignments", [])
    order = sum(1 for a in assignments if a.get("bucketId") == "ameasure")
    assignments.append(assignment(source, name, order))
    data_input.setdefault("columns", []).append(native_record(column_id, name, visual_id))
    return column_id


def blend_targets(blend: Any) -> set[str]:
    """Visual ids that a saved blend.json gives a dimension mapping (their sources may differ in grain)."""
    if not isinstance(blend, dict):
        return set()
    return {str(m.get("targetVisualId")) for m in blend.get("dimensionMappings") or [] if isinstance(m, dict)}


def source_problems(grids: list[dict], blend: Any = None) -> list[str]:
    """Offline checks of every From Sheets assignment across the definition's Planning grids."""
    problems: list[str] = []
    by_visual = {str(g["visualId"]).lower(): g for g in grids}
    mapped = {v.lower() for v in blend_targets(blend)}
    for grid in grids:
        where = repr(grid["sheet"].get("displayName"))
        for a in (grid["props"].get("properties") or {}).get("pivotAssignments") or []:
            if a.get("sourceType") != "Visual":
                continue
            label = a.get("name")
            source = by_visual.get(str(a.get("visualId")).lower())
            if source is None:
                problems.append(f"{where}: From Sheets column {label!r} points at visual {a.get('visualId')!r}, "
                                "which is not a Planning grid of this Plan")
                continue
            if source is grid:
                problems.append(f"{where}: From Sheets column {label!r} points at its own grid")
                continue
            if str(a.get("id")) != str(a.get("sourceId")):
                problems.append(f"{where}: From Sheets column {label!r} id differs from its sourceId")
            if a.get("tableName") != source["sheet"].get("displayName"):
                problems.append(f"{where}: From Sheets column {label!r} tableName {a.get('tableName')!r} is not the "
                                f"source sheet name {source['sheet'].get('displayName')!r}")
            managed = {c["id"] for c in grid_columns(source)}
            if str(a.get("sourceId")) not in managed:
                problems.append(f"{where}: From Sheets column {label!r} source column {a.get('sourceId')!r} is not a "
                                f"column of {source['sheet'].get('displayName')!r}")
            if a.get("aggregationType") != "sum" or a.get("bucketId") != "ameasure":
                problems.append(f"{where}: From Sheets column {label!r} must be a summed Values field")
            problem = None if str(grid["visualId"]).lower() in mapped else grain_problem(grid["props"], source["props"])
            if problem:
                problems.append(f"{where}: From Sheets column {label!r} comes from a grid with different rows or "
                                f"columns: {problem}; the sheet fails to load "
                                "('blend dimension mapping could not be applied')")
    return problems
