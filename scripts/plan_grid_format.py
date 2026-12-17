"""Totals, conditional formatting and presentation for a Planning grid (a module of plan_planning.py).

Everything here lives in the grid visual's `properties.json`, mostly under `visualState`
(live probes, Update Definition, December 2026; every readback kept the values exactly):

- `totals_config`: where the row and column grand totals and subtotals sit, and whether
  totals are frozen. A total that is off is JSON `null`, never `false`.
- conditional formatting rules: one list in `cfProps.rules`, mirrored in `jet_cfProps.rules`.
  A rule colours one column's cells (and optionally adds an icon) when a test column meets a
  numeric condition. Columns are referred to by their plain `manage_measures` id (not `M_<id>`).
- column expansion: `columnExpandCollapse` plus `tableState.columnHierarchyLevel`, one entry
  per `columnDimensions[].id`, so every column level opens (Year -> Quarter rendered).
- measure filter cards: one `superFilterAssignments` entry per model measure in Values, at
  All (no filter, null bounds); rendered as "is (All)".
- leaf key ("In key"): `dimension_id_mapping` keeps the leaf row's chosen key column and
  turns ancestors off (`Skip`), with a lookup descriptor per grid field plus the key.
  `keys` does the same for several row fields at once (Market -> MarketID and SKU -> ProductID),
  with optional `skip`; a probe (December 2026) saved two ID keys exactly as sent.
- header height (`chartCustomTitle.customTitleHeight` and `customTitle.containerMeta.height`)
  and the row/column hierarchy icon style (`tableState.expandCollapseIcon`,
  `columnExpandCollapseIcon`).

New rules are built from `assets/planning/cf-rule.json`, the rule the probe saved with its
measure ids and names blanked. Rules are appended here; plan_grid_cf.py repairs, changes,
reorders and deletes existing rules. Standard library only.
"""

from __future__ import annotations

import copy
import json
import math
import re
import secrets
import uuid
from pathlib import Path
from typing import Any, Callable

from plan_chart import ChartSpecError
from plan_grid_columns import grid_columns

RULE_ASSET = Path(__file__).resolve().parent.parent / "assets" / "planning" / "cf-rule.json"
TOTALS_ENUMS = {
    "row_grand_total": ("Top", "Bottom"),
    "row_sub_total": ("Top", "Bottom", "Split"),
    "column_grand_total": ("Left", "Right"),
    "column_sub_total": ("Left", "Right"),
}
TOTALS_KEYS = set(TOTALS_ENUMS) | {"freeze_total"}
RULE_KEYS = {"name", "column", "test", "operator", "value", "color", "background", "bold", "italic", "icon", "rows",
             "columns"}
REQUIRED_RULE_KEYS = ("name", "column", "operator", "value")
OPERATORS = (">", "<", ">=", "<=", "==", "!=")
ICONS = ("up", "down", "flag")
SCOPES = ("parent", "child", "both")
STORES = ("cfProps", "jet_cfProps")
HEX_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")
CONDITION_MEASURE_KEYS = ("basedOn", "comparisonMeasure", "calculationMeasure1", "calculationMeasure2",
                          "fromMeasure", "toMeasure")


def new_hex() -> str:
    """Twelve upper-case hex digits, the suffix the editor puts after a rule's measure id."""
    return secrets.token_hex(6).upper()


def load_rule_asset(path: Path = RULE_ASSET) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- totals

def apply_totals(state: dict, totals: Any) -> dict:
    """Set only the supplied totals keys; every other key of totals_config is kept. Returns what changed."""
    if not isinstance(totals, dict) or not totals:
        raise ChartSpecError("'totals' must be an object with at least one of " + ", ".join(sorted(TOTALS_KEYS)))
    unknown = set(totals) - TOTALS_KEYS
    if unknown:
        raise ChartSpecError(f"unknown totals keys {sorted(unknown)}; allowed: {sorted(TOTALS_KEYS)}")
    for key, value in totals.items():
        if key == "freeze_total":
            if not isinstance(value, bool):
                raise ChartSpecError("totals 'freeze_total' must be true or false")
            continue
        if value is False:
            raise ChartSpecError(f"totals '{key}': use null to turn a total off, not false")
        if value is not None and value not in TOTALS_ENUMS[key]:
            raise ChartSpecError(f"totals '{key}' must be one of {list(TOTALS_ENUMS[key])} or null (off); "
                                 f"got {value!r}")
    config = state.get("totals_config")
    if config is not None and not isinstance(config, dict):
        raise ChartSpecError("the grid's saved totals_config is not an object; it is not changed by this script")
    config = dict(config or {})
    changed = {k: {"from": config.get(k), "to": v} for k, v in totals.items() if config.get(k, "<unset>") != v}
    config.update(totals)
    state["totals_config"] = config
    return changed


def totals_problems(state: dict, where: str) -> list[str]:
    config = state.get("totals_config")
    if config is None:
        return []
    if not isinstance(config, dict):
        return [f"{where}: totals_config is not an object"]
    problems = []
    for key, allowed in TOTALS_ENUMS.items():
        value = config.get(key)
        if value is not None and value not in allowed:
            problems.append(f"{where}: totals_config {key} is {value!r}; expected one of {list(allowed)} or null")
    if "freeze_total" in config and not isinstance(config["freeze_total"], bool):
        problems.append(f"{where}: totals_config freeze_total is {config['freeze_total']!r}; expected true or false")
    return problems


