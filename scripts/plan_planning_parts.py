#!/usr/bin/env python3
"""Inserted rows, row templates and scenarios (read only) of a Fabric Plan grid, offline.

Each command reads a Get Definition result and writes an Update Definition body in which only the
one targeted part changes; every other part is sent back byte for byte, and the grid's
`properties.json` and `dataInput.json` are never touched.

    plan_planning_parts.py read --definition getdef.json [--sheet "Opex Plan"]
    plan_planning_parts.py scenarios --definition getdef.json [--sheet "Opex Plan"]
    plan_planning_parts.py rows --definition getdef.json --spec rows.json --out body.json   # remove only
    plan_planning_parts.py templates --definition getdef.json --spec templates.json --out body.json
    plan_planning_parts.py check --definition body.json

Parts (paths and fields from the published Plan definition article and part schemas; saved
through the API on 2026-12-07 and looked at in the editor):

- `sheets/<sheet>/visuals/<grid>/insertRows.json`: read, and removal of an inserted row by name.
  Adding is refused: a row saved through the definition is kept, but the service leaves its
  `rowPath` empty and the editor does not show it. The row path is not documented.
- `.../modelTemplate.json` (`properties.dynamicRowTemplates`): templates of static rows planners
  add from. A new template needs the top-level `parent_id` / first `previous_row_id` value that a
  saved template in the same Plan shows; with none saved, adding is refused.
- `.../scenarios.json`: read only (`scenarios`). The Plan import is documented to neither read nor export it.

Standard library only.
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import plan_chart  # noqa: E402  (definition parts and errors)
import plan_grid_columns  # noqa: E402  (decimal ids, the grid's columns)
from plan_chart import ChartSpecError  # noqa: E402

SCHEMA_ROOT = "https://developer.microsoft.com/json-schemas/fabric/item/plan/definition/"
INSERT_ROWS_SCHEMA = SCHEMA_ROOT + "Planning/InsertRows/1.0.0/schema.json"
TEMPLATE_SCHEMA = SCHEMA_ROOT + "Planning/ModelTemplate/1.0.0/schema.json"

ROWS_SPEC_KEYS = {"sheet", "rows", "remove"}
TEMPLATES_SPEC_KEYS = {"sheet", "templates"}
TEMPLATE_KEYS = {"title", "rows"}
TEMPLATE_ROW_KEYS = {"title", "includeInTotal", "distribute", "default"}
ADD_ROW_REFUSAL = ("adding inserted rows is not supported: a row saved through the definition is kept but the "
                   "editor does not show it (the service leaves its rowPath empty and the row path is not "
                   "documented). Add the row in the editor: right-click a row of that field, Insert row. For a "
                   "row of numbers that planners type, a Planning input column is the supported alternative")
SCENARIO_REFUSAL = ("scenarios are read only here: the Plan import is documented to ignore scenarios.json, so a "
                    "written scenario would not appear. Create, rename, reorder or delete them in the editor "
                    "(Model > Scenario)")
REFUSED = {
    "scenarios": SCENARIO_REFUSAL,
}


# ---------------------------------------------------------------- shared helpers

def _load(envelope: dict) -> tuple[dict, dict]:
    by_path = {p["path"]: dict(p) for p in plan_chart._parts(envelope)}
    return by_path, plan_chart._decode(by_path["definition.json"])


def _body(envelope: dict, by_path: dict, changed: dict) -> dict:
    """Update Definition body: every part as it came, except the parts in `changed` (path -> object)."""
    for path, obj in changed.items():
        by_path[path] = plan_chart._encode(path, obj)
    body = plan_chart.with_source({"definition": {"parts": list(by_path.values())}}, envelope)
    import plan_planning  # noqa: PLC0415  (plan_planning imports this module for its check)
    problems, _ = plan_planning.new_problems(envelope, body)
    if problems:
        raise ChartSpecError("the change failed its own check: " + "; ".join(problems))
    return body


def _refuse_keys(obj: dict, allowed: set, what: str) -> None:
    for key in obj:
        if key in REFUSED:
            raise ChartSpecError(f"{what}: {key!r} is not supported: {REFUSED[key]}")
    extra = sorted(set(obj) - allowed)
    if extra:
        raise ChartSpecError(f"{what}: unknown keys {extra}; allowed: {sorted(allowed)}")


def _grid(by_path: dict, definition: dict, sheet_ref: Any) -> dict:
    """The one Planning grid with fields on the named Planning sheet."""
    if not isinstance(sheet_ref, str) or not sheet_ref:
        raise ChartSpecError("'sheet' must be the name or id of a Planning sheet whose grid has fields")
    sheets = [s for s in definition.get("sheets", []) if sheet_ref in (s.get("displayName"), s.get("recordGuid"))]
    if len(sheets) != 1:
        names = [s.get("displayName") for s in definition.get("sheets", [])]
        raise ChartSpecError(f"sheet {sheet_ref!r} matched {len(sheets)} sheets; sheets are {names}")
    sheet = sheets[0]
    if sheet.get("sheetType") != "PLANNING":
        raise ChartSpecError(f"sheet {sheet_ref!r} is {sheet.get('sheetType')}; these parts belong to a Planning grid")
    visuals = [v for v in sheet.get("workloadItemEntityVisuals", [])
               if v.get("visualType") == "PLANNING" and not v.get("isEmbedded")]
    if len(visuals) != 1:
        raise ChartSpecError(f"sheet {sheet_ref!r} has {len(visuals)} Planning visuals; expected exactly one")
    visual_id = visuals[0]["visualId"]
    base = f"sheets/{sheet['recordGuid']}/visuals/{visual_id}/"
    if base + "properties.json" not in by_path or base + "dataInput.json" not in by_path:
        raise ChartSpecError(f"sheet {sheet_ref!r}: the grid has no fields yet; fill it with plan_planning.py "
                             "add-grid and send that first")
    props = plan_chart._decode(by_path[base + "properties.json"])
    state = props.get("properties", {}).get("visualState") or {}
    data_input = plan_chart._decode(by_path[base + "dataInput.json"])
    return {"sheet": sheet, "visualId": visual_id, "base": base, "props": props, "state": state,
            "assignments": props.get("properties", {}).get("pivotAssignments") or [],
            "columns": [c for c in data_input.get("columns") or [] if isinstance(c, dict)]}


def _part(by_path: dict, path: str) -> Any:
    return plan_chart._decode(by_path[path]) if path in by_path else None


def _bool(value: Any, what: str) -> bool:
    if not isinstance(value, bool):
        raise ChartSpecError(f"{what} must be true or false (it has no default: say whether the row counts "
                             "in the parent total)")
    return value


# ---------------------------------------------------------------- inserted rows

def _insert_part(by_path: dict, base: str) -> dict:
    doc = _part(by_path, base + "insertRows.json")
    if doc is None:
        return {"$schema": INSERT_ROWS_SCHEMA, "rows": []}
    if not isinstance(doc, dict) or not isinstance(doc.get("rows"), list):
        raise ChartSpecError("the saved insertRows.json has no rows list; it is left as it is")
    return copy.deepcopy(doc)


def _row_type(row: dict) -> tuple[str, dict]:
    row_type = (row.get("rowMeta") or {}).get("row_type")
    if isinstance(row_type, dict) and len(row_type) == 1:
        kind, config = next(iter(row_type.items()))
        return kind, config if isinstance(config, dict) else {}
    return "unknown", {}


def add_rows(envelope: dict, spec: Any) -> tuple[dict, dict]:
    """(Update Definition body, report) with inserted rows removed by name; adding rows is refused."""
    if not isinstance(spec, dict):
        raise ChartSpecError("the rows spec must be {\"sheet\": ..., \"remove\": [...]}")
    _refuse_keys(spec, ROWS_SPEC_KEYS, "rows spec")
    if spec.get("rows"):
        raise ChartSpecError(ADD_ROW_REFUSAL)
    by_path, definition = _load(envelope)
    grid = _grid(by_path, definition, spec.get("sheet"))
    if not grid["state"].get("rowDimensions"):
        raise ChartSpecError("the grid has no row fields; inserted rows sit under a row field")
    doc = _insert_part(by_path, grid["base"])
    rows = doc["rows"]
    removed = []
    for ref in spec.get("remove") or []:
        found = [r for r in rows if isinstance(r, dict) and r.get("name") == ref]
        if len(found) != 1:
            raise ChartSpecError(f"remove: {ref!r} matched {len(found)} inserted rows")
        rows.remove(found[0])
        removed.append(ref)
    if removed and not rows:
        raise ChartSpecError("removing every inserted row is not reliable through the definition (an empty list "
                             "is skipped on some Plans); remove the last one in the editor")
    if not removed:
        raise ChartSpecError("the rows spec removes nothing; give 'remove' with inserted row names")
    body = _body(envelope, by_path, {grid["base"] + "insertRows.json": doc})
    return body, {"sheet": grid["sheet"].get("displayName"), "visualId": grid["visualId"], "removed": removed,
                  "rows": describe_rows(doc, grid["state"])}


def describe_rows(doc: Any, state: dict) -> list[dict]:
    labels = {d.get("id"): d.get("label") for d in state.get("rowDimensions") or [] if isinstance(d, dict)}
    out = []
    for row in (doc or {}).get("rows") or []:
        if not isinstance(row, dict):
            continue
        kind, config = _row_type(row)
        meta = row.get("rowMeta") or {}
        item = {"name": row.get("name"), "dimension": labels.get(row.get("dimensionId"), row.get("dimensionId")),
                "type": {"StaticRow": "static", "CalculatedRow": "calculated"}.get(kind, kind),
                "includeInTotal": meta.get("include_in_total")}
        if kind == "CalculatedRow":
            item["formula"] = config.get("formula")
        if meta.get("column_aggregation"):
            item["aggregation"] = meta["column_aggregation"]
        out.append(item)
    return out


# ---------------------------------------------------------------- row templates

def root_convention(by_path: dict) -> str:
    """The top-level parent_id / first previous_row_id value saved templates in this Plan use."""
    seen = set()
    for path in by_path:
        if not path.endswith("/modelTemplate.json"):
            continue
        doc = _part(by_path, path)
        templates = ((doc or {}).get("properties") or {}).get("dynamicRowTemplates") if isinstance(doc, dict) else None
        for template in templates or []:
            rows = [r for r in (template or {}).get("rows") or [] if isinstance(r, dict)]
            if rows and isinstance(rows[0].get("previous_row_id"), str):
                seen.add(rows[0]["previous_row_id"])
            seen.update(r["parent_id"] for r in rows if r.get("level") == 0 and isinstance(r.get("parent_id"), str))
    if len(seen) != 1:
        reason = ("no saved row template in this Plan shows the value a top-level row uses for its parent and "
                  "previous row (it is not documented)" if not seen else
                  f"saved row templates disagree on the top-level parent value ({sorted(seen)})")
        raise ChartSpecError(reason + "; add the first template in the editor (Model > Row Model), then more "
                             "can be added here")
    return seen.pop()


def add_templates(envelope: dict, spec: Any, new_id: Callable[[], str] = plan_grid_columns.new_column_id
                  ) -> tuple[dict, dict]:
    """(Update Definition body, report) with row templates appended to one grid's modelTemplate.json."""
    if not isinstance(spec, dict) or not isinstance(spec.get("templates"), list) or not spec["templates"]:
        raise ChartSpecError("the templates spec must be {\"sheet\": ..., \"templates\": [{title, rows}]}")
    _refuse_keys(spec, TEMPLATES_SPEC_KEYS, "templates spec")
    by_path, definition = _load(envelope)
    grid = _grid(by_path, definition, spec.get("sheet"))
    root = root_convention(by_path)
    path = grid["base"] + "modelTemplate.json"
    doc = copy.deepcopy(_part(by_path, path)) or {"$schema": TEMPLATE_SCHEMA, "properties": {"dynamicRowTemplates": []}}
    templates = (doc.get("properties") or {}).get("dynamicRowTemplates") if isinstance(doc, dict) else None
    if not isinstance(templates, list):
        raise ChartSpecError("the saved modelTemplate.json has no properties.dynamicRowTemplates list")
    titles = {str(t.get("title", "")).strip().casefold() for t in templates if isinstance(t, dict)}
    added = []
    for item in spec["templates"]:
        if not isinstance(item, dict):
            raise ChartSpecError("each template must be {title, rows}")
        _refuse_keys(item, TEMPLATE_KEYS, f"template {item.get('title')!r}")
        title = item.get("title")
        if not isinstance(title, str) or not title.strip():
            raise ChartSpecError("each template needs a non-empty 'title'")
        title = title.strip()
        if title.casefold() in titles:
            raise ChartSpecError(f"a row template named {title!r} already exists")
        rows_spec = item.get("rows")
        if not isinstance(rows_spec, list) or not rows_spec:
            raise ChartSpecError(f"template {title!r} needs at least one row")
        rows, previous, row_titles = [], root, set()
        for row in rows_spec:
            if not isinstance(row, dict):
                raise ChartSpecError(f"template {title!r}: each row must be an object")
            _refuse_keys(row, TEMPLATE_ROW_KEYS, f"template {title!r} row")
            label = row.get("title")
            if not isinstance(label, str) or not label.strip() or label.strip().casefold() in row_titles:
                raise ChartSpecError(f"template {title!r}: each row needs its own non-empty 'title'")
            default = row.get("default", "")
            if not isinstance(default, (str, int, float)) or isinstance(default, bool):
                raise ChartSpecError(f"template {title!r} row {label!r}: 'default' must be a number or text")
            row_id = new_id()
            rows.append({"id": row_id, "title": label.strip(), "row_type": {"StaticRow": {
                "distribute_parent_value_to_child": _bool(row.get("distribute"),
                                                          f"template row {label!r}: 'distribute'"),
                "default_value": {"Static": str(default)}, "row_edit_mode": None}},
                "include_in_total": _bool(row.get("includeInTotal"), f"template row {label!r}: 'includeInTotal'"),
                "parent_id": root, "level": 0, "previous_row_id": previous, "disabled": False})
            previous = row_id
            row_titles.add(label.strip().casefold())
        templates.append({"id": new_id(), "title": title, "rows": rows})
        titles.add(title.casefold())
        added.append(title)
    body = _body(envelope, by_path, {path: doc})
    return body, {"sheet": grid["sheet"].get("displayName"), "visualId": grid["visualId"], "added": added,
                  "templates": describe_templates(doc)}


