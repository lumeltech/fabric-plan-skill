"""Verify a connected Plan's saved definition after Update Definition: sheet count, period scope, links.

Reads a Get Definition readback and the field catalog; sends nothing. A pass means the update saved
the expected sheets, model fields, From Sheets links and Year scope.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

import plan_blend
import plan_chart as chart
import plan_chart_links
import plan_period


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
        if props.get("visualType") == 50 and any(
                a.get("sourceType") in ("Visual", "BlendMeasure") for a in props.get("pivotAssignments", [])):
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
            if a.get("sourceType") == "Visual" and a.get("visualId") not in owners:
                problems.append(f"{path}: unresolved source visual")
            elif a.get("sourceType") == "Visual":
                source_visual = a["visualId"]
                data_path = f"sheets/{owners[source_visual]}/visuals/{source_visual}/dataInput.json"
                records = chart._decode(by_path[data_path]).get("columns", []) if data_path in by_path else []
                matches = [r for r in records if r.get("measureGuid") == a.get("sourceId")]
                if len(matches) != 1 or a.get("id") != a.get("sourceId"):
                    problems.append(f"{path}: unresolved source column identity")
    return {"passed": not problems, "problems": problems, "definitionSha256": definition_hash(envelope),
            "sheetCount": len(sheets), "linkOrder": link_order(envelope)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("definition", "fields", "spec"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--out")
    args = parser.parse_args(argv)
    try:
        envelope, catalog, spec = [json.loads(Path(p).read_text(encoding="utf-8"))
                                   for p in (args.definition, args.fields, args.spec)]
        result = check(envelope, spec, catalog)
        if args.out:
            Path(args.out).write_text(json.dumps(result), encoding="utf-8")
        print(json.dumps(result, indent=1))
        return 0 if result["passed"] else 1
    except (chart.ChartSpecError, OSError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
