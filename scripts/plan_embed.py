"""Embed a Planning grid on an Intelligence sheet of a Fabric Plan definition.

Observed, not documented (editor ground truth and a live probe, 2026-12-01; the
embedded grid rendered with the owner's values in Reading mode):

* The grid stays on its own Planning sheet, with all its parts and its registry entry
  ``{isEmbedded: false, visualId: <GUID>, visualType: PLANNING}``.
* The Intelligence (REPORTING) sheet registers the SAME GUID as
  ``{isEmbedded: true, visualId: <GUID>, visualType: PLANNING}`` and has no
  ``visuals/<GUID>/`` folder of its own.
* That sheet's ``sheet.json`` ``properties.reactiveVisualProperties`` holds one entry
  ``{visualId: <GUID>, properties: {dimension, position, originEntityId, lockAspectRatio,
  visualInteractions, visualStyles}}`` with 0-1 geometry on a ``percentage`` canvas.
  ``originEntityId`` is the owner Planning sheet's 1-based position in definition.json
  ``sheets`` (inferred from two samples, so it is recomputed at build time and checked).
* The service keeps that ``sheet.json`` even on an API-built sheet.

Used by plan_chart.py (``add`` item ``{"type": "PLANNING_GRID", "sheet": <owner>, "region": [...]}``
and ``edit`` move/resize/place), plan_editor.py and plan_planning.py ``check``.
Standard library only.
"""

from __future__ import annotations

import base64
import copy
import json
import math
from pathlib import Path
from typing import Any

EMBED_TYPE = "PLANNING_GRID"
EMBED_KEYS = {"type", "sheet", "region", "position", "size"}
PLANNING = "PLANNING"
RVP = "reactiveVisualProperties"
SHEET_SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/plan/definition/Sheets/Sheet/1.0.0/schema.json"
ASSET = Path(__file__).resolve().parent.parent / "assets" / "planning" / "embed-sheet.json"



class EmbedError(ValueError):
    """The embed request cannot be written safely (plan_chart.py reports it as a ChartSpecError)."""


def _decode(part: dict) -> Any:
    return json.loads(base64.b64decode(part["payload"]).decode("utf-8"))


def _lower_index(by_path: dict) -> dict:
    return {path.lower(): part for path, part in by_path.items()}


def load_asset(path: Path = ASSET) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def owners(definition: dict) -> dict:
    """visualId (lower case) -> (owner sheet, 1-based position) for every Planning grid registered as not embedded."""
    found = {}
    for index, sheet in enumerate(definition.get("sheets") or []):
        if sheet.get("sheetType") != PLANNING:
            continue
        for entry in sheet.get("workloadItemEntityVisuals") or []:
            if entry.get("visualType") == PLANNING and not entry.get("isEmbedded"):
                found[str(entry.get("visualId")).lower()] = (sheet, index + 1)
    return found


def embedded_entries(sheet: dict) -> list[dict]:
    return [e for e in sheet.get("workloadItemEntityVisuals") or [] if e.get("isEmbedded")]


def owner_grid(definition: dict, by_path: dict, ref: Any, where: str) -> dict:
    """The filled Planning grid of the named Planning sheet: {sheet, visualId, position, name}."""
    if not isinstance(ref, str) or not ref.strip():
        raise EmbedError(f"{where}: 'sheet' must name the Planning sheet whose grid is embedded")
    sheets = definition.get("sheets") or []
    matches = [(i, s) for i, s in enumerate(sheets) if ref in (s.get("displayName"), s.get("recordGuid"))]
    if len(matches) != 1:
        raise EmbedError(f"{where}: Planning sheet {ref!r} matched {len(matches)} sheets; sheets are "
                        f"{[s.get('displayName') for s in sheets]}")
    index, sheet = matches[0]
    if sheet.get("sheetType") != PLANNING:
        raise EmbedError(f"{where}: {ref!r} is a {sheet.get('sheetType')} sheet; 'sheet' names the Planning sheet "
                        "that owns the grid")
    grids = [e for e in sheet.get("workloadItemEntityVisuals") or []
             if e.get("visualType") == PLANNING and not e.get("isEmbedded")]
    if len(grids) != 1:
        raise EmbedError(f"{where}: {ref!r} has {len(grids)} Planning grids; expected one")
    visual_id = grids[0]["visualId"]
    part = _lower_index(by_path).get(f"sheets/{sheet['recordGuid']}/visuals/{visual_id}/properties.json".lower())
    if part is None:
        raise EmbedError(f"{where}: the grid on {ref!r} has no properties.json part")
    if not (_decode(part).get("properties") or {}).get("pivotAssignments"):
        raise EmbedError(f"{where}: the grid on {ref!r} has no fields yet; fill it first (plan_planning.py add-grid), "
                        "then embed it")
    return {"sheet": sheet, "visualId": visual_id, "position": index + 1, "name": sheet.get("displayName")}


