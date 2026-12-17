"""Verify a connected Plan's saved definition after Update Definition: sheet count, period scope, links
and the filter cards of every chart and KPI card.

Reads a Get Definition readback and the field catalog; sends nothing. A pass means the update saved
the expected sheets, model fields, From Sheets links and Year scope.

`plan_acceptance.py defaults --definition readback.json [--skip home,arial]` (or `--defaults` on the full
check) reports the application defaults of a new app: Home on with sheet cards, a dashboard embedding each
Planning grid, a Page Navigator on every dashboard and Arial on grids, text boxes and navigators. Each missing
item names the command that adds it; `--skip` lists what the user opted out of.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

import plan_blend
import plan_chart as chart
import plan_chart_links
import plan_grid_sources
import plan_navtree
import plan_period
import plan_planning
import plan_text


def definition_hash(envelope: dict) -> str:
    parts = sorted(chart._parts(envelope), key=lambda p: p["path"])
    return hashlib.sha256(json.dumps(parts, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def link_order(envelope: dict) -> list[str]:
    """Sheets that From Sheets links read, upstream first: the order to check them when a reader fails.

    Information only. Links load without an editor save (observed December 2026), so never turn this
    into an editor-save instruction for the user.

    A consumer of a sheet that is itself a consumer (a chained link) comes after its own sources.
    """
    by_path = {p["path"]: p for p in chart._parts(envelope)}
    sheets = chart._decode(by_path["definition.json"])["sheets"]
    names = {s["recordGuid"]: s["displayName"] for s in sheets}
    owner = {v["visualId"]: s["recordGuid"] for s in sheets
             for v in s.get("workloadItemEntityVisuals", []) if not v.get("isEmbedded")}
    reads: dict[str, set[str]] = {}
    for path, part in by_path.items():
        if not path.endswith("/properties.json") or not path.startswith("sheets/"):
            continue
        sheet = path.split("/")[1]
        props = chart._decode(part).get("properties", {})
        for a in props.get("pivotAssignments", []):
            source = owner.get(a.get("visualId")) if a.get("sourceType") == "Visual" else None
            if source and source != sheet:
                reads.setdefault(sheet, set()).add(source)
    sources = {s for used in reads.values() for s in used}
    order: list[str] = []
    seen: set[str] = set()

    def visit(sheet: str, stack: tuple = ()) -> None:
        if sheet in seen or sheet in stack:
            return
        for upstream in sorted(reads.get(sheet, ()), key=lambda g: names.get(g, g)):
            visit(upstream, stack + (sheet,))
        seen.add(sheet)
        if sheet in sources:
            order.append(names.get(sheet, sheet))

    position = {s["recordGuid"]: i for i, s in enumerate(sheets)}
    for sheet in sorted(sources, key=lambda g: position.get(g, 0)):
        visit(sheet)
    return order


def _hierarchy_level_problems(a: dict, catalog: dict, envelope: dict, path: str) -> list[str]:
    """A date-hierarchy level (`LocalDateTable_<guid>[Year]`) is checked against its originating date column,
    not the flat catalog, which leaves the hidden LocalDateTables out."""
    group, table, level = a.get("group"), a.get("tableName"), a.get("columnName")
    if not isinstance(group, str) or not group.endswith("]") or "[" not in group:
        return [f"{path}: date hierarchy level has no originating date column"]
    origin_table, origin_column = group[:-1].rsplit("[", 1)
    try:
        hit = chart._lookup(catalog, origin_table, origin_column, "column", path)
    except chart.ChartSpecError as exc:
        return [str(exc)]
    problems = []
    if str(hit["dataType"]).lower() not in ("datetime", "date"):
        problems.append(f"{path}: {group} is not a date column, so it has no date hierarchy")
    if level not in chart.DATE_LEVELS:
        problems.append(f"{path}: {level!r} is not a date hierarchy level")
    if not isinstance(table, str) or not table.startswith(chart.AUTO_DATE_TABLE_PREFIXES) or "[" in table:
        problems.append(f"{path}: date hierarchy level table {table!r} is not an automatic date table")
    elif a.get("id") != f"{table}[{level}]":
        problems.append(f"{path}: date hierarchy level identity differs from its table and level")
    # The model's relationships name the hierarchy's table when the catalog has them; otherwise the
    # saved definition is the fallback, and it must use one table for this date column.
    known = ((catalog or {}).get("dateHierarchies") or {}).get(f"{hit['table']}[{hit['name']}]")
    saved = chart.local_tables(envelope).get(group, set())
    if known and table != known:
        problems.append(f"{path}: {group} uses date table {table!r}; the model's hierarchy is {known!r}")
    elif not known and len(saved) > 1:
        problems.append(f"{path}: {group} uses more than one date table in this Plan")
    return problems


def _blend_grouping_problems(a: dict, props: dict, blends: dict, grids: dict, path: str) -> list[str]:
    """A Blend-backed linked chart groups by every source grid's rows then columns, as the writer requires."""
    blend = blends.get(a.get("sourceId"))
    sources = blend.get("sources") if isinstance(blend, dict) else None
    if not isinstance(sources, list) or not sources:
        return [f"{path}: unresolved Blend source"]
    axes = [field["id"] for field in props["pivotAssignments"] if field.get("dataRoleType") == "Grouping"]
    for source in sources:
        grid = grids.get(source.get("sourceVisualId")) if isinstance(source, dict) else None
        if grid is None or axes != sum(plan_grid_sources.dimensions(grid["props"]), []):
            return [f"{path}: Blend chart grouping fields must match every source's rows then columns"]
    return []


