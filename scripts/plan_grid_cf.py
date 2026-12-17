"""Repair, change, reorder and delete a Planning grid's conditional formatting rules
(a module of plan_planning.py `format`, options `ruleRepair` and `ruleEdits`, and of `check`).

A grid keeps its rules twice, in `visualState.cfProps.rules` and `visualState.jet_cfProps.rules`
(plan_grid_format.py appends to both). Every saved grid so far holds the same list, in the same
order, in both stores (probe readbacks, December 2026). A rule's stable id is its `name` (the
editor's own rules use eight capitals, the script's the target column id plus twelve hex digits);
`displayName` is the label shown in the editor's rule list. Rules carry no order key: the order is
the list position, and it is the same in both stores.

- `ruleRepair` re-syncs the two stores when one is missing, empty or behind the other (one store's
  ids are the other's in the same order, with the same content). Ids, order and every rule key are
  copied as saved. Stores that disagree any other way (each has rules the other lacks, the same
  rules in another order, or one rule with different content) are refused, unless the request
  names the store to copy from (`{"from": "cfProps"}` or `{"from": "jet_cfProps"}`); the report
  then lists what the other store loses.
- `ruleEdits` changes a rule (condition, colours, style, scope, target or tested column, label),
  moves it, or deletes it, in both stores at once. A rule is picked by its 1-based position, its
  id or its label (`list` prints all three).

Built offline from saved shapes; which store the editor's Manage Rules list reads is not
confirmed. Standard library only.
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import sys
from pathlib import Path
from typing import Any

from plan_chart import ChartSpecError
import plan_grid_format as fmt

STORES = fmt.STORES
EDIT_KEYS = {"rule", "set", "moveTo", "delete"}
SET_KEYS = {"name", "column", "test", "operator", "value", "color", "background", "bold", "italic", "icon", "rows",
            "columns"}
REPAIR_KEYS = {"from"}


# ---------------------------------------------------------------- reading

def _other(store: str) -> str:
    return "jet_cfProps" if store == "cfProps" else "cfProps"


def _containers(state: dict) -> dict[str, dict | None]:
    out = {}
    for store in STORES:
        value = state.get(store)
        if value is not None and not isinstance(value, dict):
            raise ChartSpecError(f"the grid's saved {store} is not an object; it is not changed by this script")
        if isinstance(value, dict) and value.get("rules") is not None and not isinstance(value.get("rules"), list):
            raise ChartSpecError(f"the grid's saved {store}.rules is not a list; it is not changed by this script")
        out[store] = value
    return out


def _ids(rules: list) -> list[str]:
    return [str(r.get("name")) if isinstance(r, dict) else repr(r) for r in rules]


def _duplicates(ids: list[str]) -> list[str]:
    return sorted({i for i in ids if ids.count(i) > 1})


def _labels(state: dict) -> dict[str, str]:
    return {str(m.get("id")): m.get("label") for m in state.get("manage_measures") or []}


def summary(rule: dict, index: int, labels: dict[str, str] | None = None) -> dict:
    """What the report shows for one rule: its position, id, label, column, test and style."""
    labels = labels or {}
    conditions = rule.get("conditions") if isinstance(rule.get("conditions"), list) else []
    first = conditions[0] if conditions and isinstance(conditions[0], dict) else {}
    target, tested = str(rule.get("highlightedMeasure")), str(rule.get("basedOn"))
    out = {"index": index, "id": rule.get("name"), "name": rule.get("displayName"),
           "column": labels.get(target, rule.get("highlightedMeasureName")),
           "test": (f"{labels.get(tested, rule.get('basedOnMeasureName'))} {first.get('operator')} "
                    f"{first.get('comparisonValue')}" if _simple(rule) else f"{rule.get('ruleType')} rule"),
           "color": rule.get("color") if rule.get("applyTextColor") else None,
           "background": rule.get("background") if rule.get("applyBackgroundColor") else None,
           "bold": rule.get("bold", False), "italic": rule.get("italic", False),
           "icon": rule.get("icon") if rule.get("isIconPresent") else None,
           "rows": rule.get("ruleFor"), "columns": rule.get("columnRuleFor")}
    if rule.get("enabled") is False:
        out["enabled"] = False
    return out


def _simple(rule: dict) -> bool:
    """One static numeric condition: the only rule shape plan-cli builds and changes."""
    conditions = rule.get("conditions")
    return (rule.get("ruleType", "rule") == "rule" and isinstance(conditions, list) and len(conditions) == 1
            and isinstance(conditions[0], dict) and conditions[0].get("conditionType") == "singleMeasure"
            and conditions[0].get("valueType") == "static")


def compare(state: dict) -> dict:
    """How the two stores relate: inStep, or which store is behind, or why they can't be reconciled."""
    containers = _containers(state)
    rules = {s: (containers[s] or {}).get("rules") or [] for s in STORES}
    ids = {s: _ids(rules[s]) for s in STORES}
    out: dict[str, Any] = {"ids": ids, "duplicates": {s: _duplicates(ids[s]) for s in STORES if _duplicates(ids[s])}}
    if out["duplicates"]:
        out["reason"] = f"a store repeats a rule id: {out['duplicates']}"
        return out
    if rules["cfProps"] == rules["jet_cfProps"]:
        out["inStep"] = True
        return out
    by_id = {s: {i: r for i, r in zip(ids[s], rules[s])} for s in STORES}
    common = [i for i in ids["cfProps"] if i in by_id["jet_cfProps"]]
    out["onlyIn"] = {s: [i for i in ids[s] if i not in by_id[_other(s)]] for s in STORES}
    out["contentDiffers"] = [i for i in common if by_id["cfProps"][i] != by_id["jet_cfProps"][i]]
    out["orderDiffers"] = common != [i for i in ids["jet_cfProps"] if i in by_id["cfProps"]]
    for source in STORES:
        behind = _other(source)
        if not out["onlyIn"][behind] and out["onlyIn"][source] and not out["contentDiffers"] \
                and not out["orderDiffers"]:
            out["source"] = source
            return out
    reasons = []
    if out["onlyIn"]["cfProps"] and out["onlyIn"]["jet_cfProps"]:
        reasons.append(f"each store has rules the other lacks (cfProps only {out['onlyIn']['cfProps']}, "
                       f"jet_cfProps only {out['onlyIn']['jet_cfProps']})")
    if out["orderDiffers"]:
        reasons.append("the shared rules are in a different order")
    if out["contentDiffers"]:
        reasons.append(f"rules {out['contentDiffers']} have different content")
    out["reason"] = "; ".join(reasons) or "the stores differ"
    return out


