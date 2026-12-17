"""Apply explicit inclusive numeric Year scope to Planning grids and Intelligence charts."""

from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
import re
import sys

import plan_chart as chart
from plan_chart_links import field_filter


SPEC_KEYS = {"year", "start", "end", "endFrom", "sheets", "readersOnly"}


def data_end(catalog: dict, spec: dict) -> tuple[int, str | None]:
    """The scope's last year: the explicit `end`, or the last year of data in the `endFrom` date column.

    `endFrom` names a fact table's date column (for "from 2023 on" requests). Its range comes from the
    date statistics `plan_chart.py fields` already read, so no extra model query is sent."""
    if not isinstance(spec, dict) or not {"year", "start"} <= set(spec) <= SPEC_KEYS or (
            ("end" in spec) == ("endFrom" in spec)):
        raise chart.ChartSpecError("period spec needs year {table,column}, start, and end or endFrom "
                                   "(sheets optional)")
    if "end" in spec:
        return spec["end"], None
    ref = spec["endFrom"]
    if not isinstance(ref, dict) or set(ref) != {"table", "column"}:
        raise chart.ChartSpecError("endFrom must name a model date column as {table, column}")
    hit = chart._lookup(catalog, ref["table"], ref["column"], "column", "period end")
    if hit.get("dataType") != "DateTime":
        raise chart.ChartSpecError(f"endFrom {hit['table']}[{hit['name']}] is not a date column")
    grain = hit.get("dateGrain")
    if not isinstance(grain, dict) or not re.fullmatch(r"\d{4}-\d\d-\d\d", str(grain.get("to", ""))):
        raise chart.ChartSpecError(f"no data range for {hit['table']}[{hit['name']}] in the fields file "
                                   "(the model refused date statistics); ask the user for the last year")
    end, source = int(grain["to"][:4]), f"{hit['table']}[{hit['name']}] (data to {grain['to']})"
    if isinstance(spec["start"], int) and not isinstance(spec["start"], bool) and end < spec["start"]:
        raise chart.ChartSpecError(f"{source} ends before {spec['start']}; ask the user for the period")
    return end, source


def year_scope(catalog: dict, spec: dict, envelope: dict | None = None) -> tuple[dict, list[dict]]:
    end, _ = data_end(catalog, spec)
    field, start = spec["year"], spec["start"]
    level = isinstance(field, dict) and "level" in field
    if not isinstance(field, dict) or (not level and set(field) != {"table", "column"}):
        raise chart.ChartSpecError("year must identify a model table and Year column, or a date column's "
                                   "hierarchy level Year")
    if (any(isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= 9999 for v in (start, end))
            or start > end):
        raise chart.ChartSpecError("years must be ordered integers in 1..9999")
    if level:
        if field.get("level") != "Year":
            raise chart.ChartSpecError("a period is scoped on the hierarchy's Year level")
        if envelope is not None:
            field = chart.fill_local_tables(field, envelope, catalog)
        hit = chart.date_level(field, catalog, "planning period")
        key = f"{hit['table']}[Year]"
        assignment = {
            "id": key, "sourceId": key, "sourceType": "PowerBI", "tableName": hit["table"], "columnName": "Year",
            "name": "Year", "dataType": "Int64", "dataRoleType": "Grouping", "bucketId": "category", "order": 0,
            "isFlatHierarchy": False, **chart.level_keys(hit),
        }
        return assignment, _range(key, "Year", "Hierarchy Level", hit["table"], start, end)
    hit = chart._lookup(catalog, field["table"], field["column"], "column", "planning period")
    if hit["dataType"] != "Int64":
        raise chart.ChartSpecError("use an explicit integer calendar/fiscal Year column; no date/string inference")
    key = f"{hit['table']}[{hit['name']}]"
    return _plain(hit, key), _range(key, hit["name"], "Column", hit["table"], start, end)


def _plain(hit: dict, key: str) -> dict:
    return {
        "id": key, "sourceId": key, "sourceType": "PowerBI", "tableName": hit["table"],
        "columnName": hit["name"], "name": hit["name"], "columnType": "Column",
        "dataType": "Int64", "dataRoleType": "Grouping", "bucketId": "category",
        "order": 0, "isFlatHierarchy": False, "formatString": hit.get("formatString", "0"),
    }