def check(envelope: dict, spec: dict, catalog: dict) -> dict:
    if not isinstance(spec, dict) or set(spec) != {"sheetCount", "period"}:
        raise chart.ChartSpecError("acceptance spec needs exactly sheetCount and period")
    count = spec["sheetCount"]
    if isinstance(count, bool) or not isinstance(count, int) or count < 1:
        raise chart.ChartSpecError("sheetCount must be a positive integer")
    if catalog.get("model", {}).get("id") != chart.model_reference(envelope)["id"]:
        raise chart.ChartSpecError("acceptance fields belong to another semantic model")
    by_path = {p["path"]: p for p in chart._parts(envelope)}
    definition = chart._decode(by_path["definition.json"])
    periods = spec["period"] if isinstance(spec["period"], list) else [spec["period"]]
    if not periods:
        raise chart.ChartSpecError("period must be a scope or a non-empty list of scopes")
    problems = plan_blend.check_definition(envelope)
    for period in periods:
        problems += plan_period.check_period(envelope, period, catalog)
    sheets = definition["sheets"]
    grids = {g["visualId"]: g for g in plan_planning.planning_grids(definition, by_path)}
    blends = {d["blendMeasureId"]: d for d in plan_blend._document(by_path)["blendMeasures"]}
    if len(sheets) != count:
        problems.append(f"expected exactly {count} sheets; found {len(sheets)}")
    owners = {}
    for sheet in sheets:
        for visual in sheet.get("workloadItemEntityVisuals", []):
            if not visual.get("isEmbedded"):
                if visual["visualId"] in owners:
                    problems.append("visual has multiple direct owners")
                owners[visual["visualId"]] = sheet["recordGuid"]
    for path, part in by_path.items():
        if not path.endswith("/properties.json"):
            continue
        props = chart._decode(part).get("properties", {})
        linked_chart = props.get("visualType") == 50
        if plan_chart_links.model_chart(props):
            # Every chart and KPI card has one visible filter card per field (model, linked or Blend values).
            problems.extend(f"{path}: {p}" for p in plan_chart_links.filter_problems(props))
        for a in props.get("pivotAssignments", []):
            if a.get("sourceType") == "PowerBI" and a.get("columnType") == "Hierarchy Level":
                problems.extend(_hierarchy_level_problems(a, catalog, envelope, path))
            elif a.get("sourceType") == "PowerBI":
                kind = "measure" if a.get("columnType") == "Measure" else "column"
                try:
                    hit = chart._lookup(catalog, a["tableName"], a["columnName"], kind, path)
                    if a["id"] != f"{hit['table']}[{hit['name']}]":
                        problems.append(f"{path}: model field identity differs from its catalog")
                except chart.ChartSpecError as exc:
                    problems.append(str(exc))
            if a.get("sourceType") == "BlendMeasure" and linked_chart:
                problems.extend(_blend_grouping_problems(a, props, blends, grids, path))
            if a.get("sourceType") == "Visual" and a.get("visualId") not in owners:
                problems.append(f"{path}: unresolved source visual")
            elif a.get("sourceType") == "Visual":
                source_visual = a["visualId"]
                if linked_chart:
                    source = grids.get(source_visual)
                    axes = [field["id"] for field in props["pivotAssignments"]
                            if field.get("dataRoleType") == "Grouping"]
                    if source is None or axes != sum(plan_grid_sources.dimensions(source["props"]), []):
                        problems.append(f"{path}: linked chart grouping fields must match source rows then columns")
                data_path = f"sheets/{owners[source_visual]}/visuals/{source_visual}/dataInput.json"
                records = chart._decode(by_path[data_path]).get("columns", []) if data_path in by_path else []
                matches = [r for r in records if r.get("measureGuid") == a.get("sourceId")]
                if len(matches) != 1 or a.get("id") != a.get("sourceId"):
                    problems.append(f"{path}: unresolved source column identity")
    return {"passed": not problems, "problems": problems, "definitionSha256": definition_hash(envelope),
            "sheetCount": len(sheets), "linkOrder": link_order(envelope)}