def list_rules(state: dict) -> dict:
    """Read-only view of a grid's rules: one list when both stores agree, else both lists and why."""
    view = compare(state)
    labels = _labels(state)
    containers = _containers(state)
    if view.get("inStep"):
        rules = (containers["cfProps"] or containers["jet_cfProps"] or {}).get("rules") or []
        return {"inStep": True, "rules": [summary(r, i + 1, labels) for i, r in enumerate(rules)]}
    out = {"inStep": False, "repair": ("ruleRepair copies " + view["source"] + " into " + _other(view["source"])
                                       if view.get("source") else "refused: " + view["reason"])}
    for store in STORES:
        rules = (containers[store] or {}).get("rules")
        out[store] = None if containers[store] is None else [summary(r, i + 1, labels)
                                                              for i, r in enumerate(rules or [])]
    return out


# ---------------------------------------------------------------- repair

def repair_rules(state: dict, request: Any) -> dict:
    """Copy the store that is ahead into the one that is behind (in place). Returns the report."""
    if request is True:
        source = None
    elif isinstance(request, dict) and not set(request) - REPAIR_KEYS:
        source = request.get("from")
        if source not in STORES:
            raise ChartSpecError(f"ruleRepair 'from' must be one of {list(STORES)}; got {source!r}")
    else:
        raise ChartSpecError("'ruleRepair' must be true, or {\"from\": \"cfProps\" | \"jet_cfProps\"} to copy "
                             "one rule list over the other")
    view = compare(state)
    containers = _containers(state)
    labels = _labels(state)
    if view.get("duplicates"):
        raise ChartSpecError(f"ruleRepair: {view['reason']}; send nothing and report it")
    if source is None:
        if view.get("inStep"):
            rules = (containers["cfProps"] or containers["jet_cfProps"] or {}).get("rules") or []
            return {"changed": False, "inStep": True, "rules": [summary(r, i + 1, labels) for i, r in enumerate(rules)]}
        if not view.get("source"):
            raise ChartSpecError(f"ruleRepair: the two rule lists can't be reconciled safely: {view['reason']}. "
                                 "Send nothing; list them (plan_grid_cf.py list) and ask the user which list is "
                                 "right, then repair with {\"from\": <store>}")
        source = view["source"]
    if containers[source] is None:
        raise ChartSpecError(f"ruleRepair: the grid has no {source} to copy from")
    target = _other(source)
    source_rules = containers[source].get("rules") or []
    before = (containers[target] or {}).get("rules") or []
    by_id = {i: r for i, r in zip(_ids(before), before)}
    added = [i for i in _ids(source_rules) if i not in by_id]
    replaced = [i for i, r in zip(_ids(source_rules), source_rules) if i in by_id and by_id[i] != r]
    dropped = [i for i in _ids(before) if i not in set(_ids(source_rules))]
    if containers[target] is None:
        state[target] = copy.deepcopy(containers[source])
    else:
        state[target]["rules"] = copy.deepcopy(source_rules)
    changed = before != source_rules or containers[target] is None
    return {"changed": changed, "from": source, "to": target, "added": added, "replaced": replaced,
            "dropped": dropped, "rules": [summary(r, i + 1, labels) for i, r in enumerate(source_rules)]}


