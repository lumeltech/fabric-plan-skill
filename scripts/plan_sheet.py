#!/usr/bin/env python3
"""Add empty sheets, edit existing saved sheet properties, hide Planning sheets shown on a dashboard
(hide-owners), and check a readback; reuse plan_chart.py for all transport.

    plan_sheet.py add --definition getdef.json --spec sheets.json --out body.json
        sheets.json: {"sheets": [{"type": "planning", "name": "Forecast"}, {"type": "intelligence"}]}
"""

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

SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/plan/definition/Sheets/Sheet/1.0.0/schema.json"
SIZE = {"width": int, "height": int}
CORNERS = {"isEnabled": bool, "isCustomCornerRadius": bool, "radiusTopLeft": int,
           "radiusTopRight": int, "radiusBottomLeft": int, "radiusBottomRight": int}
CANVAS = {
    "dimension": {"type": str, **SIZE, "elementScalingUnit": str},
    "background": {"type": str, "value": str, "isEnabled": bool, "fillMode": str,
                   "opacity": float, "color": str, "imageUrl": str},
    "wallpaper": {"value": {"type": str, "color": str, "imageUrl": str},
                  "isEnabled": bool, "opacity": float, "fillMode": str},
    "border": {"color": str, "side": str, "width": int, "isEnabled": bool},
    "shadow": {"blur": int, "color": str, "isEnabled": bool, "placement": str,
               "side": str, "width": int, "opacity": float, "distance": int, "angle": int},
    "cornerRadius": CORNERS,
    "isLocked": bool,
    "gridLineSettings": {"showGridLines": bool, "snapToGrid": bool, "gridRows": (int, type(None)),
                         "gridColumns": (int, type(None)), "gridLayoutType": str},
    "showVisualGuide": bool, "showSmartGuide": bool, "verticalAlign": str,
    "scrollToZoom": bool, "isAutoLayoutDisabled": bool,
    "mobileCanvas": {"editModeDimension": SIZE, "runtimeDimension": SIZE},
}
BOUNDS = {"isEnabled": bool, "min": float, "max": float}
GROUP = {
    "name": str, "isHidden": bool, "isExpanded": bool,
    "dimensionConfig": {"dimensionType": {"widthType": str, "heightType": str},
                        "fillProportion": float, "widthMinMax": BOUNDS, "heightMinMax": BOUNDS},
    "rotation": {"isEnabled": bool, "transform": float, "center": {"x": float, "y": float}},
}
PROPERTIES = {
    "canvasStyle": CANVAS,
    "filterPanePosition": str,
    "controlPanePosition": str,
    "topPositionFilterExpandConfig": {"isFilterPaneCollapsed": bool, "expandedHeight": int},
    "commentary": {"notes": {"settings": {"enable": bool, "hideAllNotes": bool},
                              "enableMarkerMode": bool},
                   "annotation": {"settings": {"hideAllAnnotations": bool}}},
}
ENUMS = {
    "filterPanePosition": {"LEFT", "RIGHT", "TOP"},
    "controlPanePosition": {"left", "right", "left-closed", "right-closed"},
    "canvasStyle.dimension.type": set((
        "CUSTOM NATIVE RESPONSIVE SLIDE_2K SLIDE_4K DEFAULT_16_9 SLIDE_16_9 SLIDE_4_3 "
        "A4 A5 A6 DESKTOP TV TABLET TOOLTIP PHONE WATCH_45_MM").split()),
    "canvasStyle.dimension.elementScalingUnit": {"pixel", "percentage"},
    "canvasStyle.background.type": {"color", "image"},
    "canvasStyle.wallpaper.value.type": {"color", "image"},
    "canvasStyle.background.fillMode": {"cover", "contain", "repeat", "auto"},
    "canvasStyle.wallpaper.fillMode": {"cover", "contain", "repeat", "auto"},
    "canvasStyle.border.side": {"all", "left", "top", "right", "bottom"},
    "canvasStyle.shadow.placement": {"inner", "outer"},
    "canvasStyle.shadow.side": set("center left right top bottom bottomRight topRight bottomLeft topLeft none custom".split()),
    "canvasStyle.gridLineSettings.gridLayoutType": {"auto", "custom"},
    "canvasStyle.verticalAlign": {"top", "center"},
}


