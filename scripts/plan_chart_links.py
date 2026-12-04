"""Source-aware numeric Planning bindings for new Intelligence column charts."""

from __future__ import annotations

import copy


def field_filter(assignment: dict, groupings: list[dict], new_id) -> dict:
    measure = assignment["dataRoleType"] == "Measure"
    numeric = assignment["dataType"] in ("Int64", "Double", "Decimal")
    key = assignment["id"]
    config = {
        "name": assignment.get("customName") or assignment["name"],
        "hide": False, "isExpanded": False, "locked": False, "singleSelect": False,
        "selectAll": True, "measureSearch": True, "filterMode": "advanced" if numeric else "basic",
        "visualType": "NUMERIC" if numeric else "FACET",
        "filterOperator": "between" if numeric else "is",
        "sort": [{"id": key, "columnId": key, "columnName": assignment["columnName"], "direction": "ASC"}],
        "sheetDataItemAggregationType": assignment.get("aggregationType") or "sum",
        "toolBarTrigger": False, "paneWidth": 200,
        "topN": {"rankMode": "TOP", "rankValue": 5, "rankType": "value", "rankMeasure": "",
                 "displayOthers": True, "otherLabel": "Others", "rankMeasureLabel": ""},
    }
    if assignment.get("columnType") == "Hierarchy Level":
        # As the editor saved a hierarchy Year (December 2026): sort typed, basic "is" filter.
        config["sort"][0]["columnType"] = "Hierarchy Level"
        config.update(filterMode="basic", filterOperator="is")
    if numeric:
        config.update(scale="none", enableNumericToFacet=False, slider=False, regex="",
                      alphaNumericValues={"minValue": None, "maxValue": None, "equalValue": None})
    return {
        "id": new_id(), "pivotAssignments": copy.deepcopy((groupings if measure else []) + [assignment]),
        "isDefault": True, "isDefaultMeasure": measure,
        "isDaxMeasure": assignment["sourceType"] == "PowerBI" and assignment["columnType"] == "Measure",
        "bucketId": "AC" if measure else assignment["bucketId"],
        "configuration": config, "filter": [], "position": "RIGHT", "filterLevel": "visual",
    }