def _range(key: str, name: str, column_type: str, table: str, start: int, end: int) -> list[dict]:
    return [{
        "columnDataType": ["Int64"], "columnIds": [key], "columnNames": [name],
        "columnType": [column_type], "dataType": ["number"], "sourceType": ["PowerBI"],
        "tableNames": [table], "filterType": "RANGE",
        "rangeFilter": [{"from": start, "fromCondition": "IS_GREATER_THAN_OR_EQUAL_TO",
                         "logicalOperator": "and", "to": end,
                         "toCondition": "IS_LESS_THAN_OR_EQUAL_TO"}],
    }]


LOOK_BACK = re.compile(r"\bCOLUMN\.ADD(?:MONTH|QUARTER|YEAR)\(\s*-|\.RELATIVE\(\s*-", re.I)


def look_back_years(data_input: dict) -> list[tuple[str, int]]:
    """(Forecast label, horizon start year) of each Forecast whose open default reads an earlier period."""
    found = []
    for column in data_input.get("columns", []):
        meta = column.get("columnMeta") or {}
        forecast = (meta.get("measure_type") or {}).get("Forecast")
        if not isinstance(forecast, dict):
            continue
        opening = (((forecast.get("open_period_config") or {}).get("method") or {}).get("DataInput"))
        formula = opening.get("Formula") if isinstance(opening, dict) else None
        start = str((forecast.get("forecast_period") or {}).get("start") or "")[:4]
        if isinstance(formula, str) and LOOK_BACK.search(formula) and start.isdigit():
            found.append((str(meta.get("label")), int(start)))
    return found


def sheet_names(spec: dict, definition: dict) -> set[str] | None:
    """The sheets a scope covers: every sheet, or the named ones (a review can keep a narrower scope)."""
    if "sheets" not in spec:
        return None
    names = spec["sheets"]
    if (not isinstance(names, list) or not names or any(not isinstance(n, str) or not n for n in names)
            or len(set(names)) != len(names)):
        raise chart.ChartSpecError("sheets must be a non-empty list of distinct sheet names")
    unknown = sorted(set(names) - {s["displayName"] for s in definition["sheets"]})
    if unknown:
        raise chart.ChartSpecError(f"no sheet named {', '.join(unknown)}")
    return set(names)


def hierarchy_year(year: dict) -> bool:
    return year.get("columnType") != "Column"


def readers_only(spec: dict) -> bool:
    """`readersOnly: true` scopes only visuals that read another sheet (the plain-Year fallback)."""
    value = spec.get("readersOnly", False)
    if not isinstance(value, bool):
        raise chart.ChartSpecError("readersOnly must be true or false")
    if value and isinstance(spec.get("year"), dict) and "level" in spec["year"]:
        raise chart.ChartSpecError("readersOnly takes a plain Year column; a date-hierarchy Year breaks readers")
    return value


def plain_years(catalog: dict, table: str) -> list[dict]:
    """Whole-number Year columns of a model table: an exact 'Year' first, else every Int64 '...year...'."""
    found = [f for f in catalog.get("fields", []) if f.get("kind") == "column" and f.get("dataType") == "Int64"
             and str(f.get("table", "")).casefold() == str(table).casefold() and "year" in str(f.get("name")).casefold()]
    exact = [f for f in found if str(f.get("name")).casefold() == "year"]
    return exact if len(exact) == 1 else found


def reader_fallback(spec: dict, catalog: dict, end: int, readers: list[dict]) -> dict:
    """What a plain Year column would scope on the readers a date-hierarchy Year skipped. Never applied here."""
    table = spec["year"].get("table", "")
    choices = plain_years(catalog, table)
    sheets = sorted({r["sheet"] for r in readers})
    if not choices:
        return {"refused": f"{table} has no whole-number Year column, so these readers keep every year their source "
                          "shows; a date-hierarchy Year breaks them (\"Failed to execute semantic model request\")"}
    if len(choices) > 1:
        return {"choices": [f"{c['table']}[{c['name']}]" for c in choices],
                "next": "ask the user which Year column should scope the readers; change nothing until they answer"}
    hit = choices[0]
    key = f"{hit['table']}[{hit['name']}]"
    return {"offer": key,
            "spec": {"year": {"table": hit["table"], "column": hit["name"]}, "start": spec["start"], "end": end,
                     "sheets": sheets, "readersOnly": True},
            "wouldChange": [{**r, "filter": f"{key} {spec['start']}..{end}"} for r in readers],
            "next": (f"offer {key} for these readers and change nothing until the user says yes; then run set "
                     "again with this spec, send one update and check it")}


def reads_sheets(props: dict) -> bool:
    """A grid or chart with a From Sheets value takes its rows from the source sheet's query."""
    return any(a.get("sourceType") == "Visual" for a in props.get("pivotAssignments", []))