# ---------------------------------------------------------------- conditional formatting

def _rules(state: dict, store: str) -> list[dict]:
    container = state.get(store)
    if not isinstance(container, dict):
        return []
    rules = container.get("rules")
    return rules if isinstance(rules, list) else []


def _numeric_columns(props: dict, data_input: dict | None) -> list[dict]:
    """Grid columns with the kind of number they hold; Text and other non-number columns are marked."""
    records = {str(c.get("measureGuid")): c for c in (data_input or {}).get("columns", [])}
    out = []
    for column in grid_columns(props, data_input):
        record = records.get(column["id"]) or {}
        meta = record.get("columnMeta") or {}
        numeric = meta.get("data_type") == "Number"
        if column["kind"] == "DataInput":
            column_type = ((meta.get("measure_type") or {}).get("DataInput") or {}).get("column_type") or {}
            numeric = numeric and "Number" in column_type
        out.append({**column, "numeric": numeric and column["kind"] in ("Native", "DataInput", "Formula")})
    return out


def _resolve(columns: list[dict], header: Any, key: str, where: str, model_only: bool = False) -> dict:
    if not isinstance(header, str) or not header.strip():
        raise ChartSpecError(f"{where}: '{key}' must be a column header of the grid")
    hits = [c for c in columns if str(c["label"]).strip().lower() == header.strip().lower()]
    labels = [c["label"] for c in columns]
    if not hits:
        raise ChartSpecError(f"{where}: '{key}' {header!r} is not a column of this grid; columns are {labels}")
    if len(hits) > 1:
        raise ChartSpecError(f"{where}: '{key}' {header!r} names {len(hits)} columns; rename one first")
    if not hits[0]["numeric"]:
        raise ChartSpecError(f"{where}: '{key}' {header!r} is not a Number column (a Text or other column); "
                             "conditional formatting here takes Number columns only")
    if model_only and hits[0]["kind"] != "Native":
        # Rules written through the API on input and formula columns saved but never showed in the editor
        # (Dec 2026, also with the editor's null measure names); rules on model values did.
        raise ChartSpecError(f"{where}: '{key}' {header!r} is an input or formula column; conditional formatting "
                             "rules are supported on the grid's model value columns only (a column style can "
                             "format any column)")
    return hits[0]


