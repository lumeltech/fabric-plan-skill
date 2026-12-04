"""Build matched-grain Planning blends from numeric input/formula columns, offline."""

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
            for source in mapped_sources:
                rules = source.get("dimensions")
                dims = [r.get("targetDimensionId") if isinstance(r, dict) else None
                        for r in rules] if isinstance(rules, list) else []
                if len(dims) != len(axes) or set(dims) != axes:
                    problems.append(f"BlendMeasure {ident!r}: mapping must cover every target axis once")
    pending = {key: set(value) for key, value in dependencies.items()}
    while pending:
        ready = {key for key, value in pending.items() if not value}
        if not ready:
            problems.append("Planning source dependency cycle")
            break
        pending = {key: value - ready for key, value in pending.items() if key not in ready}
    return problems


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
    added = []
    for request in requests:
        if (not isinstance(request, dict) or set(request) != {"name", "sheet", "column"}
                or any(not isinstance(v, str) or not v.strip() for v in request.values())):
            raise ChartSpecError("each Blend column needs nonempty name, source sheet and column only")
        name = request["name"]
        if name.strip().casefold() in labels:
            raise ChartSpecError(f"column or blend name already exists: {name!r}")
        source = plan_grid_sources.resolve_source(grids, visual, props, request, name, rollup=False)
        if source["kind"] not in ("DataInput", "Formula"):
            raise ChartSpecError("this Blend path requires a Number input or numeric formula source")
        ident = new_id()
        if not isinstance(ident, str) or not ident.startswith("bm_") or ident in ids:
            raise ChartSpecError("new Blend identity is invalid or conflicts")
        ids.add(ident)
        labels.add(name.strip().casefold())
        measure = plan_planning.field_hash(ident, "sum")
        if measure in {str(c.get("measureGuid")) for c in data["columns"]}:
            raise ChartSpecError("new Blend measure identity conflicts with an existing column")
        axes = sum(plan_grid_sources.dimensions(props), [])
        if not axes or len(axes) != len(set(axes)):
            raise ChartSpecError("each target dimension must occur once")
        doc["blendMeasures"].append({
            "blendMeasureId": ident, "name": name, "valueType": "number", "configVersion": 1,
            "sources": [{"sourceType": "planning", "sourceVisualId": source["visualId"],
                         "measureIds": [source["id"]], "measureOptions": {source["id"]: {"flipSign": False}}}],
        })
        group["mappings"].append({
            "measureId": ident, "measureType": "blend", "configVersion": 1, "valid": True,
            "sources": [{"sourceVisualId": source["visualId"], "dimensions": [
                {"targetDimensionId": axis, "method": "match"} for axis in axes]}],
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
        added.append({"name": name, "blendId": ident, "id": measure,
                      "sourceVisualId": source["visualId"], "sourceMeasureGuid": source["id"]})
    for path, value in ((BLEND_PATH, doc), (base + "properties.json", props), (base + "dataInput.json", data)):
        parts[path] = plan_chart._encode(path, value)
    body = plan_chart.with_source({"definition": {"parts": list(parts.values())}}, envelope)
    problems = check_definition(body)
    if problems:
        raise ChartSpecError("built Blend failed its own check: " + "; ".join(problems))
    return body, {"sheet": sheet["displayName"], "added": added}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add", help="append matched-grain Blend input/formula bindings")
    add.add_argument("--definition", required=True)
    add.add_argument("--spec", required=True)
    add.add_argument("--out", required=True)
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
        spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
        body, report = add_blends(envelope, spec)
        Path(args.out).write_text(json.dumps(body), encoding="utf-8")
        print(json.dumps({"out": args.out, **report}, indent=1))
        return 0
    except (ChartSpecError, OSError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