def describe_templates(doc: Any) -> list[dict]:
    templates = ((doc or {}).get("properties") or {}).get("dynamicRowTemplates") if isinstance(doc, dict) else None
    return [{"title": t.get("title"), "rows": [r.get("title") for r in t.get("rows") or [] if isinstance(r, dict)]}
            for t in templates or [] if isinstance(t, dict)]


# ---------------------------------------------------------------- read and check

def describe_scenarios(doc: Any) -> list[dict]:
    return [{"name": s.get("name"), "status": s.get("status"), "order": (s.get("meta") or {}).get("order")}
            for s in (doc or {}).get("scenarios") or [] if isinstance(s, dict)] if isinstance(doc, dict) else []


def read_parts(envelope: dict, sheet_ref: str | None = None) -> dict:
    """Every Planning grid's inserted rows, templates and scenarios (offline)."""
    by_path, definition = _load(envelope)
    grids = []
    for sheet in definition.get("sheets", []):
        if sheet.get("sheetType") != "PLANNING":
            continue
        if sheet_ref is not None and sheet_ref not in (sheet.get("displayName"), sheet.get("recordGuid")):
            continue
        try:
            grid = _grid(by_path, definition, sheet.get("recordGuid"))
        except ChartSpecError:
            continue
        base = grid["base"]
        grids.append({"sheet": sheet.get("displayName"),
                      "insertedRows": describe_rows(_part(by_path, base + "insertRows.json"), grid["state"]),
                      "rowTemplates": describe_templates(_part(by_path, base + "modelTemplate.json")),
                      "scenarios": describe_scenarios(_part(by_path, base + "scenarios.json"))})
    if sheet_ref is not None and not grids:
        raise ChartSpecError(f"sheet {sheet_ref!r} has no Planning grid with fields")
    return {"grids": grids}


