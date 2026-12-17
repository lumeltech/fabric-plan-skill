"""Repair what `check` reports for a Planning grid's saved formatting defaults and field names
(a module of plan_planning.py `repair`).

- Missing `visualState.globalStyles` default keys are filled with the values the Planning editor
  saved on probe grids (assets/planning/grid-state.json). A present value is never replaced: an
  invalid one is reported for a person to decide.
- Saved names of a model field are rewritten to agree with its id `Table[Column]`: an assignment's
  `tableName`/`columnName`, a row/column dimension label that matches none of the field's names,
  the leaf-key descriptors (`dimension_id_mapping.pivot`), filter cards' fields and sort entries,
  and filter field arrays. A user's rename (`name`/`customName`/`isRenamed`) is kept.

Ids, values, rules and columns are never changed. Standard library only.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from plan_grid_integrity import GLOBAL_STYLE_DEFAULTS, split_field, style_problems

ASSET = Path(__file__).resolve().parent.parent / "assets" / "planning" / "grid-state.json"


def _find(node: Any, key: str) -> Any:
    if isinstance(node, dict):
        if key in node:
            return node[key]
        for value in node.values():
            found = _find(value, key)
            if found is not None:
                return found
    return None


def style_defaults(path: Path = ASSET) -> dict:
    styles = _find(json.loads(path.read_text(encoding="utf-8")), "globalStyles") or {}
    return {k: styles[k] for k in GLOBAL_STYLE_DEFAULTS if k in styles}


class _Changes:
    def __init__(self, where: str):
        self.where, self.items = where, []

    def set(self, holder: dict, key: str, value: Any, path: str) -> None:
        if holder.get(key) != value:
            self.items.append({"grid": self.where, "path": f"{path}/{key}", "before": copy.deepcopy(holder.get(key)),
                               "after": copy.deepcopy(value)})
            holder[key] = copy.deepcopy(value)


def _names(holder: dict, field_id: Any, table_key: str, column_key: str, path: str, changes: _Changes) -> None:
    parsed = split_field(field_id)
    if parsed is None:
        return
    for key, value in zip((table_key, column_key), parsed):
        if key in holder and holder[key] is not None:
            changes.set(holder, key, value, path)


def _filter_arrays(node: Any, path: str, changes: _Changes) -> None:
    if isinstance(node, list):
        for i, item in enumerate(node):
            _filter_arrays(item, f"{path}/{i}", changes)
    elif isinstance(node, dict):
        keys = ("columnIds", "columnNames", "tableNames")
        if all(isinstance(node.get(k), list) for k in keys) and len({len(node[k]) for k in keys}) == 1:
            sources = node.get("sourceType") if isinstance(node.get("sourceType"), list) else []
            names, tables = list(node["columnNames"]), list(node["tableNames"])
            for i, ident in enumerate(node["columnIds"]):
                if i < len(sources) and sources[i] != "PowerBI":
                    continue
                parsed = split_field(ident)
                if parsed:
                    tables[i], names[i] = parsed
            changes.set(node, "columnNames", names, path)
            changes.set(node, "tableNames", tables, path)
        for key, value in node.items():
            _filter_arrays(value, f"{path}/{key}", changes)


def repair_grid(props: dict, where: str, defaults: dict | None = None) -> tuple[dict, list[dict], list[str]]:
    """(repaired properties, changes, problems left for a person) for one grid's properties.json."""
    out = copy.deepcopy(props)
    p = out.setdefault("properties", {})
    state = p.setdefault("visualState", {})
    changes = _Changes(where)
    styles = state.get("globalStyles")
    left: list[str] = []
    if styles is None:
        styles = state["globalStyles"] = {}
    if isinstance(styles, dict):
        for key, value in (defaults if defaults is not None else style_defaults()).items():
            if key not in styles:
                changes.set(styles, key, value, "visualState/globalStyles")
        left += [problem for problem in style_problems(state, where) if "lacks default keys" not in problem]
    else:
        left.append(f"{where}: visualState.globalStyles is not an object; it is not replaced")
    assignments = {}
    for i, a in enumerate(p.get("pivotAssignments") or []):
        if isinstance(a, dict) and a.get("sourceType") == "PowerBI" and split_field(a.get("id")):
            assignments[str(a["id"])] = a
            _names(a, a["id"], "tableName", "columnName", f"pivotAssignments/{i}", changes)
    for key in ("rowDimensions", "columnDimensions"):
        for i, dim in enumerate(state.get(key) or []):
            a = assignments.get(str(dim.get("externalKey"))) if isinstance(dim, dict) else None
            if a is None or "label" not in dim:
                continue
            names = {a.get("name"), a.get("customName"), a.get("columnName")} - {None}
            if dim["label"] not in names:
                changes.set(dim, "label", a.get("customName") or a.get("name") or a.get("columnName"),
                            f"visualState/{key}/{i}")
    mapping = state.get("dimension_id_mapping")
    for i, d in enumerate((mapping.get("pivot") or []) if isinstance(mapping, dict) else []):
        if not isinstance(d, dict) or d.get("source_type") != "PowerBI":
            continue
        path = f"visualState/dimension_id_mapping/pivot/{i}"
        _names(d, d.get("id"), "table_name", "column_name", path, changes)
        a = assignments.get(str(d.get("id")))
        if a is not None and "name" in d and a.get("name") is not None:
            changes.set(d, "name", a["name"], path)
    for i, card in enumerate(p.get("superFilterAssignments") or []):
        if not isinstance(card, dict):
            continue
        for j, a in enumerate(card.get("pivotAssignments") or []):
            if isinstance(a, dict) and a.get("sourceType") == "PowerBI":
                _names(a, a.get("id"), "tableName", "columnName", f"superFilterAssignments/{i}/pivotAssignments/{j}",
                       changes)
        for j, entry in enumerate((card.get("configuration") or {}).get("sort") or []):
            if isinstance(entry, dict) and entry.get("queryId") is None:
                _names(entry, entry.get("columnId"), "tableName", "columnName",
                       f"superFilterAssignments/{i}/configuration/sort/{j}", changes)
    _filter_arrays(p, "properties", changes)
    return out, changes.items, left
