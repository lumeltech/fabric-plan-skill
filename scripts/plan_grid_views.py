"""Saved views, measure layout, measure groups and total methods of a Planning grid
(a module of plan_planning.py; no CLI of its own).

Everything here lives in the grid visual's `properties.json` under `visualState`. The shapes come
from the Planning product's documented saved state, not from an editor capture made for this skill;
they are built offline and have not been opened in the Plan editor yet:

- **saved views** (`pivot`, `pivotExplorer`): named layouts of the same grid. `pivot.configs` always
  starts with "All" (id = XXH3-64 of `default_pivot`, every axis and measure list `null`). A named
  view lists the grid's own dimension ids (`rowDimensions[].id`, `columnDimensions[].id`) per axis:
  `null` = the grid's own axis, `[]` = nothing on that axis (totals only). `measures` is `null` (all)
  or a list of `{id, aggregation_type, column_aggregation_type}`. `active_id` `null` opens on All.
  A field never moves to the other axis (that needs tenant switches this skill can't read).
- **measures in rows** (`layout`): `{"layout_type": "Hierarchy", "measure_layout": "Rows"}`; `null`
  `measure_layout` is the default (measures across the columns).
- **measure groups** (`measure_tree`, `measure_tree_node_expand_state`): a preorder list of the
  grid's columns with a `level` each; a column directly followed by deeper columns is the group's
  header row, expanded by default. Grouping is presentation only: it never changes a formula.
  The editor's separate `measureModelConfig` is kept as saved and never written.
- **total methods** (`aggregation_config.measure_aggregation[id] = {"row", "column"}`): how a
  column's parent rows and row grand total (`row`) and its parent columns and column grand total
  (`column`) are computed. A formula column always recomputes its formula (`Formula`), which is
  how a ratio stays right at the totals.

Standard library only.
"""

from __future__ import annotations

import copy
import re
import secrets
from typing import Any, Callable

from plan_chart import ChartSpecError
from plan_grid_columns import TOTAL_METHODS, grid_columns

xxh3_64 = None  # provided by plan_planning (seed-zero XXH3-64), like plan_grid_advanced
CANONICAL_ID = re.compile(r"^(0|[1-9][0-9]{0,19})$")
ALL_NAME = "All"
DEFAULT_PIVOT_KEY = "default_pivot"
METHODS = TOTAL_METHODS
METHOD_NAMES = {m.lower(): m for m in METHODS}
REFUSED_METHODS = {
    "weightedaverage": "a weighted average is not offered for new columns",
    "weightedaveragerow": "a weighted average is not offered for new columns",
    "visiblerounding": "visible rounding depends on a tenant switch",
    "unique": "text roll-ups need a tenant switch", "concat": "text roll-ups need a tenant switch",
    "anytrue": "checkbox roll-ups need a tenant switch", "alltrue": "checkbox roll-ups need a tenant switch",
    "earliest": "date roll-ups are not supported", "latest": "date roll-ups are not supported",
    "count": "Count is not a total method of the grid", "distinctcount": "Count is not a total method of the grid",
    "median": "Median is not a total method of the grid",
    "native": "the model's own total is what a model value column has before any column is added",
}
LAYOUT_TYPES = ("Hierarchy", "Table", "Stepped", "Outline", "Drilldown", "Tree")
MEASURE_LAYOUTS = (None, "Rows", "Column")
VIEW_KEYS = {"name", "rows", "columns", "measures", "hidden"}
VIEW_MEASURE_KEYS = {"column", "aggregation", "columnAggregation"}
PIVOT_SPEC_KEYS = {"sheet", "views", "active", "remove", "replace"}
AGGREGATION_KEYS = {"column", "rowTotals", "columnTotals"}
NODE_META = {"hide_in": None, "node_type": {"Measure": {"aggregation": None}}, "rules": None}


def new_view_id() -> str:
    """A random unsigned 64-bit decimal string, like the grid's other native ids."""
    return str(secrets.randbits(64) or 1)


def default_view_id() -> str:
    if xxh3_64 is None:
        raise RuntimeError("load plan_grid_views through plan_planning, which provides XXH3-64")
    return str(xxh3_64(DEFAULT_PIVOT_KEY))


# ---------------------------------------------------------------- shared lookups

def _columns(props: dict, data_input: dict | None) -> list[dict]:
    """grid_columns plus `source` (PowerBI, Visual, ...) from the Values assignment of a Native column."""
    sources = {str(a.get("measureGuid")): a.get("sourceType")
               for a in props.get("properties", {}).get("pivotAssignments") or [] if a.get("bucketId") == "ameasure"}
    out = []
    for column in grid_columns(props, data_input):
        column["source"] = sources.get(column["id"]) if column["kind"] == "Native" else None
        out.append(column)
    return out