def apply_period(envelope: dict, spec: dict, catalog: dict) -> tuple[dict, dict]:
    if catalog.get("model", {}).get("id") != chart.model_reference(envelope)["id"]:
        raise chart.ChartSpecError("period field catalog belongs to a different model")
    year, filters = year_scope(catalog, spec, envelope)
    only_readers = readers_only(spec)
    parts = {p["path"]: dict(p) for p in chart._parts(envelope)}
    definition = chart._decode(parts["definition.json"])
    only = sheet_names(spec, definition)
    changed, readers, skipped, notes = [], [], [], []
    for sheet in definition["sheets"]:
        if only is not None and sheet["displayName"] not in only:
            continue
        for visual in sheet.get("workloadItemEntityVisuals", []):
            if visual.get("isEmbedded") or visual["visualType"] in ("TEXT", "BI_TEXT", "SHAPE"):
                continue
            path = f"sheets/{sheet['recordGuid']}/visuals/{visual['visualId']}/properties.json"
            if only_readers and not (path in parts and reads_sheets(chart._decode(parts[path]).get("properties", {}))):
                continue
            if visual["visualType"] in FILTER_ONLY and not (path in parts and _names_year(
                    chart._decode(parts[path]).get("properties", {}), year["id"])):
                skipped.append({"sheet": sheet["displayName"], "visualId": visual["visualId"],
                                "visualType": visual["visualType"]})
                continue  # a navigator or a Super Filter on another field shows no Year values
            if visual["visualType"] not in ("PLANNING", "ANALYTICS_PLUS"):
                raise chart.ChartSpecError(f"period enforcement not verified for {visual['visualType']}; nothing sent")
            if path not in parts:
                raise chart.ChartSpecError(f"missing data visual properties: {path}")
            doc = chart._decode(parts[path])
            props = doc["properties"]
            if not props.get("pivotAssignments"):
                raise chart.ChartSpecError("configure data fields before enforcing a period")
            if reads_sheets(props) and hierarchy_year(year):
                # A date-hierarchy Year filter on a From Sheets reader failed in the editor with "Failed to
                # execute semantic model request" (December 2026). A plain Year column works on readers
                # (VALUES and RANGE, December 2026), so only the hierarchy case is skipped.
                readers.append({"sheet": sheet["displayName"], "visualId": visual["visualId"]})
                continue
            regs = props.setdefault("superFilterAssignments", [])
            matches = []
            for reg in regs:
                assignments = reg.get("pivotAssignments", [])
                if (not reg.get("isDefaultMeasure") and not reg.get("isContextDimension")
                        and len(assignments) == 1 and assignments[0].get("id") == year["id"]):
                    matches.append(reg)
                elif any(year["id"] in f.get("columnIds", []) for f in reg.get("filter", [])):
                    raise chart.ChartSpecError("Year is already restricted in another filter/Context; reconcile first")
            if len(matches) > 1:
                raise chart.ChartSpecError("duplicate Year filter registrations")
            if matches:
                reg = matches[0]
            else:
                assignment = next((a for a in props["pivotAssignments"]
                                   if a.get("id") == year["id"] and a.get("dataRoleType") == "Grouping"), year)
                reg = field_filter(assignment, [], chart.new_filter_id)
                regs.append(reg)
            reg["filter"] = copy.deepcopy(filters)
            reg["configuration"].update(selectAll=False, selectAllState="UNSELECTED")
            parts[path] = chart._encode(path, doc)
            changed.append({"sheet": sheet["displayName"], "visualId": visual["visualId"]})
            inputs = path.replace("properties.json", "dataInput.json")
            for label, year_start in (look_back_years(chart._decode(parts[inputs])) if inputs in parts else []):
                if spec["start"] >= year_start:
                    notes.append(f"{sheet['displayName']}: Forecast {label!r} starts from the period before "
                                 f"{year_start}, which a scope from {spec['start']} hides; scope from "
                                 f"{year_start - 1} to keep it")
    end, source = data_end(catalog, spec)
    if not changed and readers:
        fallback = reader_fallback(spec, catalog, end, readers)
        raise chart.ChartSpecError("no configured data visuals to scope with the date-hierarchy Year: every one reads "
                                   "another sheet. " + json.dumps(fallback, ensure_ascii=False))
    if not changed:
        raise chart.ChartSpecError("no configured data visuals to scope" + (" that read another sheet"
                                                                            if only_readers else ""))
    body = chart.with_source({"definition": {"parts": list(parts.values())}}, envelope)
    report = {"yearField": year["id"], "start": spec["start"], "end": end, "visuals": changed}
    if source:
        report["endFrom"] = source
    if readers:
        report["skippedReaders"] = readers
        report["readerFallback"] = reader_fallback(spec, catalog, end, readers)
        notes.append("sheets that read another sheet keep every year their source shows: a Year filter on "
                     "a date hierarchy breaks them; see readerFallback")
    if skipped:
        report["skippedFilters"] = skipped
    hit = ({} if "level" in spec["year"] else
           chart._lookup(catalog, spec["year"]["table"], spec["year"]["column"], "column", "planning period"))
    if hit.get("hidden"):
        notes.append(f"{year['id']} is hidden in the model; the scope works, but Plan users can't pick it "
                     "in the field list")
    if notes:
        report["notes"] = notes
    return body, report