def _rekey(value: Any, new_id: Callable[[], str]) -> None:
    """Fresh ids for the template's inactive bucket entries, so no two rules share one."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "id" and isinstance(item, str):
                value[key] = new_id()
            else:
                _rekey(item, new_id)
    elif isinstance(value, list):
        for item in value:
            _rekey(item, new_id)


def build_rule(request: Any, columns: list[dict], row_dimension: str | None, template: dict,
               where: str, new_id: Callable[[], str] = new_hex) -> dict:
    """One rule in the shape the probe saved; refuses anything the probe did not cover."""
    if not isinstance(request, dict):
        raise ChartSpecError(f"{where}: must be an object with keys from {sorted(RULE_KEYS)}")
    unknown = set(request) - RULE_KEYS
    if unknown:
        hint = ("; fonts, data bars, colour scales and icon sets are not supported yet"
                if unknown & {"font", "fontFamily", "dataBar", "colorScale", "iconSet"} else "")
        raise ChartSpecError(f"{where}: unknown keys {sorted(unknown)}; allowed: {sorted(RULE_KEYS)}{hint}")
    missing = [k for k in REQUIRED_RULE_KEYS if k not in request]
    if missing:
        raise ChartSpecError(f"{where}: give {missing}")
    name = request["name"]
    if not isinstance(name, str) or not name.strip():
        raise ChartSpecError(f"{where}: 'name' must be a non-empty string")
    target = _resolve(columns, request["column"], "column", where, model_only=True)
    tested = _resolve(columns, request.get("test", request["column"]), "test", where, model_only=True)
    operator = request["operator"]
    if operator not in OPERATORS:
        hint = " ('<>' means between in the editor, which is not supported here)" if operator == "<>" else ""
        raise ChartSpecError(f"{where}: 'operator' must be one of {list(OPERATORS)}{hint}; got {operator!r}")
    value = request["value"]
    if type(value) is bool or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ChartSpecError(f"{where}: 'value' must be a number (blank tests are not supported)")
    color, background = request.get("color"), request.get("background")
    styles = {key: request.get(key, False) for key in ("bold", "italic")}
    for key, value_ in styles.items():
        if not isinstance(value_, bool):
            raise ChartSpecError(f"{where}: '{key}' must be true or false")
    if color is None and background is None and not any(styles.values()):
        raise ChartSpecError(f"{where}: give 'color' (text), 'background', 'bold' or 'italic'")
    for key, value_ in (("color", color), ("background", background)):
        if value_ is not None and (not isinstance(value_, str) or not HEX_COLOR.match(value_)):
            raise ChartSpecError(f"{where}: '{key}' must be a hex colour like #A60000; got {value_!r}")
    icon = request.get("icon")
    if icon is not None and color is None:
        raise ChartSpecError(f"{where}: an icon takes the text 'color'; give 'color' too")
    if icon is not None and icon not in ICONS:
        raise ChartSpecError(f"{where}: 'icon' must be one of {list(ICONS)}; got {icon!r}")
    scopes = {}
    for key in ("rows", "columns"):
        scope = request.get(key, "both")
        if scope not in SCOPES:
            raise ChartSpecError(f"{where}: '{key}' must be one of {list(SCOPES)}; got {scope!r}")
        scopes[key] = scope
    rule = copy.deepcopy(template)
    _rekey(rule, new_id)
    rule.update({
        "name": f"{target['id']}{new_id()}",
        "displayName": name.strip(),
        "enabled": True,
        "newRule": True,
        "ruleType": "rule",
        "highlightedMeasure": target["id"],
        "highlightedMeasureName": target["label"],
        "basedOn": tested["id"],
        "basedOnMeasureName": tested["label"],
        "bubbleBasedOn": tested["id"],
        "highlightedRowMembers": None,
        "highlightedColumnMembers": None,
        "selectedColumnMeasures": None,
        "ruleFor": scopes["rows"],
        "columnRuleFor": scopes["columns"],
        "applyTextColor": color is not None,
        "applyBackgroundColor": background is not None,
        "color": color or template.get("color"),
        "isIconPresent": icon is not None,
        "icon": icon or "up",
        "iconColor": color or template.get("iconColor"),
        "iconPosition": "left",
    })
    condition = rule["conditions"][0]
    for key in CONDITION_MEASURE_KEYS:
        condition[key] = tested["id"]
    condition.update({"name": "Condition 0", "conditionType": "singleMeasure", "valueType": "static",
                      "operator": operator, "comparisonValue": value})
    rule["conditions"] = [condition]
    if background is not None:
        rule["background"] = background
    rule.update(styles)
    if isinstance(rule.get("ranking"), dict):
        rule["ranking"]["row_dimension_id"] = row_dimension
    return rule


def append_rules(props: dict, data_input: dict | None, requests: Any, template: dict | None = None,
                 new_id: Callable[[], str] = new_hex) -> list[dict]:
    """Append rules to both stores of the grid's visualState (in place). Returns a report per rule."""
    if not isinstance(requests, list) or not requests:
        raise ChartSpecError("'rules' must be a non-empty list of rules")
    state = props.setdefault("properties", {}).setdefault("visualState", {})
    for store in STORES:
        if state.get(store) is not None and not isinstance(state.get(store), dict):
            raise ChartSpecError(f"the grid's saved {store} is not an object; it is not changed by this script")
    names = {store: [r.get("name") for r in _rules(state, store)] for store in STORES}
    if any(state.get(store) is not None for store in STORES) and sorted(map(str, names["cfProps"])) != \
            sorted(map(str, names["jet_cfProps"])):
        raise ChartSpecError("the grid's cfProps and jet_cfProps hold different rules; rules are not added to a "
                             "grid whose two rule stores disagree (add \"ruleRepair\": true first)")
    columns = _numeric_columns(props, data_input)
    if not columns:
        raise ChartSpecError("the grid has no columns yet; fill it with plan_planning.py add-grid first")
    template = template or load_rule_asset()
    row_dims = state.get("rowDimensions") or []
    row_dimension = str(row_dims[-1].get("id")) if row_dims and row_dims[-1].get("id") is not None else None
    taken = {str(r.get("displayName", "")).strip().lower() for store in STORES for r in _rules(state, store)}
    built, report = [], []
    for i, request in enumerate(requests):
        where = f"rule {i + 1}"
        rule = build_rule(request, columns, row_dimension, template, where, new_id)
        key = rule["displayName"].lower()
        if key in taken:
            raise ChartSpecError(f"{where}: the grid already has a rule named {rule['displayName']!r}; pick "
                                 "another name, or change that rule with 'ruleEdits'")
        taken.add(key)
        used = {str(n) for store in STORES for n in names[store]} | {r["name"] for r in built}
        while rule["name"] in used:  # a rule's id must be unique in its store (check refuses repeats)
            rule["name"] = f"{rule['highlightedMeasure']}{new_id()}"
        built.append(rule)
        condition = rule["conditions"][0]
        report.append({"name": rule["displayName"], "id": rule["name"], "column": rule["highlightedMeasureName"],
                       "test": f"{rule['basedOnMeasureName']} {condition['operator']} {condition['comparisonValue']}",
                       "color": rule["color"] if rule["applyTextColor"] else None,
                       "background": rule.get("background") if rule["applyBackgroundColor"] else None,
                       "bold": rule.get("bold", False), "italic": rule.get("italic", False),
                       "icon": rule["icon"] if rule["isIconPresent"] else None,
                       "rows": rule["ruleFor"], "columns": rule["columnRuleFor"]})
    original = {store: copy.deepcopy(state.get(store)) for store in STORES}
    for store in STORES:  # a missing store starts as a copy of the other one (both hold the same rules)
        if not isinstance(state.get(store), dict):
            other = original["jet_cfProps" if store == "cfProps" else "cfProps"]
            state[store] = copy.deepcopy(other) if isinstance(other, dict) else {"enabled": True, "rules": []}
    for store in STORES:
        state[store].setdefault("rules", []).extend(copy.deepcopy(built))
    return report


