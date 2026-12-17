"""Build Planning Blends from numeric grid columns, offline.

A Blend sums one or more Planning source columns into a new column of another Planning grid.
Each source gives one rule per destination axis: match, constant, byMeasure or repeat.
match, constant, byMeasure, repeat, several sources and flipSign have rendered on a live Plan.
attribute rules and source filters are refused: the editor failed the grid on both.

`edit` replaces one Blend's sources and rules (same id, name, grid measureGuid and Values binding),
`remove` takes one Blend and its grid records out and refuses while anything else uses it, and
`verify` compares a readback's blend.json with the sent body by id. edit and remove are dry runs
until `--out` is given.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from uuid import uuid4

import plan_chart
from plan_chart import ChartSpecError
import plan_grid_columns
import plan_grid_sources
import plan_planning

BLEND_PATH = "connectedPlanning/blend.json"
METHODS = ("match", "constant", "byMeasure", "repeat")
CHECKED_METHODS = METHODS + ("attribute",)  # attribute is read in saved Blends, never authored
READ_ONLY_METHODS = ("mappingTable", None)  # tolerated in a saved Blend; never authored here
LONG_SOURCE_KINDS = ("DataInput", "Formula", "Forecast", "Native")
SOURCE_KEYS = {"sheet", "columns", "rules", "default", "flipSign", "filters"}
MAPPING_TABLE = ("mapping tables are not supported yet; set the lookup in the editor's Map Dimensions "
                 "for that column")
STATUS = ("match, constant, byMeasure, repeat, several sources and flipSign rendered on a live Plan; "
          "open every source sheet once before the destination")
FILTERS = ("source filters are not supported: the editor fails the grid (\"A filter in the blend dimension "
           "mapping is not supported\"). Leave the rows out in the source sheet instead")
ATTRIBUTE = ("attribute rules are not supported: the editor failed the grid (\"Attribute mapping matches a "
             "source value to more than one target member\") because it checks every value of the model column, "
             "blank included. Set it in the editor's Map Dimensions, or put the parent field on the source grid and "
             "use match")
CONFIRM = ("members are not checked against the model's data; show each member to the user and confirm it "
           "exists exactly as written")


def _document(by_path: dict) -> dict:
    doc = plan_chart._decode(by_path[BLEND_PATH]) if BLEND_PATH in by_path else {
        "schemaVersion": 1, "blendMeasures": [], "dimensionMappings": []
    }
    if (not isinstance(doc, dict) or doc.get("schemaVersion") != 1
            or any(not isinstance(doc.get(key), list) for key in ("blendMeasures", "dimensionMappings"))):
        raise ChartSpecError("invalid or unsupported blend document")
    for key, ident in (("blendMeasures", "blendMeasureId"), ("dimensionMappings", "targetVisualId")):
        ids = [item.get(ident) if isinstance(item, dict) else None for item in doc[key]]
        if any(not isinstance(value, str) or not value for value in ids) or len(set(ids)) != len(ids):
            raise ChartSpecError(f"missing or duplicate {ident}")
    return doc


def _rule_problems(ident: str, rules: list, definition_source: dict, grid: dict | None) -> list[str]:
    """Required fields of each saved rule; an exported null method and mapping tables are read as saved."""
    problems = []
    where = f"BlendMeasure {ident!r}"
    measures = definition_source.get("measureIds") if isinstance(definition_source.get("measureIds"), list) else []
    source_axes = set(sum(plan_grid_sources.dimensions(grid["props"]), [])) if grid else set()
    for rule in rules:
        axis, method = rule.get("targetDimensionId"), rule.get("method")
        if method not in CHECKED_METHODS and method not in READ_ONLY_METHODS:
            problems.append(f"{where}: axis {axis!r} has unknown method {method!r}")
        elif method == "constant":
            member = rule.get("member")
            if not isinstance(member, str) or not member.strip():
                problems.append(f"{where}: constant rule on {axis!r} needs a nonempty member")
        elif method == "byMeasure":
            table = rule.get("measureToMember")
            if (not isinstance(table, dict) or set(table) != set(measures)
                    or any(m is not None and (not isinstance(m, str) or not m.strip()) for m in table.values())):
                problems.append(f"{where}: byMeasure rule on {axis!r} must give a member for exactly the "
                                "source's measures")
        elif method == "attribute":
            attribute = rule.get("attribute")
            table = attribute.get("table") if isinstance(attribute, dict) else None
            column = attribute.get("column") if isinstance(attribute, dict) else None
            if (not isinstance(table, str) or not table or not isinstance(column, str)
                    or not column.startswith(table + "[")):
                problems.append(f"{where}: attribute rule on {axis!r} needs a table and a column of that table")
        elif method == "repeat" and axis in source_axes:
            problems.append(f"{where}: repeat rule on {axis!r}, but the source grid has that field; use match")
        elif method == "mappingTable" and not isinstance(rule.get("mapping"), dict):
            problems.append(f"{where}: mapping-table rule on {axis!r} has no mapping")
    return problems


def check_definition(envelope: dict) -> list[str]:
    """Check grid registrations and blend ownership, mappings and dependency cycles."""
    problems = plan_planning.check_definition(envelope)
    by_path = {p["path"]: p for p in plan_chart._parts(envelope)}
    doc = _document(by_path)
    definition = plan_chart._decode(by_path["definition.json"])
    grids = {g["visualId"]: g for g in plan_planning.planning_grids(definition, by_path)}
    targets = dict(grids)
    for sheet in definition["sheets"]:
        for visual in sheet.get("workloadItemEntityVisuals", []):
            if visual.get("isEmbedded") or visual["visualType"] != "ANALYTICS_PLUS":
                continue
            path = f"sheets/{sheet['recordGuid']}/visuals/{visual['visualId']}/properties.json"
            if path in by_path:
                targets[visual["visualId"]] = {"props": plan_chart._decode(by_path[path])}
    definitions = {d["blendMeasureId"]: d for d in doc["blendMeasures"]}
    groups = {g["targetVisualId"]: g for g in doc["dimensionMappings"]}
    dependencies = {visual: set() for visual in targets}
    for visual, grid in targets.items():
        for assignment in grid["props"]["properties"].get("pivotAssignments", []):
            if assignment.get("sourceType") == "Visual":
                source = assignment.get("visualId")
                if source in grids:
                    dependencies[visual].add(source)
            if assignment.get("sourceType") != "BlendMeasure":
                continue
            ident = assignment.get("sourceId")
            if ident != assignment.get("id") or ident not in definitions:
                problems.append(f"BlendMeasure {ident!r}: missing definition or conflicting identity")
                continue
            mappings = groups.get(visual, {}).get("mappings")
            if not isinstance(mappings, list):
                problems.append(f"BlendMeasure {ident!r}: missing target mappings")
                continue
            matched = [m for m in mappings if isinstance(m, dict)
                       and m.get("measureType") == "blend" and m.get("measureId") == ident]
            if len(matched) != 1 or matched[0].get("valid") is not True:
                problems.append(f"BlendMeasure {ident!r}: missing, duplicate or invalid target mapping")
                continue
            sources = definitions[ident].get("sources")
            mapped_sources = matched[0].get("sources")
            if (not isinstance(sources, list) or not sources or not isinstance(mapped_sources, list)
                    or any(not isinstance(s, dict) for s in sources + mapped_sources)):
                problems.append(f"BlendMeasure {ident!r}: invalid sources")
                continue
            source_ids = [s.get("sourceVisualId") for s in sources]
            mapped_ids = [s.get("sourceVisualId") for s in mapped_sources]
            if any(not isinstance(s, str) for s in source_ids + mapped_ids):
                problems.append(f"BlendMeasure {ident!r}: missing source identity")
                continue
            if (len(set(source_ids)) != len(source_ids) or set(source_ids) != set(mapped_ids)
                    or len(mapped_ids) != len(source_ids)):
                problems.append(f"BlendMeasure {ident!r}: definition and mapping sources disagree")
            axes = {a["id"] for a in grid["props"]["properties"]["pivotAssignments"]
                    if a.get("dataRoleType") == "Grouping"}
            for source in sources:
                source_id = source.get("sourceVisualId")
                if source.get("sourceType") != "planning" or source_id not in grids:
                    problems.append(f"BlendMeasure {ident!r}: unresolved Planning source")
                    continue
                dependencies[visual].add(source_id)
                known = {c["measureGuid"] for c in grids[source_id]["dataInput"]["columns"]}
                measures = source.get("measureIds")
                if (not isinstance(measures, list) or not measures
                        or any(not isinstance(m, str) or m not in known for m in measures)):
                    problems.append(f"BlendMeasure {ident!r}: unresolved source measure")
            by_source = {s.get("sourceVisualId"): s for s in sources}
            for source in mapped_sources:
                rules = source.get("dimensions")
                dims = [r.get("targetDimensionId") if isinstance(r, dict) else None
                        for r in rules] if isinstance(rules, list) else []
                if len(dims) != len(axes) or set(dims) != axes:
                    problems.append(f"BlendMeasure {ident!r}: mapping must cover every target axis once")
                    continue
                problems.extend(_rule_problems(ident, rules, by_source.get(source.get("sourceVisualId")) or {},
                                               grids.get(source.get("sourceVisualId"))))
    pending = {key: set(value) for key, value in dependencies.items()}
    while pending:
        ready = {key for key, value in pending.items() if not value}
        if not ready:
            problems.append("Planning source dependency cycle")
            break
        pending = {key: value - ready for key, value in pending.items() if key not in ready}
    return problems


def _axes(props: dict) -> list[dict]:
    """A grid's grouping fields, rows then columns: [{id, label, table}]."""
    by_id = {str(a.get("id")): a for a in (props.get("properties") or {}).get("pivotAssignments") or []
             if a.get("dataRoleType") == "Grouping"}
    return [{"id": ident, "label": str(by_id.get(ident, {}).get("customName") or by_id.get(ident, {}).get("name")
                                       or by_id.get(ident, {}).get("columnName") or ident),
             "table": str(by_id.get(ident, {}).get("tableName") or "")}
            for ident in sum(plan_grid_sources.dimensions(props), [])]


