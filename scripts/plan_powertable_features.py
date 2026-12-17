"""PowerTable form definitions built from the owning table's saved columns.

Shapes match editor-exported forms.json; identities always come from the target
PowerTable. This module builds definition parts only, never submits a form or
writes a SQL row.
"""

from __future__ import annotations

import uuid
from typing import Any

from plan_chart import ChartSpecError

FORM_SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/plan/definition/PowerTable/Forms/1.0.0/schema.json"


def append_forms(existing: dict | None, configs: list[dict], source_id: str, requests: Any) -> tuple[dict, list[dict]]:
    if not isinstance(requests, list) or not requests:
        raise ChartSpecError("'forms' must be a non-empty list")
    doc = existing if existing is not None else {"$schema": FORM_SCHEMA, "forms": []}
    forms = doc.get("forms")
    if not isinstance(forms, list) or not all(isinstance(f, dict) for f in forms):
        raise ChartSpecError("saved forms must be a list of objects; they are not replaced")
    taken = {str(f.get("title", "")).casefold() for f in forms}
    report = []
    for request in requests:
        if isinstance(request, dict) and set(request) - {"name", "columns"}:
            raise ChartSpecError(f"form options {sorted(set(request) - {'name', 'columns'})} are not supported yet "
                                 "(descriptions, defaults, required fields, title, logo, message, label layout and "
                                 "one entry per user are set in the editor); a form request takes name and "
                                 "optional columns")
        if not isinstance(request, dict):
            raise ChartSpecError("a form request needs name and optional columns (physical SQL column names)")
        name = request.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ChartSpecError("give each form a non-empty name")
        name = name.strip()
        if name.casefold() in taken:
            raise ChartSpecError(f"a form named {name!r} already exists; existing forms are never changed")
        taken.add(name.casefold())
        wanted = request.get("columns", [c["columnName"] for c in configs if c.get("allowEdit") == 1])
        if not isinstance(wanted, list) or not wanted or not all(isinstance(c, str) for c in wanted):
            raise ChartSpecError("form columns must be a non-empty list of SQL column names")
        selected, seen = [], set()
        for column in wanted:
            hits = [c for c in configs if c["columnName"].casefold() == column.casefold()]
            if len(hits) != 1 or column.casefold() in seen:
                raise ChartSpecError(f"form column {column!r} is missing, ambiguous or repeated")
            if hits[0].get("allowEdit") != 1:
                raise ChartSpecError(f"form column {column!r} is read-only; generated identities are omitted")
            seen.add(column.casefold())
            selected.append(hits[0])
        required = {c["columnName"].casefold() for c in configs
                    if c.get("mandatory") == 1 and not (c.get("columnMeta", {}).get("dbMeta") or {}).get("isIdentity")}
        if not required <= seen:
            raise ChartSpecError(f"form must include mandatory columns {sorted(required - seen)}")
        ident = str(uuid.uuid4())
        fields, children = [], []
        for c in selected:
            if not c.get("recordGuid"):
                raise ChartSpecError(f"form column {c['columnName']!r} has no saved recordGuid")
            fields.append({"columnConfigId": c["recordGuid"], "defaultValue": "", "description": "",
                           "formId": ident, "recordGuid": str(uuid.uuid4()), "required": c.get("mandatory", 0)})
            label = c.get("displayName") or c["columnName"]
            children.append({"allowEdit": c.get("allowEdit", 0), "dataKey": c["recordGuid"], "id": c["recordGuid"],
                             "mandatory": c.get("mandatory", 0), "name": label,
                             "props": {"name": label}, "type": "field"})
        forms.append({
            "config": {"fieldLabel": "stacked", "showLogo": True, "showTitle": True, "submissionMessage": ""},
            "description": "", "formFields": fields,
            "layoutMeta": {"children": children, "id": children[0]["id"], "layoutType": "default",
                           "status": 10, "type": "form"},
            "logo": None, "recordGuid": ident, "restrictMultipleEntry": 0, "sourceId": source_id, "title": name,
        })
        report.append({"name": name, "id": ident, "columns": [c["columnName"] for c in selected]})
    return doc, report


def form_problems(doc: dict, configs: list[dict], source_id: str, where: str) -> list[str]:
    forms = doc.get("forms")
    if not isinstance(forms, list):
        return [f"{where}: forms is not a list"]
    known = {str(c.get("recordGuid")).casefold() for c in configs}
    problems, seen = [], set()
    for form in forms:
        if not isinstance(form, dict):
            problems.append(f"{where}: a form is not an object")
            continue
        ident = str(form.get("recordGuid", "")).casefold()
        if not ident or ident in seen:
            problems.append(f"{where}: missing or duplicate form recordGuid")
        seen.add(ident)
        if str(form.get("sourceId", "")).casefold() != source_id.casefold():
            problems.append(f"{where}: form {form.get('title')!r} belongs to another source")
        fields = form.get("formFields")
        if not isinstance(fields, list) or not fields:
            problems.append(f"{where}: form {form.get('title')!r} has no formFields")
            continue
        for field in fields:
            if not isinstance(field, dict) or str(field.get("columnConfigId", "")).casefold() not in known:
                problems.append(f"{where}: form references an unknown columnConfigId")
            elif str(field.get("formId", "")).casefold() != ident:
                problems.append(f"{where}: form field points to a different formId")
    return problems




