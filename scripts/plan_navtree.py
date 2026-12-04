"""Build a Page Navigator or a decomposition tree for an Intelligence sheet of a Fabric Plan definition.

Observed, not documented (editor ground truth and one live probe, December 2026; both rendered
in Reading mode after a public Update Definition, and the service saved them exactly as sent):

* Page Navigator: registered ``BI_RUNTIME_INPUT``, ``visualType`` 203, ``visualState.navigatorState``
  of type ``PAGE_NAVIGATOR_TABS`` with ``reportMode``. With no ``selectedPages`` it shows a tab for
  every sheet, highlights the current one and navigates on click. ``selectedPages`` set to sheet
  recordGuids showed "No destination selected": the ids it needs are runtime page ids that the public
  API does not expose, so a navigator over chosen sheets is refused. Button navigators were not probed.
* Decomposition tree: registered ``TREE``, ``visualType`` 25, ``chartType`` ``DECOMPOSITION_TREE`` at the
  top level and in ``visualState.chartType``; levels in bucket ``rows`` (drill order) and one measure in
  bucket ``ameasure``, plus the per-field filter cards the editor writes. A summed column carries
  ``aggregationType`` sum, ``customName`` "Sum of <column>" and ``measureGuid`` = XXH3 of
  ``SUM__Table[Column]`` (equal to an editor-saved tree). It shows only when the tenant's decomposition
  tree setting is on.
* Organization tree: saved, but rendered flat (parent links not applied), so it is refused.

Used by plan_chart.py (``add`` items ``{"type": "PAGE_NAVIGATOR"}`` and ``{"type": "DECOMPOSITION_TREE",
"levels": [...], "measure": {...}}``, ``visuals`` and ``edit`` move/resize/place) and by
plan_planning.py ``check``. Standard library only.
"""

from __future__ import annotations

import base64
import copy
import json
from pathlib import Path
from typing import Any, Callable

ASSETS = Path(__file__).resolve().parent.parent / "assets" / "charts"

NAVIGATOR_TYPE = "PAGE_NAVIGATOR"
NAVIGATOR_REGISTRATION = "BI_RUNTIME_INPUT"
NAVIGATOR_VISUAL_TYPE = 203
NAVIGATOR_TABS = "PAGE_NAVIGATOR_TABS"
TREE_TYPE = "DECOMPOSITION_TREE"
TREE_REGISTRATION = "TREE"
TREE_VISUAL_TYPE = 25
ORG_TREE = "ORGANIZATION_TREE"
TYPES = {NAVIGATOR_TYPE, TREE_TYPE}
MAX_LEVELS = 6  # this skill's cap; no editor limit was found
DATE_TYPES = {"datetime", "date"}
NUMERIC_TYPES = {"int64", "integer", "decimal", "double", "number", "currency"}

ORG_REFUSAL = ("an organization tree is not supported yet: it saves through the API but renders as a flat list "
               "(parent links are not applied). Offer a decomposition tree or a table instead")
BUTTON_REFUSAL = ("a button-style navigator is not supported yet; this skill adds the tab navigator, which shows "
                  "every sheet")
PAGES_REFUSAL = ("a navigator over chosen sheets is not supported: it needs page ids the public API does not "
                 "expose, and sheet ids leave it showing 'No destination selected'. The navigator shows all sheets")
REFUSED_TYPES = {
    ORG_TREE: ORG_REFUSAL, "ORG_TREE": ORG_REFUSAL, "ORGANIZATION_CHART": ORG_REFUSAL,
    "PAGE_NAVIGATOR_BUTTONS": BUTTON_REFUSAL, "BUTTON_NAVIGATOR": BUTTON_REFUSAL,
    "BOOKMARK_NAVIGATOR": BUTTON_REFUSAL, "NAVIGATOR_BUTTON": BUTTON_REFUSAL,
}
NAVIGATOR_KEYS = {"type", "title", "region", "position", "size"}
NAVIGATOR_REFUSED_KEYS = {"pages": PAGES_REFUSAL, "selectedPages": PAGES_REFUSAL, "sheets": PAGES_REFUSAL,
                          "destinations": PAGES_REFUSAL, "buttons": BUTTON_REFUSAL, "style": BUTTON_REFUSAL}
TREE_KEYS = {"type", "title", "levels", "measure", "region", "position", "size"}
TENANT_NOTE = "shows only when the tenant's decomposition tree setting is on"


class NavTreeError(ValueError):
    pass


def _asset(name: str) -> dict:
    return json.loads((ASSETS / name).read_text(encoding="utf-8"))