def _column(columns: list[dict], header: Any, where: str) -> dict:
    if not isinstance(header, str) or not header.strip():
        raise ChartSpecError(f"{where}: give a column header of the grid")
    hits = [c for c in columns if str(c["label"]).strip().lower() == header.strip().lower()]
    if len(hits) != 1:
        labels = [c["label"] for c in columns]
        what = "is not a column of this grid" if not hits else f"names {len(hits)} columns; rename one first"
        raise ChartSpecError(f"{where}: {header!r} {what}; columns are {labels}")
    return hits[0]


def _method(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ChartSpecError(f"{where}: give a total method, one of {list(METHODS)}")
    key = value.strip().replace(" ", "").replace("_", "").lower()
    if key in METHOD_NAMES:
        return METHOD_NAMES[key]
    if key in REFUSED_METHODS:
        raise ChartSpecError(f"{where}: {value!r} is not supported: {REFUSED_METHODS[key]}. "
                             f"Use one of {list(METHODS)}")
    raise ChartSpecError(f"{where}: {value!r} is not a total method; use one of {list(METHODS)}")


def _methods_for(column: dict, where: str) -> str:
    """'numeric' or 'formula'; refuses columns whose total method this skill does not set."""
    label = column["label"]
    if column["kind"] == "Formula":
        return "formula"
    if column["kind"] == "DataInput" and column["valueType"] != "Number":
        raise ChartSpecError(f"{where}: {label!r} is a {column['valueType']} input; only Number columns have "
                             "total methods here")
    if column["kind"] == "Native" and column["source"] not in (None, "PowerBI"):
        raise ChartSpecError(f"{where}: {label!r} shows a column of another grid; its totals follow that "
                             "column and are not changed here")
    if column["kind"] not in ("Native", "DataInput"):
        raise ChartSpecError(f"{where}: {label!r} is a {column['kind']} column; its total method is not "
                             "changed here")
    return "numeric"


# ---------------------------------------------------------------- total methods (aggregation)

def set_aggregation(state: dict, props: dict, data_input: dict | None, requests: Any) -> list[dict]:
    """Set how each named column's parent rows/columns and grand totals are computed."""
    if not isinstance(requests, list) or not requests:
        raise ChartSpecError("'aggregation' must be a non-empty list of {\"column\", \"rowTotals\", "
                             "\"columnTotals\"}")
    columns = _columns(props, data_input)
    config = state.get("aggregation_config")
    if config is not None and not isinstance(config, dict):
        raise ChartSpecError("the grid's saved aggregation_config is not an object; it is not changed here")
    config = state["aggregation_config"] = dict(config or {})
    measures = config.get("measure_aggregation")
    if measures is not None and not isinstance(measures, dict):
        raise ChartSpecError("the grid's saved aggregation_config.measure_aggregation is not an object")
    measures = config["measure_aggregation"] = dict(measures or {})
    for name in ("row_measure_aggregation", "row_member_measure_aggregation", "row_dimension_aggregation"):
        config.setdefault(name, {})
    report, seen = [], set()
    for i, request in enumerate(requests):
        where = f"aggregation {i + 1}"
        if not isinstance(request, dict) or set(request) - AGGREGATION_KEYS or "column" not in request \
                or not set(request) & {"rowTotals", "columnTotals"}:
            raise ChartSpecError(f"{where}: give 'column' and at least one of 'rowTotals' or 'columnTotals'")
        column = _column(columns, request["column"], where)
        if column["id"] in seen:
            raise ChartSpecError(f"{where}: {column['label']!r} is listed twice")
        seen.add(column["id"])
        family = _methods_for(column, where)
        saved = measures.get(column["id"])
        saved = dict(saved) if isinstance(saved, dict) else {}
        wanted = {}
        for key, axis in (("rowTotals", "row"), ("columnTotals", "column")):
            if key not in request:
                continue
            if family == "formula" and str(request[key]).strip().lower() == "formula":
                wanted[axis] = "Formula"  # recompute the formula on the totals (right for ratios and margins)
            else:
                # A formula column may also add up its line values instead (Sum: overtime, shortfalls);
                # saved and read back live 2026-12-10.
                wanted[axis] = _method(request[key], f"{where} {key}")
        before = {"row": saved.get("row"), "column": saved.get("column")}
        default = wanted.get("row") or wanted.get("column")
        after = {"row": wanted.get("row", saved.get("row") or default),
                 "column": wanted.get("column", saved.get("column") or default)}
        measures[column["id"]] = {**saved, **after}
        report.append({"column": column["label"], "from": before, "to": after})
    return report


def aggregation_problems(state: dict, where: str) -> list[str]:
    config = state.get("aggregation_config")
    if config is None:
        return []
    if not isinstance(config, dict):
        return [f"{where}: aggregation_config is not an object"]
    problems = []
    for key in ("measure_aggregation", "row_measure_aggregation", "row_member_measure_aggregation",
                "row_dimension_aggregation"):
        if key in config and not isinstance(config[key], dict):
            problems.append(f"{where}: aggregation_config.{key} is not an object")
    return problems


# ---------------------------------------------------------------- measures in rows

def _layout(state: dict) -> dict:
    layout = state.get("layout")
    if layout is not None and not isinstance(layout, dict):
        raise ChartSpecError("the grid's saved layout is not an object; it is not changed here")
    layout = dict(layout or {})
    kind = layout.get("layout_type")
    if kind not in (None, "Hierarchy"):
        raise ChartSpecError(f"the grid uses the {kind} layout; measures in rows and measure groups are only "
                             "set on the default Hierarchy layout here")
    return layout


def set_measure_layout(state: dict, value: Any) -> dict:
    """Show the grid's columns (measures) down the rows, or back across the columns (default)."""
    if value not in ("rows", "default"):
        raise ChartSpecError("'measuresIn' must be 'rows' or 'default' (measures across the columns); a "
                             "separate measures-in-columns level is not supported")
    layout = _layout(state)
    before = layout.get("measure_layout")
    if value == "default":
        if state.get("measure_tree"):
            raise ChartSpecError("'measuresIn': the grid has measure groups, which show only with measures in "
                                 "rows; they are not removed here")
        if "layout" not in state:
            return {"from": None, "to": None}
        layout["measure_layout"] = None
    else:
        if not state.get("rowDimensions"):
            raise ChartSpecError("'measuresIn': the grid has no row fields; measures in rows needs at least one")
        layout["layout_type"] = layout.get("layout_type") or "Hierarchy"
        layout["measure_layout"] = "Rows"
    state["layout"] = layout
    return {"from": before, "to": layout["measure_layout"]}


def layout_problems(state: dict, where: str) -> list[str]:
    layout = state.get("layout")
    if layout is None:
        return []
    if not isinstance(layout, dict):
        return [f"{where}: layout is not an object"]
    problems = []
    if "layout_type" in layout and layout["layout_type"] is not None and layout["layout_type"] not in LAYOUT_TYPES:
        problems.append(f"{where}: layout layout_type {layout['layout_type']!r} is not one of {list(LAYOUT_TYPES)}")
    if layout.get("measure_layout") not in MEASURE_LAYOUTS:
        problems.append(f"{where}: layout measure_layout {layout.get('measure_layout')!r} is not 'Rows', "
                        "'Column' or null")
    return problems


# ---------------------------------------------------------------- measure groups

def _groups(value: Any) -> tuple[list, bool]:
    if isinstance(value, list):
        return value, False
    if isinstance(value, dict) and set(value) <= {"groups", "replace"} and isinstance(value.get("groups"), list):
        replace = value.get("replace", False)
        if not isinstance(replace, bool):
            raise ChartSpecError("'measureGroups' replace must be true or false")
        return value["groups"], replace
    raise ChartSpecError("'measureGroups' must be a list of {\"header\": <column>, \"columns\": [<column>, ...]} "
                         "or {\"groups\": [...], \"replace\": true}")


def describe_tree(state: dict) -> list[dict]:
    """The saved measure groups in words: [{header, columns}] for every node with deeper nodes after it."""
    labels = {str(m.get("id")): m.get("label") for m in state.get("manage_measures") or []}
    nodes = [n for n in state.get("measure_tree") or [] if isinstance(n, dict)]
    out = []
    for i, node in enumerate(nodes):
        level = node.get("level")
        children = []
        for later in nodes[i + 1:]:
            if not isinstance(later.get("level"), int) or not isinstance(level, int) or later["level"] <= level:
                break
            if later["level"] == level + 1:
                children.append(labels.get(str(later.get("id")), str(later.get("id"))))
        if children:
            out.append({"header": labels.get(str(node.get("id")), str(node.get("id"))), "columns": children})
    return out


def set_measure_groups(state: dict, props: dict, data_input: dict | None, value: Any) -> dict:
    """Group visible columns under header columns (measure_tree) and show measures in rows."""
    groups, replace = _groups(value)
    if not groups:
        raise ChartSpecError("'measureGroups' needs at least one group")
    existing = [n for n in state.get("measure_tree") or [] if isinstance(n, dict)]
    if existing and not replace:
        raise ChartSpecError(f"'measureGroups': the grid already has measure groups {describe_tree(state)}; "
                             "they are replaced only with {\"groups\": [...], \"replace\": true} after the user "
                             "confirms")
    ragged = state.get("ragged_hierarchy_config")
    if isinstance(ragged, dict) and ragged.get("enabled"):
        raise ChartSpecError("'measureGroups': the grid shows a ragged hierarchy; measure groups are not set on it")
    columns = _columns(props, data_input)
    managed = state.get("manage_measures") or []
    visible = [str(m.get("id")) for m in sorted(managed, key=lambda m: m.get("order", 0)) if m.get("visible", True)]
    children: dict[str, list[str]] = {}
    parent_of: dict[str, str] = {}
    for i, group in enumerate(groups):
        where = f"measureGroups {i + 1}"
        if not isinstance(group, dict) or set(group) != {"header", "columns"} or not isinstance(group["columns"], list) \
                or not group["columns"]:
            raise ChartSpecError(f"{where}: give 'header' (a column of the grid) and a non-empty 'columns' list. "
                                 "A group header that is not a column (a folder) is not supported; use a column, "
                                 "for example a formula that adds the group up")
        header = _column(columns, group["header"], f"{where} header")["id"]
        if header in children:
            raise ChartSpecError(f"{where}: {group['header']!r} already heads a group; list all its columns once")
        children[header] = []
        for ref in group["columns"]:
            child = _column(columns, ref, f"{where} columns")["id"]
            if child == header:
                raise ChartSpecError(f"{where}: {ref!r} can't be in its own group")
            if child in parent_of:
                raise ChartSpecError(f"{where}: {ref!r} is already in another group; a column is in one group only")
            parent_of[child] = header
            children[header].append(child)
    hidden = [c["label"] for c in columns if c["id"] in set(children) | set(parent_of) and c["id"] not in visible]
    if hidden:
        raise ChartSpecError(f"'measureGroups': {hidden} are hidden columns; group visible columns only")
    for start in children:  # a header nested under itself through other groups is a loop
        seen, node = {start}, start
        while node in parent_of:
            node = parent_of[node]
            if node in seen:
                raise ChartSpecError("'measureGroups': the groups form a loop; a header can't be inside its own "
                                     "columns")
            seen.add(node)
    old = {str(n.get("id")): n for n in existing}
    nodes: list[dict] = []

    def emit(ident: str, level: int) -> None:
        node = copy.deepcopy(old.get(ident)) if ident in old else {"id": ident, "meta": copy.deepcopy(NODE_META)}
        node["id"], node["level"] = ident, level
        nodes.append(node)
        for child in children.get(ident, []):
            emit(child, level + 1)

    for ident in visible:
        if ident not in parent_of:
            emit(ident, 0)
    order = [n["id"] for n in nodes]
    by_id = {str(m.get("id")): m for m in managed}
    state["manage_measures"] = [by_id[i] for i in order] + [m for m in managed if str(m.get("id")) not in order]
    for i, m in enumerate(state["manage_measures"]):
        m["order"] = i
    state["measure_tree"] = nodes
    expand = state.get("measure_tree_node_expand_state")
    expand = copy.deepcopy(expand) if isinstance(expand, dict) else {}
    kept = {k: v for k, v in (expand.get("expanded") or {}).items() if k in order} \
        if isinstance(expand.get("expanded"), dict) else {}
    expand.update(default_count=1, max_count=len(nodes), expanded={**kept, **{h: True for h in children}})
    state["measure_tree_node_expand_state"] = expand
    layout = set_measure_layout(state, "rows")
    labels = {c["id"]: c["label"] for c in columns}
    return {"groups": [{"header": labels[h], "columns": [labels[c] for c in cs]} for h, cs in children.items()],
            "order": [labels.get(i, i) for i in order], "measuresIn": layout, "replaced": describe_tree(
                {"manage_measures": managed, "measure_tree": existing}) if existing else None}


def tree_problems(state: dict, where: str) -> list[str]:
    tree = state.get("measure_tree")
    if tree is None:
        return []
    if not isinstance(tree, list):
        return [f"{where}: measure_tree is not a list"]
    managed = {str(m.get("id")) for m in state.get("manage_measures") or []}
    problems, seen, prior = [], set(), None
    for i, node in enumerate(tree):
        if not isinstance(node, dict):
            problems.append(f"{where}: measure_tree node {i + 1} is not an object")
            continue
        ident, level = str(node.get("id")), node.get("level")
        if ident not in managed:
            problems.append(f"{where}: measure_tree node {ident!r} is not a column of the grid")
        if ident in seen:
            problems.append(f"{where}: measure_tree lists {ident!r} twice")
        seen.add(ident)
        if type(level) is not int or level < 0 or (prior is None and level != 0) \
                or (prior is not None and level > prior + 1):
            problems.append(f"{where}: measure_tree node {ident!r} level {level!r} does not follow the node before "
                            "it (start at 0, go down one level at a time)")
        prior = level if type(level) is int else prior
    return problems


# ---------------------------------------------------------------- saved views (pivot)

def _dims(state: dict, key: str) -> list[dict]:
    return [d for d in state.get(key) or [] if isinstance(d, dict)]


def _dim(dims: list[dict], other: list[dict], ref: Any, axis: str, where: str) -> str:
    def matches(d: dict) -> bool:
        ext, label = str(d.get("externalKey") or ""), str(d.get("label") or "")
        column = ext.rsplit("[", 1)[-1].rstrip("]") if "[" in ext else ext
        return ref.strip().lower() in (ext.lower(), label.lower(), column.lower())
    if not isinstance(ref, str) or not ref.strip():
        raise ChartSpecError(f"{where}: {axis} fields are names such as 'Region' or 'Geo[Region]'")
    hits = [d for d in dims if matches(d)]
    if len(hits) == 1:
        return str(hits[0].get("id"))
    if not hits and any(matches(d) for d in other):
        flip = "column" if axis == "rows" else "row"
        raise ChartSpecError(f"{where}: {ref!r} is a {flip} field of the grid; a view keeps each field on its own "
                             "axis (moving it across needs tenant switches this skill can't check), so this view "
                             "is not built")
    names = [d.get("label") for d in dims]
    what = "matches more than one" if hits else "is not one"
    raise ChartSpecError(f"{where}: {ref!r} {what} of the grid's {axis} fields {names}")


def _axis(value: Any, dims: list[dict], other: list[dict], axis: str, where: str) -> list[str] | None:
    if value is None:
        return None
    if not isinstance(value, list):
        raise ChartSpecError(f"{where}: '{axis}' must be a list of the grid's {axis} fields, [] for none, or null "
                             "for the grid's own")
    ids = [_dim(dims, other, ref, axis, where) for ref in value]
    if len(set(ids)) != len(ids):
        raise ChartSpecError(f"{where}: '{axis}' repeats a field")
    return ids


def _view_measures(value: Any, columns: list[dict], saved: dict, where: str) -> list[dict] | None:
    if value is None:
        return None
    if not isinstance(value, list) or not value:
        raise ChartSpecError(f"{where}: 'measures' is null (every column) or a non-empty list; an empty list is "
                             "not allowed")
    out, seen = [], set()
    for i, item in enumerate(value):
        here = f"{where} measure {i + 1}"
        if isinstance(item, str):
            item = {"column": item}
        if not isinstance(item, dict) or set(item) - VIEW_MEASURE_KEYS or "column" not in item:
            raise ChartSpecError(f"{here}: give a column header, or {{\"column\", \"aggregation\", "
                                 "\"columnAggregation\"}")
        column = _column(columns, item["column"], here)
        if column["id"] in seen:
            raise ChartSpecError(f"{here}: {column['label']!r} is listed twice")
        seen.add(column["id"])
        family = _methods_for(column, here)
        if family == "formula":
            for key in ("aggregation", "columnAggregation"):
                if key in item and str(item[key]).strip().lower() != "formula":
                    raise ChartSpecError(f"{here}: {column['label']!r} is a formula column; a view recomputes it "
                                         "('Formula') and takes no other method")
            row = col = "Formula"
        else:
            current = saved.get(column["id"]) if isinstance(saved.get(column["id"]), dict) else {}
            fallback = current.get("row") if current.get("row") in METHODS else "Sum"
            row = _method(item["aggregation"], here) if "aggregation" in item else fallback
            col = _method(item["columnAggregation"], here) if "columnAggregation" in item else row
        out.append({"id": column["id"], "aggregation_type": row, "column_aggregation_type": col})
    return out


def _pivot(state: dict) -> dict:
    """The grid's saved views, or a new store holding only All. Refuses shapes it does not understand."""
    pivot = state.get("pivot")
    if pivot is None:
        return {"configs": [{"id": default_view_id(), "name": ALL_NAME, "row_dimensions": None,
                             "col_dimensions": None, "measures": None, "hidden": False}], "active_id": None}
    if not isinstance(pivot, dict) or not isinstance(pivot.get("configs"), list) \
            or not all(isinstance(c, dict) for c in pivot["configs"]):
        raise ChartSpecError("the grid's saved views (pivot) are not in the expected shape; they are not changed "
                             "here")
    pivot = copy.deepcopy(pivot)
    if not any(_is_all(c) for c in pivot["configs"]):
        raise ChartSpecError("the grid's saved views have no All view; they are not changed here")
    return pivot


def _is_all(config: dict) -> bool:
    return str(config.get("id")) == default_view_id() or str(config.get("name", "")).strip().lower() == "all"


def _find_view(configs: list[dict], name: Any, where: str) -> dict | None:
    if not isinstance(name, str) or not name.strip():
        raise ChartSpecError(f"{where}: give a view name")
    hits = [c for c in configs if str(c.get("name", "")).strip().lower() == name.strip().lower()]
    return hits[0] if hits else None


def _has_anchor(state: dict) -> bool:
    return any(isinstance(m, dict) and isinstance(m.get("anchor_config"), dict)
               and (m["anchor_config"].get("row_dimensions") or m["anchor_config"].get("col_dimensions"))
               for m in state.get("manage_measures") or [])


def _set_active(state: dict, pivot: dict, name: Any, where: str) -> str | None:
    if name is None or (isinstance(name, str) and name.strip().lower() == "all"):
        active = None
    else:
        config = _find_view(pivot["configs"], name, where)
        if config is None:
            raise ChartSpecError(f"{where}: no view named {name!r}; views are {[c.get('name') for c in pivot['configs']]}")
        if _is_all(config):
            active = None
        else:
            if config.get("hidden"):
                raise ChartSpecError(f"{where}: {config.get('name')!r} is hidden; the grid can't open on a hidden "
                                     "view")
            if _has_anchor(state):
                raise ChartSpecError(f"{where}: the grid has anchored inputs, which are entered against its own "
                                     "rows; opening it on another view is not supported")
            active = str(config["id"])
    pivot["active_id"] = active
    return active


def set_views(state: dict, props: dict, data_input: dict | None, spec: dict,
              new_id: Callable[[], str] = new_view_id) -> dict:
    """Add, update, hide or remove saved views and optionally choose the view the grid opens on."""
    unknown = set(spec) - PIVOT_SPEC_KEYS
    if unknown:
        raise ChartSpecError(f"unknown view spec keys {sorted(unknown)}; allowed: {sorted(PIVOT_SPEC_KEYS)}")
    if not set(spec) & {"views", "active", "remove"}:
        raise ChartSpecError("give 'views', 'remove' or 'active'")
    replace = spec.get("replace", False)
    if not isinstance(replace, bool):
        raise ChartSpecError("'replace' must be true or false")
    rows, cols = _dims(state, "rowDimensions"), _dims(state, "columnDimensions")
    if not all(CANONICAL_ID.match(str(d.get("id"))) for d in rows + cols):
        raise ChartSpecError("the grid's dimension ids are not plain numbers; saved views are not supported on it")
    pivot = _pivot(state)
    before_active = _name_of(pivot, pivot.get("active_id"))
    report: dict[str, Any] = {"added": [], "updated": [], "removed": []}
    remove = spec.get("remove", [])
    if not isinstance(remove, list):
        raise ChartSpecError("'remove' must be a list of view names")
    for name in remove:
        config = _find_view(pivot["configs"], name, "remove")
        if config is None:
            raise ChartSpecError(f"remove: no view named {name!r}")
        if _is_all(config):
            raise ChartSpecError("remove: the All view is always kept")
        pivot["configs"].remove(config)
        if str(pivot.get("active_id")) == str(config.get("id")):
            pivot["active_id"] = None
        report["removed"].append(config.get("name"))
    columns = _columns(props, data_input)
    saved = (state.get("aggregation_config") or {}).get("measure_aggregation") or {}
    views = spec.get("views", [])
    if not isinstance(views, list):
        raise ChartSpecError("'views' must be a list")
    for i, view in enumerate(views):
        where = f"view {i + 1}"
        if not isinstance(view, dict) or set(view) - VIEW_KEYS or "name" not in view:
            raise ChartSpecError(f"{where}: give 'name' and any of 'rows', 'columns', 'measures', 'hidden'")
        name = view["name"].strip() if isinstance(view["name"], str) else ""
        if not name:
            raise ChartSpecError(f"{where}: the name must be non-blank text")
        if name.lower() == "all":
            raise ChartSpecError(f"{where}: 'All' is the grid's own view and can't be redefined")
        where = f"view {name!r}"
        r = _axis(view.get("rows"), rows, cols, "rows", where)
        c = _axis(view.get("columns"), cols, rows, "columns", where)
        if r is None and c is None:
            raise ChartSpecError(f"{where}: a view needs 'rows' or 'columns' (or both); with neither it is the "
                                 "All view")
        effective_r = r if r is not None else [str(d.get("id")) for d in rows]
        effective_c = c if c is not None else [str(d.get("id")) for d in cols]
        if set(effective_r) & set(effective_c):
            raise ChartSpecError(f"{where}: a field can't be on both rows and columns")
        hidden = view.get("hidden", False)
        if not isinstance(hidden, bool):
            raise ChartSpecError(f"{where}: 'hidden' must be true or false")
        for axis, given, own in (("rows", r, rows), ("columns", c, cols)):
            if given == [] and own:
                report.setdefault("warnings", []).append(
                    f"{where}: \"{axis}\": [] drops every {axis[:-1]} field the grid has; leave '{axis}' out "
                    f"to keep them, and use [] only when the user asked for no {axis[:-1]} fields")
        config = {"name": name, "row_dimensions": r, "col_dimensions": c,
                  "measures": _view_measures(view.get("measures"), columns, saved, where), "hidden": hidden}
        if any(name.lower() == str(v.get("name", "")).strip().lower() for v in views[:i] if isinstance(v, dict)):
            raise ChartSpecError(f"{where}: the name is used twice in this request")
        same = _find_view(pivot["configs"], name, where)
        if same is not None:
            if not replace:
                raise ChartSpecError(f"{where}: a view with this name exists; it is changed only with "
                                     "\"replace\": true after the user confirms")
            same.update(config)
            report["updated"].append(name)
        else:
            ident = new_id()
            taken = {str(x.get("id")) for x in pivot["configs"]}
            if not CANONICAL_ID.match(ident) or ident in taken:
                raise ChartSpecError(f"{where}: could not make a new view id")
            pivot["configs"].append({"id": ident, **config})
            report["added"].append(name)
    if "active" in spec:
        _set_active(state, pivot, spec["active"], "active")
    active = pivot.get("active_id")
    if active is not None and any(str(c.get("id")) == str(active) and c.get("hidden") for c in pivot["configs"]):
        raise ChartSpecError("the view the grid opens on can't be hidden; choose another 'active' view first")
    if not any(not c.get("hidden") for c in pivot["configs"]):
        raise ChartSpecError("at least one view must stay visible")
    state["pivot"] = pivot
    explorer = state.get("pivotExplorer")
    explorer = dict(explorer) if isinstance(explorer, dict) else {}
    explorer.update(showPivotExplorer=True, activePivot=active)
    state["pivotExplorer"] = explorer
    report["active"] = {"from": before_active, "to": _name_of(pivot, active)}
    report["views"] = describe_views(state)
    return report


def select_view(state: dict, name: Any) -> dict:
    """Choose the saved view the grid opens on ('All' for the grid's own)."""
    if state.get("pivot") is None:
        raise ChartSpecError("the grid has no saved views; add one with pivot set first")
    pivot = _pivot(state)
    before = pivot.get("active_id")
    active = _set_active(state, pivot, name, "select")
    state["pivot"] = pivot
    explorer = state.get("pivotExplorer")
    explorer = dict(explorer) if isinstance(explorer, dict) else {}
    explorer.update(showPivotExplorer=True, activePivot=active)
    state["pivotExplorer"] = explorer
    return {"from": _name_of(pivot, before), "to": _name_of(pivot, active)}


def _name_of(pivot: dict, ident: Any) -> str:
    if ident is None:
        return ALL_NAME
    hits = [c.get("name") for c in pivot.get("configs") or [] if str(c.get("id")) == str(ident)]
    return hits[0] if hits else str(ident)


def describe_views(state: dict) -> list[dict]:
    """Every saved view in words: its rows, columns and measures by label, hidden flag and whether it opens."""
    pivot = state.get("pivot")
    if not isinstance(pivot, dict):
        return []
    labels = {str(d.get("id")): d.get("label") for d in _dims(state, "rowDimensions") + _dims(state, "columnDimensions")}
    attributes = (state.get("attributes") or {}).get("items") if isinstance(state.get("attributes"), dict) else None
    for item in attributes or []:
        if isinstance(item, dict) and item.get("id") and xxh3_64 is not None:
            column = (item.get("attribute") or {}).get("column") if isinstance(item.get("attribute"), dict) else None
            labels[str(xxh3_64(str(item["id"])))] = f"{column} (attribute)"
    names = {str(m.get("id")): m.get("label") for m in state.get("manage_measures") or []}
    out = []
    for c in pivot.get("configs") or []:
        if not isinstance(c, dict):
            continue

        def axis(value: Any) -> Any:
            if value is None:
                return "the grid's own"
            return [labels.get(str(i), str(i)) for i in value] if isinstance(value, list) else value
        measures = c.get("measures")
        out.append({"name": c.get("name"), "rows": axis(c.get("row_dimensions")),
                    "columns": axis(c.get("col_dimensions")),
                    "measures": "every column" if measures is None else
                    [{"column": names.get(str(m.get("id")), str(m.get("id"))), "rowTotals": m.get("aggregation_type"),
                      "columnTotals": m.get("column_aggregation_type")} for m in measures if isinstance(m, dict)],
                    "hidden": bool(c.get("hidden")),
                    "opens": (pivot.get("active_id") is None and _is_all(c))
                    or str(pivot.get("active_id")) == str(c.get("id"))})
    return out


def pivot_problems(state: dict, where: str) -> list[str]:
    pivot = state.get("pivot")
    if pivot is None:
        return []
    if not isinstance(pivot, dict) or not isinstance(pivot.get("configs"), list):
        return [f"{where}: pivot has no configs list"]
    configs = [c for c in pivot["configs"] if isinstance(c, dict)]
    problems = []
    if len(configs) != len(pivot["configs"]):
        problems.append(f"{where}: pivot configs holds a non-object entry")
    if configs and not any(_is_all(c) for c in configs):
        problems.append(f"{where}: pivot has no All view")
    dims = {"row_dimensions": {str(d.get("id")) for d in _dims(state, "rowDimensions")},
            "col_dimensions": {str(d.get("id")) for d in _dims(state, "columnDimensions")}}
    attributes = (state.get("attributes") or {}).get("items") if isinstance(state.get("attributes"), dict) else None
    attribute_rows = {str(xxh3_64(str(i.get("id")))) for i in attributes or [] if isinstance(i, dict) and i.get("id")} \
        if xxh3_64 is not None else set()
    every = dims["row_dimensions"] | dims["col_dimensions"] | attribute_rows
    managed = {str(m.get("id")) for m in state.get("manage_measures") or []}
    ids, names = [], []
    for c in configs:
        name = c.get("name")
        ids.append(str(c.get("id")))
        names.append(str(name or "").strip().lower())
        if not isinstance(name, str) or not name.strip():
            problems.append(f"{where}: view {c.get('id')!r} has no name")
        for key in ("row_dimensions", "col_dimensions"):
            value = c.get(key)
            if value is None:
                continue
            if not isinstance(value, list):
                problems.append(f"{where}: view {name!r} {key} is not a list or null")
                continue
            unknown = [str(i) for i in value if str(i) not in every]
            if unknown:
                problems.append(f"{where}: view {name!r} {key} names {unknown}, not fields of the grid")
        rows, cols = c.get("row_dimensions"), c.get("col_dimensions")
        effective_r = set(map(str, rows)) if isinstance(rows, list) else dims["row_dimensions"]
        effective_c = set(map(str, cols)) if isinstance(cols, list) else dims["col_dimensions"]
        if effective_r & effective_c:
            problems.append(f"{where}: view {name!r} puts a field on both rows and columns")
        measures = c.get("measures")
        if measures is not None:
            if not isinstance(measures, list) or not measures:
                problems.append(f"{where}: view {name!r} measures must be null or a non-empty list")
            else:
                for m in measures:
                    ident = str(m.get("id")) if isinstance(m, dict) else None
                    if ident not in managed:
                        problems.append(f"{where}: view {name!r} measure {ident!r} is not a column of the grid")
        if not isinstance(c.get("hidden", False), bool):
            problems.append(f"{where}: view {name!r} hidden must be true or false")
    if len(set(ids)) != len(ids):
        problems.append(f"{where}: pivot repeats a view id")
    if len(set(names)) != len(names):
        problems.append(f"{where}: pivot repeats a view name")
    active = pivot.get("active_id")
    if active is not None:
        hits = [c for c in configs if str(c.get("id")) == str(active)]
        if not hits:
            problems.append(f"{where}: pivot active_id {active!r} is not a saved view")
        elif hits[0].get("hidden"):
            problems.append(f"{where}: pivot opens on the hidden view {hits[0].get('name')!r}")
    return problems


def view_problems(state: dict, where: str) -> list[str]:
    """Offline checks of saved views, measure layout, measure groups and aggregation_config."""
    return (pivot_problems(state, where) + layout_problems(state, where) + tree_problems(state, where)
            + aggregation_problems(state, where))
