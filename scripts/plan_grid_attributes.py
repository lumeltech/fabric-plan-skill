"""Row attributes that a Planning grid's formulas can read (a module of plan_planning.py; no CLI of its own).

An attribute is a model column shown beside a row field that owns it (Description beside Sub Region,
Brand beside Product). The grid keeps one registration per owner and attribute, in two stores that
must be equal: `properties.attributeColumns.items` and `properties.visualState.attributes.items`. Each
item is `{id, owner: {table, column}, attribute: {table, column}}`, where `id` is a UUID string.

A formula reads a registration as `Attr_<n>`, with `n` the seed-zero XXH3-64 of the UUID text as an
unsigned decimal string (a saved probe formula used exactly that token, December 2026). That formula
saved but returned 0 on every row: the grid had no saved view for the attribute. The documented
binding is a saved view (`visualState.pivot.configs[]`) whose `row_dimensions` holds the same `n`
(without the `Attr_` prefix), every column field in order, and `measures` null. This module writes
both. The view half is built from documented state only: it has not been saved through the API or
opened in the editor, so whether it makes the formula compute is still to be checked.

Spec (add-column's top-level `attributes`): `[{"owner": "<row field>", "field": "Table[Column]"}]`.
A formula refers to a registered attribute as `[attr:<attribute column name>]`.

Standard library only.
"""

from __future__ import annotations

import copy
import re
import uuid
from typing import Any, Callable

from plan_chart import ChartSpecError

xxh3_64: Any = None  # seed-zero XXH3-64, set by plan_planning (which owns the implementation)
plan_grid_views: Any = None  # set by plan_planning (the saved-view store and its All view)
ATTRIBUTE_KEYS = {"owner", "field"}
TOKEN = re.compile(r"\bAttr_([0-9]+)\b")
PREFIX = "attr:"


def new_registration_id() -> str:
    return str(uuid.uuid4())


def attribute_hash(registration_id: str) -> str:
    """The unsigned decimal XXH3-64 of the registration UUID text: a view's row id; `Attr_` + it in formulas."""
    if xxh3_64 is None:
        raise RuntimeError("load plan_grid_attributes through plan_planning, which provides XXH3-64")
    return str(xxh3_64(registration_id))


def _items(props: dict) -> list[dict]:
    store = (props.get("properties") or {}).get("attributeColumns")
    items = store.get("items") if isinstance(store, dict) else None
    return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []


def _ref(side: Any) -> str:
    return f"{side.get('table')}[{side.get('column')}]" if isinstance(side, dict) else str(side)


def registrations(props: dict) -> list[dict]:
    """The grid's attribute registrations: [{id, owner, field, hash, name}] ("Table[Column]" refs)."""
    out = []
    for item in _items(props):
        if not isinstance(item.get("id"), str):
            continue
        attribute = item.get("attribute") if isinstance(item.get("attribute"), dict) else {}
        out.append({"id": item["id"], "owner": _ref(item.get("owner")), "field": _ref(attribute),
                    "name": str(attribute.get("column") or ""), "hash": attribute_hash(item["id"])})
    return out


def formula_attributes(props: dict) -> dict[str, list[str]]:
    """{lower-case attribute column name: [Attr_<n> token, ...]} for formula references `[attr:Name]`."""
    out: dict[str, list[str]] = {}
    for r in registrations(props):
        out.setdefault(r["name"].strip().lower(), []).append(f"Attr_{r['hash']}")
    return out


def _split(field: Any, where: str) -> tuple[str, str]:
    if not isinstance(field, str) or "[" not in field or not field.endswith("]"):
        raise ChartSpecError(f"{where}: 'field' must be a model column as Table[Column]; got {field!r}")
    table, column = field[:field.rindex("[")].strip(), field[field.rindex("[") + 1:-1].strip()
    if not table or not column:
        raise ChartSpecError(f"{where}: 'field' must be a model column as Table[Column]; got {field!r}")
    return table, column


def _owner(rows: list[dict], ref: Any, where: str) -> dict:
    if not isinstance(ref, str) or not ref.strip():
        raise ChartSpecError(f"{where}: 'owner' is a row field of the grid, as Table[Column] or its name")
    ref = ref.strip().lower()
    hits = [a for a in rows if ref in (str(a.get("id")).lower(), str(a.get("columnName")).lower(),
                                       str(a.get("name") or "").lower())]
    if len(hits) != 1:
        what = "names more than one row field" if hits else "is not a row field of the grid"
        raise ChartSpecError(f"{where}: owner {ref!r} {what}; rows are {[a.get('id') for a in rows]}. An attribute "
                             "belongs to a row field (attributes of column fields are not supported)")
    if hits[0].get("sourceType") not in (None, "PowerBI") or hits[0].get("columnType") not in (None, "Column"):
        raise ChartSpecError(f"{where}: owner {hits[0].get('id')!r} is not a model column on the rows")
    return hits[0]