class SheetSpecError(ValueError):
    """The sheet-property edit or readback cannot be used safely."""


def _merge(current, patch, shape, path=""):
    if isinstance(shape, dict):
        if not isinstance(current, dict) or not isinstance(patch, dict) or not patch:
            raise SheetSpecError(f"{path or 'properties'} needs an existing object and a non-empty patch")
        result = copy.deepcopy(current)
        for key, value in patch.items():
            child = f"{path}.{key}" if path else key
            if key not in shape:
                raise SheetSpecError(f"{child} is not an editable property")
            if key not in current:
                raise SheetSpecError(f"{child} is absent in the saved sheet; no defaults are invented")
            result[key] = _merge(current[key], value, shape[key], child)
        return result
    allowed = (int, float) if shape is float else shape if isinstance(shape, tuple) else (shape,)
    if type(patch) not in allowed:
        raise SheetSpecError(f"{path} has the wrong value type")
    if type(patch) is float and not math.isfinite(patch):
        raise SheetSpecError(f"{path} must be finite")
    if path in ENUMS and patch not in ENUMS[path]:
        raise SheetSpecError(f"{path} must be one of {sorted(ENUMS[path])}")
    if path.endswith((".widthType", ".heightType")) and patch not in {"fixed", "fill"}:
        raise SheetSpecError(f"{path} must be fixed or fill")
    if path.endswith(".opacity") and not 0 <= patch <= (100 if path == "canvasStyle.shadow.opacity" else 1):
        raise SheetSpecError(f"{path} is outside its opacity range")
    positive = path.endswith((".gridRows", ".gridColumns")) or path in {
        "canvasStyle.dimension.width", "canvasStyle.dimension.height"}
    if positive and patch is not None and patch <= 0:
        raise SheetSpecError(f"{path} must be positive")
    if path.endswith((".expandedHeight", ".min", ".max", ".fillProportion")) and patch < 0:
        raise SheetSpecError(f"{path} cannot be negative")
    return copy.deepcopy(patch)