# Page Navigator (BI_RUNTIME_INPUT) and Super Filter registrations: `set` and `check` skip one that has
# no Year field (it shows no Year values). One with a Year field is refused by `set` and flagged by
# `check`: a Year scope on a slicer is unverified.
FILTER_ONLY = ("BI_RUNTIME_INPUT", "SUPER_FILTER")


def _names_year(props: dict, year_id: str) -> bool:
    fields = [props.get(key) for key in ("pivotAssignments", "superFilterAssignments", "groupMeasureAssignments")]
    return json.dumps(year_id) in json.dumps(fields)


def check_period(envelope: dict, spec: dict, catalog: dict) -> list[str]:
    if catalog.get("model", {}).get("id") != chart.model_reference(envelope)["id"]:
        raise chart.ChartSpecError("period field catalog belongs to a different model")
    year, expected = year_scope(catalog, spec, envelope)
    only_readers = readers_only(spec)
    problems = []
    by_path = {p["path"]: p for p in chart._parts(envelope)}
    definition = chart._decode(by_path["definition.json"])
    only = sheet_names(spec, definition)
    for sheet in definition["sheets"]:
        if only is not None and sheet["displayName"] not in only:
            continue
        for visual in sheet.get("workloadItemEntityVisuals", []):
            if visual.get("isEmbedded") or visual["visualType"] in ("TEXT", "BI_TEXT", "SHAPE"):
                continue
            path = f"sheets/{sheet['recordGuid']}/visuals/{visual['visualId']}/properties.json"
            if only_readers and not (path in by_path and reads_sheets(chart._decode(by_path[path]).get("properties", {}))):
                continue
            if visual["visualType"] in FILTER_ONLY and path in by_path and not _names_year(
                    chart._decode(by_path[path]).get("properties", {}), year["id"]):
                continue  # a navigator or a Super Filter on another field shows no Year values
            if visual["visualType"] not in ("PLANNING", "ANALYTICS_PLUS"):
                problems.append(f"{sheet['displayName']}: period scope unverified for {visual['visualType']}")
                continue
            if path not in by_path:
                problems.append(f"{sheet['displayName']}: missing visual properties")
                continue
            props = chart._decode(by_path[path])["properties"]
            if reads_sheets(props) and hierarchy_year(year):
                if any(year["id"] in f.get("columnIds", []) for r in props.get("superFilterAssignments", [])
                       for f in r.get("filter", [])):
                    problems.append(f"{sheet['displayName']}/{visual['visualId']}: a date-hierarchy Year filter "
                                    "on a From Sheets reader breaks it; remove it or use a plain Year column")
                continue
            matches = [r for r in props.get("superFilterAssignments", [])
                       if not r.get("isDefaultMeasure") and not r.get("isContextDimension")
                       and len(r.get("pivotAssignments", [])) == 1
                       and r["pivotAssignments"][0].get("id") == year["id"]]
            if len(matches) != 1 or matches[0].get("filter") != expected:
                problems.append(f"{sheet['displayName']}/{visual['visualId']}: requested Year scope missing")
    return problems


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("set", "check"))
    parser.add_argument("--definition", required=True)
    parser.add_argument("--fields", required=True)
    parser.add_argument("--spec", required=True)
    parser.add_argument("--out")
    args = parser.parse_args(argv)
    try:
        envelope, catalog, spec = [json.loads(Path(p).read_text(encoding="utf-8"))
                                   for p in (args.definition, args.fields, args.spec)]
        if args.command == "check":
            problems = check_period(envelope, spec, catalog)
            print(json.dumps({"problems": problems}))
            return 1 if problems else 0
        if not args.out:
            raise chart.ChartSpecError("set requires --out")
        body, report = apply_period(envelope, spec, catalog)
        Path(args.out).write_text(json.dumps(body), encoding="utf-8")
        print(json.dumps(report, indent=1))
        return 0
    except (chart.ChartSpecError, OSError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