def list_scenarios(envelope: dict, sheet_ref: str | None = None) -> dict:
    """Saved scenarios per Planning grid, read only, with what to tell a user who asks to change them."""
    parts = read_parts(envelope, sheet_ref)
    return {"grids": [{"sheet": g["sheet"], "scenarios": g["scenarios"]} for g in parts["grids"]],
            "changes": SCENARIO_REFUSAL}


def part_problems(get: Callable[[str], Any], visual_id: str, where: str) -> list[str]:
    """Checks one Planning visual's inserted rows and row templates (used by plan_planning.py check)."""
    problems: list[str] = []
    doc = get("insertRows.json")
    if doc is not None:
        rows = doc.get("rows") if isinstance(doc, dict) else None
        if not isinstance(rows, list):
            problems.append(f"{where}: insertRows.json has no rows list")
        else:
            seen = set()
            for row in rows:
                meta = (row or {}).get("rowMeta") if isinstance(row, dict) else None
                if not isinstance(meta, dict) or not all(row.get(k) for k in ("id", "name", "dimensionId")):
                    problems.append(f"{where}: an inserted row lacks id, name, dimensionId or rowMeta")
                    continue
                if row.get("visualId") != visual_id:
                    problems.append(f"{where}: inserted row {row.get('name')!r} names another visual")
                if row["id"] in seen:
                    problems.append(f"{where}: inserted row id {row['id']} is used twice")
                seen.add(row["id"])
    doc = get("modelTemplate.json")
    if doc is not None:
        templates = ((doc.get("properties") or {}) if isinstance(doc, dict) else {}).get("dynamicRowTemplates")
        if not isinstance(templates, list):
            problems.append(f"{where}: modelTemplate.json has no properties.dynamicRowTemplates list")
    return problems