def edit(envelope, spec):
    if not isinstance(spec, dict) or set(spec) != {"sheet", "properties"}:
        raise SheetSpecError("spec must contain exactly sheet and properties")
    if not isinstance(spec["sheet"], str) or not spec["sheet"]:
        raise SheetSpecError("sheet must be an exact name or ID")
    patch = spec["properties"]
    if not isinstance(patch, dict) or not patch:
        raise SheetSpecError("properties must be a non-empty object")
    decoded = plan_definition.decode_parts(envelope)
    sheets = decoded["definition.json"].get("sheets")
    if not isinstance(sheets, list) or not all(isinstance(s, dict) for s in sheets):
        raise SheetSpecError("definition.json has no valid sheet list")
    matches = [s for s in sheets if spec["sheet"] in (s.get("recordGuid"), s.get("displayName"))]
    if len(matches) != 1:
        raise SheetSpecError(f"sheet {spec['sheet']!r} matched {len(matches)} sheets; use its exact ID")
    sheet = matches[0]
    sheet_id = sheet.get("recordGuid")
    if not isinstance(sheet_id, str) or not plan_chart.GUID.fullmatch(sheet_id):
        raise SheetSpecError("selected sheet has no valid recordGuid")
    path = f"sheets/{sheet_id}/sheet.json"
    if path not in decoded:
        raise SheetSpecError(f"{path} is missing; cannot edit or synthesize saved sheet properties")
    document = copy.deepcopy(decoded[path])
    if str(document.get("$schema", "")).lower() != SCHEMA.lower():
        raise SheetSpecError("saved sheet has an unrecognized schema")
    current = document.get("properties")
    if not isinstance(current, dict) or "aiState" in current:
        raise SheetSpecError("saved sheet must have properties without a pending aiState layer")
    allowed = set(PROPERTIES) | {"visualGroupMap", "assignmentColumnMap", "sourceVisualsMeta"}
    if set(patch) - allowed:
        raise SheetSpecError(f"not editable: {sorted(set(patch) - allowed)}")
    regular = {k: v for k, v in patch.items() if k in PROPERTIES}
    result = _merge(current, regular, PROPERTIES) if regular else copy.deepcopy(current)
    for key in ("visualGroupMap", "assignmentColumnMap", "sourceVisualsMeta"):
        if key not in patch:
            continue
        changes, existing = patch[key], current.get(key)
        if not isinstance(changes, dict) or not changes or not isinstance(existing, dict):
            raise SheetSpecError(f"{key} needs an existing map and a non-empty patch")
        for identifier, value in changes.items():
            if identifier not in existing:
                raise SheetSpecError(f"{key}: unknown existing ID {identifier!r}")
            if key == "visualGroupMap":
                result[key][identifier] = _merge(existing[identifier], value, GROUP, f"{key}.{identifier}")
                if "dimensionConfig" in value:
                    config = result[key][identifier]["dimensionConfig"]
                    for axis in ("widthMinMax", "heightMinMax"):
                        if axis in value["dimensionConfig"]:
                            bounds = config[axis]
                            if "min" in bounds and "max" in bounds and bounds["min"] > bounds["max"]:
                                raise SheetSpecError("group minimum cannot exceed its maximum")
            elif key == "assignmentColumnMap":
                # Identity and hierarchy remain unchanged; only existing assignment labels are editable.
                shape = {assignment: {"label": str} for assignment in existing[identifier]}
                result[key][identifier] = _merge(existing[identifier], value, shape, f"{key}.{identifier}")
            else:
                visuals = {v["visualId"] for v in sheet.get("workloadItemEntityVisuals", [])}
                retained = existing[identifier]
                if (not isinstance(retained, list) or not isinstance(value, list)
                        or not all(isinstance(v, str) for v in value)
                        or len(value) != len(set(value)) or not set(retained) <= set(value)
                        or not set(value) <= visuals):
                    raise SheetSpecError("sourceVisualsMeta needs retained plus existing sheet visual IDs; no removals")
                result[key][identifier] = copy.deepcopy(value)
    if "elementScalingUnit" in patch.get("canvasStyle", {}).get("dimension", {}):
        old_unit = current["canvasStyle"]["dimension"]["elementScalingUnit"]
        new_unit = result["canvasStyle"]["dimension"]["elementScalingUnit"]
        if old_unit != new_unit and sheet.get("workloadItemEntityVisuals"):
            raise SheetSpecError("cannot switch coordinate units without converting existing visuals")
    document["properties"] = result
    body = copy.deepcopy(envelope)
    for part in body["definition"]["parts"]:
        if part["path"] == path:
            part["payload"] = plan_chart._encode(path, document)["payload"]
    return body