def rule_problems(state: dict, where: str) -> list[str]:
    """Every rule's measure ids exist in manage_measures, and both stores hold the same rule names."""
    problems: list[str] = []
    managed = {str(m.get("id")) for m in state.get("manage_measures", [])}
    present = [store for store in STORES if state.get(store) is not None]
    for store in present:
        if not isinstance(state.get(store), dict):
            problems.append(f"{where}: {store} is not an object")
    if len(present) == 1 and _rules(state, present[0]):
        problems.append(f"{where}: {present[0]} has rules but {[s for s in STORES if s not in present][0]} "
                        "is missing; the two stores must mirror each other")
    names = {store: sorted(str(r.get("name")) for r in _rules(state, store)) for store in STORES}
    if len(present) == 2 and names["cfProps"] != names["jet_cfProps"]:
        problems.append(f"{where}: cfProps rules {names['cfProps']} differ from jet_cfProps rules "
                        f"{names['jet_cfProps']}")
    for store in present:
        for rule in _rules(state, store):
            label = rule.get("displayName") or rule.get("name")
            ids = [("highlightedMeasure", rule.get("highlightedMeasure")), ("basedOn", rule.get("basedOn"))]
            ids += [("condition basedOn", c.get("basedOn")) for c in rule.get("conditions") or []
                    if isinstance(c, dict)]
            for key, ident in ids:
                text = "" if ident is None else str(ident)
                if not text or text in managed:
                    continue
                hint = " (use the plain id, not M_<id>)" if text.startswith("M_") and text[2:] in managed else ""
                problems.append(f"{where}: {store} rule {label!r} {key} {text!r} is not in manage_measures{hint}")
    return problems


# ---------------------------------------------------------------- presentation

ICON_STYLES = ("gmate",)
HEADER_KEYS = {"height"}
LEAF_KEY_KEYS = {"ancestors", "leaf", "key"}
NUMERIC_TYPES = {"Int64", "Double", "Decimal"}
DESCRIPTOR_BUCKETS = {"rows": "Row", "columns": "Column", "ameasure": "ACMeasure"}
DESCRIPTOR_KEYS = ("aggregation_type", "bucket_type", "column_name", "column_type", "custom_name",
                   "external_data_type", "field_parameter_data_type", "group_data_type", "id", "name", "order",
                   "relationships", "source_type")
LOOKUP_AGGREGATIONS = {None: "None", "": "None", "none": "None", "sum": "Sum"}


def _table_state(state: dict) -> dict:
    table = state.get("tableState")
    if table is not None and not isinstance(table, dict):
        raise ChartSpecError("the grid's saved tableState is not an object; it is not changed by this script")
    table = state["tableState"] = dict(table or {})
    return table


def expand_columns(state: dict, value: Any) -> dict:
    """Open every column level: one Expanded entry per column dimension; other tableState keys are kept."""
    if value is not True:
        raise ChartSpecError("'expandColumns' takes only true; collapsing column levels is not supported")
    dims = state.get("columnDimensions") or []
    ids = [str(d.get("id")) for d in dims if isinstance(d, dict) and d.get("id") is not None]
    if not ids:
        raise ChartSpecError("'expandColumns': the grid has no column fields, so there is nothing to expand")
    if len(set(ids)) != len(ids) or len(ids) != len(dims):
        raise ChartSpecError("'expandColumns': the grid's columnDimensions ids are missing or repeated")
    state["columnExpandCollapse"] = {"columnExpandCollapse": {}, "expandColumnToLastLevel": True}
    _table_state(state)["columnHierarchyLevel"] = {i: {"collapsed": "Expanded"} for i in ids}
    return {"levels": [d.get("label") for d in dims]}


def set_icons(state: dict, value: Any) -> dict:
    if value not in ICON_STYLES:
        raise ChartSpecError(f"'icons' must be one of {list(ICON_STYLES)}; got {value!r}")
    table = _table_state(state)
    before = {k: table.get(k) for k in ("expandCollapseIcon", "columnExpandCollapseIcon")}
    table["expandCollapseIcon"] = table["columnExpandCollapseIcon"] = value
    return {"from": before, "to": value}


def set_header(state: dict, header: Any) -> dict:
    """The saved header height, in all four places (outer, container, element height and layout rows).
    Text is not changed; {"fit": true} (plan_grid_display.fit_header) measures it instead."""
    if not isinstance(header, dict) or set(header) != HEADER_KEYS:
        raise ChartSpecError("'header' must be {\"height\": <pixels>} or {\"fit\": true}; header text is set "
                             "with 'headerText'")
    height = header["height"]
    if type(height) is not int or height % 10 or not 30 <= height <= 400:
        raise ChartSpecError(f"'header' height must be a whole number of pixels from 30 to 400 in steps of 10 "
                             f"(30 fits one line); got {height!r}")
    title = state.get("chartCustomTitle")
    meta = (title.get("customTitle") or {}).get("containerMeta") if isinstance(title, dict) else None
    if not isinstance(meta, dict):
        raise ChartSpecError("'header': the grid has no saved header (chartCustomTitle.customTitle.containerMeta)")
    import plan_grid_display  # lazy: it imports this module
    before = title.get("customTitleHeight", meta.get("height"))
    plan_grid_display.sync_heights(title, title["customTitle"], height, strict=False)
    return {"from": before, "to": height,
            "warning": "the height is not fitted to the text: a header shorter than its text clips the second "
                       "line, a taller one leaves a gap above the grid"}


