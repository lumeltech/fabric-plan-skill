"""Read and check a Plan's InfoBridge (connectedPlanning/infobridge.json) offline. Never writes.

    plan_bridge.py read  --definition getdef.json
    plan_bridge.py check --definition getdef.json [--base before.json]

`read` lists sources, queries (name, type, inputs, steps), each query's output fields and the grids and
charts that read an output (From Queries values). `check` validates ids and references (owners, step
order, links, groups, consumers) and dependency cycles; with `--base` it also fails when the InfoBridge
part or any From Queries value differs from the earlier definition. Creating, running or refreshing
queries, SQL tables, appends, merges and joins are not done by this skill.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import plan_chart
from plan_chart import ChartSpecError

BRIDGE_PATH = "connectedPlanning/infobridge.json"
BLEND_PATH = "connectedPlanning/blend.json"
SCHEMA = ("https://developer.microsoft.com/json-schemas/fabric/item/plan/definition/ConnectedPlanning/"
          "Infobridge/1.0.0/schema.json")
EMPTY = {"$schema": SCHEMA, "linkedQueries": [], "queryGroups": [], "sources": []}  # what the service returns
TYPES = {10: "PLANNING", 20: "APPEND", 30: "MERGE", 40: "CSV", 50: "JSON", 60: "XLSX", 70: "PARQUET",
         80: "JOIN", 170: "ENCRYPTED_PARQUET", 220: "EDITABLE", 230: "SQL_SOURCE"}
STEPS = {10: "load", 50: "pivot", 60: "rename", 130: "add measure", 140: "append", 150: "merge",
         170: "add dimension", 180: "filter rows", 200: "find and replace", 230: "join", 310: "remove columns"}
OUTPUT_KEYS = (("dimensions", "selectedDimensions"), ("columns", "selectedColumns"),
               ("dateColumns", "selectedDateColumns"), ("hierarchyColumns", "selectedHierarchyColumns"),
               ("measures", "selectedMeasures"))
REFUSED = ("creating, running or refreshing queries, SQL tables, appends, merges, joins and new From Queries "
           "values are not done by this skill; use the editor's InfoBridge")


def _type(value: object) -> str:
    if isinstance(value, int) and not isinstance(value, bool):
        return TYPES.get(value, str(value))
    return str(value).upper() if isinstance(value, str) else "UNKNOWN"


def _name(item: object) -> str:
    if isinstance(item, dict):
        return str(item.get("name") or item.get("label") or item.get("columnName") or item.get("id") or "")
    return str(item)


def _load(envelope: dict) -> tuple[dict, dict, dict, bool]:
    """(parts by path, definition.json, the InfoBridge document, whether the part exists)."""
    by_path = {p["path"]: p for p in plan_chart._parts(envelope)}
    definition = plan_chart._decode(by_path["definition.json"])
    if BRIDGE_PATH not in by_path:
        return by_path, definition, json.loads(json.dumps(EMPTY)), False
    doc = plan_chart._decode(by_path[BRIDGE_PATH])
    if not isinstance(doc, dict) or any(not isinstance(doc.get(k, []), list)
                                        for k in ("sources", "linkedQueries", "queryGroups")):
        raise ChartSpecError("the InfoBridge part is not an object with sources, linkedQueries and queryGroups lists")
    return by_path, definition, doc, True


def _visuals(definition: dict) -> dict[str, tuple[str, str, str]]:
    """visualId -> (sheet name, visual type, properties path)."""
    out = {}
    for sheet in definition.get("sheets", []):
        for visual in sheet.get("workloadItemEntityVisuals", []):
            out[visual.get("visualId")] = (str(sheet.get("displayName")), str(visual.get("visualType")),
                                           f"sheets/{sheet.get('recordGuid')}/visuals/{visual.get('visualId')}/"
                                           "properties.json")
    return out


def _queries(doc: dict) -> list[tuple[dict, dict]]:
    """(owner source, query) of every query."""
    return [(s, q) for s in doc.get("sources", []) if isinstance(s, dict)
            for q in s.get("queries") or [] if isinstance(q, dict)]


def _refs(meta: object) -> list[str]:
    """Query ids a derived source or query names in its meta.queries (append, merge, join, SQL)."""
    refs = []
    for item in (meta or {}).get("queries") or [] if isinstance(meta, dict) else []:
        if isinstance(item, str):
            refs.append(item)
        elif isinstance(item, dict):
            ref = item.get("id") or item.get("queryId") or item.get("sourceId")
            if isinstance(ref, str):
                refs.append(ref)
    return refs


def _inputs(doc: dict, source: dict, query: dict) -> list[str]:
    linked = [str(l.get("queryId")) for l in doc.get("linkedQueries", [])
              if isinstance(l, dict) and l.get("sourceId") == source.get("sourceGuid")]
    out = []
    for ref in linked + _refs(source.get("meta")) + _refs(query.get("meta")):
        if ref not in out:
            out.append(ref)
    return out


def _outputs(query: dict) -> tuple[dict, set[str]]:
    """Output fields by kind (the selected list when saved, else the full list) and their ids."""
    meta = query.get("meta") if isinstance(query.get("meta"), dict) else {}
    out, ids = {}, set()
    for full, selected in OUTPUT_KEYS:
        items = meta.get(selected) if meta.get(selected) else meta.get(full)
        if items:
            out[full] = [_name(i) for i in items]
            ids |= {str(i.get("id")) for i in items if isinstance(i, dict) and i.get("id") is not None}
    for item in meta.get("includeMeasures") or []:
        if isinstance(item, dict) and item.get("id") is not None:
            ids.add(str(item["id"]))
    return out, ids


def _walk(value: object):
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from _walk(item)
    elif isinstance(value, list):
        for item in value:
            yield from _walk(item)


def consumers(by_path: dict, definition: dict) -> list[dict]:
    """Every From Queries value (sourceType InfoBridge) on any visual, with its query and output field."""
    out = []
    for visual, (sheet, kind, path) in _visuals(definition).items():
        if path not in by_path:
            continue
        seen = set()
        for node in _walk(plan_chart._decode(by_path[path])):
            if node.get("sourceType") != "InfoBridge":
                continue
            ident = str(node.get("id") or node.get("sourceId") or "")
            if ident in seen:
                continue  # a filter card or view can repeat the same value
            seen.add(ident)
            field = ident[ident.find("[") + 1:-1] if "[" in ident and ident.endswith("]") else None
            out.append({"sheet": sheet, "visualType": kind, "visualId": visual,
                        "value": node.get("customName") or node.get("name") or node.get("columnName"),
                        "queryId": str(node.get("queryId") or (ident.split("[")[0] if "[" in ident else "")),
                        "outputField": field, "assignment": node})
    return out


def read_bridge(envelope: dict) -> dict:
    by_path, definition, doc, present = _load(envelope)
    visuals = _visuals(definition)
    used = consumers(by_path, definition)
    names = {q.get("queryId"): q.get("name") for _, q in _queries(doc)}
    sources, queries = [], []
    for source in doc.get("sources", []):
        if not isinstance(source, dict):
            continue
        sources.append({"sourceGuid": source.get("sourceGuid"), "name": source.get("name"),
                        "type": _type(source.get("type")),
                        "sheet": visuals.get(source.get("visualId"), (None,))[0],
                        "queries": [q.get("queryId") for q in source.get("queries") or [] if isinstance(q, dict)]})
    for source, query in _queries(doc):
        outputs, _ = _outputs(query)
        steps = [s.get("meta", {}) for s in sorted(query.get("transformationSteps") or [],
                                                   key=lambda s: s.get("stepIndex", 0) if isinstance(s, dict) else 0)
                 if isinstance(s, dict)]
        readers = [{k: c[k] for k in ("sheet", "visualType", "value", "outputField")}
                   for c in used if c["queryId"] == query.get("queryId")]
        queries.append({"queryId": query.get("queryId"), "name": query.get("name"), "type": _type(query.get("type")),
                        "source": source.get("name"),
                        "inputs": [{"queryId": i, "name": names.get(i)} for i in _inputs(doc, source, query)],
                        "steps": [STEPS.get(m.get("type"), m.get("name") or str(m.get("type"))) for m in steps],
                        "outputs": outputs, "readBy": readers})
    unresolved = [{k: c[k] for k in ("sheet", "visualType", "value", "queryId", "outputField")}
                  for c in used if c["queryId"] not in names]
    summary = [f"{len(sources)} source(s), {len(queries)} query(ies), {len(used)} From Queries value(s)"]
    if not present:
        summary.append("this definition has no InfoBridge part")
    for query in queries:
        line = f"{query['name']} ({query['type']}, from {query['source']})"
        if query["inputs"]:
            line += " <- " + ", ".join(str(i["name"] or i["queryId"]) for i in query["inputs"])
        if query["readBy"]:
            line += "; read by " + ", ".join(f"{r['sheet']}/{r['value']}" for r in query["readBy"])
        summary.append(line)
    if unresolved:
        summary.append(f"{len(unresolved)} From Queries value(s) name a query this file does not hold")
    return {"sources": sources, "queries": queries, "unresolvedConsumers": unresolved,
            "groups": [{"name": g.get("name"), "queryIds": g.get("queryIds")} for g in doc.get("queryGroups", [])
                       if isinstance(g, dict)],
            "summary": summary, "writes": REFUSED}


def _cycle(edges: dict[str, set[str]]) -> list[str] | None:
    state, stack = {}, []

    def visit(node: str) -> list[str] | None:
        state[node] = 1
        stack.append(node)
        for nxt in sorted(edges.get(node, ())):
            if state.get(nxt) == 1:
                return stack[stack.index(nxt):] + [nxt]
            if nxt not in state:
                found = visit(nxt)
                if found:
                    return found
        stack.pop()
        state[node] = 2
        return None

    for node in sorted(edges):
        if node not in state:
            found = visit(node)
            if found:
                return found
    return None


def _owned(by_path: dict) -> dict[str, object]:
    """The InfoBridge part (a missing one reads as the service's empty document) and other InfoBridge parts."""
    out = {BRIDGE_PATH: plan_chart._decode(by_path[BRIDGE_PATH]) if BRIDGE_PATH in by_path else EMPTY}
    for path, part in by_path.items():
        if path.startswith("connectedPlanning/") and path not in (BRIDGE_PATH, BLEND_PATH):
            out[path] = plan_chart._decode(part)
    return out


def check_bridge(envelope: dict, base: dict | None = None) -> dict:
    by_path, definition, doc, present = _load(envelope)
    problems, notes = [], []
    sources = [s for s in doc.get("sources", []) if isinstance(s, dict)]
    if len(sources) != len(doc.get("sources", [])):
        problems.append("a source is not an object")
    guids = [s.get("sourceGuid") for s in sources]
    if any(not isinstance(g, str) or not g for g in guids) or len(set(guids)) != len(guids):
        problems.append("missing or duplicate sourceGuid")
    queries = _queries(doc)
    ids = [q.get("queryId") for _, q in queries]
    if any(not isinstance(i, str) or not i for i in ids) or len(set(ids)) != len(ids):
        problems.append("missing or duplicate queryId")
    known, owners = set(ids), set(guids)
    edges: dict[str, set[str]] = {str(i): set() for i in ids}
    for source, query in queries:
        where = f"query {query.get('name') or query.get('queryId')!r}"
        if "sourceId" in query and query.get("sourceId") != source.get("sourceGuid"):
            problems.append(f"{where}: sourceId is not its source {source.get('name')!r}")
        steps = query.get("transformationSteps")
        if isinstance(steps, list) and steps:
            order = [s.get("stepIndex") if isinstance(s, dict) else None for s in steps]
            if sorted(o for o in order if isinstance(o, int)) != list(range(1, len(steps) + 1)):
                problems.append(f"{where}: steps are not numbered 1..{len(steps)}")
        if "writebackSettings" in query and query["writebackSettings"] is not None:
            problems.append(f"{where}: writebackSettings must be null (an empty object failed an import)")
        for ref in _inputs(doc, source, query):
            if ref not in known:
                problems.append(f"{where}: input {ref!r} is not a query of this Plan")
            else:
                edges.setdefault(ref, set()).add(str(query.get("queryId")))
    links = [l for l in doc.get("linkedQueries", []) if isinstance(l, dict)]
    link_ids = [l.get("linkedQueryGuid") for l in links if l.get("linkedQueryGuid") is not None]
    if len(set(link_ids)) != len(link_ids):
        problems.append("duplicate linkedQueryGuid")
    for link in links:
        if link.get("queryId") not in known:
            problems.append(f"link {link.get('linkedQueryGuid')!r}: query {link.get('queryId')!r} does not exist")
        if link.get("sourceId") not in owners:
            problems.append(f"link {link.get('linkedQueryGuid')!r}: source {link.get('sourceId')!r} does not exist")
    for group in doc.get("queryGroups", []):
        for ref in (group.get("queryIds") or []) if isinstance(group, dict) else []:
            if ref not in known:
                problems.append(f"group {group.get('name')!r}: query {ref!r} does not exist")
    loop = _cycle(edges)
    if loop:
        problems.append("query dependency cycle: " + " -> ".join(loop))
    for item in consumers(by_path, definition):
        where = f"{item['sheet']} ({item['visualType']}) value {item['value']!r}"
        if item["queryId"] in known:
            _, outputs = _outputs(next(q for _, q in queries if q.get("queryId") == item["queryId"]))
            if item["outputField"] and outputs and item["outputField"] not in outputs:
                notes.append(f"{where}: output field {item['outputField']!r} is not in the query's saved field "
                             "list; the service resolves it, so it is not checked here")
        elif item["queryId"].isdigit():
            notes.append(f"{where}: query {item['queryId']} is a storage key, which this file does not hold; "
                         "not checked offline")
        else:
            problems.append(f"{where}: query {item['queryId']!r} does not exist")
    if not present:
        notes.append("no InfoBridge part; the service returns an empty one on readback")
    report = {"ok": not problems, "problems": problems, "notes": notes,
              "counts": {"sources": len(sources), "queries": len(queries)}}
    if base is not None:
        base_parts = {p["path"]: p for p in plan_chart._parts(base)}
        before, after = _owned(base_parts), _owned(by_path)
        changed = sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p))
        base_definition = plan_chart._decode(base_parts["definition.json"])
        was = {(c["visualId"], json.dumps(c["assignment"], sort_keys=True)) for c in consumers(base_parts,
                                                                                            base_definition)}
        now = {(c["visualId"], json.dumps(c["assignment"], sort_keys=True)) for c in consumers(by_path, definition)}
        for path in changed:
            report["problems"].append(f"{path} differs from the base definition")
        if was != now:
            report["problems"].append(f"From Queries values differ from the base definition "
                                      f"({len(was - now)} gone or changed, {len(now - was)} new or changed)")
        report["ok"] = not report["problems"]
        report["unchangedFromBase"] = not changed and was == now
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    read = sub.add_parser("read", help="list sources, queries, outputs and the visuals that read them")
    read.add_argument("--definition", required=True)
    check = sub.add_parser("check", help="validate references and cycles; --base: fail on any InfoBridge change")
    check.add_argument("--definition", required=True)
    check.add_argument("--base", help="an earlier definition the InfoBridge must equal")
    args = parser.parse_args(argv)
    try:
        envelope = json.loads(Path(args.definition).read_text(encoding="utf-8"))
        if args.command == "read":
            print(json.dumps(read_bridge(envelope), indent=1, ensure_ascii=False))
            return 0
        base = json.loads(Path(args.base).read_text(encoding="utf-8")) if args.base else None
        report = check_bridge(envelope, base)
        print(json.dumps(report, indent=1, ensure_ascii=False))
        return 0 if report["ok"] else 1
    except (ChartSpecError, OSError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