def _axis(axes: list[dict], key: str, where: str) -> dict:
    """The axis a spec key names: a field id (Table[Column]) or a field label, exactly one."""
    hits = [a for a in axes if a["id"] == key] or [a for a in axes if a["label"].strip().casefold()
                                                   == key.strip().casefold()]
    if len(hits) != 1:
        names = [a["label"] for a in axes]
        raise ChartSpecError(f"{where}: {key!r} names {len(hits)} of the fields {names}; use one field label "
                             "or its Table[Column] id")
    return hits[0]


def _members(value: object, where: str) -> list[str]:
    if (not isinstance(value, list) or not value
            or any(not isinstance(v, str) or not v.strip() for v in value)):
        raise ChartSpecError(f"{where}: give a nonempty list of exact member names")
    return list(value)


def _member(value: object, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ChartSpecError(f"{where}: give the exact member name as nonempty text")
    return value


def _source_grid(definition: dict, grids: list[dict], sheet_ref: object, where: str) -> None:
    """Refuse a source sheet that is not a Planning grid, with the reason."""
    if not isinstance(sheet_ref, str) or not sheet_ref.strip():
        raise ChartSpecError(f"{where}: 'sheet' must name the source Planning sheet")
    sheets = [s for s in definition.get("sheets", []) if sheet_ref in (s.get("displayName"), s.get("recordGuid"))]
    if len(sheets) == 1 and sheets[0].get("sheetType") != plan_planning.PLANNING_TYPE:
        raise ChartSpecError(f"{where}: {sheet_ref!r} is a {sheets[0].get('sheetType')} sheet; Blend sources must "
                             "be Planning grids (PowerTable and InfoBridge sources are not supported)")


def _rule(value: object, axis: dict, src_axes: list[dict], columns: list[dict], where: str,
          members: list[dict]) -> dict:
    """One portable dimension rule for a destination axis, validated against the source grid."""
    out = {"targetDimensionId": axis["id"]}
    if isinstance(value, dict) and len(value) == 1:
        method, arg = next(iter(value.items()))
    elif isinstance(value, str):
        method, arg = value, None
    else:
        raise ChartSpecError(f"{where}: a rule is \"match\", \"repeat\", {{\"constant\": member}}, "
                             "or {\"byMeasure\": {column: member}}")
    src_ids = {a["id"] for a in src_axes}
    if method in ("mappingTable", "mapping", "lookup"):
        raise ChartSpecError(f"{where}: {MAPPING_TABLE}")
    if method == "attribute":
        raise ChartSpecError(f"{where}: {ATTRIBUTE}")
    if method in ("match", "repeat") and arg is not None and not (isinstance(value, dict) and arg is True):
        raise ChartSpecError(f"{where}: {method} takes no value")
    if method == "match":
        if axis["id"] not in src_ids:
            raise ChartSpecError(f"{where}: match needs the same field on the source grid, which has "
                                 f"{[a['label'] for a in src_axes]}; use repeat, constant or byMeasure")
    elif method == "repeat":
        if axis["id"] in src_ids:
            raise ChartSpecError(f"{where}: repeat is for a field the source grid lacks; the source has "
                                 f"{axis['label']!r}, so use match")
    elif method == "constant":
        out["member"] = _member(arg, where + " constant")
        members.append({"field": axis["label"], "member": arg, "rule": "constant"})
    elif method == "byMeasure":
        if not isinstance(arg, dict) or not arg:
            raise ChartSpecError(f"{where}: byMeasure maps each selected source column to one member")
        mapped = {}
        for label, member in arg.items():
            hits = [c for c in columns if c["label"].strip().casefold() == str(label).strip().casefold()]
            if len(hits) != 1:
                raise ChartSpecError(f"{where}: byMeasure key {label!r} is not one of the selected columns "
                                     f"{[c['label'] for c in columns]}")
            if hits[0]["id"] in mapped:
                raise ChartSpecError(f"{where}: byMeasure names column {label!r} twice")
            mapped[hits[0]["id"]] = _member(member, f"{where} byMeasure {label!r}")
            members.append({"field": axis["label"], "member": member, "rule": "byMeasure", "column": hits[0]["label"]})
        missing = [c["label"] for c in columns if c["id"] not in mapped]
        if missing:
            raise ChartSpecError(f"{where}: byMeasure has no member for {missing}; every selected column needs one")
        out["measureToMember"] = {c["id"]: mapped[c["id"]] for c in columns}
    else:
        raise ChartSpecError(f"{where}: unknown rule {method!r}; use one of {list(METHODS)}")
    out["method"] = method
    return {k: out[k] for k in ("targetDimensionId", "method", "member", "measureToMember") if k in out}


def _long_sources(definition: dict, grids: list[dict], visual: str, props: dict, request: dict,
                  where: str, members: list[dict]) -> list[dict]:
    sources = request.get("sources")
    if not isinstance(sources, list) or not sources:
        raise ChartSpecError(f"{where}: 'sources' must list at least one source grid")
    dest_axes = _axes(props)
    built, seen = [], set()
    for number, source in enumerate(sources, 1):
        at = f"{where} source {number}"
        if not isinstance(source, dict) or not {"sheet", "columns"} <= set(source) <= SOURCE_KEYS:
            raise ChartSpecError(f"{at}: give 'sheet', 'columns' and 'rules' (optional with default match), optional 'default', 'flipSign', "
                                 "'filters'")
        _source_grid(definition, grids, source["sheet"], at)
        labels = source["columns"]
        if (not isinstance(labels, list) or not labels or any(not isinstance(c, str) or not c.strip() for c in labels)
                or len({c.strip().casefold() for c in labels}) != len(labels)):
            raise ChartSpecError(f"{at}: 'columns' must list distinct source column headers")
        columns = []
        for label in labels:
            column = plan_grid_sources.resolve_source(grids, visual, props, {"sheet": source["sheet"], "column": label},
                                                      at, grain=False)
            if column["kind"] not in LONG_SOURCE_KINDS:
                raise ChartSpecError(f"{at}: {label!r} is a {column['kind']} column; a Blend needs a numeric column")
            columns.append(column)
        grid = next(g for g in grids if g["visualId"] == columns[0]["visualId"])
        if grid["visualId"] in seen:
            raise ChartSpecError(f"{at}: {source['sheet']!r} is listed twice; put all its columns in one source")
        seen.add(grid["visualId"])
        flips = source.get("flipSign", [])
        if not isinstance(flips, list) or any(not isinstance(f, str) for f in flips):
            raise ChartSpecError(f"{at}: 'flipSign' must list selected column headers")
        flip_ids = set()
        for label in flips:
            hits = [c for c in columns if c["label"].strip().casefold() == label.strip().casefold()]
            if len(hits) != 1:
                raise ChartSpecError(f"{at}: flipSign {label!r} is not one of the selected columns")
            flip_ids.add(hits[0]["id"])
        rules, default = source.get("rules", {} if source.get("default") == "match" else None), source.get("default")
        if not isinstance(rules, dict) or default not in (None, "match"):
            raise ChartSpecError(f"{at}: 'rules' maps destination fields to rules; 'default' may only be \"match\"")
        src_axes = _axes(grid["props"])
        by_axis = {}
        for key, value in rules.items():
            axis = _axis(dest_axes, key, at + " rules")
            if axis["id"] in by_axis:
                raise ChartSpecError(f"{at}: two rules for {axis['label']!r}")
            by_axis[axis["id"]] = (axis, value)
        dimensions = []
        for axis in dest_axes:
            if axis["id"] not in by_axis and default is None:
                raise ChartSpecError(f"{at}: no rule for destination field {axis['label']!r}; give one of "
                                     f"{list(METHODS)} (or \"default\": \"match\")")
            value = by_axis[axis["id"]][1] if axis["id"] in by_axis else "match"
            dimensions.append(_rule(value, axis, src_axes, columns, f"{at} {axis['label']!r}", members))
        entry = {"visualId": grid["visualId"], "sheet": grid["sheet"].get("displayName"),
                 "measureIds": [c["id"] for c in columns],
                 "measureOptions": {c["id"]: {"flipSign": c["id"] in flip_ids} for c in columns},
                 "dimensions": dimensions, "columns": columns}
        if "filters" in source:
            raise ChartSpecError(f"{at}: {FILTERS}")
        built.append(entry)
    return built


def add_blends(envelope: dict, spec: dict, new_id=lambda: "bm_" + uuid4().hex) -> tuple[dict, dict]:
    if not isinstance(spec, dict) or set(spec) != {"sheet", "columns"}:
        raise ChartSpecError('blend spec must be {"sheet": ..., "columns": [...]}')
    requests = spec["columns"]
    if not isinstance(requests, list) or not requests:
        raise ChartSpecError("supply at least one Blend column")
    parts = {p["path"]: dict(p) for p in plan_chart._parts(envelope)}
    definition = plan_chart._decode(parts["definition.json"])
    sheet, visual, base = plan_planning._planning_grid(definition, parts, spec["sheet"])
    grids = plan_planning.planning_grids(definition, parts)
    props = plan_chart._decode(parts[base + "properties.json"])
    data = plan_chart._decode(parts[base + "dataInput.json"])
    doc = _document(parts)
    state = props["properties"]["visualState"]
    labels = {c["label"].strip().casefold() for c in plan_grid_sources.grid_columns(
        {"props": props, "dataInput": data})}
    labels.update(str(d.get("name", "")).strip().casefold() for d in doc["blendMeasures"])
    ids = {d["blendMeasureId"] for d in doc["blendMeasures"]}
    group = next((g for g in doc["dimensionMappings"] if g["targetVisualId"] == visual), None)
    if group is None:
        group = {"targetVisualId": visual, "mappings": []}
        doc["dimensionMappings"].append(group)
    if not isinstance(group.get("mappings"), list):
        raise ChartSpecError("target mappings must be an array")
    added, members, long_form = [], [], False
    for request in requests:
        if isinstance(request, dict) and set(request) == {"name", "sources"}:
            long_form = True
            name = request["name"]
            if not isinstance(name, str) or not name.strip():
                raise ChartSpecError("each Blend column needs a nonempty name")
        elif (not isinstance(request, dict) or set(request) != {"name", "sheet", "column"}
                or any(not isinstance(v, str) or not v.strip() for v in request.values())):
            raise ChartSpecError('each Blend column is {"name", "sheet", "column"} (every field matched) or '
                                 '{"name", "sources": [...]} with per-field rules')
        else:
            name = request["name"]
        if name.strip().casefold() in labels:
            raise ChartSpecError(f"column or blend name already exists: {name!r}")
        axes = sum(plan_grid_sources.dimensions(props), [])
        if not axes or len(axes) != len(set(axes)):
            raise ChartSpecError("each target dimension must occur once")
        if "sources" in request:
            sources = _long_sources(definition, grids, visual, props, request, repr(name), members)
        else:
            source = plan_grid_sources.resolve_source(grids, visual, props, request, name, rollup=False)
            if source["kind"] not in ("DataInput", "Formula"):
                raise ChartSpecError("this Blend path requires a Number input or numeric formula source")
            sources = [{"visualId": source["visualId"], "sheet": source["sheet"], "measureIds": [source["id"]],
                        "measureOptions": {source["id"]: {"flipSign": False}}, "columns": [source],
                        "dimensions": [{"targetDimensionId": axis, "method": "match"} for axis in axes]}]
        ident = new_id()
        if not isinstance(ident, str) or not ident.startswith("bm_") or ident in ids:
            raise ChartSpecError("new Blend identity is invalid or conflicts")
        ids.add(ident)
        labels.add(name.strip().casefold())
        measure = plan_planning.field_hash(ident, "sum")
        if measure in {str(c.get("measureGuid")) for c in data["columns"]}:
            raise ChartSpecError("new Blend measure identity conflicts with an existing column")
        doc["blendMeasures"].append({
            "blendMeasureId": ident, "name": name, "valueType": "number", "configVersion": 1,
            "sources": [{"sourceType": "planning", "sourceVisualId": s["visualId"],
                         "measureIds": s["measureIds"], "measureOptions": s["measureOptions"]} for s in sources],
        })
        group["mappings"].append({
            "measureId": ident, "measureType": "blend", "configVersion": 1, "valid": True,
            "sources": [{"sourceVisualId": s["visualId"], "dimensions": s["dimensions"],
                         **({"filters": s["filters"]} if "filters" in s else {})} for s in sources],
        })
        assignments = props["properties"]["pivotAssignments"]
        assignments.append({
            "aggregationType": "sum", "bucketId": "ameasure", "columnName": name,
            "columnType": "Column", "customName": name, "dataRoleType": "Measure",
            "dataType": "Double", "id": ident, "isFlatHierarchy": False, "name": name,
            "order": sum(a.get("bucketId") == "ameasure" for a in assignments),
            "sourceId": ident, "sourceType": "BlendMeasure", "tableName": "Blend Measures",
            "measureGuid": measure, "customSource": True,
        })
        existing = plan_grid_columns.grid_columns(props, data)
        data["columns"].append(plan_grid_sources.native_record(measure, name, visual))
        plan_grid_columns.register(state, measure, name, "Native", existing)
        if "sources" in request:
            added.append({"name": name, "blendId": ident, "id": measure, "sources": [
                {"sheet": s["sheet"], "sourceVisualId": s["visualId"],
                 "columns": [{"label": c["label"], "measureGuid": c["id"],
                              "flipSign": s["measureOptions"][c["id"]]["flipSign"]} for c in s["columns"]],
                 "rules": {r["targetDimensionId"]: r["method"] for r in s["dimensions"]},
                 **({"filters": len(s["filters"]["conditions"])} if "filters" in s else {})} for s in sources]})
        else:
            added.append({"name": name, "blendId": ident, "id": measure,
                          "sourceVisualId": sources[0]["visualId"], "sourceMeasureGuid": sources[0]["measureIds"][0]})
    for path, value in ((BLEND_PATH, doc), (base + "properties.json", props), (base + "dataInput.json", data)):
        parts[path] = plan_chart._encode(path, value)
    body = plan_chart.with_source({"definition": {"parts": list(parts.values())}}, envelope)
    problems = check_definition(body)
    if problems:
        raise ChartSpecError("built Blend failed its own check: " + "; ".join(problems))
    report = {"sheet": sheet["displayName"], "added": added}
    if long_form:
        report.update(members=members, confirmMembers=CONFIRM, status=STATUS)
    return body, report


# ---------------------------------------------------------------- edit, remove and verify one Blend

DRY_RUN_STOP = ("STOP: this was a dry run and nothing was saved. Show these changes and the dependents to the user "
                "and end your turn. Run again with --out and send the update only after the user replies yes to "
                "this list; the original request is not that yes")
EDITOR_RULES = ("mappingTable", "attribute")  # saved from the editor's Map Dimensions; kept as saved
EDIT_KEYS = {"sources", "sheet", "column", "rename"}


class BlendInUse(ChartSpecError):
    """A removal refused because other parts still use the Blend; `dependents` says where."""

    def __init__(self, message: str, dependents: list[dict]):
        super().__init__(message)
        self.dependents = dependents


def _context(envelope: dict) -> tuple[dict, dict, dict, list[dict]]:
    parts = {p["path"]: dict(p) for p in plan_chart._parts(envelope)}
    definition = plan_chart._decode(parts["definition.json"])
    if BLEND_PATH not in parts:
        raise ChartSpecError("this definition has no Blends (no connectedPlanning/blend.json)")
    return parts, definition, _document(parts), plan_planning.planning_grids(definition, parts)


def find_blend(doc: dict, ref: object) -> dict:
    """One saved Blend definition by its bm_ id or its exact name (case-insensitive)."""
    if not isinstance(ref, str) or not ref.strip():
        raise ChartSpecError("--id must be a Blend's bm_ id or its name")
    hits = ([d for d in doc["blendMeasures"] if d.get("blendMeasureId") == ref]
            or [d for d in doc["blendMeasures"] if str(d.get("name", "")).strip().casefold() == ref.strip().casefold()])
    if len(hits) != 1:
        saved = [f"{d.get('name')} ({d.get('blendMeasureId')})" for d in doc["blendMeasures"]]
        raise ChartSpecError(f"{ref!r} names {len(hits)} Blends; the saved Blends are {saved}")
    return hits[0]


def _blend_mappings(doc: dict, ident: str) -> list[tuple[dict, dict]]:
    """(target group, mapping) of every grid that shows the Blend."""
    return [(g, m) for g in doc["dimensionMappings"] for m in g.get("mappings") or []
            if isinstance(m, dict) and m.get("measureType") == "blend" and m.get("measureId") == ident]


def _grid_base(definition: dict, visual: str) -> str | None:
    for sheet in definition.get("sheets", []):
        for item in sheet.get("workloadItemEntityVisuals", []):
            if item.get("visualId") == visual:
                return f"sheets/{sheet['recordGuid']}/visuals/{visual}/"
    return None


def _describe(definition_entry: dict, mapping: dict | None, grids: list[dict], dest_props: dict | None) -> dict:
    """A readable summary of one Blend's sources and rules (for the dry-run diff)."""
    by_visual = {g["visualId"]: g for g in grids}
    labels = {a["id"]: a["label"] for a in _axes(dest_props)} if dest_props else {}
    mapped = {s.get("sourceVisualId"): s for s in (mapping or {}).get("sources") or [] if isinstance(s, dict)}
    sources = []
    for source in definition_entry.get("sources") or []:
        grid = by_visual.get(source.get("sourceVisualId"))
        names = {c["id"]: c["label"] for c in plan_grid_sources.grid_columns(grid)} if grid else {}
        options = source.get("measureOptions") or {}
        rules = {}
        saved = mapped.get(source.get("sourceVisualId"), {})
        for rule in saved.get("dimensions") or []:
            text = rule.get("method")
            if rule.get("method") == "constant":
                text = f"constant {rule.get('member')!r}"
            elif rule.get("method") == "byMeasure":
                text = "byMeasure " + json.dumps({names.get(k, k): v for k, v in
                                                  (rule.get("measureToMember") or {}).items()}, ensure_ascii=False)
            rules[labels.get(rule.get("targetDimensionId"), rule.get("targetDimensionId"))] = text
        entry = {"sheet": grid["sheet"].get("displayName") if grid else source.get("sourceVisualId"),
                 "columns": [names.get(m, m) for m in source.get("measureIds") or []],
                 "flipSign": [names.get(m, m) for m in source.get("measureIds") or []
                              if (options.get(m) or {}).get("flipSign")],
                 "rules": rules}
        if "filters" in saved:
            entry["filters"] = "saved source filter (the editor fails the grid on it)"
        sources.append(entry)
    return {"name": definition_entry.get("name"), "sources": sources}


def edit_blend(envelope: dict, ref: str, spec: dict) -> tuple[dict, dict]:
    """Replace one Blend's sources and rules, keeping its id, name, grid measureGuid and Values binding."""
    if not isinstance(spec, dict) or not set(spec) <= EDIT_KEYS or (
            ("sources" in spec) == bool({"sheet", "column"} & set(spec))):
        raise ChartSpecError('edit spec is {"sources": [...]} (per-field rules, as in add) or {"sheet", "column"} '
                             '(every field matched), with an optional "rename"')
    parts, definition, doc, grids = _context(envelope)
    entry = find_blend(doc, ref)
    ident = entry["blendMeasureId"]
    targets = _blend_mappings(doc, ident)
    if len(targets) != 1:
        raise ChartSpecError(f"Blend {entry.get('name')!r} is shown on {len(targets)} grids; edit changes one "
                             "grid's Blend only. Add a new Blend for the other grid instead")
    group, mapping = targets[0]
    editor = sorted({r.get("method") for s in mapping.get("sources") or [] if isinstance(s, dict)
                     for r in s.get("dimensions") or [] if isinstance(r, dict) and r.get("method") in EDITOR_RULES})
    if editor:
        raise ChartSpecError(f"Blend {entry.get('name')!r} uses {' and '.join(editor)} rules; edit keeps those "
                             "as saved. Change them in the editor's Map Dimensions, or remove this "
                             "Blend and add a new one")
    visual = group["targetVisualId"]
    base = _grid_base(definition, visual)
    if base is None or base + "properties.json" not in parts or base + "dataInput.json" not in parts:
        raise ChartSpecError(f"Blend {entry.get('name')!r}: its grid {visual} is not in this definition")
    props = plan_chart._decode(parts[base + "properties.json"])
    data = plan_chart._decode(parts[base + "dataInput.json"])
    bound = [a for a in props["properties"].get("pivotAssignments", [])
             if a.get("sourceType") == "BlendMeasure" and a.get("id") == ident]
    if len(bound) != 1:
        raise ChartSpecError(f"Blend {entry.get('name')!r}: expected one Values field on its grid, found {len(bound)}")
    before = _describe(entry, mapping, grids, props)
    members: list[dict] = []
    name = entry.get("name")
    if "sources" in spec:
        sources = _long_sources(definition, grids, visual, props, {"sources": spec["sources"]}, repr(name), members)
    else:
        source = plan_grid_sources.resolve_source(grids, visual, props, spec, repr(name), rollup=False)
        if source["kind"] not in ("DataInput", "Formula"):
            raise ChartSpecError("the all-match form needs a Number input or numeric formula source")
        axes = sum(plan_grid_sources.dimensions(props), [])
        sources = [{"visualId": source["visualId"], "measureIds": [source["id"]],
                    "measureOptions": {source["id"]: {"flipSign": False}},
                    "dimensions": [{"targetDimensionId": axis, "method": "match"} for axis in axes]}]
    entry["sources"] = [{"sourceType": "planning", "sourceVisualId": s["visualId"], "measureIds": s["measureIds"],
                         "measureOptions": s["measureOptions"]} for s in sources]
    mapping["sources"] = [{"sourceVisualId": s["visualId"], "dimensions": s["dimensions"]} for s in sources]
    for record in (entry, mapping):
        if isinstance(record.get("configVersion"), int) and not isinstance(record.get("configVersion"), bool):
            record["configVersion"] += 1
    mapping["valid"] = True
    changed = {BLEND_PATH}
    rename = spec.get("rename")
    if rename is not None:
        if not isinstance(rename, str) or not rename.strip():
            raise ChartSpecError("'rename' must be the new header as nonempty text")
        taken = {c["label"].strip().casefold() for c in plan_grid_sources.grid_columns({"props": props,
                                                                                         "dataInput": data})}
        taken |= {str(d.get("name", "")).strip().casefold() for d in doc["blendMeasures"] if d is not entry}
        if rename.strip().casefold() in taken - {str(name).strip().casefold()}:
            raise ChartSpecError(f"column or blend name already exists: {rename!r}")
        guids = {str(bound[0].get("measureGuid") or plan_planning.field_hash(ident, "sum"))}
        entry["name"] = rename
        bound[0].update(columnName=rename, name=rename, customName=rename)
        for record in data.get("columns", []):
            if str(record.get("measureGuid")) in guids:
                record["name"] = rename
                meta = record.get("columnMeta")
                if isinstance(meta, dict):
                    meta.update(label=rename, name=rename)
        for managed in props["properties"].get("visualState", {}).get("manage_measures") or []:
            if str(managed.get("id")) in guids:
                managed["label"] = rename
        parts[base + "properties.json"] = plan_chart._encode(base + "properties.json", props)
        parts[base + "dataInput.json"] = plan_chart._encode(base + "dataInput.json", data)
        changed |= {base + "properties.json", base + "dataInput.json"}
    parts[BLEND_PATH] = plan_chart._encode(BLEND_PATH, doc)
    body = plan_chart.with_source({"definition": {"parts": list(parts.values())}}, envelope)
    problems = check_definition(body)
    if problems:
        raise ChartSpecError("edited Blend failed its own check: " + "; ".join(problems))
    after = _describe(entry, mapping, plan_planning.planning_grids(definition, {**parts}), props)
    report = {"blendId": ident, "sheet": next((g["sheet"].get("displayName") for g in grids
                                               if g["visualId"] == visual), visual),
              "before": before, "after": after, "changedParts": sorted(changed), "dependents": _uses(envelope, ident),
              "status": "edit keeps the Blend id; configVersion goes up by one (not yet checked on a live Plan)"}
    if members:
        report.update(members=members, confirmMembers=CONFIRM)
    return body, report


def _walk(value: object, pointer: tuple = ()):
    """(pointer, key-or-text) of every dict key and string in a JSON value."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield pointer + (key,), key
            yield from _walk(item, pointer + (key,))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _walk(item, pointer + (index,))
    elif isinstance(value, str):
        yield pointer, value


def _hits(parts: dict, tokens: set[str]) -> dict[str, list[tuple]]:
    found: dict[str, list[tuple]] = {}
    for path, part in parts.items():
        try:
            value = plan_chart._decode(part)
        except (ValueError, KeyError, TypeError):
            continue
        for pointer, text in _walk(value):
            if any(token in text for token in tokens):
                found.setdefault(path, []).append(pointer)
    return found


def _place(definition: dict, path: str) -> tuple[str, str]:
    """(sheet name, visual type) of a visual part path."""
    bits = path.split("/")
    if len(bits) >= 4 and bits[0] == "sheets":
        for sheet in definition.get("sheets", []):
            if sheet.get("recordGuid") == bits[1]:
                kind = next((v.get("visualType") for v in sheet.get("workloadItemEntityVisuals", [])
                             if v.get("visualId") == bits[3]), "visual")
                return str(sheet.get("displayName")), str(kind)
    return "", ""


def _dependents(parts: dict, definition: dict, tokens: set[str]) -> list[dict]:
    """Where anything still names the Blend or its grid column, grouped per part and area."""
    out, seen = [], set()
    doc = plan_chart._decode(parts[BLEND_PATH]) if BLEND_PATH in parts else {}
    for path, pointers in _hits(parts, tokens).items():
        value = plan_chart._decode(parts[path])
        sheet, kind = _place(definition, path)
        for pointer in pointers:
            if path == BLEND_PATH and pointer[:1] == ("blendMeasures",):
                what = f"Blend {doc['blendMeasures'][pointer[1]].get('name')!r} uses it as a source"
            elif path == BLEND_PATH and pointer[:1] == ("dimensionMappings",) and len(pointer) > 3:
                found = doc["dimensionMappings"][pointer[1]]["mappings"][pointer[3]]
                what = f"a {found.get('measureType')} mapping ({found.get('measureId')}) uses it"
            elif path.endswith("dataInput.json") and pointer[:1] == ("columns",) and len(pointer) > 1:
                record = value["columns"][pointer[1]]
                label = (record.get("columnMeta") or {}).get("label") or record.get("name")
                what = f"column {label!r} on {sheet!r} (a formula or rule) uses it"
            elif kind == "PLANNING":
                area = ".".join(str(k) for k in pointer[:3] if not isinstance(k, int))
                what = f"the {sheet!r} grid still names it in {area}"
            else:
                what = f"a {kind or 'part'} on {sheet!r} uses it" if sheet else f"{path} uses it"
            if (path, what) not in seen:
                seen.add((path, what))
                out.append({"part": path, "use": what})
    return out


def _uses(envelope: dict, ident: str) -> list[dict]:
    """What would stop a removal of the Blend: everything outside its own grid records that uses it."""
    try:
        remove_blend(envelope, ident)
    except BlendInUse as exc:
        return exc.dependents
    return []


def _drop_keys(container: object, keys: set[str]) -> None:
    if isinstance(container, dict):
        for key in keys & set(container):
            del container[key]


def _compact(items: list, removed: list[int]) -> None:
    """Close the gaps the removed entries left in an `order` sequence."""
    for item in items:
        if isinstance(item, dict) and isinstance(item.get("order"), int):
            item["order"] -= sum(1 for gone in removed if gone < item["order"])


def remove_blend(envelope: dict, ref: str) -> tuple[dict, dict]:
    """Remove one Blend: its definition, its mappings and its Values field and grid records on every grid."""
    parts, definition, doc, grids = _context(envelope)
    entry = find_blend(doc, ref)
    ident, name = entry["blendMeasureId"], entry.get("name")
    targets = {g["targetVisualId"] for g, _ in _blend_mappings(doc, ident)}
    for grid in grids:
        if any(a.get("sourceType") == "BlendMeasure" and a.get("id") == ident
               for a in grid["props"].get("properties", {}).get("pivotAssignments", [])):
            targets.add(grid["visualId"])
    tokens, grids_changed, changed = {ident, plan_planning.field_hash(ident, "sum")}, [], {BLEND_PATH}
    for visual in sorted(targets):
        base = _grid_base(definition, visual)
        if base is None or base + "properties.json" not in parts:
            continue
        props = plan_chart._decode(parts[base + "properties.json"])
        assignments = props["properties"].get("pivotAssignments", [])
        mine = [a for a in assignments if a.get("sourceType") == "BlendMeasure" and a.get("id") == ident]
        guids = {str(a.get("measureGuid")) for a in mine if a.get("measureGuid")} | {plan_planning.field_hash(ident, "sum")}
        tokens |= guids
        gone = [a["order"] for a in mine if isinstance(a.get("order"), int)]
        props["properties"]["pivotAssignments"] = [a for a in assignments if a not in mine]
        _compact([a for a in props["properties"]["pivotAssignments"] if a.get("bucketId") == "ameasure"], gone)
        state = props["properties"].get("visualState") or {}
        managed = state.get("manage_measures")
        if isinstance(managed, list):
            gone = [m["order"] for m in managed if str(m.get("id")) in guids and isinstance(m.get("order"), int)]
            state["manage_measures"] = [m for m in managed if str(m.get("id")) not in guids]
            _compact(state["manage_measures"], gone)
        for config in (state.get("aggregation_config") or {}).values():
            _drop_keys(config, guids)
        _drop_keys((state.get("formatConfig") or {}).get("measure"), guids)
        parts[base + "properties.json"] = plan_chart._encode(base + "properties.json", props)
        changed.add(base + "properties.json")
        if base + "dataInput.json" in parts:
            data = plan_chart._decode(parts[base + "dataInput.json"])
            data["columns"] = [c for c in data.get("columns", []) if str(c.get("measureGuid")) not in guids]
            parts[base + "dataInput.json"] = plan_chart._encode(base + "dataInput.json", data)
            changed.add(base + "dataInput.json")
        grids_changed.append(next((g["sheet"].get("displayName") for g in grids if g["visualId"] == visual), visual))
    doc["blendMeasures"] = [d for d in doc["blendMeasures"] if d is not entry]
    emptied = []
    for group in doc["dimensionMappings"]:
        kept = [m for m in group.get("mappings") or []
                if not (isinstance(m, dict) and m.get("measureType") == "blend" and m.get("measureId") == ident)]
        if len(kept) != len(group.get("mappings") or []):
            group["mappings"] = kept
            if not kept:
                emptied.append(group)
    # Drop only the groups this removal emptied; another grid's group that was already empty stays as saved.
    doc["dimensionMappings"] = [g for g in doc["dimensionMappings"] if not any(g is e for e in emptied)]
    parts[BLEND_PATH] = plan_chart._encode(BLEND_PATH, doc)
    dependents = _dependents(parts, definition, tokens)
    if dependents:
        raise BlendInUse(f"Blend {name!r} is still used; nothing was built. Remove or repoint these first", dependents)
    body = plan_chart.with_source({"definition": {"parts": list(parts.values())}}, envelope)
    problems = check_definition(body)
    if problems:
        raise ChartSpecError("the Plan without this Blend failed its check: " + "; ".join(problems))
    report = {"removed": {"name": name, "blendId": ident}, "grids": grids_changed, "changedParts": sorted(changed),
              "dependents": [], "remainingBlends": [d.get("name") for d in doc["blendMeasures"]]}
    if not doc["blendMeasures"]:
        report["note"] = ("this was the last Blend: blend.json is sent with empty lists, which clears the Plan's "
                          "Blends; From Sheets mappings in it are kept")
    return body, report


def _sorted_doc(doc: dict) -> tuple[dict, dict, dict]:
    definitions = {d.get("blendMeasureId"): d for d in doc.get("blendMeasures") or [] if isinstance(d, dict)}
    mappings = {}
    for group in doc.get("dimensionMappings") or []:
        for mapping in group.get("mappings") or []:
            if isinstance(mapping, dict):
                mappings[(group.get("targetVisualId"), mapping.get("measureType"), mapping.get("measureId"))] = mapping
    extra = {k: v for k, v in doc.items() if k not in ("blendMeasures", "dimensionMappings")}
    return definitions, mappings, extra


def _without_version(record: dict) -> dict:
    return {k: v for k, v in record.items() if k != "configVersion"}


def verify_blends(readback: dict, body: dict) -> dict:
    """Compare the readback's blend.json with the body's by id (list order ignored), then run check."""
    docs = []
    for envelope in (body, readback):
        by_path = {p["path"]: p for p in plan_chart._parts(envelope)}
        docs.append(_document(by_path))
    (sent, sent_maps, sent_extra), (saved, saved_maps, saved_extra) = (_sorted_doc(d) for d in docs)
    blends = []
    for ident in sorted(set(sent) | set(saved)):
        name = (sent.get(ident) or saved.get(ident) or {}).get("name")
        keys = sorted(k for k in set(sent_maps) | set(saved_maps) if k[1] == "blend" and k[2] == ident)
        if ident not in saved or ident not in sent:
            blends.append({"blendId": ident, "name": name, "result": "missing" if ident not in saved else "extra"})
            continue
        differences, offsets = [], set()
        for record_sent, record_saved, what in [(sent[ident], saved[ident], "definition")] + [
                (sent_maps.get(k), saved_maps.get(k), f"mapping on {k[0]}") for k in keys]:
            if record_sent is None or record_saved is None:
                differences.append(f"{what} {'missing' if record_saved is None else 'extra'}")
                continue
            if _without_version(record_sent) != _without_version(record_saved):
                differences.append(f"{what} differs")
            a, b = record_sent.get("configVersion"), record_saved.get("configVersion")
            if isinstance(a, int) and isinstance(b, int):
                offsets.add(b - a)
            elif a != b:
                differences.append(f"{what} configVersion {a!r} -> {b!r}")
        if len(offsets) > 1 or any(o < 0 for o in offsets):
            differences.append(f"configVersion changed unevenly {sorted(offsets)}")
        item = {"blendId": ident, "name": name, "result": "different" if differences else "equal"}
        if differences:
            item["differences"] = differences
        elif offsets - {0}:
            item["note"] = f"configVersion raised by {max(offsets)} by the service"
        blends.append(item)
    planning_keys = sorted(k for k in set(sent_maps) | set(saved_maps) if k[1] != "blend")
    others = [{"mapping": f"{k[1]} {k[2]} on {k[0]}",
               "result": "equal" if sent_maps.get(k) == saved_maps.get(k) else "different"} for k in planning_keys]
    problems = check_definition(readback)
    equal = (all(b["result"] == "equal" for b in blends) and all(o["result"] == "equal" for o in others)
             and sent_extra == saved_extra)
    report = {"verified": equal and not problems, "blends": blends, "otherMappings": others, "problems": problems}
    if sent_extra != saved_extra:
        report["topLevel"] = "the readback's other blend.json keys differ from the body's"
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add", help="append Blend columns (shorthand all-match, or per-field rules)")
    add.add_argument("--definition", required=True)
    add.add_argument("--spec", required=True)
    add.add_argument("--out", required=True)
    edit = sub.add_parser("edit", help="replace one Blend's sources and rules (dry run without --out)")
    edit.add_argument("--definition", required=True)
    edit.add_argument("--id", required=True, help="the Blend's bm_ id or name")
    edit.add_argument("--spec", required=True)
    edit.add_argument("--out", help="where to write the Update Definition body (leave out for a dry run)")
    remove = sub.add_parser("remove", help="remove one Blend and its grid records (dry run without --out)")
    remove.add_argument("--definition", required=True)
    remove.add_argument("--id", required=True, help="the Blend's bm_ id or name")
    remove.add_argument("--out", help="where to write the Update Definition body (leave out for a dry run)")
    verify = sub.add_parser("verify", help="compare a readback's Blends with the sent body by id, then check")
    verify.add_argument("--definition", required=True, help="the Get Definition readback")
    verify.add_argument("--body", required=True, help="the Update Definition body that was sent")
    check = sub.add_parser("check", help="validate grid and Blend dependencies offline")
    check.add_argument("--definition", required=True)
    args = parser.parse_args(argv)
    try:
        envelope = json.loads(Path(args.definition).read_text(encoding="utf-8"))
        if args.command == "check":
            problems = check_definition(envelope)
            for problem in problems:
                print(f"problem: {problem}")
            print(f"{len(problems)} problem(s)" if problems else "ok: grids and Blend references are consistent")
            return 1 if problems else 0
        if args.command == "verify":
            report = verify_blends(envelope, json.loads(Path(args.body).read_text(encoding="utf-8")))
            print(json.dumps(report, indent=1, ensure_ascii=False))
            return 0 if report["verified"] else 1
        if args.command == "add":
            spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
            body, report = add_blends(envelope, spec)
            Path(args.out).write_text(json.dumps(body), encoding="utf-8")
            print(json.dumps({"out": args.out, **report}, indent=1))
            return 0
        if args.command == "edit":
            body, report = edit_blend(envelope, args.id, json.loads(Path(args.spec).read_text(encoding="utf-8")))
        else:
            body, report = remove_blend(envelope, args.id)
        if args.out:
            Path(args.out).write_text(json.dumps(body), encoding="utf-8")
        result = {"out": args.out, "dryRun": not args.out, **report}
        if not args.out:
            result["next"] = DRY_RUN_STOP
        print(json.dumps(result, indent=1, ensure_ascii=False))
        return 0
    except BlendInUse as exc:
        print(json.dumps({"refused": str(exc), "dependents": exc.dependents}, indent=1, ensure_ascii=False))
        return 2
    except (ChartSpecError, OSError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