def hide_owners(envelope, spec):
    """Hide Planning sheets whose grid is shown on a visible dashboard (definition.json isHidden true).

    spec: {"sheets": [names or ids]} or {"dashboard": name or id} (every Planning sheet embedded there).
    Only definition.json changes. The API cannot show a hidden sheet again (only the editor can).
    """
    if not isinstance(spec, dict) or len(spec) != 1 or not set(spec) <= {"sheets", "dashboard"}:
        raise SheetSpecError('spec must be {"sheets": [...]} or {"dashboard": ...}')
    decoded = plan_definition.decode_parts(envelope)
    definition = copy.deepcopy(decoded["definition.json"])
    sheets = definition.get("sheets")
    if not isinstance(sheets, list) or not all(isinstance(s, dict) for s in sheets):
        raise SheetSpecError("definition.json has no valid sheet list")

    def find(ref):
        hits = [s for s in sheets if ref in (s.get("recordGuid"), s.get("displayName"))]
        if len(hits) != 1:
            raise SheetSpecError(f"sheet {ref!r} matched {len(hits)} sheets; use its exact ID")
        return hits[0]

    owned = {str(v.get("visualId")).lower(): s for s in sheets if s.get("sheetType") == "PLANNING"
             for v in s.get("workloadItemEntityVisuals") or [] if not v.get("isEmbedded")}
    shown_on = {}
    for s in sheets:
        if s.get("sheetType") != "REPORTING" or s.get("isHidden") is True:
            continue
        for v in s.get("workloadItemEntityVisuals") or []:
            owner = owned.get(str(v.get("visualId")).lower()) if v.get("isEmbedded") else None
            if owner is not None:
                shown_on.setdefault(owner["recordGuid"], []).append(s.get("displayName"))
    if "dashboard" in spec:
        board = find(spec["dashboard"])
        if board.get("sheetType") != "REPORTING":
            raise SheetSpecError(f"{board.get('displayName')!r} is not an Intelligence (dashboard) sheet")
        targets = [owned[str(v.get("visualId")).lower()] for v in board.get("workloadItemEntityVisuals") or []
                   if v.get("isEmbedded") and str(v.get("visualId")).lower() in owned]
        if not targets:
            raise SheetSpecError(f"{board.get('displayName')!r} shows no Planning grid")
    else:
        refs = spec["sheets"]
        if not isinstance(refs, list) or not refs:
            raise SheetSpecError("sheets must be a non-empty list of Planning sheet names or IDs")
        targets = [find(r) for r in refs]
    report = {"bodySetsHidden": [], "alreadyHidden": [], "shownOn": {}, "sent": False,
              "next": "send the body with plan_chart.py update, read back with getdef, then plan_sheet.py check",
              "note": "a hidden sheet can be shown again only in the Plan editor; the API keeps it hidden"}
    for sheet in targets:
        name = sheet.get("displayName")
        if sheet.get("sheetType") != "PLANNING":
            raise SheetSpecError(f"{name!r} is not a Planning sheet; only a Planning sheet shown on a dashboard "
                                 "is hidden here")
        if not shown_on.get(sheet["recordGuid"]):
            raise SheetSpecError(f"{name!r} is not shown on any visible dashboard; hiding it would leave its grid "
                                 "on no visible sheet. Embed the grid on a dashboard first")
        if "isHidden" not in sheet or type(sheet["isHidden"]) is not bool:
            raise SheetSpecError(f"{name!r} has no saved isHidden flag; it is not changed")
        report["shownOn"][name] = shown_on[sheet["recordGuid"]]
        if sheet["isHidden"]:
            report["alreadyHidden"].append(name)
            continue
        sheet["isHidden"] = True
        report["bodySetsHidden"].append(name)
    if not report["bodySetsHidden"]:
        report["next"] = "nothing to send: every named sheet is already hidden"
        return None, report
    report["navigatorProblems"] = _navigators_listing_hidden(decoded, sheets)
    body = copy.deepcopy(envelope)
    for part in body["definition"]["parts"]:
        if part["path"] == "definition.json":
            part["payload"] = plan_chart._encode("definition.json", definition)["payload"]
    return body, report


def _navigators_listing_hidden(decoded, sheets):
    """Tab navigators that would list hidden sheets (destinationType.hidden not false)."""
    out = []
    for s in sheets:
        for v in s.get("workloadItemEntityVisuals") or []:
            doc = decoded.get(f"sheets/{s.get('recordGuid')}/visuals/{v.get('visualId')}/properties.json")
            nav = (((doc or {}).get("properties") or {}).get("visualState") or {}).get("navigatorState")
            tabs = nav.get("navigatorTabsState") if isinstance(nav, dict) else None
            if isinstance(tabs, dict) and (tabs.get("destinationType") or {}).get("hidden") is not False:
                out.append(f"{s.get('displayName')!r} navigator {v.get('visualId')} lists hidden sheets "
                           "(destinationType.hidden is not false)")
    return out