def add_measure_cards(props: dict, value: Any) -> dict:
    """One filter card at All per model measure in Values that has none yet; existing cards are kept."""
    if value is not True:
        raise ChartSpecError("'measureCards' takes only true; removing filter cards is not supported")
    p = props.setdefault("properties", {})
    assignments = p.get("pivotAssignments") or []
    cards = p.get("superFilterAssignments")
    if cards is not None and not isinstance(cards, list):
        raise ChartSpecError("the grid's saved superFilterAssignments is not a list; it is not changed here")
    cards = p["superFilterAssignments"] = list(cards or [])
    have = {str(a.get("id")) for c in cards if isinstance(c, dict) and c.get("isDefaultMeasure")
            for a in c.get("pivotAssignments") or [] if a.get("dataRoleType") == "Measure"}
    groupings = [a for a in assignments if a.get("bucketId") in ("rows", "columns")
                 and a.get("dataRoleType") == "Grouping"]
    added, skipped = [], []
    for a in assignments:
        if a.get("bucketId") != "ameasure":
            continue
        name = a.get("customName") or a.get("name") or a.get("columnName")
        if a.get("columnType") != "Measure" or a.get("sourceType") != "PowerBI":
            skipped.append({"name": name, "reason": "only model measures were verified; a summed column gets no card"})
        elif a.get("dataType") not in NUMERIC_TYPES:
            skipped.append({"name": name, "reason": f"{a.get('dataType')} is not a number type"})
        elif str(a.get("id")) in have:
            skipped.append({"name": name, "reason": "already has a card"})
        else:
            cards.append(_measure_card(a, groupings, name))
            have.add(str(a.get("id")))
            added.append(name)
    return {"added": added, "skipped": skipped}


def _measure_card(measure: dict, groupings: list[dict], name: str) -> dict:
    sort = {"columnId": measure["id"], "columnName": measure.get("columnName"), "direction": "ASC",
            "id": measure["id"]}
    configuration = {
        "alphaNumericValues": {"equalValue": None, "maxValue": None, "minValue": None},
        "enableNumericToFacet": False, "filterMode": "advanced", "filterOperator": "between", "hide": False,
        "isExpanded": False, "locked": False, "measureSearch": True, "name": name, "paneWidth": 200, "regex": "",
        "scale": "none", "selectAll": True, "sheetDataItemAggregationType": "sum", "singleSelect": False,
        "slider": False, "sort": [sort], "toolBarTrigger": False,
        "topN": {"displayOthers": True, "otherLabel": "Others", "rankMeasure": "", "rankMeasureLabel": "",
                 "rankMode": "TOP", "rankType": "value", "rankValue": 5},
        "visualType": "NUMERIC"}
    return {"bucketId": "ameasure", "configuration": configuration, "filter": [], "filterLevel": "visual",
            "id": f"filter_{uuid.uuid4()}", "isDaxMeasure": True, "isDefault": True, "isDefaultMeasure": True,
            "pivotAssignments": copy.deepcopy(groupings) + [copy.deepcopy(measure)], "position": "RIGHT"}


def _table_of(field_id: str) -> str:
    return field_id[:field_id.rindex("[")] if "[" in field_id else ""


def _row_field(rows: list[dict], ref: Any, key: str, owner: str = "'leafKey'") -> dict:
    if not isinstance(ref, str) or not ref.strip():
        raise ChartSpecError(f"{owner} {key}: give a row field as Table[Column] or a column name")
    ref = ref.strip()
    hits = [a for a in rows if ref.lower() in (str(a.get("id")).lower(), str(a.get("columnName")).lower())]
    names = [a.get("id") for a in rows]
    if not hits:
        raise ChartSpecError(f"{owner} {key} {ref!r} is not in the grid's rows; rows are {names}")
    if len(hits) > 1:
        raise ChartSpecError(f"{owner} {key} {ref!r} names {len(hits)} rows; give it as Table[Column]")
    return hits[0]


def _descriptor(a: dict) -> dict:
    agg = a.get("aggregationType")
    agg = LOOKUP_AGGREGATIONS.get(str(agg).lower() if agg is not None else None)
    if agg is None:
        raise ChartSpecError(f"'leafKey': {a.get('id')!r} has aggregation {a.get('aggregationType')!r}, which has "
                             "no verified lookup descriptor")
    return {"aggregation_type": agg, "bucket_type": DESCRIPTOR_BUCKETS[a["bucketId"]],
            "column_name": a.get("columnName"), "column_type": a.get("columnType"),
            "custom_name": a.get("customName"), "external_data_type": a.get("dataType"),
            "field_parameter_data_type": None, "group_data_type": None, "id": a.get("id"), "name": a.get("name"),
            "order": a.get("order"), "relationships": None, "source_type": a.get("sourceType")}


def _field_table(a: dict) -> str:
    return a.get("tableName") or _table_of(str(a.get("id")))


