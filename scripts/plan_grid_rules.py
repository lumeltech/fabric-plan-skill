"""Data input rules for a Planning grid (a module of plan_planning.py, `format` option `inputRules`).

A rule is one record in the grid's `visualState.data_input_rules` list. The record shape is the
one the Planning editor saves (`id` = `rule_id`, a decimal string; `name`; `rule_type`; `rows`,
`columns` and `measures` selectors; `is_disabled`). The editor also stores who created and
updated the rule; this module never writes user identities.

Rule types written here:

- **distribute**: a value typed on a parent is spread to its children in proportion to another
  measure of the same grid (`Distribute.operation.Column|Row`, `apply_to_dimensions` "All",
  `reference.MeasureIdWithReference.measure.Measure` = the weight measure id). Across rows the
  weights come from the current year (`weights_from.Period` "CurrentYear").
- **lock**: the selected inputs cannot be edited (`Lock.all_children`).
- **minMax**: the selected inputs only accept values in a range; each bound is a static number
  (`Static`), another Number column (`Measure.measure` = its id) or a number page parameter
  (`Variable.variable` = its `CALC_VARIABLE_` id, `value` = its current value).

Other weight sources (previous periods, columns, manual weights) are refused. Existing rules are
never changed. Standard library only.
"""

from __future__ import annotations

import copy
from typing import Any

import plan_grid_columns
from plan_chart import ChartSpecError

RULE_KEYS = {
    "distribute": {"name", "type", "measures", "by", "across"},
    "lock": {"name", "type", "measures", "allChildren"},
    "minMax": {"name", "type", "measures", "min", "max"},
}
ACROSS = {"columns": "Column", "rows": "Row"}
RULE_TYPES = {"Distribute", "Lock", "MinMax"}


def _columns_by_label(props: dict, data_input: dict | None) -> dict[str, dict]:
    columns = plan_grid_columns.grid_columns(props, data_input)
    return {str(c["label"]).strip().lower(): c for c in columns if c.get("label") is not None}


def _column(columns: dict[str, dict], label: Any, where: str) -> dict:
    if not isinstance(label, str) or not label.strip():
        raise ChartSpecError(f"{where}: a column is named by its label")
    column = columns.get(label.strip().lower())
    if column is None:
        raise ChartSpecError(f"{where}: the grid has no column {label!r}; its columns are "
                             f"{[c['label'] for c in columns.values()]}")
    return column


def _spreads(data_input: dict | None, column_id: str) -> bool:
    """Whether a Number input accepts a value on a parent row (distribute_parent_value_to_children)."""
    for record in (data_input or {}).get("columns", []):
        if str(record.get("measureGuid") or (record.get("columnMeta") or {}).get("id")) == column_id:
            body = ((record.get("columnMeta") or {}).get("measure_type") or {}).get("DataInput") or {}
            number = (body.get("column_type") or {}).get("Number") or {}
            return number.get("distribute_parent_value_to_children") is True
    return False


def _targets(request: dict, columns: dict[str, dict], kind: str, where: str,
             data_input: dict | None = None) -> list[str]:
    labels = request.get("measures")
    if not isinstance(labels, list) or not labels:
        raise ChartSpecError(f"{where}: 'measures' must list the input columns the rule applies to")
    ids = []
    for label in labels:
        column = _column(columns, label, where)
        if column["kind"] != "DataInput":
            raise ChartSpecError(f"{where}: {column['label']!r} is a {column['kind']} column; rules apply to "
                                 "input columns only")
        if kind != "lock" and column["valueType"] != "Number":
            raise ChartSpecError(f"{where}: {column['label']!r} is a {column['valueType']} input; {kind} rules "
                                 "apply to Number inputs only")
        if column["id"] in ids:
            raise ChartSpecError(f"{where}: {column['label']!r} is listed twice")
        if kind == "distribute" and not _spreads(data_input, column["id"]):
            raise ChartSpecError(f"{where}: {column['label']!r} does not take a value on parent rows "
                                 "(it was added with \"distribute\": false), so the editor never spreads it; "
                                 "a spread rule needs an input added with \"distribute\": true")
        ids.append(column["id"])
    return ids


