#!/usr/bin/env python3
"""Prepare native saved-definition edits offline; plan_chart owns all transport."""

from __future__ import annotations

import argparse
import copy
import json
import math
from pathlib import Path
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
import plan_chart
import plan_definition
import plan_embed
import plan_sheet

VISUAL_TYPES = {10, 15, 50, 60, 201, 202, 203, 206, 207}
VISUAL_KEYS = {"position", "dimension", "dimensionConfig", "layerProperties",
               "visualStyles", "visualState", "shapeType", "mobileProperties"}
SHEET_KEYS = {"pageLevelFilterAssignments", "entityLevelVariables",
              "excludedFilterContextAssignments", "filterContextUserConfig"}
PLAN_KEYS = {"theme", "workloadModeConfig", "workloadLevelFilterAssignments",
             "workloadLevelVariables", "workloadLevelQueryFilterAssignments"}
SHAPES = set("CIRCLE RECTANGLE ROUNDED_RECTANGLE TRIANGLE RIGHTANGLEDTRIANGLE LINE ARROW PENTAGON HEXAGON HEART CHEVRONARROW OCTAGON PARALLELOGRAM PENTAGONARROW PILL SPEECHBUBBLE TRAPEZOID".split())


class EditorError(ValueError):
    """The requested edit lacks a safe, saved-definition representation."""


def require(condition, message):
    if not condition:
        raise EditorError(message)


def _native(value):
    if isinstance(value, dict):
        require(not ({"aiState", "$delete", "toBeApplied", "schemaRequest"} & value.keys()),
                "runtime commands and aiState are not saved-definition properties")
        for item in value.values():
            _native(item)
    elif isinstance(value, list):
        for item in value:
            _native(item)
    elif type(value) is float:
        require(math.isfinite(value), "numbers must be finite")


def merge_saved(current, patch, path="properties"):
    """Only patch evidenced native keys; arrays are explicit complete replacements."""
    _native(patch)
    if isinstance(patch, dict):
        require(isinstance(current, dict) and bool(patch), f"{path} needs an existing object and nonempty patch")
        out = copy.deepcopy(current)
        for key, value in patch.items():
            require(key in current, f"{path}.{key} is absent; supply a saved native template, not runtime defaults")
            out[key] = merge_saved(current[key], value, f"{path}.{key}")
        return out
    if isinstance(patch, list):
        require(isinstance(current, list), f"{path} must retain its saved type")
    elif type(current) in (int, float):
        require(type(patch) in (int, float), f"{path} must be numeric, not boolean")
    else:
        require(type(patch) is type(current), f"{path} must retain its saved type")
    return copy.deepcopy(patch)


def _resolve_visual(visuals, ref):
    require(isinstance(ref, str) and bool(ref), "visual must be an exact ID or layer name")
    if ref in visuals:
        return ref
    matches = [ident for ident, props in visuals.items()
               if props.get("layerProperties", {}).get("layerProperties", {}).get("name") == ref]
    require(len(matches) == 1, f"visual {ref!r} matched {len(matches)} visuals; use its ID")
    return matches[0]


def _layers(props):
    layer = props.get("layerProperties", {}).get("layerProperties")
    require(isinstance(layer, dict) and isinstance(layer.get("groupIds"), list),
            "visual has no saved layerProperties.layerProperties.groupIds")
    return layer


def _visual_patch(patch):
    require(isinstance(patch, dict) and not set(patch) - VISUAL_KEYS, "unsupported visual properties")
    state = patch.get("visualState", {})
    require(isinstance(state, dict) and not ({"visualType", "chartType"} & state.keys()),
            "a native edit cannot change the visual discriminator")
    layers = patch.get("layerProperties", {})
    require(isinstance(layers, dict) and not set(layers) - {"order", "layerProperties"}, "unsupported layer properties")
    inner = layers.get("layerProperties", {})
    require(isinstance(inner, dict) and not set(inner) - {"name", "isHidden", "groupIds"},
            "layer edits cannot delete or replace visual identity")
    if "shapeType" in patch:
        require(isinstance(patch["shapeType"], str) and patch["shapeType"] in SHAPES, "unknown shapeType")