def _decode(part: dict) -> Any:
    return json.loads(base64.b64decode(part["payload"]).decode("utf-8"))


def _layer(title: str, layer: int) -> dict:
    return {"layerProperties": {"name": title, "groupIds": [], "isHidden": False}, "order": layer}


def _title(where: str, spec: dict, default: str) -> str:
    title = spec.get("title", default)
    if not isinstance(title, str) or not title.strip() or len(title) > 120:
        raise NavTreeError(f"{where}: 'title' must be non-empty text of 120 characters or fewer")
    return title.strip()


def navigator_properties(where: str, spec: dict, position: dict, size: dict, layer: int) -> tuple[dict, str]:
    """(properties, name) of a tab Page Navigator over every sheet."""
    for key, why in NAVIGATOR_REFUSED_KEYS.items():
        if key in spec:
            raise NavTreeError(f"{where}: {why}")
    extra = set(spec) - NAVIGATOR_KEYS
    if extra:
        raise NavTreeError(f"{where}: a Page Navigator takes no {sorted(extra)} (it has no model fields)")
    title = _title(where, spec, "Page Navigator")
    props = copy.deepcopy(_asset("page-navigator.json")["properties"])
    props["layerProperties"] = _layer(title, layer)
    props["position"] = {"x": position["x"], "y": position["y"]}
    props["dimension"] = {"height": size["height"], "width": size["width"]}
    return props, title


def _field(where: str, field: Any, kind: str, catalog: dict | None, lookup: Callable | None) -> dict:
    """{table, name, dataType, formatString, hidden} of a level column or the measure."""
    if not isinstance(field, dict) or not isinstance(field.get("table"), str) or not field["table"] \
            or not isinstance(field.get(kind), str) or not field[kind]:
        raise NavTreeError(f"{where}: give 'table' and '{kind}'")
    if catalog is not None:
        hit = lookup(catalog, field["table"], field[kind], kind, where)
        return {"table": hit["table"], "name": hit["name"], "dataType": hit["dataType"],
                "formatString": hit.get("formatString") or "", "hidden": bool(hit.get("hidden"))}
    data_type = field.get("dataType")
    if not isinstance(data_type, str) or not data_type:
        raise NavTreeError(f"{where}: give 'dataType' (or pass --fields)")
    return {"table": field["table"], "name": field[kind], "dataType": data_type,
            "formatString": field.get("formatString", ""), "hidden": False}


def _assignment(hit: dict, bucket: str, order: int, measure: bool, column_measure: bool = False) -> dict:
    ident = f"{hit['table']}[{hit['name']}]"
    a = {"bucketId": bucket, "columnName": hit["name"], "columnType": "Measure" if measure and not column_measure
         else "Column", "contents": "", "dataRoleType": "Measure" if measure else "Grouping",
         "dataType": hit["dataType"], "formatString": hit["formatString"], "id": ident, "isFlatHierarchy": False,
         "name": hit["name"], "order": order, "sourceId": ident, "sourceType": "PowerBI", "tableName": hit["table"]}
    if column_measure:
        import plan_planning  # lazy: plan_planning imports plan_chart, which imports this module
        a["aggregationType"] = "sum"
        a["customName"] = a["name"] = f"Sum of {hit['name']}"
        a["measureGuid"] = plan_planning.field_hash(ident, "sum")
    elif measure:
        a["customName"] = hit["name"]
    return a


def _card(template: dict, assignment: dict, filter_id: str, measure: bool) -> dict:
    card = copy.deepcopy(template)
    config = card["configuration"]
    config["name"] = assignment.get("customName") or assignment["name"]
    config["sort"] = [{"id": assignment["id"], "columnId": assignment["id"], "columnName": assignment["columnName"],
                       "direction": "ASC"}]
    return {"id": filter_id, "pivotAssignments": [copy.deepcopy(assignment)], "isDefault": True,
            "isDefaultMeasure": measure, "isDaxMeasure": measure and assignment["columnType"] == "Measure",
            "bucketId": assignment["bucketId"], "configuration": config, "filter": [],
            "position": card.get("position", "RIGHT"), "filterLevel": card.get("filterLevel", "visual")}


