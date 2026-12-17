"""Filter cards for Intelligence charts, numeric Planning bindings for new column charts, Context-slicer checks.

Every chart and KPI card gets one visible filter card per field (`superFilterAssignments`), matched on
source, query, bucket, role and aggregation, never on the name. A grid's storage Context is never copied to a
chart (a hidden Context filter on a chart did not scope it in the editor), and a Super Filter on a Context
field of a grid shown on the sheet is refused.
"""

from __future__ import annotations

import base64
import copy
import json
from typing import Any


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
    import plan_chart as chart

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


# ---------------------------------------------------------------- filter cards on every chart (F26)

CARD_IDENTITY = ("id", "sourceId", "sourceType", "visualId", "queryId", "bucketId",
                 "columnType", "dataRoleType", "aggregationType")


def identity(a: dict) -> tuple:
    """What makes two assignments the same field: source, query, bucket, role and aggregation, never the name."""
    return tuple(a.get(key) for key in CARD_IDENTITY)


def model_chart(props: dict) -> bool:
    """A chart or KPI card (visualType 50) with fields; tables, trees, slicers and text are other visuals."""
    return props.get("visualType") == 50 and bool(props.get("chartType")) and bool(props.get("pivotAssignments"))


def _generated(card: Any) -> bool:
    return isinstance(card, dict) and card.get("isDefault") is True and not card.get("isContextDimension")


def _leaf(card: dict) -> dict | None:
    """The field a generated card is for: its one measure (a measure card) or its one field."""
    assigned = [a for a in card.get("pivotAssignments") or [] if isinstance(a, dict)]
    leaves = [a for a in assigned if a.get("dataRoleType") == "Measure"] if card.get("isDefaultMeasure") else assigned
    return leaves[0] if len(leaves) == 1 else None


def _label(a: dict) -> str:
    return str(a.get("customName") or a.get("name") or a.get("columnName") or a.get("id"))


def reconcile_cards(props: dict, new_id) -> dict:
    """Give every chart field one visible card and drop stale generated ones (in place).

    A field keeps its matching card (its id, settings and any saved selection); the card's own copy of the
    field and of the chart's groupings is refreshed. A generated card whose field left the chart is dropped
    when it holds no selection, and kept (reported) when it does. Context and hand-made cards are kept.
    """
    fields = [a for a in props.get("pivotAssignments") or [] if isinstance(a, dict)]
    groupings = [a for a in fields if a.get("dataRoleType") == "Grouping"]
    cards = props.get("superFilterAssignments")
    if cards is not None and not isinstance(cards, list):
        raise ValueError("the chart's saved superFilterAssignments is not a list; it is not changed")
    cards = list(cards or [])
    report = {"added": [], "updated": [], "shown": [], "dropped": [], "keptWithSelection": []}
    used: set[int] = set()
    for field in fields:
        measure = field.get("dataRoleType") == "Measure"
        hits = [i for i, c in enumerate(cards) if i not in used and _generated(c)
                and bool(c.get("isDefaultMeasure")) is measure and _leaf(c) is not None
                and identity(_leaf(c)) == identity(field)]
        if not hits:
            cards.append(field_filter(field, groupings, new_id))
            used.add(len(cards) - 1)
            report["added"].append(_label(field))
            continue
        keep = next((i for i in hits if cards[i].get("filter")), hits[0])
        used.add(keep)
        card = cards[keep] = copy.deepcopy(cards[keep])
        expected = copy.deepcopy((groupings if measure else []) + [field])
        if [identity(a) for a in card.get("pivotAssignments") or []] != [identity(a) for a in expected]:
            report["updated"].append(_label(field))
        card["pivotAssignments"] = expected
        # filter_problems needs the generated-card flags as saved booleans; an older save can lack
        # isDefaultMeasure on a field card, which matched here but never converged there.
        card["isDefault"], card["isDefaultMeasure"] = True, measure
        configuration = card.setdefault("configuration", {})
        if configuration.get("hide") is not False:
            configuration["hide"] = False
            report["shown"].append(_label(field))
        card["filterLevel"] = "visual"
    kept = []
    for i, card in enumerate(cards):
        if i in used or not _generated(card):
            kept.append(card)
        elif card.get("filter"):
            kept.append(card)
            report["keptWithSelection"].append(_label(_leaf(card) or {}))
        else:
            report["dropped"].append(_label(_leaf(card) or {}))
    props["superFilterAssignments"] = kept
    return report


def chart_parts(definition: dict, by_path: dict, sheet_ref: str | None = None):
    """(sheet, visual id, path, document) of every model chart and KPI card on the Intelligence sheets."""
    sheets = [s for s in definition.get("sheets") or [] if s.get("sheetType") == "REPORTING"]
    if sheet_ref is not None:
        sheets = [s for s in sheets if sheet_ref in (s.get("displayName"), s.get("recordGuid"))]
        if len(sheets) != 1:
            raise ValueError(f"sheet {sheet_ref!r} is not exactly one Intelligence sheet")
    for sheet in sheets:
        for entry in sheet.get("workloadItemEntityVisuals") or []:
            if entry.get("isEmbedded"):
                continue
            path = f"sheets/{sheet['recordGuid']}/visuals/{entry.get('visualId')}/properties.json"
            if path not in by_path:
                continue
            doc = json.loads(base64.b64decode(by_path[path]["payload"]).decode("utf-8"))
            if model_chart(doc.get("properties") or {}):
                yield sheet, entry["visualId"], path, doc


# ---------------------------------------------------------------- Context fields on a dashboard

CONTEXT_SCOPE_REFUSAL = ("a chart or KPI card scoped to the embedded grid's storage Context is not supported: a "
                         "probe Plan with the Context saved as a hidden chart filter still showed all members in the "
                         "editor. Build that card in the editor, or say the card shows every member")


def context_slicer_problems(definition: dict, by_path: dict, sheet: dict, fields: set[str]) -> list[str]:
    """Super Filters on a sheet that filter, or hold a saved selection on, a Context field of a grid shown there.
    A Context is set on the grid, never as an ordinary slicer; these are changed in the editor, not here."""
    out = []
    for entry in sheet.get("workloadItemEntityVisuals") or []:
        path = f"sheets/{sheet['recordGuid']}/visuals/{entry.get('visualId')}/properties.json"
        if entry.get("isEmbedded") or path not in by_path:
            continue
        props = json.loads(base64.b64decode(by_path[path]["payload"]).decode("utf-8")).get("properties") or {}
        if props.get("visualType") != 60:
            continue
        used = {str(a.get("id")) for a in props.get("pivotAssignments") or [] if isinstance(a, dict)}
        used |= {str(dto["columnIds"][0]) for dto in (props.get("visualState") or {}).get("slicerFilterAssignments") or []
                 if isinstance(dto, dict) and isinstance(dto.get("columnIds"), list) and dto["columnIds"]}
        for field in sorted(used & fields):
            out.append(f"Super Filter {entry.get('visualId')} on {sheet.get('displayName')!r} filters {field}, the "
                       "storage Context of the grid shown there; a Context is set on the grid, not as a slicer "
                       "(change the slicer in the editor)")
    return out