def _key_column(field: dict, ref: Any, catalog: dict, assignments: list[dict], label: str,
                owner_table: str = "the field's table") -> tuple[str, dict]:
    """(Table[Column] id, catalog field) of the key column the user named for one row field."""
    table = _field_table(field)
    if not isinstance(ref, str) or not ref.strip():
        raise ChartSpecError(f"{label} must be the key column the user named, in {owner_table}")
    key = ref.strip()
    if "[" in key and key.endswith("]"):
        if _table_of(key) != table:
            raise ChartSpecError(f"{label} {key!r} is not in {owner_table} {table!r}")
        key = key[len(table) + 1:-1]
    hits = [f for f in catalog["fields"] if f.get("kind") == "column" and str(f.get("table")) == table
            and str(f.get("name")).lower() == key.lower()]
    if not hits:
        raise ChartSpecError(f"{label} {key!r} is not a column of {table!r} in the model")
    key_id = f"{table}[{hits[0]['name']}]"
    if any(str(a.get("id")) == key_id for a in assignments):
        raise ChartSpecError(f"{label} {key_id} is already a field of the grid; name a column that is not")
    return key_id, hits[0]


def _write_keys(props: dict, assignments: list[dict], keyed: list[tuple[dict, str, dict]], skipped: list[dict],
                owner: str) -> tuple[dict, bool]:
    """Write `dimension_id_mapping` for the keyed and skipped row fields; returns (mappings, changed).

    The pivot holds one descriptor per grid field, then one per key column, deepest keyed row first.
    Each key descriptor copies the deepest keyed row's descriptor (its order too) with the key
    column's id, names and data type: the single-key shape the editor saves, and the two-key body a
    probe saved exactly as sent (December 2026)."""
    state = props.setdefault("properties", {}).setdefault("visualState", {})
    axes = [a for a in assignments if a.get("bucketId") in ("rows", "columns")]
    if any(a.get("sourceType") != "PowerBI" for a in axes):
        raise ChartSpecError(f"{owner} needs every row and column field to come from the model")
    mappings = {str(a["id"]): {"Skip": {}} for a in skipped}
    for field, key_id, _ in keyed:
        mappings[str(field["id"])] = {"ID": key_id}
    pivot = [_descriptor(a) for a in assignments]
    ordered = sorted(keyed, key=lambda k: -(k[0].get("order") or 0))
    deepest = _descriptor(ordered[0][0])
    for _, key_id, key_field in ordered:
        pivot.append({**deepest, "id": key_id, "column_name": key_field["name"], "name": key_field["name"],
                      "custom_name": None, "external_data_type": key_field.get("dataType"), "column_type": "Column"})
    existing = state.get("dimension_id_mapping")
    if existing is not None and not isinstance(existing, dict):
        raise ChartSpecError("the grid's saved dimension_id_mapping is not an object; it is not changed here")
    old = (existing or {}).get("mappings") or {}
    if old and old != mappings:
        raise ChartSpecError(f"the grid already has key settings {old}; changing them would re-key values users "
                             "already typed, which is not supported")
    state["dimension_id_mapping"] = {"mappings": mappings, "pivot": pivot}
    return mappings, old != mappings


def _key_inputs(props: dict, catalog: dict | None, owner: str) -> tuple[list[dict], list[dict]]:
    if not isinstance(catalog, dict) or not isinstance(catalog.get("fields"), list):
        raise ChartSpecError(f"{owner} needs --fields (the output of plan_chart.py fields) to check the key column")
    p = props.setdefault("properties", {})
    p.setdefault("visualState", {})
    assignments = [a for a in p.get("pivotAssignments") or [] if a.get("bucketId") in DESCRIPTOR_BUCKETS]
    return assignments, [a for a in assignments if a.get("bucketId") == "rows"]


def set_leaf_key(props: dict, request: Any, catalog: dict | None) -> dict:
    """The leaf row keeps the user's key column; its same-table ancestors are left out of the key (Skip)."""
    if not isinstance(request, dict) or set(request) != LEAF_KEY_KEYS:
        raise ChartSpecError("'leafKey' must be {\"ancestors\": [...], \"leaf\": ..., \"key\": ...}; "
                             "the key column is the user's choice and is never guessed")
    assignments, rows = _key_inputs(props, catalog, "'leafKey'")
    leaf = _row_field(rows, request["leaf"], "leaf")
    table = _field_table(leaf)
    ancestors = request["ancestors"]
    if not isinstance(ancestors, list) or not ancestors:
        raise ChartSpecError("'leafKey' ancestors must be a non-empty list of the row fields above the leaf")
    skipped = []
    for ref in ancestors:
        a = _row_field(rows, ref, "ancestor")
        if a is leaf or a in skipped:
            raise ChartSpecError(f"'leafKey' ancestor {a.get('id')!r} is repeated or is the leaf itself")
        if _field_table(a) != table:
            raise ChartSpecError(f"'leafKey' ancestor {a.get('id')!r} is not in the leaf's table {table!r}; "
                                 "only same-table ancestors can leave the key")
        if (a.get("order") or 0) >= (leaf.get("order") or 0):
            raise ChartSpecError(f"'leafKey' ancestor {a.get('id')!r} is not above the leaf in the rows")
        skipped.append(a)
    key_id, key_field = _key_column(leaf, request["key"], catalog, assignments, "'leafKey' key", "the leaf's table")
    mappings, changed = _write_keys(props, assignments, [(leaf, key_id, key_field)], skipped, "'leafKey'")
    return {"leaf": leaf["id"], "key": key_id, "skipped": [a["id"] for a in skipped], "changed": changed}