def placements(sheet_doc: dict | None) -> list[dict]:
    props = (sheet_doc or {}).get("properties")
    value = props.get(RVP) if isinstance(props, dict) else None
    return value if isinstance(value, list) else []


def placement(sheet_doc: dict | None, visual_id: str) -> dict | None:
    hits = [e for e in placements(sheet_doc) if str(e.get("visualId")).lower() == str(visual_id).lower()]
    return hits[0] if len(hits) == 1 else None


def is_pixel(sheet_doc: dict | None) -> bool:
    props = (sheet_doc or {}).get("properties") or {}
    return ((props.get("canvasStyle") or {}).get("dimension") or {}).get("elementScalingUnit") == "pixel"


def boxes(sheet_doc: dict | None, names: dict | None = None) -> list[dict]:
    """Saved boxes of the embedded grids on a sheet (saved units), as plan_chart's overlap boxes."""
    out = []
    for entry in placements(sheet_doc):
        props = entry.get("properties") or {}
        pos, dim = props.get("position") or {}, props.get("dimension") or {}
        try:
            box = {"x": float(pos["x"]), "y": float(pos["y"]), "w": float(dim["width"]), "h": float(dim["height"])}
        except (KeyError, TypeError, ValueError):
            continue
        vid = str(entry.get("visualId"))
        label = (names or {}).get(vid.lower()) or vid
        out.append({"name": f"embedded Planning grid {label!r}", "id": vid.lower(), "backdrop": False, **box})
    return out


def owner_names(definition: dict) -> dict:
    return {vid: sheet.get("displayName") for vid, (sheet, _) in owners(definition).items()}


def overlaps(a: dict, b: dict) -> bool:
    return (a["x"] + a["w"] > b["x"] + 1e-6 and b["x"] + b["w"] > a["x"] + 1e-6 and
            a["y"] + a["h"] > b["y"] + 1e-6 and b["y"] + b["h"] > a["y"] + 1e-6)


def add_embed(definition: dict, by_path: dict, sheet: dict, item: dict, position: dict, size: dict,
              sheet_doc: dict | None, where: str) -> tuple[dict, dict]:
    """Register the owner's grid on `sheet` and add its placement to the sheet.json document (returned)."""
    unknown = set(item) - EMBED_KEYS
    if unknown:
        raise EmbedError(f"{where}: a {EMBED_TYPE} takes only {sorted(EMBED_KEYS)}; not {sorted(unknown)}")
    owner = owner_grid(definition, by_path, item.get("sheet"), where)
    vid = owner["visualId"]
    if any(str(e.get("visualId")).lower() == str(vid).lower() for e in sheet.get("workloadItemEntityVisuals") or []):
        raise EmbedError(f"{where}: the grid of {owner['name']!r} is already on this sheet; move or resize it with "
                        "plan_chart.py edit")
    prefix = f"sheets/{sheet['recordGuid']}/visuals/{vid}/".lower()
    if any(path.lower().startswith(prefix) for path in by_path):
        raise EmbedError(f"{where}: this sheet already has parts for visual {vid}; nothing written")
    asset = load_asset()
    doc = copy.deepcopy(sheet_doc) if sheet_doc is not None else copy.deepcopy(asset["sheet"])
    if str(doc.get("$schema", "")).lower() != SHEET_SCHEMA.lower() or not isinstance(doc.get("properties"), dict):
        raise EmbedError(f"{where}: the sheet's saved sheet.json has an unrecognized shape; nothing written")
    if is_pixel(doc):
        raise EmbedError(f"{where}: this sheet's canvas is in pixels; an embedded grid was observed only on a "
                        "percentage canvas, so it is not written")
    props = doc["properties"]
    current = props.get(RVP)
    if current is not None and not isinstance(current, list):
        raise EmbedError(f"{where}: the sheet's {RVP} is not a list; nothing written")
    if placement(doc, vid) is not None:
        raise EmbedError(f"{where}: the sheet already has a placement for visual {vid}; nothing written")
    entry_props = {"dimension": {"height": size["height"], "width": size["width"]},
                   **copy.deepcopy(asset["placement"]),
                   "originEntityId": str(owner["position"]),
                   "position": {"x": position["x"], "y": position["y"]}}
    props[RVP] = list(current or []) + [{"properties": entry_props, "visualId": vid}]
    sheet.setdefault("workloadItemEntityVisuals", []).append(
        {"isEmbedded": True, "visualId": vid, "visualType": PLANNING})
    return doc, {"visualId": vid, "type": EMBED_TYPE, "title": f"Planning grid from {owner['name']}",
                 "from": owner["name"], "originEntityId": str(owner["position"]),
                 "sheetJson": "created with editor defaults" if sheet_doc is None else "merged"}