def _bound(value: Any, key: str, where: str, columns: dict[str, dict], parameters: dict[str, dict]) -> dict:
    """A static number, another Number column ({"column": label}) or a number parameter ({"parameter": name})."""
    if isinstance(value, dict) and set(value) == {"column"}:
        column = _column(columns, value["column"], where)
        if column["valueType"] != "Number":
            raise ChartSpecError(f"{where}: '{key}' column {column['label']!r} is not a Number column")
        return {"Measure": {"is_exclusive": False, "measure": column["id"]}}
    if isinstance(value, dict) and set(value) == {"parameter"}:
        parameter = parameters.get(str(value["parameter"]).strip().lower())
        if not parameter or parameter.get("valueType") != "number":
            raise ChartSpecError(f"{where}: '{key}' parameter {value['parameter']!r} is not a number parameter of "
                                 f"this grid; number parameters are {sorted(k for k, v in parameters.items() if v.get('valueType') == 'number')}")
        return {"Variable": {"is_exclusive": False, "value": parameter["value"], "variable": parameter["id"]}}
    if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))):
        raise ChartSpecError(f"{where}: '{key}' must be a number, {{\"column\": ...}}, {{\"parameter\": ...}} or null")
    return {"Static": {"is_exclusive": False, "value": value}}


def rule_type(request: dict, columns: dict[str, dict], targets: list[str], where: str,
              parameters: dict[str, dict] | None = None) -> dict:
    kind = request["type"]
    if kind == "lock":
        all_children = request.get("allChildren", False)
        if not isinstance(all_children, bool):
            raise ChartSpecError(f"{where}: 'allChildren' must be true or false")
        return {"Lock": {"all_children": all_children}}
    if kind == "minMax":
        low, high = request.get("min"), request.get("max")
        if low is None and high is None:
            raise ChartSpecError(f"{where}: give 'min', 'max' or both")
        rule = {"MinMax": {"max": _bound(high, "max", where, columns, parameters or {}),
                           "min": _bound(low, "min", where, columns, parameters or {})}}
        for bound in rule["MinMax"].values():
            if bound.get("Measure", {}).get("measure") in targets:
                raise ChartSpecError(f"{where}: an input cannot bound itself")
        if isinstance(low, (int, float)) and isinstance(high, (int, float)) and low > high:
            raise ChartSpecError(f"{where}: 'min' {low} is above 'max' {high}")
        return rule
    across = request.get("across")
    if across not in ACROSS:
        raise ChartSpecError(f"{where}: 'across' must be \"columns\" or \"rows\"; other weight sources "
                             "(previous periods, a column, manual weights) are not supported")
    weight = _column(columns, request.get("by"), where)
    if weight["valueType"] != "Number":
        raise ChartSpecError(f"{where}: the weight column {weight['label']!r} is not a Number column")
    if weight["id"] in targets:
        raise ChartSpecError(f"{where}: {weight['label']!r} cannot weight itself")
    # Optional members written as the editor saves them (explicit nulls, Dec 2026).
    reference: dict[str, Any] = {"measure": {"Measure": weight["id"]}}
    if across == "rows":
        reference.update(operation=None, weights_from={"Period": "CurrentYear"})
    else:
        reference.update(weights_from_period=None, weights_from_row=None)
    return {"Distribute": {"operation": {ACROSS[across]: {"apply_to_dimensions": "All",
                                                          "reference": {"MeasureIdWithReference": reference}}}}}


def _next_id(rules: list[dict]) -> int:
    taken = [int(str(r.get(k))) for r in rules for k in ("id", "rule_id") if str(r.get(k, "")).isdigit()]
    return max(taken, default=0) + 1