def set_keys(props: dict, keys: Any, skip: Any, catalog: dict | None) -> dict:
    """Key several row fields by the key columns the user named; `skip` leaves row fields out of the key.

    `keys` is {row field: key column} (a column name of the field's own table or Table[Column]);
    `skip` an optional list of row fields, each with a keyed row field of its table below it."""
    if not isinstance(keys, dict) or not keys:
        raise ChartSpecError("'keys' must be an object of row field to key column, such as {\"Market\": "
                             "\"MarketID\", \"SKU\": \"ProductID\"}; the key columns are the user's choice and "
                             "are never guessed")
    assignments, rows = _key_inputs(props, catalog, "'keys'")
    column_fields = [a for a in assignments if a.get("bucketId") == "columns"]
    keyed: list[tuple[dict, str, dict]] = []
    for ref, column in keys.items():
        lowered = str(ref).strip().lower()
        if any(lowered in (str(a.get("id")).lower(), str(a.get("columnName")).lower()) for a in column_fields):
            raise ChartSpecError(f"'keys' field {ref!r} is a column field; only row fields take a key here")
        field = _row_field(rows, ref, "field", "'keys'")
        if any(field is k[0] for k in keyed):
            raise ChartSpecError(f"'keys' field {field.get('id')!r} is listed twice")
        key_id, key_field = _key_column(field, column, catalog, assignments, f"'keys' {field.get('id')} key")
        clash = [k[0].get("id") for k in keyed if k[1] == key_id]
        if clash:
            raise ChartSpecError(f"'keys' {key_id} is the key of {clash[0]!r} and {field.get('id')!r}; give each "
                                 "field its own key column")
        keyed.append((field, key_id, key_field))
    if skip is None:
        skip = []
    if not isinstance(skip, list):
        raise ChartSpecError("'skip' must be a list of row fields left out of the key")
    skipped: list[dict] = []
    for ref in skip:
        a = _row_field(rows, ref, "field", "'skip'")
        if a in skipped or any(a is k[0] for k in keyed):
            raise ChartSpecError(f"'skip' field {a.get('id')!r} is repeated or has a key in 'keys'")
        below = [k for k in keyed if _field_table(k[0]) == _field_table(a)
                 and (k[0].get("order") or 0) > (a.get("order") or 0)]
        if not below:
            raise ChartSpecError(f"'skip' field {a.get('id')!r} has no keyed row field of its table "
                                 f"{_field_table(a)!r} below it; a field left out of the key needs one")
        skipped.append(a)
    mappings, changed = _write_keys(props, assignments, keyed, skipped, "'keys'")
    return {"keys": {str(k[0]["id"]): k[1] for k in keyed}, "skipped": [a["id"] for a in skipped],
            "changed": changed}


def presentation_problems(props: dict, where: str) -> list[str]:
    """Offline checks for expansion, icons, header height, measure cards and leaf keys."""
    problems: list[str] = []
    p = props.get("properties", {})
    state = p.get("visualState") or {}
    dims = {str(d.get("id")) for d in state.get("columnDimensions") or [] if isinstance(d, dict)}
    expand = state.get("columnExpandCollapse")
    if isinstance(expand, dict) and expand.get("expandColumnToLastLevel") and not dims:
        problems.append(f"{where}: columnExpandCollapse expands columns but the grid has no column fields")
    table = state.get("tableState")
    if table is not None and not isinstance(table, dict):
        problems.append(f"{where}: tableState is not an object")
        table = {}
    levels = (table or {}).get("columnHierarchyLevel") or {}
    unknown = sorted(str(k) for k in levels if str(k) not in dims) if isinstance(levels, dict) else []
    if unknown:
        problems.append(f"{where}: tableState.columnHierarchyLevel names {unknown}, not columnDimensions ids")
    for key in ("expandCollapseIcon", "columnExpandCollapseIcon"):
        if key in (table or {}) and not isinstance(table[key], str):
            problems.append(f"{where}: tableState.{key} is {table[key]!r}; expected a style name")
    title = state.get("chartCustomTitle")
    if isinstance(title, dict) and "customTitleHeight" in title:
        meta = (title.get("customTitle") or {}).get("containerMeta") or {}
        if meta.get("height") != title["customTitleHeight"]:
            problems.append(f"{where}: header customTitleHeight {title['customTitleHeight']!r} differs from "
                            f"customTitle.containerMeta.height {meta.get('height')!r}")
    values = {str(a.get("id")) for a in p.get("pivotAssignments") or [] if a.get("bucketId") == "ameasure"}
    for card in p.get("superFilterAssignments") or []:
        if not isinstance(card, dict) or not card.get("isDefaultMeasure"):
            continue
        measures = [str(a.get("id")) for a in card.get("pivotAssignments") or [] if a.get("dataRoleType") == "Measure"]
        if len(measures) != 1 or measures[0] not in values:
            problems.append(f"{where}: measure filter card {card.get('id')!r} names {measures}, not one Values field")
    mapping = state.get("dimension_id_mapping")
    if isinstance(mapping, dict) and mapping.get("mappings"):
        problems += _mapping_problems(p, mapping, where)
    return problems