def owner_positions(sheets: list[dict]) -> dict:
    """visualId -> owner sheet position, for every grid that some sheet embeds."""
    found = owners({"sheets": sheets})
    embedded = {str(e.get("visualId")).lower() for s in sheets for e in embedded_entries(s)}
    return {vid: pos for vid, (_, pos) in found.items() if vid in embedded}


def embed_problems(definition: dict, by_path: dict) -> list[str]:
    """Every embedded grid resolves to a filled owner grid on another sheet, has one placement with
    sane geometry and the owner's sheet position, and no copied owner parts."""
    problems: list[str] = []
    index = _lower_index(by_path)
    found = owners(definition)
    for sheet in definition.get("sheets") or []:
        sid = sheet.get("recordGuid")
        where = f"{sheet.get('displayName')!r}"
        embedded = embedded_entries(sheet)
        sheet_path = f"sheets/{sid}/sheet.json".lower()
        doc = None
        if sheet_path in index:
            try:
                doc = _decode(index[sheet_path])
            except ValueError:
                doc = None
        registered = {str(e.get("visualId")).lower() for e in embedded}
        for entry in placements(doc):
            if str(entry.get("visualId")).lower() not in registered:
                problems.append(f"{where}: sheet.json places visual {entry.get('visualId')!r} that the sheet does "
                                "not register as embedded")
        if not embedded:
            continue
        if sheet.get("sheetType") != "REPORTING":
            problems.append(f"{where}: embedded grids belong on an Intelligence (REPORTING) sheet")
        if doc is None:
            problems.append(f"{where}: embeds a Planning grid but has no readable sheet.json")
        for entry in embedded:
            vid = str(entry.get("visualId"))
            label = f"{where} embedded grid {vid}"
            if entry.get("visualType") != PLANNING:
                problems.append(f"{label}: visualType is {entry.get('visualType')!r}, expected {PLANNING}")
            if vid.lower() not in found:
                problems.append(f"{label}: no Planning sheet registers this grid as its own (isEmbedded false)")
                continue
            owner, position = found[vid.lower()]
            if owner.get("recordGuid") == sid:
                problems.append(f"{label}: the owner is the same sheet")
            if f"sheets/{owner.get('recordGuid')}/visuals/{vid}/properties.json".lower() not in index:
                problems.append(f"{label}: the owner sheet {owner.get('displayName')!r} has no properties.json for it")
            if any(path.startswith(f"sheets/{sid}/visuals/{vid}/".lower()) for path in index):
                problems.append(f"{label}: owner parts are duplicated under the Intelligence sheet")
            if doc is None:
                continue
            hits = [e for e in placements(doc) if str(e.get("visualId")).lower() == vid.lower()]
            if len(hits) != 1:
                problems.append(f"{label}: sheet.json has {len(hits)} placements for it, expected 1")
                continue
            props = hits[0].get("properties") or {}
            if str(props.get("originEntityId")) != str(position):
                problems.append(f"{label}: originEntityId is {props.get('originEntityId')!r}, but the owner "
                                f"{owner.get('displayName')!r} is sheet {position}")
            dims = ((doc.get("properties") or {}).get("canvasStyle") or {}).get("dimension") or {}
            width, height = (1.0, 1.0)
            if dims.get("elementScalingUnit") == "pixel":
                width, height = dims.get("width"), dims.get("height")
            pos, dim = props.get("position") or {}, props.get("dimension") or {}
            values = [pos.get("x"), pos.get("y"), dim.get("width"), dim.get("height"), width, height]
            if not all(type(v) in (int, float) and math.isfinite(v) for v in values):
                problems.append(f"{label}: position and dimension must be numbers")
                continue
            x, y, w, h = values[:4]
            if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > width + 1e-9 or y + h > height + 1e-9:
                problems.append(f"{label}: geometry x={x}, y={y}, width={w}, height={h} is outside the canvas")
    return problems
