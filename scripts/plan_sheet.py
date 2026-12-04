#!/usr/bin/env python3
"""Edit existing saved sheet properties; reuse plan_chart.py for all transport."""

from __future__ import annotations

import argparse
import copy
import json
import math
from pathlib import Path
import sys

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
                # The service drops an empty destinations list from a new grid's writeback.
                document = {k: v for k, v in document.items() if k != "destinations"}
        if "/visuals/" in path and path.endswith("/properties.json"):
            value = _without_added_custom_source(value, document)
        if path == BLEND_PATH:
            value, document = _blend_unordered(value), _blend_unordered(document)
        if path == "definition.json":
            # The service may reorder a sheet's visual registry (an embedded grid moves first); order is not state.
            value, document = _registry_unordered(value), _registry_unordered(document)
            value = _without_editor_relations(value, document)
        if json.dumps(value, sort_keys=True) != json.dumps(document, sort_keys=True):
            raise SheetSpecError(f"readback differs at {path}; do not claim the edit persisted")
    return {"verified": True, "parts": len(want)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("edit")
    build.add_argument("--definition", type=Path, required=True)
    build.add_argument("--spec", type=Path, required=True)
    build.add_argument("--out", type=Path, required=True)
    verify = commands.add_parser("check")
    verify.add_argument("--body", type=Path, required=True)
    verify.add_argument("--definition", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        envelope = plan_definition.load_json(args.definition.read_text(encoding="utf-8"))
        if args.command == "edit":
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