# ---------------------------------------------------------------- application defaults (new apps)

DEFAULT_ITEMS = ("home", "dashboards", "navigators", "arial")
ARIAL_CSS = re.compile(r"font-family\s*:\s*['\"]?Arial['\"]?\s*(;|$)", re.I)
HOME_SPEC = ('{"items": [{"kind": "text", "title": "<Plan title>", "description": "<purpose>"}, '
             '{"kind": "cards", "columns": 3}]}')


def _text_runs(content) -> list[str]:
    try:
        state = json.loads(content) if isinstance(content, str) else content
    except ValueError:
        return []
    out: list[str] = []

    def visit(node) -> None:
        if isinstance(node, dict):
            if node.get("type") == "text" and isinstance(node.get("text"), str) and node["text"].strip():
                out.append(str(node.get("style") or ""))
            for child in node.get("children") or []:
                visit(child)
    visit((state or {}).get("root") if isinstance(state, dict) else None)
    return out


def defaults(envelope: dict, skip=()) -> dict:
    """Application defaults of a new app: Home on with sheet cards, a dashboard embedding each filled Planning
    grid, a Page Navigator on every dashboard, and Arial where plan-cli sets fonts (grids, text boxes,
    navigators; charts keep their own font). Read-only; each missing item names the command that adds it.
    `skip` lists items the user opted out of (home, dashboards, navigators, arial)."""
    import plan_home  # lazy: plan_home imports plan_sheet, which imports plan_planning lazily

    unknown = set(skip) - set(DEFAULT_ITEMS)
    if unknown:
        raise chart.ChartSpecError(f"--skip takes {list(DEFAULT_ITEMS)}; not {sorted(unknown)}")
    by_path = {p["path"]: p for p in chart._parts(envelope)}
    definition = chart._decode(by_path["definition.json"])
    sheets = definition.get("sheets") or []
    missing: list[dict] = []

    def need(item: str, where: str, problem: str, fix: str) -> None:
        if item not in skip:
            missing.append({"item": item, "where": where, "problem": problem, "fix": fix})

    def props_of(sheet: dict, visual_id: str) -> dict:
        path = f"sheets/{sheet['recordGuid']}/visuals/{visual_id}/properties.json"
        return (chart._decode(by_path[path]).get("properties") or {}) if path in by_path else {}

    # Home
    home = {"enabled": False, "cards": False}
    if "planProperties.json" in by_path:
        saved = plan_home.home_of(chart._decode(by_path["planProperties.json"]))
        role = saved["everyone"]
        home = {"enabled": bool(plan_home.has_content(role) and role.get("homeLayoutEnabled") is True
                                and saved["show"] is True),
                "show": saved["show"], "content": plan_home.has_content(role),
                "cards": any(b.get("type") == "cards" for b in plan_home.summarize(plan_home._layout(role)))}
    if not home.get("content"):
        need("home", "Plan", "no Home", "plan_home.py set --definition getdef.json --spec home.json --out body.json "
             f"with {HOME_SPEC} (home.md)")
    elif not home["enabled"]:
        need("home", "Plan", "Home is turned off",
             "plan_home.py show --definition getdef.json --visible true --out body.json")
    elif not home["cards"]:
        need("home", "Plan", "Home has no sheet cards", "plan_home.py set with a cards block and \"replace\": "
             "true, only after the user agrees to replace the Home")
    # dashboards per Planning grid
    boards = [s for s in sheets if s.get("sheetType") == "REPORTING" and s.get("isHidden") is not True]
    shown: dict[str, list[str]] = {}
    for board in boards:
        for v in board.get("workloadItemEntityVisuals") or []:
            if v.get("isEmbedded") and v.get("visualType") == "PLANNING":
                shown.setdefault(str(v.get("visualId")).lower(), []).append(board.get("displayName"))
    grids = []
    for g in plan_planning.planning_grids(definition, by_path):
        if not (g["props"].get("properties") or {}).get("pivotAssignments"):
            continue
        name = g["sheet"].get("displayName")
        on = shown.get(str(g["visualId"]).lower(), [])
        grids.append({"sheet": name, "dashboards": on, "hidden": g["sheet"].get("isHidden") is True})
        if not on:
            need("dashboards", name, "no visible dashboard embeds this grid",
                 f"plan_chart.py add with {{\"newSheet\": \"{name} Dashboard\", \"charts\": [{{\"type\": "
                 "\"PAGE_NAVIGATOR\", \"region\": [1, 1, 12, 1]}, {\"type\": \"PLANNING_GRID\", \"sheet\": "
                 f"\"{name}\", \"region\": [1, 2, 12, 12]}}]}} (embedded-grid.md)")
        state = (g["props"].get("properties") or {}).get("visualState") or {}
        font = (state.get("globalStyles") or {}).get("fontFamily")
        if font != "Arial":
            need("arial", name, f"the grid's font is {font or 'the editor default'}",
                 f"plan_planning.py format with {{\"sheet\": \"{name}\", \"typography\": {{\"font\": \"Arial\"}}}}")
    # navigators, text boxes on dashboards
    dashboards = []
    for board in boards:
        name = board.get("displayName")
        navigators = 0
        for v in board.get("workloadItemEntityVisuals") or []:
            if v.get("isEmbedded"):
                continue
            props = props_of(board, v.get("visualId"))
            title = ((props.get("layerProperties") or {}).get("layerProperties") or {}).get("name") or v.get("visualId")
            state = props.get("visualState") or {}
            if props.get("visualType") == plan_navtree.NAVIGATOR_VISUAL_TYPE and isinstance(
                    state.get("navigatorState"), dict):
                navigators += 1
                text = ((((state["navigatorState"].get("style") or {}).get("DEFAULT") or {})
                         .get("shapeState") or {}).get("text") or {})
                if text.get("fontFamily") != "Arial":
                    need("arial", f"{name} / {title}", f"the navigator's font is {text.get('fontFamily')}",
                         f"plan_navtree.py style with {{\"sheet\": \"{name}\", \"navigator\": \"{v.get('visualId')}\", "
                         "\"font\": \"Arial\"}")
            elif props.get("visualType") == plan_text.TEXT_VISUAL_TYPE:
                runs = _text_runs(state.get("text"))
                if runs and not all(ARIAL_CSS.search(r) for r in runs):
                    need("arial", f"{name} / {title}", "the text box is not in Arial",
                         f"plan_chart.py edit with {{\"sheet\": \"{name}\", \"edits\": [{{\"op\": \"font\", "
                         f"\"visual\": \"{title}\", \"font\": \"Arial\"}}]}}")
        dashboards.append({"sheet": name, "pageNavigators": navigators})
        if not navigators:
            need("navigators", name, "no Page Navigator",
                 f"plan_chart.py add with {{\"sheet\": \"{name}\", \"charts\": [{{\"type\": \"PAGE_NAVIGATOR\", "
                 "\"region\": <a free strip such as [1, 1, 12, 1]>}]} (navigation-and-trees.md)")
    return {"passed": not missing, "home": home, "grids": grids, "dashboards": dashboards,
            "skipped": sorted(skip), "missing": missing,
            "note": "charts and KPI cards keep their own font; hidden owner sheets are optional (ask first)"}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["defaults"]:
        parser = argparse.ArgumentParser(description="Report the application defaults of a new app (read-only).")
        parser.add_argument("--definition", required=True)
        parser.add_argument("--skip", default="", help="comma-separated items the user opted out of: "
                            + ", ".join(DEFAULT_ITEMS))
        args = parser.parse_args(argv[1:])
        try:
            envelope = json.loads(Path(args.definition).read_text(encoding="utf-8"))
            result = defaults(envelope, [s.strip() for s in args.skip.split(",") if s.strip()])
        except (chart.ChartSpecError, OSError, json.JSONDecodeError, KeyError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(result, indent=1))
        return 0 if result["passed"] else 1
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("definition", "fields", "spec"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--out")
    parser.add_argument("--defaults", action="store_true", help="also report the application defaults of a new app")
    parser.add_argument("--skip", default="", help="with --defaults: items the user opted out of")
    args = parser.parse_args(argv)
    try:
        envelope, catalog, spec = [json.loads(Path(p).read_text(encoding="utf-8"))
                                   for p in (args.definition, args.fields, args.spec)]
        result = check(envelope, spec, catalog)
        if args.defaults:
            result["defaults"] = defaults(envelope, [s.strip() for s in args.skip.split(",") if s.strip()])
            result["passed"] = result["passed"] and result["defaults"]["passed"]
        if args.out:
            Path(args.out).write_text(json.dumps(result), encoding="utf-8")
        print(json.dumps(result, indent=1))
        return 0 if result["passed"] else 1
    except (chart.ChartSpecError, OSError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