def _registry_unordered(definition):
    """A copy of definition.json with each sheet's workloadItemEntityVisuals sorted by visual ID."""
    result = copy.deepcopy(definition)
    for sheet in result.get("sheets") or []:
        visuals = sheet.get("workloadItemEntityVisuals") if isinstance(sheet, dict) else None
        if isinstance(visuals, list):
            visuals.sort(key=lambda v: json.dumps(v, sort_keys=True))
    return result


# Parts the service adds to a Plan after an update; tolerated only when the body did not send them
# and they come back empty (every list empty).
SERVICE_ADDED = ("cube/cube.json", "connectedPlanning/infobridge.json")
BLEND_PATH = "connectedPlanning/blend.json"


def _service_added_empty(path, document):
    if _editor_comment_settings(path) and isinstance(document, dict):
        return True
    return (path in SERVICE_ADDED and isinstance(document, dict)
            and all(v == [] for k, v in document.items() if k != "$schema"))


def _editor_comment_settings(path):
    """The editor writes a default sheets/<id>/commentSettings.json the first time a sheet is opened
    (observed December 2026); it is not part of the build."""
    parts = path.split("/")
    return len(parts) == 3 and parts[0] == "sheets" and parts[2] == "commentSettings.json"


def _without_editor_relations(saved, sent):
    """Drop semanticModelReference.datasetRelations the editor adds on open when the body sent none."""
    ref, mine = saved.get("semanticModelReference"), sent.get("semanticModelReference")
    if (isinstance(ref, dict) and isinstance(mine, dict) and "datasetRelations" in ref
            and not mine.get("datasetRelations")):
        saved = copy.deepcopy(saved)
        if "datasetRelations" in mine:
            saved["semanticModelReference"]["datasetRelations"] = mine["datasetRelations"]
        else:
            del saved["semanticModelReference"]["datasetRelations"]
    return saved


def _blend_unordered(document):
    """blend.json with blendMeasures, dimensionMappings and each target's mappings in a fixed order;
    the service reorders these lists."""
    result = copy.deepcopy(document)
    if isinstance(result, dict):
        for target in result.get("dimensionMappings") or []:
            if isinstance(target, dict) and isinstance(target.get("mappings"), list):
                target["mappings"].sort(key=lambda v: json.dumps(v, sort_keys=True))
        for key in ("blendMeasures", "dimensionMappings"):
            if isinstance(result.get(key), list):
                result[key].sort(key=lambda v: json.dumps(v, sort_keys=True))
    return result


def _without_added_custom_source(saved, sent):
    """Drop `customSource: true` the service added to a pivot assignment the body sent without it."""
    sent_list = (sent.get("properties") or {}).get("pivotAssignments") if isinstance(sent, dict) else None
    saved_list = (saved.get("properties") or {}).get("pivotAssignments") if isinstance(saved, dict) else None
    if not isinstance(sent_list, list) or not isinstance(saved_list, list) or len(sent_list) != len(saved_list):
        return saved
    result = copy.deepcopy(saved)
    for mine, theirs in zip(sent_list, result["properties"]["pivotAssignments"]):
        if (isinstance(mine, dict) and isinstance(theirs, dict) and "customSource" not in mine
                and theirs.get("customSource") is True):
            del theirs["customSource"]
    return result


def _without_kept_home(saved, sent):
    """Drop a saved Home the body did not send: Update Definition with `almHomeLayout.roles: []` keeps the
    Plan's existing Home (probe December 2026), so an empty role list in the body is not a removal."""
    alm = ((sent.get("properties") or {}).get("almHomeLayout") if isinstance(sent, dict) else None)
    kept = ((saved.get("properties") or {}).get("almHomeLayout") if isinstance(saved, dict) else None)
    if not (isinstance(alm, dict) and alm.get("roles") == [] and isinstance(kept, dict) and kept.get("roles")):
        return saved
    result = copy.deepcopy(saved)
    result["properties"]["almHomeLayout"]["roles"] = []
    if "homeLayout" not in sent["properties"]:
        result["properties"].pop("homeLayout", None)
    return result