def _mapping_problems(p: dict, mapping: dict, where: str) -> list[str]:
    problems = []
    axes = {str(a.get("id")): a for a in p.get("pivotAssignments") or [] if a.get("bucketId") in ("rows", "columns")}
    descriptors = {str(d.get("id")): d for d in mapping.get("pivot") or [] if isinstance(d, dict)}
    mappings = mapping["mappings"]
    kept_tables = {_table_of(f) for f, s in mappings.items() if isinstance(s, dict) and set(s) == {"ID"}}
    owners: dict[str, list[str]] = {}
    for field, strategy in mappings.items():
        if isinstance(strategy, dict) and set(strategy) == {"ID"}:
            owners.setdefault(str(strategy["ID"]), []).append(field)
    for key, fields in owners.items():
        if len(fields) > 1:
            problems.append(f"{where}: dimension_id_mapping uses {key!r} as the key of {fields}; each field needs "
                            "its own key column")
    for field, strategy in mappings.items():
        if field not in axes:
            problems.append(f"{where}: dimension_id_mapping maps {field!r}, which is not a row or column field")
        if not isinstance(strategy, dict) or set(strategy) not in ({"ID"}, {"Skip"}):
            problems.append(f"{where}: dimension_id_mapping {field!r} has {strategy!r}; expected ID or Skip")
            continue
        needed = [field] + ([str(strategy["ID"])] if "ID" in strategy else [])
        if "ID" in strategy and _table_of(str(strategy["ID"])) != _table_of(field):
            problems.append(f"{where}: dimension_id_mapping key {strategy['ID']!r} is not in {field!r}'s table")
        if "Skip" in strategy and _table_of(field) not in kept_tables:
            problems.append(f"{where}: dimension_id_mapping leaves {field!r} out of the key, but no field of its "
                            "table keeps an ID key")
        for ident in needed:
            d = descriptors.get(ident)
            if d is None or any(k not in d for k in DESCRIPTOR_KEYS):
                problems.append(f"{where}: dimension_id_mapping pivot has no complete descriptor for {ident!r}")
    return problems


# ---------------------------------------------------------------- column styles

STYLE_KEYS = {"column", "bold", "italic", "color", "background"}
STYLE_CODES = {"bold": "1", "italic": "2", "color": "3", "background": "5"}  # formatConfig operation keys


def add_column_styles(props: dict, data_input: dict | None, requests: Any) -> list[dict]:
    """Append a static style to whole columns: formatConfig.measure[<column id>][] = {order, format}.

    Operation keys are the editor's: "1" bold, "2" italic, "3" text colour, "5" background. Each new
    operation takes the next order (formatSize) after every existing operation; nothing is replaced.
    """
    if not isinstance(requests, list) or not requests:
        raise ChartSpecError("'columnStyles' must be a non-empty list of {column, bold, italic, color, background}")
    state = props.setdefault("properties", {}).setdefault("visualState", {})
    config = state.get("formatConfig")
    if config is not None and not isinstance(config, dict):
        raise ChartSpecError("the grid's saved formatConfig is not an object; it is not changed by this script")
    config = state["formatConfig"] = dict(config or {})
    orders = [e.get("order") for scope in config.values() if isinstance(scope, dict)
              for entries in scope.values() if isinstance(entries, list) for e in entries if isinstance(e, dict)]
    if any(type(n) is not int or n < 0 for n in orders):
        raise ChartSpecError("the grid's formatConfig has an operation without a whole-number order")
    size = config.get("formatSize", 0)
    if type(size) is not int or size < 0:
        raise ChartSpecError("the grid's formatConfig.formatSize is not a whole number")
    size = max([size, *[n + 1 for n in orders]])
    measures = config.get("measure")
    if measures is not None and not isinstance(measures, dict):
        raise ChartSpecError("the grid's saved formatConfig.measure is not an object")
    measures = config["measure"] = {k: list(v) for k, v in (measures or {}).items()}
    columns = _numeric_columns(props, data_input)
    report = []
    for i, request in enumerate(requests):
        where = f"column style {i + 1}"
        if not isinstance(request, dict) or set(request) - STYLE_KEYS:
            raise ChartSpecError(f"{where}: allowed keys are {sorted(STYLE_KEYS)}; fonts, sizes and number formats "
                                 "are not supported yet")
        target = _resolve(columns, request.get("column"), "column", where)
        fmt = {}
        for key in ("bold", "italic"):
            if key in request:
                if not isinstance(request[key], bool):
                    raise ChartSpecError(f"{where}: '{key}' must be true or false")
                fmt[STYLE_CODES[key]] = request[key]
        for key in ("color", "background"):
            if key in request:
                if not isinstance(request[key], str) or not HEX_COLOR.match(request[key]):
                    raise ChartSpecError(f"{where}: '{key}' must be a hex colour like #1F4E79; got {request[key]!r}")
                fmt[STYLE_CODES[key]] = request[key]
        if not fmt:
            raise ChartSpecError(f"{where}: give at least one of bold, italic, color or background")
        measures.setdefault(target["id"], []).append({"format": fmt, "order": size})
        report.append({"column": target["label"], "id": target["id"], "order": size, "format": fmt})
        size += 1
    config["formatSize"] = size
    return report