def tree_properties(where: str, spec: dict, position: dict, size: dict, layer: int, catalog: dict | None,
                    lookup: Callable | None, new_filter_id: Callable[[], str]) -> tuple[dict, str, list, list]:
    """(properties, name, field labels, notes) of a decomposition tree."""
    extra = set(spec) - TREE_KEYS
    if "measures" in extra:
        raise NavTreeError(f"{where}: a decomposition tree analyses one measure; give 'measure'")
    if "fields" in extra:
        raise NavTreeError(f"{where}: a decomposition tree takes 'levels' (columns, in drill order) and "
                           "'measure', not 'fields'")
    if extra:
        raise NavTreeError(f"{where}: a decomposition tree takes no {sorted(extra)}")
    levels = spec.get("levels")
    if not isinstance(levels, list) or not levels:
        raise NavTreeError(f"{where}: 'levels' must list the columns to break the measure down by, in drill order")
    if len(levels) > MAX_LEVELS:
        raise NavTreeError(f"{where}: {len(levels)} levels; this skill builds at most {MAX_LEVELS}")
    if "measure" not in spec:
        raise NavTreeError(f"{where}: a decomposition tree needs a 'measure' to break down")
    notes, rows, seen = [], [], set()
    for i, level in enumerate(levels):
        at = f"{where} level {i + 1}"
        if isinstance(level, dict) and "measure" in level:
            raise NavTreeError(f"{at}: a level is a column, not a measure")
        if isinstance(level, dict) and set(level) - {"table", "column", "dataType", "formatString"}:
            raise NavTreeError(f"{at}: a level takes only 'table' and 'column'")
        hit = _field(at, level, "column", catalog, lookup)
        ident = f"{hit['table']}[{hit['name']}]"
        if ident.lower() in seen:
            raise NavTreeError(f"{at}: {ident} is already a level; each level is a different column")
        seen.add(ident.lower())
        if hit["dataType"].lower() in DATE_TYPES:
            raise NavTreeError(f"{at}: {ident} is a date column; date levels in a decomposition tree are not "
                               "verified yet. Use a text or number column")
        if hit["hidden"]:
            notes.append(f"{ident} is hidden in the model")
        rows.append(_assignment(hit, "rows", i, measure=False))
    measure = spec["measure"]
    if not isinstance(measure, dict) or ("measure" in measure) == ("column" in measure):
        raise NavTreeError(f"{where}: 'measure' needs 'table' and exactly one of 'measure' (a model measure) or "
                           "'column' (summed)")
    if "column" in measure:
        aggregation = str(measure.get("aggregation", "sum")).lower()
        if aggregation != "sum":
            raise NavTreeError(f"{where}: only a summed column was verified on a decomposition tree; use "
                               "'aggregation': 'sum' or a model measure")
        hit = _field(f"{where} measure", measure, "column", catalog, lookup)
        if hit["dataType"].lower() not in NUMERIC_TYPES:
            raise NavTreeError(f"{where}: {hit['table']}[{hit['name']}] is a {hit['dataType']} column; the "
                               "summed measure must be a number column or a model measure")
        value = _assignment(hit, "ameasure", 0, measure=True, column_measure=True)
    else:
        if "aggregation" in measure:
            raise NavTreeError(f"{where}: a model measure takes no 'aggregation'")
        hit = _field(f"{where} measure", measure, "measure", catalog, lookup)
        value = _assignment(hit, "ameasure", 0, measure=True)
    if value["id"].lower() in seen:
        raise NavTreeError(f"{where}: {value['id']} is both a level and the measure")
    if hit["hidden"]:
        notes.append(f"{value['id']} is hidden in the model")
    notes.append(TENANT_NOTE)
    asset = _asset("decomposition-tree.json")
    props = copy.deepcopy(asset["properties"])
    title = _title(where, spec, "Decomposition tree")
    cards = [_card(asset["groupingCard"], a, new_filter_id(), False) for a in rows]
    cards.append(_card(asset["measureCard"], value, new_filter_id(), True))
    out = {"visualType": TREE_VISUAL_TYPE, "pivotAssignments": rows + [value], "superFilterAssignments": cards}
    out.update({k: v for k, v in props.items() if k != "visualType"})
    out["chartType"] = TREE_TYPE
    out["visualState"]["chartType"] = TREE_TYPE
    out["layerProperties"] = _layer(title, layer)
    out["position"] = {"x": position["x"], "y": position["y"]}
    out["dimension"] = {"height": size["height"], "width": size["width"]}
    labels = [f"rows: {a['name']}" for a in rows] + [f"ameasure: {value['customName']}"]
    return out, title, labels, notes


def kind_of(registration: Any, props: dict) -> str | None:
    """PAGE_NAVIGATOR or the tree's chartType for a navigator or tree visual, else None."""
    if props.get("visualType") == NAVIGATOR_VISUAL_TYPE:
        return NAVIGATOR_TYPE
    if props.get("visualType") == TREE_VISUAL_TYPE or registration == TREE_REGISTRATION:
        return props.get("chartType") or TREE_REGISTRATION
    return None