# ---------------------------------------------------------------- edits

def _pick(rules: list[dict], ref: Any, where: str) -> str:
    ids = _ids(rules)
    if isinstance(ref, int) and not isinstance(ref, bool):
        if not 1 <= ref <= len(rules):
            raise ChartSpecError(f"{where}: rule {ref} is out of range; the grid has {len(rules)} rule(s)")
        return ids[ref - 1]
    if not isinstance(ref, str) or not ref.strip():
        raise ChartSpecError(f"{where}: 'rule' must be a position (1 = first), a rule id or a rule label")
    if ref in ids:
        return ref
    hits = [i for i, r in zip(ids, rules) if str(r.get("displayName", "")).strip().lower() == ref.strip().lower()]
    if len(hits) > 1:
        raise ChartSpecError(f"{where}: {len(hits)} rules are labelled {ref!r}; pick one by position or id")
    if not hits:
        known = [f"{n + 1}: {r.get('displayName')} ({i})" for n, (i, r) in enumerate(zip(ids, rules))]
        raise ChartSpecError(f"{where}: no rule {ref!r}; the grid's rules are {known}")
    return hits[0]


def _color(value: Any, key: str, where: str) -> str | None:
    if value is not None and (not isinstance(value, str) or not fmt.HEX_COLOR.match(value)):
        raise ChartSpecError(f"{where}: '{key}' must be a hex colour like #A60000, or null to remove it; "
                             f"got {value!r}")
    return value


def _apply_set(rule: dict, changes: Any, columns: list[dict], taken: set[str], where: str) -> dict:
    """Change one rule in place; returns {key: {from, to}}."""
    if not isinstance(changes, dict) or not changes:
        raise ChartSpecError(f"{where}: 'set' must be an object with keys from {sorted(SET_KEYS)}")
    unknown = set(changes) - SET_KEYS
    if unknown:
        raise ChartSpecError(f"{where}: unknown keys {sorted(unknown)} in 'set'; allowed: {sorted(SET_KEYS)} "
                             "(fonts, data bars, colour scales, icon sets and between or blank tests are not "
                             "supported)")
    if rule.get("ruleType", "rule") != "rule" or ({"test", "operator", "value"} & set(changes) and not _simple(rule)):
        raise ChartSpecError(f"{where}: rule {rule.get('displayName')!r} is not a single number test; change it "
                             "in the editor (it can still be moved or deleted here)")
    before = summary(rule, 0)
    condition = rule["conditions"][0] if _simple(rule) else {}
    if "name" in changes:
        name = changes["name"]
        if not isinstance(name, str) or not name.strip():
            raise ChartSpecError(f"{where}: 'name' must be a non-empty string")
        if name.strip().lower() in taken:
            raise ChartSpecError(f"{where}: the grid already has a rule named {name.strip()!r}")
        rule["displayName"] = name.strip()
    if "column" in changes:
        target = fmt._resolve(columns, changes["column"], "column", where, model_only=True)
        rule.update(highlightedMeasure=target["id"], highlightedMeasureName=target["label"])
    if "test" in changes:
        tested = fmt._resolve(columns, changes["test"], "test", where, model_only=True)
        rule.update(basedOn=tested["id"], basedOnMeasureName=tested["label"], bubbleBasedOn=tested["id"])
        for key in fmt.CONDITION_MEASURE_KEYS:
            condition[key] = tested["id"]
    if "operator" in changes:
        if changes["operator"] not in fmt.OPERATORS:
            raise ChartSpecError(f"{where}: 'operator' must be one of {list(fmt.OPERATORS)}; got "
                                 f"{changes['operator']!r}")
        condition["operator"] = changes["operator"]
    if "value" in changes:
        value = changes["value"]
        if type(value) is bool or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ChartSpecError(f"{where}: 'value' must be a number")
        condition["comparisonValue"] = value
    for key in ("bold", "italic"):
        if key in changes:
            if not isinstance(changes[key], bool):
                raise ChartSpecError(f"{where}: '{key}' must be true or false")
            rule[key] = changes[key]
    for key, scope_key in (("rows", "ruleFor"), ("columns", "columnRuleFor")):
        if key in changes:
            if changes[key] not in fmt.SCOPES:
                raise ChartSpecError(f"{where}: '{key}' must be one of {list(fmt.SCOPES)}; got {changes[key]!r}")
            rule[scope_key] = changes[key]
    color = _color(changes["color"], "color", where) if "color" in changes else before["color"]
    background = (_color(changes["background"], "background", where) if "background" in changes
                  else before["background"])
    icon = changes["icon"] if "icon" in changes else before["icon"]
    if icon is not None and icon not in fmt.ICONS:
        raise ChartSpecError(f"{where}: 'icon' must be one of {list(fmt.ICONS)} or null; got {icon!r}")
    if icon is not None and color is None:
        raise ChartSpecError(f"{where}: an icon takes the text 'color'; keep or give a colour, or set 'icon' null")
    if color is None and background is None and icon is None and not rule.get("bold") and not rule.get("italic"):
        raise ChartSpecError(f"{where}: the rule would show nothing; keep a 'color', 'background', 'bold' or "
                             "'italic'")
    if "color" in changes:
        rule["applyTextColor"] = color is not None
        if color is not None:
            rule["color"] = color
    if "background" in changes:
        rule["applyBackgroundColor"] = background is not None
        if background is not None:
            rule["background"] = background
    if "icon" in changes:
        rule["isIconPresent"] = icon is not None
        if icon is not None:
            rule["icon"] = icon
    if rule.get("isIconPresent") and ("icon" in changes or "color" in changes):
        rule["iconColor"] = color
    after = summary(rule, 0)
    return {k: {"from": before[k], "to": after[k]} for k in before if before[k] != after[k] and k != "index"}


