"""Offline integrity checks for a saved Planning grid (a module of plan_planning.py `check`).

These catch saved states that stop a grid from reading or that disagree with themselves.
They send nothing and do not prove the grid renders or computes.

- Default formatting: `visualState.globalStyles` must hold the grid's known default keys with
  the right types (a missing or null default can stop the grid reading its formatting);
  `row_height_config` heights, when present, are unsigned 32-bit integers; per-column
  `formatConfig.measure` entries are lists of `{order: <int>, format: {...}}` (format optional).
- Field names: a model field is named by its id `Table[Column]`. Every place that repeats it
  must agree with that id: the assignment's `tableName`/`columnName`, the row/column dimension
  label, the leaf-key lookup descriptors (`dimension_id_mapping.pivot`), the filter cards'
  assignments and sort entries, and filter field arrays. A stale name left by a rename is
  reported.

The default keys and types are those every editor-made and API-made grid on the probe Plans
carried (December 2026), which match the Planning editor's GlobalStyles initializer.
Standard library only.
"""

from __future__ import annotations

import math
import re
from typing import Any

U32_MAX = 2 ** 32 - 1
WEIGHTS = {"normal", "bold", "semiBold"}
FONT_STYLES = {"normal", "italic"}
# key -> kind: "text" non-empty string, "bool", "number" positive number, or a set of allowed words
GLOBAL_STYLE_DEFAULTS: dict[str, Any] = {
    "chartScale": "text", "fontFamily": "text", "fontSize": "text", "headerFontColor": "text",
    "headerFontSize": "text", "headerLabelOrient": "text", "textColor": "text", "variableColor": "text",
    "headerFormat": "bool", "isHeightUpdatedManually": "bool", "showRowLabelEditor": "bool",
    "headerHeight": "number", "kpiFontSize": "number", "varianceBarFont": "number",
    "fontWeight": WEIGHTS, "hierarchyfontWeight": WEIGHTS, "columnHierarchyFontWeight": WEIGHTS,
    "subTotalFontWeight": WEIGHTS,
    "fontStyle": FONT_STYLES, "hierarchyFontStyle": FONT_STYLES, "columnHierarchyFontStyle": FONT_STYLES,
}
FIELD_ID = re.compile(r"^(?P<table>.+)\[(?P<column>[^\[\]]+)\]$")


def _positive(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value) and value > 0


def _u32(value: Any) -> bool:
    return type(value) is int and 0 <= value <= U32_MAX


def split_field(field_id: Any) -> tuple[str, str] | None:
    """(table, column) of a model field id `Table[Column]`, or None for anything else.

    A hierarchy level is saved as `[Table[Hierarchy]]~||~Table[Column]`; its table and column are
    those of the last segment (editor-saved grids name it `Table`/`Column`, Dec 2026).
    """
    if isinstance(field_id, str) and "~||~" in field_id:
        field_id = field_id.rsplit("~||~", 1)[1]
    found = FIELD_ID.match(field_id) if isinstance(field_id, str) else None
    return (found["table"], found["column"]) if found else None


# ---------------------------------------------------------------- default formatting

def style_problems(state: dict, where: str) -> list[str]:
    problems: list[str] = []
    styles = state.get("globalStyles")
    if not isinstance(styles, dict):
        return [f"{where}: visualState.globalStyles is {'missing' if styles is None else 'not an object'}; "
                "the grid reads its default formatting from it"]
    missing = sorted(k for k in GLOBAL_STYLE_DEFAULTS if k not in styles)
    if missing:
        problems.append(f"{where}: globalStyles lacks default keys {missing}")
    for key, kind in GLOBAL_STYLE_DEFAULTS.items():
        if key not in styles:
            continue
        value = styles[key]
        if kind == "text":
            ok = isinstance(value, str) and bool(value.strip())
        elif kind == "bool":
            ok = type(value) is bool
        elif kind == "number":
            ok = _positive(value)
        else:
            ok = isinstance(value, str) and value in kind
        if not ok:
            problems.append(f"{where}: globalStyles.{key} is {value!r}; expected "
                            f"{sorted(kind) if isinstance(kind, set) else 'a positive number' if kind == 'number' else kind}")
    size = styles.get("fontSize")
    if isinstance(size, str) and size.strip() and not re.fullmatch(r"\d+(\.\d+)?", size):
        problems.append(f"{where}: globalStyles.fontSize is {size!r}; expected a number as text, such as \"14\"")
    header = styles.get("headerFontSize")
    if isinstance(header, str) and header.strip() and not re.fullmatch(r"\d+(\.\d+)?(px)?", header):
        problems.append(f"{where}: globalStyles.headerFontSize is {header!r}; expected pixels, such as \"14px\"")
    return problems


def row_height_problems(state: dict, where: str) -> list[str]:
    heights = state.get("row_height_config")
    if heights is None:
        return []
    if not isinstance(heights, dict):
        return [f"{where}: row_height_config is not an object"]
    problems = []
    if "default_row_height" in heights and not _u32(heights["default_row_height"]):
        problems.append(f"{where}: row_height_config.default_row_height is {heights['default_row_height']!r}; "
                        "expected a whole number of pixels")
    sub = heights.get("sub_total_row_height")
    if sub is not None and not _u32(sub):
        problems.append(f"{where}: row_height_config.sub_total_row_height is {sub!r}; expected a whole number or null")
    custom = heights.get("custom_row_height", {})
    if not isinstance(custom, dict) or any(not _u32(v) for v in custom.values()):
        problems.append(f"{where}: row_height_config.custom_row_height needs whole-number heights")
    levels = heights.get("row_level_height", [])
    if not isinstance(levels, list) or any(not _u32(v) for v in levels):
        problems.append(f"{where}: row_height_config.row_level_height needs whole-number heights")
    return problems