def check(envelope: dict) -> list[str]:
    import plan_planning  # noqa: PLC0415
    return plan_planning.check_definition(envelope)


# ---------------------------------------------------------------- CLI

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    read = sub.add_parser("read", help="list inserted rows, row templates and scenarios (offline)")
    read.add_argument("--definition", required=True)
    read.add_argument("--sheet", help="only this Planning sheet")
    scen = sub.add_parser("scenarios", help="list saved scenarios (read only; changes are made in the editor)")
    scen.add_argument("--definition", required=True)
    scen.add_argument("--sheet", help="only this Planning sheet")
    scen.add_argument("--spec", help=argparse.SUPPRESS)
    scen.add_argument("--out", help=argparse.SUPPRESS)
    for name, text in (("rows", "{sheet, remove: [inserted row names]} (adding rows is refused)"),
                       ("templates", "{sheet, templates: [{title, rows: [{title, includeInTotal, distribute, "
                                     "default}]}]}")):
        cmd = sub.add_parser(name, help=text)
        cmd.add_argument("--definition", required=True, help="Get Definition result, or another command's body")
        cmd.add_argument("--spec", required=True, help=text)
        cmd.add_argument("--out", required=True, help="where to write the Update Definition body")
    chk = sub.add_parser("check", help="check grids, inserted rows and templates offline")
    chk.add_argument("--definition", required=True)
    args = parser.parse_args(argv)
    try:
        envelope = json.loads(Path(args.definition).read_text(encoding="utf-8"))
        if args.command == "read":
            print(json.dumps(read_parts(envelope, args.sheet), indent=1))
            return 0
        if args.command == "scenarios":
            if args.spec or args.out:
                raise ChartSpecError(SCENARIO_REFUSAL)
            print(json.dumps(list_scenarios(envelope, args.sheet), indent=1))
            return 0
        if args.command == "check":
            problems = check(envelope)
            for problem in problems:
                print(f"problem: {problem}")
            print(f"{len(problems)} problem(s)" if problems else "ok: grids and Plan parts are consistent")
            return 1 if problems else 0
        spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
        build = {"rows": add_rows, "templates": add_templates}
        body, report = build[args.command](envelope, spec)
        Path(args.out).write_text(json.dumps(body), encoding="utf-8")
        print(json.dumps({"out": args.out, **report}, indent=1))
        return 0
    except (ChartSpecError, OSError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