def edit_rules(props: dict, data_input: dict | None, edits: Any) -> dict:
    """Change, move or delete existing rules in both stores (in place). Returns the report."""
    if not isinstance(edits, list) or not edits:
        raise ChartSpecError("'ruleEdits' must be a non-empty list of {rule, set | moveTo | delete}")
    state = props.setdefault("properties", {}).setdefault("visualState", {})
    view = compare(state)
    if not view.get("inStep"):
        raise ChartSpecError("ruleEdits: the grid's cfProps and jet_cfProps rule lists are not in step ("
                             + (f"{view['source']} is ahead; add \"ruleRepair\": true first" if view.get("source")
                                else view["reason"]) + ")")
    containers = _containers(state)
    rules = copy.deepcopy((containers["cfProps"] or containers["jet_cfProps"] or {}).get("rules") or [])
    if not rules:
        raise ChartSpecError("ruleEdits: the grid has no conditional formatting rules; add one with 'rules'")
    labels = _labels(state)
    original = [summary(r, i + 1, labels) for i, r in enumerate(rules)]
    columns = fmt._numeric_columns(props, data_input)
    picked: list[tuple[str, dict, str]] = []
    for n, edit in enumerate(edits):
        where = f"rule edit {n + 1}"
        if not isinstance(edit, dict) or "rule" not in edit or set(edit) - EDIT_KEYS:
            raise ChartSpecError(f"{where}: give 'rule' plus 'set' and/or 'moveTo', or 'delete': true; unknown keys "
                                 f"{sorted(set(edit) - EDIT_KEYS) if isinstance(edit, dict) else []}")
        actions = set(edit) - {"rule"}
        if not actions:
            raise ChartSpecError(f"{where}: give 'set', 'moveTo' or 'delete'")
        if "delete" in edit and (edit["delete"] is not True or len(actions) > 1):
            raise ChartSpecError(f"{where}: 'delete' takes only true, on its own")
        rule_id = _pick(rules, edit["rule"], where)
        if rule_id in [p[0] for p in picked]:
            raise ChartSpecError(f"{where}: rule {rule_id!r} is already edited by an earlier entry; put 'set' and "
                                 "'moveTo' in one entry")
        picked.append((rule_id, edit, where))
    by_id = dict(zip(_ids(rules), rules))
    report: list[dict] = []
    for rule_id, edit, where in picked:
        if "set" in edit:
            rule = by_id[rule_id]
            taken = {str(r.get("displayName", "")).strip().lower() for i, r in by_id.items() if i != rule_id}
            changes = _apply_set(rule, edit["set"], columns, taken, where)
            report.append({"rule": rule_id, "name": rule.get("displayName"), "changed": changes})
    order = _ids(rules)
    deleted = [rule_id for rule_id, edit, _ in picked if edit.get("delete")]
    for rule_id in deleted:
        order.remove(rule_id)
        report.append({"rule": rule_id, "name": by_id[rule_id].get("displayName"), "deleted": True})
    for rule_id, edit, where in picked:
        if "moveTo" in edit:
            to = edit["moveTo"]
            if not isinstance(to, int) or isinstance(to, bool) or not 1 <= to <= len(order):
                raise ChartSpecError(f"{where}: 'moveTo' must be a position from 1 to {len(order)}")
            start = order.index(rule_id) + 1
            order.remove(rule_id)
            order.insert(to - 1, rule_id)
            report.append({"rule": rule_id, "name": by_id[rule_id].get("displayName"), "moved": {"from": start,
                                                                                               "to": to}})
    final = [by_id[i] for i in order]
    for store in STORES:
        container = state.get(store)
        if not isinstance(container, dict):
            container = state[store] = {"enabled": True}
        container["rules"] = copy.deepcopy(final)
        if container.get("lastUpdatedRule") in deleted:  # the editor's pointer to its last edited rule
            container["lastUpdatedRule"] = None
    return {"before": original, "edits": report, "rules": [summary(r, i + 1, labels) for i, r in enumerate(final)]}