def _view_name(configs: list[dict], column: str) -> str:
    taken = {str(c.get("name", "")).strip().lower() for c in configs}
    name, n = f"{column} View", 2
    while name.lower() in taken:
        name, n = f"{column} View {n}", n + 1
    return name


def ensure_views(state: dict, registrations_: list[dict], new_view_id: Callable[[], str]) -> list[str]:
    """Add a saved view for each row-owned registration that has none; returns the names added.

    The view: the registration's hash as its only row dimension, every column field in order,
    `measures` null (every column), not hidden. The view the grid opens on is not changed.
    """
    if not registrations_:
        return []
    pivot = plan_grid_views._pivot(state)
    configs = pivot["configs"]
    columns = [str(d.get("id")) for d in state.get("columnDimensions") or [] if isinstance(d, dict)]
    added = []
    for r in registrations_:
        if any(isinstance(c.get("row_dimensions"), list) and r["hash"] in map(str, c["row_dimensions"])
               for c in configs):
            continue
        ident = new_view_id()
        if ident in {str(c.get("id")) for c in configs}:
            raise ChartSpecError("could not make a new view id")
        name = _view_name(configs, r["name"] or "Attribute")
        configs.append({"id": ident, "name": name, "row_dimensions": [r["hash"]], "col_dimensions": list(columns),
                        "measures": None, "hidden": False})
        added.append(name)
    if added:
        state["pivot"] = pivot
        explorer = state.get("pivotExplorer")
        explorer = dict(explorer) if isinstance(explorer, dict) else {}
        explorer["showPivotExplorer"] = True
        explorer.setdefault("activePivot", pivot.get("active_id"))
        state["pivotExplorer"] = explorer
    return added


def register(props: dict, requests: Any, catalog: dict | None,
             new_id: Callable[[], str] = new_registration_id) -> list[dict]:
    """Register each requested attribute once (reusing a saved registration of the same owner and field).

    Writes both stores. Returns [{owner, field, id, hash, reused}]. Saved views are added separately
    (`ensure_views`) once the formulas are built.
    """
    if not isinstance(requests, list) or not requests:
        raise ChartSpecError("'attributes' must be a non-empty list of {\"owner\": <row field>, \"field\": "
                             "\"Table[Column]\"}")
    if not isinstance(catalog, dict) or not isinstance(catalog.get("fields"), list):
        raise ChartSpecError("'attributes' needs --fields (the output of plan_chart.py fields) to check each "
                             "attribute column against the model")
    p = props.setdefault("properties", {})
    state = p.setdefault("visualState", {})
    for key, store in (("attributeColumns", p.get("attributeColumns")), ("attributes", state.get("attributes"))):
        if store is not None and not (isinstance(store, dict) and isinstance(store.get("items"), list)):
            raise ChartSpecError(f"the grid's saved {key} is not {{\"items\": [...]}}; it is not changed here")
    if (p.get("attributeColumns") or {"items": []}) != (state.get("attributes") or {"items": []}):
        raise ChartSpecError("the grid's two attribute stores (attributeColumns and visualState.attributes) "
                             "differ; they are not changed here")
    assignments = [a for a in p.get("pivotAssignments") or [] if isinstance(a, dict)]
    rows = [a for a in assignments if a.get("bucketId") == "rows"]
    on_axes = {str(a.get("id")).lower(): a.get("bucketId") for a in assignments if a.get("bucketId") in ("rows", "columns")}
    items = copy.deepcopy(_items(props))
    report: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for i, request in enumerate(requests):
        where = f"attribute {i + 1}"
        if not isinstance(request, dict) or set(request) != ATTRIBUTE_KEYS:
            raise ChartSpecError(f"{where}: give exactly 'owner' (a row field) and 'field' (Table[Column])")
        owner = _owner(rows, request["owner"], where)
        table, column = _split(request["field"], where)
        hits = [f for f in catalog["fields"] if f.get("kind") == "column" and str(f.get("table")) == table
                and str(f.get("name")).lower() == column.lower()]
        if not hits:
            raise ChartSpecError(f"{where}: {table}[{column}] is not a column of the model")
        column = str(hits[0]["name"])
        field_id = f"{table}[{column}]"
        if field_id.lower() in on_axes:
            raise ChartSpecError(f"{where}: {field_id} is already on the grid's {on_axes[field_id.lower()]}; a field "
                                 "is either a row or column field or an attribute of one, not both")
        owner_ref = {"table": owner.get("tableName") or str(owner["id"])[:str(owner["id"]).rindex("[")],
                     "column": owner.get("columnName") or str(owner["id"]).rsplit("[", 1)[-1].rstrip("]")}
        attribute_ref = {"table": table, "column": column}
        pair = (_ref(owner_ref).lower(), field_id.lower())
        if pair in seen:
            raise ChartSpecError(f"{where}: {field_id} is listed twice for owner {_ref(owner_ref)}")
        seen.add(pair)
        same = [it for it in items if it.get("owner") == owner_ref and it.get("attribute") == attribute_ref]
        if same:
            item, reused = same[0], True
        else:
            item, reused = {"id": new_id(), "owner": owner_ref, "attribute": attribute_ref}, False
            uuid.UUID(item["id"])
            items.append(item)
        report.append({"owner": _ref(owner_ref), "field": field_id, "id": item["id"],
                       "hash": attribute_hash(item["id"]), "reused": reused})
    p["attributeColumns"] = {**(p.get("attributeColumns") or {}), "items": items}
    state["attributes"] = {**(state.get("attributes") or {}), "items": copy.deepcopy(items)}
    return report