def append_input_rules(props: dict, data_input: dict | None, requests: Any) -> list[dict]:
    """Append data input rules to the grid's visualState (in place). Returns a report per rule."""
    if not isinstance(requests, list) or not requests:
        raise ChartSpecError("'inputRules' must be a non-empty list of rules")
    state = props.setdefault("properties", {}).setdefault("visualState", {})
    existing = state.get("data_input_rules")
    if existing is not None and not isinstance(existing, list):
        raise ChartSpecError("the grid's saved data_input_rules is not a list; it is not changed by this script")
    rules = copy.deepcopy(existing or [])
    columns = _columns_by_label(props, data_input)
    values = state.get("calculatedVariables") or {}
    parameters = {str(v.get("label", "")).strip().lower(): {**v, "value": (values.get(v.get("id")) or {}).get("value")}
                  for v in state.get("globalVariables") or [] if isinstance(v, dict) and v.get("id")}
    taken = {str(r.get("name", "")).strip().lower() for r in rules}
    report = []
    for i, request in enumerate(requests):
        where = f"input rule {i + 1}"
        if not isinstance(request, dict) or request.get("type") not in RULE_KEYS:
            raise ChartSpecError(f"{where}: 'type' must be one of {sorted(RULE_KEYS)}")
        unknown = set(request) - RULE_KEYS[request["type"]]
        if unknown:
            raise ChartSpecError(f"{where}: unknown keys {sorted(unknown)} for a {request['type']} rule")
        name = request.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ChartSpecError(f"{where}: give the rule a 'name'")
        if name.strip().lower() in taken:
            raise ChartSpecError(f"{where}: the grid already has a rule named {name!r}; existing rules are never "
                                 "changed, so pick another name")
        taken.add(name.strip().lower())
        targets = _targets(request, columns, request["type"], where, data_input)
        ident = str(_next_id(rules))
        rules.append({"columns": "All", "id": ident, "is_disabled": False, "measures": {"SelectedMeasures": targets},
                      "name": name.strip(), "rows": "All", "rule_id": ident,
                      "rule_type": rule_type(request, columns, targets, where, parameters)})
        report.append({"name": name.strip(), "id": ident, "type": request["type"],
                       "measures": request["measures"]})
    state["data_input_rules"] = rules
    return report


def input_rule_problems(state: dict, where: str) -> list[str]:
    rules = state.get("data_input_rules")
    if rules is None:
        return []
    if not isinstance(rules, list):
        return [f"{where}: data_input_rules is not a list"]
    problems: list[str] = []
    measures = {str(m.get("id")) for m in state.get("manage_measures", [])}
    seen: set[str] = set()
    for rule in rules:
        ident = str(rule.get("id"))
        if ident in seen:
            problems.append(f"{where}: two data input rules have id {ident!r}")
        seen.add(ident)
        kind = rule.get("rule_type") or {}
        if not isinstance(kind, dict) or len(kind) != 1 or next(iter(kind)) not in RULE_TYPES:
            continue  # rule types this script never writes are left to the service
        selected = rule.get("measures")
        if isinstance(selected, dict):
            for m in selected.get("SelectedMeasures", []):
                if str(m) not in measures:
                    problems.append(f"{where}: data input rule {ident!r} applies to {m!r}, which is not a grid column")
        for bound in (kind.get("MinMax") or {}).values():
            measure = (bound or {}).get("Measure", {}).get("measure") if isinstance(bound, dict) else None
            if measure is not None and str(measure) not in measures:
                problems.append(f"{where}: data input rule {ident!r} is bounded by {measure!r}, which is not a grid "
                                "column")
        dist = kind.get("Distribute", {}).get("operation", {}) if "Distribute" in kind else {}
        for axis in dist.values():
            weight = (((axis or {}).get("reference") or {}).get("MeasureIdWithReference") or {}).get("measure", {})
            if "Measure" in weight and str(weight["Measure"]) not in measures:
                problems.append(f"{where}: data input rule {ident!r} is weighted by {weight['Measure']!r}, which "
                                "is not a grid column")
    return problems