def check(expected, actual):
    want, saved = plan_definition.decode_parts(expected), plan_definition.decode_parts(actual)
    if expected.get("source") and actual.get("source") != expected["source"]:
        raise SheetSpecError("readback source does not match the edited Plan")
    if any(not _service_added_empty(path, saved[path]) for path in set(saved) - set(want)):
        raise SheetSpecError("readback has unexpected parts; a removed part may have been restored")
    for path, document in want.items():
        if path not in saved:
            raise SheetSpecError(f"readback is missing {path}; the service did not retain the change")
        value = saved[path]
        if ("/visuals/" in path and path.endswith("/writeback.json")
                and "version" not in document and type(value.get("version")) is int
                and value["version"] == 1):
            value = {k: v for k, v in value.items() if k != "version"}
            if document.get("destinations") == [] and "destinations" not in value:
                # The service drops an empty destinations list from a new grid's settings part.
                document = {k: v for k, v in document.items() if k != "destinations"}
        if "/visuals/" in path and path.endswith("/properties.json"):
            value = _without_added_custom_source(value, document)
        if path == BLEND_PATH:
            value, document = _blend_unordered(value), _blend_unordered(document)
        if path == "planProperties.json":
            value = _without_kept_home(value, document)
        if path == "definition.json":
            # The service may reorder a sheet's visual registry (an embedded grid moves first); order is not state.
            value, document = _registry_unordered(value), _registry_unordered(document)
            value = _without_editor_relations(value, document)
        if json.dumps(value, sort_keys=True) != json.dumps(document, sort_keys=True):
            raise SheetSpecError(f"readback differs at {path}; do not claim the edit persisted")
    return {"verified": True, "parts": len(want)}


# ---------------------------------------------------------------- add empty sheets

SHEET_TYPES = {"planning": ("PLANNING", "Planning"), "intelligence": ("REPORTING", "Intelligence"),
               "reporting": ("REPORTING", "Intelligence")}
ADD_KEYS = {"type", "name"}