def _merge_visual_properties(current: dict, patch: dict) -> dict:
    if current.get("visualType") == plan_chart.SLICER_VISUAL_TYPE and "visualState" in patch:
        try:
            state = plan_chart.merge_slicer_state(current.get("visualState", {}), patch["visualState"], current)
        except plan_chart.ChartSpecError as error:
            raise EditorError(str(error)) from error
        current = {**current, "visualState": state}
        patch = {key: value for key, value in patch.items() if key != "visualState"}
    return merge_saved(current, patch) if patch else current


def _layout(props, canvas):
    pos, dim = props.get("position"), props.get("dimension")
    require(isinstance(pos, dict) and isinstance(dim, dict), "saved visual position/dimension is missing")
    values = [pos.get("x"), pos.get("y"), dim.get("width"), dim.get("height")]
    require(all(type(v) in (int, float) and math.isfinite(v) for v in values),
            "visual position and dimension must be finite numbers")
    x, y, w, h = values
    unit = canvas.get("elementScalingUnit")
    require(unit in {"percentage", "pixel"}, "saved canvas coordinate unit is missing or unsupported")
    width, height = (1, 1) if unit == "percentage" else (canvas.get("width"), canvas.get("height"))
    require(all(type(v) in (int, float) and v > 0 for v in (width, height)), "invalid saved canvas dimensions")
    require(x >= 0 and y >= 0 and w > 0 and h > 0 and x + w <= width + 1e-9 and y + h <= height + 1e-9,
            "visual must stay within the saved canvas using its existing coordinate unit")


def _validate_groups(visuals, group_map):
    boxes = {ident for ident, props in visuals.items() if props.get("visualType") == 206}
    known = set(group_map) | boxes
    parents = {}
    for ident, props in visuals.items():
        ids = _layers(props)["groupIds"]
        require(all(isinstance(g, str) and g in known for g in ids), "groupIds contains an unknown group or box")
        require(len(ids) == len(set(ids)) and ident not in ids, "group ancestry contains a cycle")
        for index, group in enumerate(ids):
            prefix = tuple(ids[:index])
            require(group not in parents or parents[group] == prefix, "group members have conflicting ancestry")
            parents[group] = prefix
    for box in boxes:
        if box in parents:
            require(tuple(_layers(visuals[box])["groupIds"]) == parents[box], "box ancestry disagrees with its children")


def _catalog(envelope, catalog):
    require(isinstance(catalog, dict), "a bound-model --fields catalog is required for binding/filter edits")
    require(catalog.get("model", {}).get("id") == plan_chart.model_reference(envelope)["id"],
            "--fields catalog belongs to a different model")
    return {f"{f['table']}[{f['name']}]" for f in catalog.get("fields", [])}


def _remap(value, mapping):
    if isinstance(value, dict):
        return {mapping.get(key, key): _remap(item, mapping) for key, item in value.items()}
    if isinstance(value, list):
        return [_remap(item, mapping) for item in value]
    return mapping.get(value, value) if isinstance(value, str) else value


def _bindings(props, fields, envelope, catalog):
    _catalog(envelope, catalog)
    visual_type = props.get("visualType")
    _, types = plan_chart.load_assets()
    if visual_type == 50:
        kind = props.get("chartType")
        require(kind in types["types"], "saved chart type has no supported field contract")
    else:
        contracts = {
            15: ("TABLE", plan_chart.TABLE_SPEC),
            10: ("MATRIX", {"requiresCategory": False, "buckets": [
                {"fieldId": "rows", "type": "category"}, {"fieldId": "columns", "type": "category"},
                {"fieldId": "ameasure", "type": "measure"}]}),
            60: ("SUPER_FILTER", plan_chart.SLICER_SPEC),
        }
        require(visual_type in contracts, "this visual does not take model fields")
        kind, contract = contracts[visual_type]
        types = {**types, "types": {**types["types"], kind: contract}}
    resolved, _ = plan_chart.resolve_fields(kind, fields, catalog, types)
    assignments = plan_chart.build_assignments(kind, resolved, types)
    old = props.get("pivotAssignments")
    if visual_type == plan_chart.SLICER_VISUAL_TYPE:
        try:
            return plan_chart.rebind_slicer_fields(props, assignments)
        except plan_chart.ChartSpecError as error:
            raise EditorError(str(error)) from error
    require(isinstance(old, list) and len(old) == len(assignments),
            "native template rebinding must retain the saved field count; use the chart builder for new chart layouts")
    require([a.get("bucketId") for a in old] == [a["bucketId"] for a in assignments],
            "native template rebinding must retain field bucket order")
    mapping = {}
    for before, after in zip(old, assignments):
        for source, target in ((before.get("id"), after["id"]),
                               (plan_chart.measure_key(before), plan_chart.measure_key(after))):
            require(source not in mapping or mapping[source] == target, "one source field cannot map to conflicting replacements")
            if source:
                mapping[source] = target
    result = _remap(props, mapping)
    result["pivotAssignments"] = assignments
    return result