def prepare(envelope: dict, chart_type: str, fields: list, catalog: dict, types: dict):
    import plan_chart as chart
    import plan_planning as planning
    import plan_grid_sources as sources
    import plan_blend

    if chart_type != "COLUMN_VERTICAL" or catalog is None:
        raise chart.ChartSpecError("Planning chart values currently require COLUMN_VERTICAL and --fields")
    by_path = {p["path"]: p for p in chart._parts(envelope)}
    definition = chart._decode(by_path["definition.json"])
    grids = planning.planning_grids(definition, by_path)
    doc = plan_blend._document(by_path)
    resolved, bindings, blend_ids = [], {}, []
    for index, field in enumerate(fields):
        if not isinstance(field, dict) or not ({"sheet", "blend"} & field.keys()):
            normal, _ = chart.resolve_fields(chart_type, [field], catalog, types)
            resolved.extend(normal)
            continue
        is_blend = "blend" in field
        required = {"blend", "bucket"} if is_blend else {"sheet", "column", "bucket"}
        if (set(field) - (required | {"label"}) or not required <= field.keys()
                or field["bucket"] != "AC"):
            raise chart.ChartSpecError("linked value needs sheet/column or blend, bucket AC, optional label")
        if is_blend:
            matches = [d for d in doc["blendMeasures"] if field["blend"] in (d["blendMeasureId"], d.get("name"))]
            if len(matches) != 1:
                raise chart.ChartSpecError("resolve exactly one saved Blend by name or ID")
            blend = matches[0]
            if (blend.get("valueType") != "number" or not isinstance(blend.get("sources"), list)
                    or len(blend["sources"]) != 1 or blend["sources"][0].get("sourceType") != "planning"):
                raise chart.ChartSpecError("this chart path requires a single-source numeric Planning Blend")
            ident, label = blend["blendMeasureId"], blend["name"]
            binding = {"id": ident, "sourceId": ident, "sourceType": "BlendMeasure", "tableName": "Blend Measures"}
            blend_ids.append(ident)
        else:
            owners = [g for g in grids if field["sheet"] in (g["sheet"]["displayName"], g["sheet"]["recordGuid"])]
            if len(owners) != 1:
                raise chart.ChartSpecError("resolve exactly one source Planning sheet")
            owner = owners[0]
            matches = [c for c in sources.grid_columns(owner) if c["label"] == field["column"]]
            if len(matches) != 1:
                raise chart.ChartSpecError("resolve exactly one source Planning column")
            record = next(c for c in owner["dataInput"]["columns"] if c["measureGuid"] == matches[0]["id"])
            kind = sources._kinds(owner["dataInput"])[record["measureGuid"]]
            if kind not in ("DataInput", "Formula"):
                raise chart.ChartSpecError("chart source must be a Number input or numeric formula, not a Native companion")
            ident, label = record["measureGuid"], record["name"]
            binding = {"id": ident, "sourceId": ident, "sourceType": "Visual",
                       "visualId": owner["visualId"], "tableName": owner["sheet"]["displayName"]}
        resolved.append({"table": binding["tableName"], "column": label, "bucket": field["bucket"],
                         "dataType": "Double", "aggregation": "sum", "formatString": "#,0.00",
                         "label": field.get("label", label)})
        bindings[index] = {**binding, "columnName": label}
    assignments = chart.build_assignments(chart_type, resolved, types)
    axes = [a["id"] for a in assignments if a["dataRoleType"] == "Grouping"]
    for index, binding in bindings.items():
        a = assignments[index]
        a.update(binding)
        a["measureGuid"] = planning.field_hash(a["id"], "sum")
        if binding["sourceType"] == "Visual":
            owner = next(g for g in grids if g["visualId"] == binding["visualId"])
            if axes != sum(sources.dimensions(owner["props"]), []):
                raise chart.ChartSpecError("linked chart grouping fields must match source rows then columns")
    for ident in blend_ids:
        blend = next(d for d in doc["blendMeasures"] if d["blendMeasureId"] == ident)
        for source in blend["sources"]:
            owner = next((g for g in grids if g["visualId"] == source["sourceVisualId"]), None)
            if owner is None or axes != sum(sources.dimensions(owner["props"]), []):
                raise chart.ChartSpecError("Blend chart grouping fields must match every source's rows then columns")
            kinds = sources._kinds(owner["dataInput"])
            if (not source.get("measureIds") or any(kinds.get(mid) not in ("DataInput", "Formula")
                                                   for mid in source["measureIds"])):
                raise chart.ChartSpecError("Blend chart source measures must resolve to numeric inputs/formulas")
    return assignments, blend_ids


def map_blends(document: dict, blend_ids: list[str], visual: str, assignments: list[dict]) -> None:
    axes = [a["id"] for a in assignments if a["dataRoleType"] == "Grouping"]
    mappings = []
    for ident in set(blend_ids):
        definition = next(d for d in document["blendMeasures"] if d["blendMeasureId"] == ident)
        mappings.append({
            "measureId": ident, "measureType": "blend", "configVersion": 1, "valid": True,
            "sources": [{"sourceVisualId": s["sourceVisualId"], "dimensions": [
                {"targetDimensionId": axis, "method": "match"} for axis in axes]}
                for s in definition["sources"]],
        })
    document["dimensionMappings"].append({"targetVisualId": visual, "mappings": mappings})


def filter_problems(props: dict) -> list[str]:
    fields = props.get("pivotAssignments", [])
    groups = [a for a in fields if a.get("dataRoleType") == "Grouping"]
    keys = ("id", "sourceId", "sourceType", "visualId", "queryId", "bucketId",
            "columnType", "dataRoleType", "aggregationType")

    def identity(a):
        return tuple(a.get(key) for key in keys)

    problems = []
    for field in fields:
        measure = field.get("dataRoleType") == "Measure"
        matches = []
        for reg in props.get("superFilterAssignments", []):
            assigned = reg.get("pivotAssignments", [])
            leaves = [a for a in assigned if a.get("dataRoleType") == "Measure"] if measure else assigned
            if (reg.get("isDefault") is True and reg.get("isDefaultMeasure") is measure
                    and len(leaves) == 1 and identity(leaves[0]) == identity(field)):
                matches.append(reg)
        expected = (groups if measure else []) + [field]
        if (len(matches) != 1
                or [identity(a) for a in matches[0]["pivotAssignments"]] != [identity(a) for a in expected]
                or matches[0].get("configuration", {}).get("hide") is not False
                or matches[0].get("filterLevel") != "visual"):
            problems.append(f"chart filter binding/grain missing or inconsistent for {field.get('id')!r}")
    return problems