def used_registrations(props: dict, texts: list[str]) -> list[dict]:
    """The registrations whose `Attr_<n>` token appears in any of the formula texts."""
    found = {m.group(1) for text in texts for m in TOKEN.finditer(text or "")}
    return [r for r in registrations(props) if r["hash"] in found]


def attribute_problems(props: dict, formula_texts: list[str], where: str) -> list[str]:
    """Offline checks of the two stores, the owners, the formula tokens and their saved views."""
    p = props.get("properties") or {}
    state = p.get("visualState") or {}
    outer, inner = p.get("attributeColumns"), state.get("attributes")
    found = {m.group(1) for text in formula_texts for m in TOKEN.finditer(text or "")}
    if outer is None and inner is None:
        return [f"{where}: a formula reads Attr_{n}, but the grid registers no attributes" for n in sorted(found)]
    problems = []
    if (outer or {"items": []}) != (inner or {"items": []}):
        problems.append(f"{where}: attributeColumns and visualState.attributes differ; the editor keeps them equal")
    ids = []
    rows = {str(a.get("id")).lower() for a in p.get("pivotAssignments") or [] if isinstance(a, dict)
            and a.get("bucketId") == "rows"}
    axes = {str(a.get("id")).lower() for a in p.get("pivotAssignments") or [] if isinstance(a, dict)
            and a.get("bucketId") in ("rows", "columns")}
    for item in _items(props):
        ident = item.get("id")
        try:
            uuid.UUID(str(ident))
        except ValueError:
            problems.append(f"{where}: attribute registration id {ident!r} is not a UUID")
            continue
        ids.append(ident)
        for side in ("owner", "attribute"):
            if not isinstance(item.get(side), dict) or not item[side].get("table") or not item[side].get("column"):
                problems.append(f"{where}: attribute {ident!r} {side} is not {{table, column}}")
        if _ref(item.get("owner")).lower() not in rows and _ref(item.get("owner")).lower() not in axes:
            problems.append(f"{where}: attribute {ident!r} belongs to {_ref(item.get('owner'))}, which is not a field "
                            "of the grid")
        if _ref(item.get("attribute")).lower() in axes:
            problems.append(f"{where}: {_ref(item.get('attribute'))} is both a grid field and an attribute")
    if len(set(ids)) != len(ids):
        problems.append(f"{where}: two attribute registrations share an id")
    known = {r["hash"]: r for r in registrations(props)}
    for n in sorted(found - set(known)):
        problems.append(f"{where}: a formula reads Attr_{n}, which is not one of the grid's attribute registrations")
    configs = ((state.get("pivot") or {}).get("configs") or []) if isinstance(state.get("pivot"), dict) else []
    viewed = {str(i) for c in configs if isinstance(c, dict) and isinstance(c.get("row_dimensions"), list)
              for i in c["row_dimensions"]}
    for n in sorted(found & set(known)):
        r = known[n]
        if r["owner"].lower() in rows and n not in viewed:
            problems.append(f"{where}: a formula reads attribute {r['field']} (Attr_{n}) but no saved view has it "
                            "in row_dimensions; such formulas returned 0 on a probe Plan. Run repair-formulas")
    return problems