def _references(value, known):
    if isinstance(value, dict):
        if "columnIds" in value and "tableNames" in value and "columnNames" in value:
            tables, columns, ids = value["tableNames"], value["columnNames"], value["columnIds"]
            require(all(isinstance(items, list) for items in (tables, columns, ids))
                    and len(tables) == len(columns) == len(ids), "filter column metadata lengths disagree")
            require(all(f"{table}[{column}]" == ident for table, column, ident in zip(tables, columns, ids)),
                    "filter column identity and metadata disagree")
        for key, item in value.items():
            if key in {"columnIds", "rankByColumnId"}:
                ids = item if isinstance(item, list) else [item]
                require(all(isinstance(i, str) and i in known for i in ids), "filter references an unknown model field")
            _references(item, known)
    elif isinstance(value, list):
        for item in value:
            _references(item, known)


def _arrays(current, patch, path, known):
    require(isinstance(current, list), f"saved {path} is not a list")
    if "FilterAssignments" in path or path == "superFilterAssignments":
        require(isinstance(patch, list), f"{path} must be a complete native assignment list")
        old = {a.get("id", a.get("groupId")): a for a in current if isinstance(a, dict)}
        seen = set()
        for item in patch:
            require(isinstance(item, dict), "filter assignments must be objects")
            ident = item.get("id", item.get("groupId"))
            require(isinstance(ident, str) and ident in old and ident not in seen,
                    "new filters need a saved native template; existing filter IDs must be unique")
            seen.add(ident)
            require(set(old[ident]) <= set(item), "retain every saved filter field in a replacement list")
            merge_saved(old[ident], item, path)
            if item.get("isDeleted"):
                require(item.get("filter") == [], "deactivation must clear executable filters, not only isDeleted")
                config = item.get("configuration", {})
                require(not config.get("selectedPreset") and not config.get("lastAppliedSelectedPreset"),
                        "deactivation must clear date presets")
        _references(patch, known)
    elif "Variables" in path:
        require(isinstance(patch, list), f"{path} must be a complete native variable list")
        old = {a.get("id"): a for a in current if isinstance(a, dict)}
        seen = set()
        for item in patch:
            require(isinstance(item, dict), "variables must be objects")
            ident = item.get("id")
            require(isinstance(ident, str) and ident in old and ident not in seen,
                    "new variables need a saved native template; existing variable IDs must be unique")
            seen.add(ident)
            require(set(old[ident]) <= set(item), "retain every saved variable field in a replacement list")
            require(all(item.get(k) == old[ident].get(k) for k in ("type", "scope")),
                    "variable type and scope cannot be changed through native list edits")
            merge_saved(old[ident], item, path)


def _expand_entries(current, entries, new_id):
    require(isinstance(current, list) and isinstance(entries, list), "native assignments/variables must be lists")
    by_id = {item.get("id", item.get("groupId")): item for item in current if isinstance(item, dict)}
    result, created = [], []
    for entry in entries:
        if isinstance(entry, dict) and "template" in entry:
            require(set(entry) == {"template", "properties"}, "array creation needs exactly template and properties")
            template = entry["template"]
            require(isinstance(template, str) and template in by_id, "unknown saved filter/variable template ID")
            props = entry["properties"]
            require(isinstance(props, dict) and not ({"id", "groupId", "children", "type", "scope"} & props.keys()),
                    "template identity and advanced-filter child identities cannot be copied")
            original = by_id[template]
            require("children" not in original, "advanced-filter groups require independently saved child identities")
            value = merge_saved(original, props)
            ident = new_id()
            require(plan_chart.GUID.fullmatch(ident) and ident not in by_id, "invalid generated native entry ID")
            value["id" if "id" in original else "groupId"] = ident
            value = _remap(value, {template: ident})
            by_id[ident] = value
            result.append(value)
            created.append(value)
        else:
            result.append(copy.deepcopy(entry))
    return current + created, result