def add_sheets(envelope, spec, new_id=lambda: str(uuid.uuid4())):
    """(Update Definition body, report) with empty sheets appended; every returned part is sent back as it came.

    An Intelligence sheet is only its entry. A Planning sheet is its entry, one registered Planning visual and
    that visual's two empty parts, exactly as plan_planning.py add-grid writes them for a new sheet."""
    import plan_planning  # noqa: PLC0415  (Planning visual constants and the default properties asset)
    items = spec.get("sheets") if isinstance(spec, dict) and set(spec) == {"sheets"} else None
    if not isinstance(items, list) or not items:
        raise SheetSpecError('spec must be {"sheets": [{"type": "planning" | "intelligence", "name"?: ...}]}')
    parts = [dict(p) for p in plan_chart._parts(envelope)]
    by_path = {p["path"]: p for p in parts}
    if "definition.json" not in by_path:
        raise SheetSpecError("--definition has no definition.json part")
    definition = plan_chart._decode(by_path["definition.json"])
    sheets = definition.setdefault("sheets", [])
    if not isinstance(sheets, list) or not all(isinstance(s, dict) for s in sheets):
        raise SheetSpecError("definition.json has no valid sheet list")
    taken = {str(s.get("displayName", "")).strip().casefold() for s in sheets}
    properties = plan_planning.load_assets()["properties"]
    added = []
    for item in items:
        if not isinstance(item, dict) or set(item) - ADD_KEYS or "type" not in item:
            raise SheetSpecError(f"each sheet is {{type, name?}}; got {item!r}")
        kind = SHEET_TYPES.get(str(item["type"]).strip().lower())
        if kind is None:
            raise SheetSpecError(f"sheet type {item['type']!r} is not supported; use planning or intelligence")
        sheet_type, word = kind
        name = item.get("name")
        if name is None:
            n = 1
            while f"{word} {n}".casefold() in taken:
                n += 1
            name = f"{word} {n}"
        if not isinstance(name, str) or not name.strip():
            raise SheetSpecError("a sheet name must be non-empty text")
        name = name.strip()
        if name.casefold() in taken:
            raise SheetSpecError(f"a sheet named {name!r} already exists; pick another name")
        taken.add(name.casefold())
        sheet_id = new_id()
        entry = {"recordGuid": sheet_id, "displayName": name, "sheetType": sheet_type, "isHidden": False,
                 "workloadItemEntityVisuals": []}
        report = {"name": name, "type": sheet_type, "sheetId": sheet_id}
        if sheet_type == plan_planning.PLANNING_TYPE:
            visual_id = new_id()
            entry["workloadItemEntityVisuals"].append(
                {"visualType": plan_planning.PLANNING_TYPE, "visualId": visual_id, "isEmbedded": False})
            folder = f"sheets/{sheet_id}/visuals/{visual_id}"
            new_parts = {f"{folder}/writeback.json": {"$schema": plan_planning.WRITEBACK_SCHEMA, "destinations": []},
                         f"{folder}/properties.json": copy.deepcopy(properties)}
            for path, doc in new_parts.items():
                if path in by_path:
                    raise SheetSpecError(f"{path} already exists")
                by_path[path] = plan_chart._encode(path, doc)
            report["visualId"] = visual_id
        sheets.append(entry)
        added.append(report)
    by_path["definition.json"] = plan_chart._encode("definition.json", definition)
    body = plan_chart.with_source({"definition": {"parts": list(by_path.values())}}, envelope)
    problems = plan_planning.check_definition(body)
    if problems:
        raise SheetSpecError("the new sheets failed their own check: " + "; ".join(problems))
    return body, {"added": added, "sent": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("add", help="add empty Intelligence or Planning sheets (offline; writes a body)")
    add.add_argument("--definition", type=Path, required=True)
    add.add_argument("--spec", type=Path, required=True,
                     help='{"sheets": [{"type": "planning" | "intelligence", "name"?: "..."}]}')
    add.add_argument("--out", type=Path, required=True)
    build = commands.add_parser("edit")
    build.add_argument("--definition", type=Path, required=True)
    build.add_argument("--spec", type=Path, required=True)
    build.add_argument("--out", type=Path, required=True)
    owners = commands.add_parser("hide-owners", help="hide Planning sheets whose grid is shown on a dashboard")
    owners.add_argument("--definition", type=Path, required=True)
    owners.add_argument("--spec", type=Path, required=True, help='{"sheets": [...]} or {"dashboard": ...}')
    owners.add_argument("--out", type=Path, required=True)
    verify = commands.add_parser("check")
    verify.add_argument("--body", type=Path, required=True)
    verify.add_argument("--definition", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        envelope = plan_definition.load_json(args.definition.read_text(encoding="utf-8"))
        if args.command == "hide-owners":
            body, report = hide_owners(envelope, plan_definition.load_json(args.spec.read_text(encoding="utf-8")))
            if body is not None:
                args.out.write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(json.dumps({"out": str(args.out) if body is not None else None, **report}))
        elif args.command == "add":
            body, report = add_sheets(envelope, plan_definition.load_json(args.spec.read_text(encoding="utf-8")))
            args.out.write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(json.dumps({"out": str(args.out), **report}))
        elif args.command == "edit":
            spec = plan_definition.load_json(args.spec.read_text(encoding="utf-8"))
            body = edit(envelope, spec)
            args.out.write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(json.dumps({"out": str(args.out), "sheet": spec["sheet"],
                              "editedProperties": sorted(spec["properties"]), "persisted": False}))
        else:
            body = plan_definition.load_json(args.body.read_text(encoding="utf-8"))
            print(json.dumps(check(body, envelope)))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