def problems(definition: dict, by_path: dict) -> list[str]:
    """Shape problems of the navigators and trees on every Intelligence sheet (offline)."""
    out: list[str] = []
    sheet_ids = {str(s.get("recordGuid")).lower() for s in definition.get("sheets", [])}
    for sheet in definition.get("sheets", []):
        if sheet.get("sheetType") != "REPORTING":
            continue
        for entry in sheet.get("workloadItemEntityVisuals") or []:
            if entry.get("isEmbedded"):
                continue
            path = f"sheets/{sheet['recordGuid']}/visuals/{entry.get('visualId')}/properties.json"
            if path not in by_path:
                continue
            props = (_decode(by_path[path]) or {}).get("properties") or {}
            registration, visual_type = entry.get("visualType"), props.get("visualType")
            where = f"{sheet.get('displayName')!r} visual {entry.get('visualId')}"
            if visual_type == NAVIGATOR_VISUAL_TYPE or (registration == NAVIGATOR_REGISTRATION
                                                         and "navigatorState" in (props.get("visualState") or {})):
                out += _navigator_problems(where, registration, props, sheet_ids)
            elif visual_type == TREE_VISUAL_TYPE or registration == TREE_REGISTRATION:
                out += _tree_problems(where, registration, props)
    return out


def _navigator_problems(where: str, registration: Any, props: dict, sheet_ids: set) -> list[str]:
    out = []
    if registration != NAVIGATOR_REGISTRATION or props.get("visualType") != NAVIGATOR_VISUAL_TYPE:
        out.append(f"{where}: a navigator is registered {NAVIGATOR_REGISTRATION} with visualType "
                   f"{NAVIGATOR_VISUAL_TYPE} (found {registration}, {props.get('visualType')})")
    state = (props.get("visualState") or {}).get("navigatorState")
    if not isinstance(state, dict) or not isinstance(state.get("type"), str):
        return out + [f"{where}: a navigator needs visualState.navigatorState with a type"]
    tabs = state.get("navigatorTabsState") or {}
    chosen = tabs.get("selectedPages") if isinstance(tabs, dict) else None
    if isinstance(chosen, list) and any(str(p).lower() in sheet_ids for p in chosen):
        out.append(f"{where}: navigator selectedPages names sheet ids; it shows 'No destination selected' "
                   "(observed December 2026). Remove selectedPages to show every sheet")
    return out


def _tree_problems(where: str, registration: Any, props: dict) -> list[str]:
    out = []
    chart = props.get("chartType")
    if registration != TREE_REGISTRATION or props.get("visualType") != TREE_VISUAL_TYPE:
        out.append(f"{where}: a tree is registered {TREE_REGISTRATION} with visualType {TREE_VISUAL_TYPE} "
                   f"(found {registration}, {props.get('visualType')})")
    if chart not in (TREE_TYPE, ORG_TREE):
        return out + [f"{where}: a tree's chartType must be {TREE_TYPE} or {ORG_TREE}, not {chart!r}"]
    state_chart = (props.get("visualState") or {}).get("chartType")
    if state_chart is not None and state_chart != chart:
        out.append(f"{where}: visualState.chartType {state_chart!r} differs from chartType {chart!r}")
    assignments = props.get("pivotAssignments") or []
    if chart != TREE_TYPE or not assignments:
        return out
    rows = [a for a in assignments if a.get("bucketId") == "rows"]
    values = [a for a in assignments if a.get("bucketId") == "ameasure"]
    if not rows:
        out.append(f"{where}: a decomposition tree needs at least one level in bucket 'rows'")
    if len(values) != 1:
        out.append(f"{where}: a decomposition tree needs exactly one measure in bucket 'ameasure' (found {len(values)})")
    ids = [str(a.get("id")).lower() for a in rows]
    if len(ids) != len(set(ids)):
        out.append(f"{where}: a decomposition tree repeats a level")
    for a in values:
        if a.get("aggregationType"):
            import plan_planning  # lazy, see _assignment
            want = plan_planning.field_hash(str(a.get("id")), str(a["aggregationType"]))
            if str(a.get("measureGuid")) != want:
                out.append(f"{where}: summed measure {a.get('id')} needs measureGuid {want}")
    cards = props.get("superFilterAssignments") or []
    for a in assignments:
        if not any(c.get("bucketId") == a.get("bucketId") and any(
                p.get("id") == a.get("id") for p in c.get("pivotAssignments") or []) for c in cards):
            out.append(f"{where}: field {a.get('id')} ({a.get('bucketId')}) has no filter card")
    return out