def apply(props: dict, data_input: dict | None, spec: dict) -> dict:
    """The `format` hook: `ruleRepair` first, then `ruleEdits`. Returns the report keys to add."""
    report: dict[str, Any] = {}
    state = props.setdefault("properties", {}).setdefault("visualState", {})
    if "ruleRepair" in spec:
        report["ruleRepair"] = repair_rules(state, spec["ruleRepair"])
    if "ruleEdits" in spec:
        report["ruleEdits"] = edit_rules(props, data_input, spec["ruleEdits"])
    return report


# ---------------------------------------------------------------- check

def cf_problems(state: dict, where: str) -> list[str]:
    """Beyond plan_grid_format.rule_problems: unique ids, same order and content in both stores, a target."""
    problems: list[str] = []
    if any(state.get(s) is not None and not isinstance(state.get(s), dict) for s in STORES):
        return problems  # rule_problems reports a store that is not an object
    try:
        view = compare(state)
    except ChartSpecError as exc:
        return [f"{where}: {exc}"]
    for store, ids in view.get("duplicates", {}).items():
        problems.append(f"{where}: {store} repeats rule ids {ids}; each rule needs its own id")
    shared_only = not view.get("duplicates") and not view.get("inStep")
    if shared_only and not view["onlyIn"]["cfProps"] and not view["onlyIn"]["jet_cfProps"]:
        if view["orderDiffers"]:
            problems.append(f"{where}: cfProps and jet_cfProps hold the same rules in a different order "
                            f"({view['ids']['cfProps']} vs {view['ids']['jet_cfProps']})")
        if view["contentDiffers"]:
            problems.append(f"{where}: rules {view['contentDiffers']} differ between cfProps and jet_cfProps")
    for store in STORES:
        container = state.get(store)
        for rule in (container.get("rules") or []) if isinstance(container, dict) else []:
            if isinstance(rule, dict) and not str(rule.get("highlightedMeasure") or "").strip():
                problems.append(f"{where}: {store} rule {rule.get('displayName') or rule.get('name')!r} has no "
                                "target column (highlightedMeasure)")
    return problems


# ---------------------------------------------------------------- CLI (read-only)

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="List a Planning grid's conditional formatting rules (read-only).")
    sub = parser.add_subparsers(dest="command", required=True)
    lst = sub.add_parser("list", help="each grid's rules with position, id and label, and whether both stores agree")
    lst.add_argument("--definition", required=True, help="Get Definition result, or a command's body")
    lst.add_argument("--sheet", help="only this Planning sheet (name or id)")
    args = parser.parse_args(argv)
    import plan_chart
    import plan_planning
    envelope = json.loads(Path(args.definition).read_text(encoding="utf-8"))
    by_path = {p["path"]: p for p in plan_chart._parts(envelope)}
    definition = plan_chart._decode(by_path["definition.json"])
    grids = []
    for grid in plan_planning.planning_grids(definition, by_path):
        sheet = grid["sheet"]
        if args.sheet and args.sheet not in (sheet.get("displayName"), sheet.get("recordGuid")):
            continue
        state = (grid["props"].get("properties") or {}).get("visualState") or {}
        try:
            rules = list_rules(state)
        except ChartSpecError as exc:
            rules = {"error": str(exc)}
        grids.append({"sheet": sheet.get("displayName"), "visualId": grid["visualId"], **rules})
    print(json.dumps({"grids": grids}, indent=1))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ChartSpecError as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(2)