def edit(envelope, spec, catalog=None, new_id=lambda: str(uuid.uuid4())):
    require(isinstance(spec, dict) and bool(spec), "spec must be a nonempty object")
    allowed = {"sheet", "groups", "visuals", "add", "remove", "sheetProperties", "planProperties", "sheets", "sheetOrder"}
    require(not set(spec) - allowed and bool(set(spec) - {"sheet"}), "unknown or missing edit operations")
    _native(spec)
    decoded = plan_definition.decode_parts(envelope)
    root = decoded["definition.json"]
    out = copy.deepcopy(envelope)
    changed = {}
    report = {"groups": [], "added": [], "edited": [], "removed": [], "persisted": False}
    if "sheets" in spec or "sheetOrder" in spec:
        sheets = root.get("sheets")
        require(isinstance(sheets, list) and bool(sheets), "saved sheet list is missing")
        seen_sheets = set()
        if "sheets" in spec:
            require(isinstance(spec["sheets"], list) and bool(spec["sheets"]), "sheets must be a nonempty edit list")
        for request in spec.get("sheets", []):
            require(isinstance(request, dict) and set(request) == {"id", "isHidden"}, "sheet edit needs exactly id and isHidden")
            matches = [s for s in sheets if request["id"] in (s.get("recordGuid"), s.get("displayName"))]
            require(len(matches) == 1, "sheet name/ID is missing or ambiguous")
            selected = matches[0]
            require(selected["recordGuid"] not in seen_sheets, "duplicate sheet edit")
            seen_sheets.add(selected["recordGuid"])
            require("isHidden" in selected and type(request["isHidden"]) is bool, "sheet visibility needs an existing boolean")
            # Probed Nov 2026: the service keeps a hidden sheet hidden when isHidden false is sent.
            require(not (selected["isHidden"] is True and request["isHidden"] is False),
                    "a hidden sheet can be shown again only in the Plan editor; the API keeps it hidden")
            selected["isHidden"] = request["isHidden"]
        require(any(s.get("isHidden") is not True for s in sheets), "cannot hide every sheet")
        if "sheetOrder" in spec:
            order = spec["sheetOrder"]
            require(isinstance(order, list) and all(isinstance(s, str) for s in order), "sheetOrder must list every exact sheet ID")
            by_id = {s["recordGuid"]: s for s in sheets}
            require(len(order) == len(set(order)) and set(order) == set(by_id), "sheetOrder must retain every saved sheet exactly once")
            before = plan_embed.owner_positions(sheets)
            root["sheets"] = [by_id[ident] for ident in order]
            # An embedded grid's placement names its Planning sheet by position (originEntityId); keep it valid.
            require(plan_embed.owner_positions(root["sheets"]) == before,
                    "this order moves a Planning sheet whose grid is embedded on an Intelligence sheet; its placement "
                    "names that sheet by position, so keep the Planning sheet where it is")
        changed["definition.json"] = root
    if "planProperties" in spec:
        patch = copy.deepcopy(spec["planProperties"])
        require(isinstance(patch, dict) and bool(patch) and not set(patch) - PLAN_KEYS, "unsupported Plan properties")
        require("planProperties.json" in decoded, "saved planProperties.json is missing")
        doc = copy.deepcopy(decoded["planProperties.json"])
        current = doc.get("properties")
        require(isinstance(current, dict), "saved Plan properties is not an object")
        for key, value in patch.items():
            require(key in current, f"saved Plan property {key} is missing")
            if "FilterAssignments" in key or "Variables" in key:
                known = _catalog(envelope, catalog) if "FilterAssignments" in key else set()
                base, patch[key] = _expand_entries(current[key], value, new_id)
                _arrays(base, patch[key], key, known)
        doc["properties"] = merge_saved(current, patch)
        changed["planProperties.json"] = doc
    sheet_ops = set(spec) - {"sheet", "planProperties", "sheets", "sheetOrder"}
    if sheet_ops:
        require(isinstance(spec.get("sheet"), str), "sheet operations require an exact sheet name or ID")
        sheet = plan_chart._find_sheet(root, spec["sheet"])
        sid = sheet["recordGuid"]
        sheet_path = f"sheets/{sid}/sheet.json"
        require(sheet_path in decoded, "saved sheet.json is missing; no defaults are invented")
        sheet_doc = copy.deepcopy(decoded[sheet_path])
        require(str(sheet_doc.get("$schema", "")).lower() == plan_sheet.SCHEMA.lower(), "unrecognized saved sheet schema")
        sheet_props = sheet_doc.get("properties")
        require(isinstance(sheet_props, dict) and "aiState" not in sheet_props, "saved sheet properties are missing or pending")
        registry = sheet.get("workloadItemEntityVisuals", [])
        visuals, docs = {}, {}
        for entry in registry:
            ident = entry["visualId"]
            path = f"sheets/{sid}/visuals/{ident}/properties.json"
            if path not in decoded:
                # An editor-made Intelligence sheet can also register a Planning grid whose
                # parts live under its own Planning sheet. Keep that entry as saved; never edit it.
                elsewhere = any(key.endswith(f"/visuals/{ident}/properties.json") for key in decoded)
                require(entry.get("visualType") == "PLANNING" and elsewhere,
                        f"visual {ident} has no saved properties")
                continue
            doc = copy.deepcopy(decoded[path])
            props = doc.get("properties")
            require(isinstance(props, dict) and "aiState" not in props.get("visualState", {}),
                    "visual needs native saved properties, not an AI projection")
            require(str(doc.get("$schema", "")).lower() == plan_chart.PROPERTIES_SCHEMA.lower(),
                    "unrecognized saved visual schema; do not convert it to a runtime payload")
            visuals[ident], docs[ident] = props, doc
        original_visuals = copy.deepcopy(visuals)
        group_map = sheet_props.get("visualGroupMap")
        require(isinstance(group_map, dict), "saved visualGroupMap is missing")
        if "sheetProperties" in spec:
            patch = copy.deepcopy(spec["sheetProperties"])
            require(isinstance(patch, dict) and bool(patch) and not set(patch) - SHEET_KEYS, "unsupported sheetProperties")
            for key, value in patch.items():
                require(key in sheet_props, f"saved {key} is missing")
                known = _catalog(envelope, catalog) if "FilterAssignments" in key else set()
                if "FilterAssignments" in key or "Variables" in key:
                    base, patch[key] = _expand_entries(sheet_props[key], value, new_id)
                    _arrays(base, patch[key], key, known)
            sheet_doc["properties"] = sheet_props = merge_saved(sheet_props, patch)
            group_map = sheet_props["visualGroupMap"]
            changed[sheet_path] = sheet_doc
        for operation in ("groups", "visuals", "add", "remove"):
            if operation in spec:
                require(isinstance(spec[operation], list) and bool(spec[operation]), f"{operation} must be a nonempty list")
        for request in spec.get("groups", []):
            require(isinstance(request, dict) and not set(request) - {"id", "name", "members"}, "invalid group operation")
            members = request.get("members")
            require(isinstance(members, list) and bool(members), "a group needs an explicit nonempty member list")
            member_ids = [_resolve_visual(visuals, ref) for ref in members]
            require(len(member_ids) == len(set(member_ids)), "group members must be unique")
            ident = request.get("id")
            if ident is None:
                name = request.get("name")
                require(isinstance(name, str) and bool(name.strip()), "new groups require a name")
                require(not any(g.get("name") == name for g in group_map.values()), "group name already exists; use its ID")
                ident = new_id()
                require(plan_chart.GUID.fullmatch(ident) and ident not in group_map and ident not in visuals,
                        "generated group ID collides or is not a UUID")
                group_map[ident] = {"name": name, "isHidden": False, "isExpanded": True}
            else:
                require(isinstance(ident, str) and ident in group_map, "unknown existing group ID")
                require("name" not in request, "rename existing groups with plan_sheet.py edit")
            chains = [_layers(visuals[v])["groupIds"] for v in member_ids]
            parents = [chain[:chain.index(ident)] if ident in chain else chain for chain in chains]
            require(all(p == parents[0] for p in parents), "group members must share the same parent ancestry")
            parent = parents[0]
            for visual_id, props in visuals.items():
                chain = _layers(props)["groupIds"]
                if ident in chain:
                    require(chain[-1] == ident, "nested group membership needs explicit visual groupIds edits")
                    chain.remove(ident)
                if visual_id in member_ids:
                    _layers(props)["groupIds"] = parent + [ident]
            changed[sheet_path] = sheet_doc
            report["groups"].append({"id": ident, "name": group_map[ident]["name"], "members": member_ids})
        seen = set()
        for request in spec.get("visuals", []):
            require(isinstance(request, dict) and not set(request) - {"id", "properties", "fields", "filters", "slicerMode"}, "invalid visual edit")
            ident = _resolve_visual(visuals, request.get("id"))
            require(ident not in seen, "duplicate visual edit")
            seen.add(ident)
            props, patch = visuals[ident], request.get("properties", {})
            require(props.get("visualType") in VISUAL_TYPES, "unsupported visual type")
            require(isinstance(patch, dict) and not set(patch) - VISUAL_KEYS and (bool(patch) or bool({"fields", "filters", "slicerMode"} & request.keys())), "unsupported visual properties")
            _visual_patch(patch)
            if "fields" in request:
                props = _bindings(props, request["fields"], envelope, catalog)
            if "slicerMode" in request:
                try:
                    props = plan_chart.configure_slicer_mode(props, request["slicerMode"])
                except plan_chart.ChartSpecError as error:
                    raise EditorError(str(error)) from error
            if "filters" in request:
                require(props.get("visualType") in {10, 15, 50, 60}, "this visual does not support data filters")
                current = props.get("superFilterAssignments")
                base, assignments = _expand_entries(current, request["filters"], new_id)
                _arrays(base, assignments, "superFilterAssignments", _catalog(envelope, catalog))
                props = {**props, "superFilterAssignments": assignments}
            visuals[ident] = docs[ident]["properties"] = _merge_visual_properties(props, patch)
            if "slicerMode" in request:
                require(plan_chart.slicer_mode(visuals[ident]) == request["slicerMode"],
                        "native settings conflict with the requested slicerMode")
            if set(patch) & {"position", "dimension"}:
                _layout(visuals[ident], sheet_props.get("canvasStyle", {}).get("dimension", {}))
            report["edited"].append(ident)
        for request in spec.get("add", []):
            require(isinstance(request, dict) and not set(request) - {"template", "name", "properties", "fields", "slicerMode"}, "invalid template addition")
            template = _resolve_visual(original_visuals, request.get("template"))
            props = copy.deepcopy(original_visuals[template])
            require(props.get("visualType") in VISUAL_TYPES, "unsupported template visual type")
            require(not docs[template].get("eventTriggers"), "templates with event triggers cannot be cloned")
            prefix = f"sheets/{sid}/visuals/{template}/"
            require(not any(p.startswith(prefix) and p[len(prefix):] not in {"properties.json", "writeback.json"} for p in decoded),
                    "template has dependent parts; cannot safely clone this visual")
            writeback = decoded.get(prefix + "writeback.json", {})
            # The editor writes `destinations: []` on every new visual; an empty list configures nothing.
            configured = {key: value for key, value in writeback.items()
                          if key not in {"$schema", "version"} and not (key == "destinations" and value == [])}
            require(not configured, "templates with configured destination settings cannot be cloned")
            require(props.get("visualType") in {15, 50} or bool(props.get("visualState")), "template has no native visual state")
            name, patch = request.get("name"), request.get("properties", {})
            require(isinstance(name, str) and bool(name.strip()), "new visual needs a layer name")
            require(isinstance(patch, dict) and {"position", "dimension"} <= set(patch) <= VISUAL_KEYS,
                    "new visual needs explicit position/dimension and only editable native properties")
            _visual_patch(patch)
            if "fields" in request:
                props = _bindings(props, request["fields"], envelope, catalog)
            if "slicerMode" in request:
                try:
                    props = plan_chart.configure_slicer_mode(props, request["slicerMode"])
                except plan_chart.ChartSpecError as error:
                    raise EditorError(str(error)) from error
            props = _merge_visual_properties(props, patch)
            if "slicerMode" in request:
                require(plan_chart.slicer_mode(props) == request["slicerMode"],
                        "native settings conflict with the requested slicerMode")
            _layout(props, sheet_props.get("canvasStyle", {}).get("dimension", {}))
            _layers(props).update({"name": name, "groupIds": []})
            props["layerProperties"]["order"] = max((v.get("layerProperties", {}).get("order", 0) for v in visuals.values()), default=0) + 1
            ident = new_id()
            require(plan_chart.GUID.fullmatch(ident) and ident not in visuals and ident not in group_map, "invalid generated visual ID")
            doc = copy.deepcopy(docs[template])
            props = _remap(props, {template: ident})
            doc["properties"] = props
            visuals[ident], docs[ident] = props, doc
            if prefix + "writeback.json" in decoded:
                changed[f"sheets/{sid}/visuals/{ident}/writeback.json"] = copy.deepcopy(writeback)
            registration = copy.deepcopy(next(v for v in registry if v["visualId"] == template))
            registration["visualId"] = ident
            registry.append(registration)
            changed["definition.json"] = root
            report["added"].append({"id": ident, "template": template, "name": name})
        removed = set()
        for ref in spec.get("remove", []):
            ident = _resolve_visual(visuals, ref)
            require(ident not in seen and ident not in removed, "visual cannot be edited and removed or removed twice")
            require(not any(ident in _layers(p)["groupIds"] for p in visuals.values()), "cannot delete a box with children")
            require(not any(ident in str(value) for key, value in sheet_props.items() if key != "canvasStyle"),
                    "visual has sheet metadata references; remove those references explicitly first")
            require(not any(ident in json.dumps(p) for key, p in decoded.items() if key != "definition.json" and not key.startswith(f"sheets/{sid}/visuals/{ident}/")),
                    "visual is referenced by other saved configuration")
            removed.add(ident)
            del visuals[ident]
            registry[:] = [v for v in registry if v["visualId"] != ident]
            changed["definition.json"] = root
            report["removed"].append(ident)
        _validate_groups(visuals, group_map)
        # Nothing new or moved may sit under an embedded Planning grid: the grid would hide it.
        embed_boxes = plan_embed.boxes(sheet_doc, plan_embed.owner_names(root))
        for ident, props in visuals.items():
            if ident in original_visuals and (props.get("position"), props.get("dimension")) == (
                    original_visuals[ident].get("position"), original_visuals[ident].get("dimension")):
                continue
            pos, dim = props.get("position") or {}, props.get("dimension") or {}
            mine = {"x": pos.get("x", 0), "y": pos.get("y", 0), "w": dim.get("width", 0), "h": dim.get("height", 0)}
            hit = next((b for b in embed_boxes if plan_embed.overlaps(mine, b)), None)
            require(hit is None, f"visual {_layers(props).get('name') or ident!r} would overlap the {hit['name'] if hit else ''}; "
                                 "choose a position clear of it or move the grid with plan_chart.py edit")
        for ident, props in visuals.items():
            if ident not in original_visuals or props != original_visuals[ident]:
                docs[ident]["properties"] = props
                changed[f"sheets/{sid}/visuals/{ident}/properties.json"] = docs[ident]
        if removed:
            prefixes = tuple(f"sheets/{sid}/visuals/{ident}/" for ident in removed)
            out["definition"]["parts"] = [p for p in out["definition"]["parts"] if not p["path"].startswith(prefixes)]
    require(bool(changed), "edit produced no changes")
    for path, doc in changed.items():
        part = next((p for p in out["definition"]["parts"] if p["path"] == path), None)
        if part is None:
            out["definition"]["parts"].append(plan_chart._encode(path, doc))
        else:
            part["payload"] = plan_chart._encode(path, doc)["payload"]
    plan_definition.decode_parts(out)
    return out, report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--definition", type=Path, required=True)
    parser.add_argument("--spec", type=Path, required=True)
    parser.add_argument("--fields", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        load = lambda path: plan_definition.load_json(path.read_text(encoding="utf-8"))
        body, report = edit(load(args.definition), load(args.spec), load(args.fields) if args.fields else None)
        args.out.write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"out": str(args.out), **report}))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