def format_config_problems(state: dict, where: str) -> list[str]:
    config = state.get("formatConfig")
    if config is None:
        return []
    if not isinstance(config, dict):
        return [f"{where}: formatConfig is not an object"]
    measures = config.get("measure")
    if measures is None:
        return []
    if not isinstance(measures, dict):
        return [f"{where}: formatConfig.measure is not an object"]
    problems = []
    for column, entries in measures.items():
        good = isinstance(entries, list) and all(
            isinstance(e, dict) and type(e.get("order")) is int and isinstance(e.get("format", {}), dict)
            for e in entries)
        if not good:
            problems.append(f"{where}: formatConfig.measure[{column!r}] is not a list of "
                            "{order: <whole number>, format: {...}} entries")
    return problems


# ---------------------------------------------------------------- field names

def _name_problems(holder: dict, field_id: str, table_key: str, column_key: str, place: str) -> list[str]:
    parsed = split_field(field_id)
    if parsed is None:
        return []
    table, column = parsed
    problems = []
    if table_key in holder and holder[table_key] is not None and holder[table_key] != table:
        problems.append(f"{place} {field_id!r} has {table_key} {holder[table_key]!r}, not {table!r}")
    if column_key in holder and holder[column_key] is not None and holder[column_key] != column:
        problems.append(f"{place} {field_id!r} has {column_key} {holder[column_key]!r}, not {column!r}")
    return problems


def _model_field(a: Any) -> bool:
    return isinstance(a, dict) and a.get("sourceType") == "PowerBI" and split_field(a.get("id")) is not None


def field_name_problems(props: dict, where: str) -> list[str]:
    p = props.get("properties", {})
    state = p.get("visualState") or {}
    found: list[str] = []
    assignments = {str(a["id"]): a for a in p.get("pivotAssignments") or [] if _model_field(a)}
    for ident, a in assignments.items():
        found += _name_problems(a, ident, "tableName", "columnName", "assignment")
    for key in ("rowDimensions", "columnDimensions"):
        for dim in state.get(key) or []:
            a = assignments.get(str(dim.get("externalKey"))) if isinstance(dim, dict) else None
            if a is None or "label" not in dim:
                continue
            names = {a.get("name"), a.get("customName"), a.get("columnName")} - {None}
            if dim["label"] not in names:
                found.append(f"{key} label {dim['label']!r} for {a['id']!r} matches none of its names {sorted(names)}")
    mapping = state.get("dimension_id_mapping")
    for d in (mapping.get("pivot") or []) if isinstance(mapping, dict) else []:
        if not isinstance(d, dict) or d.get("source_type") != "PowerBI":
            continue
        found += _name_problems(d, str(d.get("id")), "table_name", "column_name", "dimension_id_mapping pivot")
        a = assignments.get(str(d.get("id")))
        if a is not None and "name" in d and d["name"] != a.get("name"):
            found.append(f"dimension_id_mapping pivot {a['id']!r} has name {d['name']!r}, but the grid field is "
                         f"named {a.get('name')!r}")
    for card in p.get("superFilterAssignments") or []:
        if not isinstance(card, dict):
            continue
        for a in card.get("pivotAssignments") or []:
            if _model_field(a):
                found += _name_problems(a, str(a["id"]), "tableName", "columnName", "filter card field")
        for entry in (card.get("configuration") or {}).get("sort") or []:
            if isinstance(entry, dict) and entry.get("queryId") is None:
                found += _name_problems(entry, str(entry.get("columnId")), "tableName", "columnName",
                                        "filter card sort")
    found += _filter_array_problems(p)
    return [f"{where}: {problem}" for problem in found]


def _filter_array_problems(node: Any) -> list[str]:
    """Filter field arrays (columnIds/columnNames/tableNames side by side) must line up with each id."""
    problems: list[str] = []
    if isinstance(node, list):
        for item in node:
            problems += _filter_array_problems(item)
    elif isinstance(node, dict):
        keys = ("columnIds", "columnNames", "tableNames")
        if all(isinstance(node.get(k), list) for k in keys):
            if len({len(node[k]) for k in keys}) != 1:
                problems.append(f"filter field arrays have different lengths: "
                                f"{[len(node[k]) for k in keys]}")
            else:
                sources = node.get("sourceType") if isinstance(node.get("sourceType"), list) else []
                for i, (ident, column, table) in enumerate(zip(*(node[k] for k in keys))):
                    if i < len(sources) and sources[i] != "PowerBI":
                        continue  # query outputs and other sources are named by their own rules
                    parsed = split_field(ident)
                    if parsed and (table, column) != parsed:
                        problems.append(f"filter field {ident!r} is listed as {table!r}[{column!r}]")
        for value in node.values():
            problems += _filter_array_problems(value)
    return problems


def integrity_problems(props: dict, where: str) -> list[str]:
    """Every check in this module, for one grid with fields."""
    state = props.get("properties", {}).get("visualState") or {}
    return (style_problems(state, where) + row_height_problems(state, where)
            + format_config_problems(state, where) + field_name_problems(props, where))
