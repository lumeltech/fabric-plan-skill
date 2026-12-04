#!/usr/bin/env python3
"""Add a PowerTable sheet to a Fabric Plan, bound to an existing table of a Fabric SQL database.

A PowerTable sheet shows the rows of one SQL table. This script binds an EXISTING table
(creation mode 2): it never creates or changes a table, and never reads or writes rows.

    plan_powertable.py tables --workspace <id> --database <id> --out tables.json
    plan_powertable.py connections --out connections.json
    plan_powertable.py add --definition getdef.json --tables tables.json --connections connections.json \
        --spec table.json --out body.json
    plan_powertable.py check --definition body.json

`tables` reads the database's item properties and its public definition in the `sqlproj`
format (Get SQL Database Definition, `?format=sqlproj`; the default format returns only a
dacpac) and lists every table with its columns and primary key. `connections` lists the
caller's FabricSql connections with their role (`myRole`); the user picks one, the agent never
does. `add` writes the Update Definition body: every part Get Definition returned, plus the new
sheet entry and its parts. `check` validates every PowerTable sheet offline. Send the body
with `plan_chart.py update`. Standard library only.

Observed, not documented (December 2026): on a probe Plan a POWERTABLE sheet built in this
shape saved, and the editor showed the table's 83 rows and 7 columns in Reading mode (INT as
Number, BIT as Checkbox, VARCHAR as Text) with Save greyed out while row add, update and
delete were off. The service added `sourceId` (the source record id) to every column config
and dropped `appDBconnection` from definition.json and the sheet `order`; this script writes
the saved shape. On first open the editor added `dbMeta.maxLength`,
`dbMeta.uniqueConstraintName` and `source.meta.totalRows`; this script writes the first two.
"""

from __future__ import annotations

import argparse
import base64
import copy
import json
import re
import sys
import time
import uuid
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import plan_chart  # noqa: E402  (definition parts, HTTP and LRO helpers, errors)
from plan_chart import ChartSpecError  # noqa: E402

ASSETS = Path(__file__).resolve().parent.parent / "assets" / "powertable"
SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/plan/definition/"
SCHEMAS = {"source.json": SCHEMA + "PowerTable/Source/1.0.0/schema.json",
           "columnConfigs.json": SCHEMA + "PowerTable/ColumnConfigs/1.0.0/schema.json",
           "sourceSettings.json": SCHEMA + "PowerTable/Settings/1.0.0/schema.json"}
POWERTABLE = "POWERTABLE"
VISUAL_TYPE = 30
CREATION_EXISTING = 2  # bind an existing table (1 = a table the editor created)
TABLE_TYPE = 1
ARTIFACT_TYPE = "SQLDbNative"
CONNECTION_TYPE = "FabricSql"
REQUIRED_PARTS = ("properties.json", "source.json", "columnConfigs.json", "sourceSettings.json")
ROW_ACTIONS = {"add": "ROW_ADD", "update": "ROW_UPDATE", "delete": "ROW_DELETE"}
SPEC_KEYS = {"sheet", "database", "schema", "table", "connection", "rows"}
COLUMN_WIDTH = 150

# SQL type -> (PowerTable column type, column kind). Only these rendered on the probe or share their
# code: INT and VARCHAR and BIT rendered; the other integer and text types use the same codes.
INTEGER_BYTES = {"int": 4, "bigint": 8, "smallint": 2, "tinyint": 1}
TEXT_TYPES = {"varchar": 1, "char": 1, "nvarchar": 2, "nchar": 2}  # bytes per character
COLUMN_TYPES = {"number": 6, "checkbox": 11, "text": 1, "decimal": 13, "date": 4, "datetime": 12}
DECIMAL_TYPES = {"decimal", "numeric", "float", "real"}
DATE_BYTES = {"date": 3, "datetime": 8, "smalldatetime": 4}


# ---------------------------------------------------------------- reading CREATE TABLE

def _split_top(text: str) -> list[str]:
    """Split on commas outside parentheses, brackets and quotes."""
    out, depth, cur, quote = [], 0, [], None
    for c in text:
        if quote:
            cur.append(c)
            if c == quote:
                quote = None
            continue
        if c in "[" and depth >= 0:
            quote = "]"
        elif c in "'\"":
            quote = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        elif c == "," and depth == 0:
            out.append("".join(cur).strip())
            cur = []
            continue
        cur.append(c)
    if "".join(cur).strip():
        out.append("".join(cur).strip())
    return out


IDENT = r'(?:\[(?:[^\]]|\]\])+\]|"[^"]+"|[A-Za-z_@#][\w@#$]*)'


def _unquote(ident: str) -> str:
    ident = ident.strip()
    if ident.startswith("[") and ident.endswith("]"):
        return ident[1:-1].replace("]]", "]")
    if ident.startswith('"') and ident.endswith('"'):
        return ident[1:-1]
    return ident


def _names(text: str) -> list[str]:
    """Column names inside `( [a] ASC, [b] )`."""
    return [_unquote(re.match(r"\s*(" + IDENT + ")", item).group(1)) for item in _split_top(text) if item.strip()]


def _max_length(base: str, args: str | None) -> int | None:
    """dbMeta.maxLength: the SQL storage size in bytes, as the editor saves it (Dec 2026 captures)."""
    if base in INTEGER_BYTES:
        return INTEGER_BYTES[base]
    if base in ("decimal", "numeric"):
        precision = int((args or "18").split(",")[0].strip() or 18)
        return 5 if precision <= 9 else 9 if precision <= 19 else 13 if precision <= 28 else 17
    if base == "float":
        return 4 if args and args.strip().isdigit() and int(args) <= 24 else 8
    if base == "real":
        return 4
    if base in DATE_BYTES:
        return DATE_BYTES[base]
    if base == "datetime2":
        return 6 if args and args.strip().isdigit() and int(args) <= 2 else 7 if args and args.strip().isdigit() and int(args) <= 4 else 8
    if base == "bit":
        return 1
    if base in TEXT_TYPES:
        size = (args or "1").strip().lower()
        if size == "max":
            return -1
        return int(size) * TEXT_TYPES[base] if size.isdigit() else None
    return None


def parse_create_table(sql: str) -> dict:
    """{schema, table, primaryKey, columns, problems} from one `CREATE TABLE` script of a sqlproj."""
    head = re.search(r"CREATE\s+TABLE\s+(" + IDENT + r")(?:\s*\.\s*(" + IDENT + r"))?\s*\(", sql, re.I)
    if not head:
        raise ChartSpecError("no CREATE TABLE statement found")
    if head.group(2):
        schema, table = _unquote(head.group(1)), _unquote(head.group(2))
    else:
        schema, table = "dbo", _unquote(head.group(1))
    depth, start, end = 0, head.end() - 1, None
    for i in range(start, len(sql)):
        if sql[i] == "(":
            depth += 1
        elif sql[i] == ")":
            depth -= 1
            if depth == 0:
                end = i
                break
    if end is None:
        raise ChartSpecError(f"{schema}.{table}: the CREATE TABLE statement is not closed")
    columns: list[dict] = []
    primary: list[str] = []
    uniques: list[tuple[str | None, list[str]]] = []
    problems: list[str] = []
    for item in _split_top(sql[start + 1:end]):
        constraint = re.match(r"(?:CONSTRAINT\s+(" + IDENT + r")\s+)?"
                              r"(PRIMARY\s+KEY|UNIQUE|FOREIGN\s+KEY|CHECK|INDEX)\b(.*)", item, re.I | re.S)
        if constraint:
            name, kind, rest = constraint.groups()
            keys = re.search(r"\((.*)\)", rest, re.S)
            kind = kind.upper().split()[0]
            if kind == "PRIMARY" and keys:
                primary += _names(keys.group(1))
            elif kind == "UNIQUE" and keys:
                uniques.append((_unquote(name) if name else None, _names(keys.group(1))))
            continue
        match = re.match(r"(" + IDENT + r")\s+(.*)", item, re.S)
        if not match:
            continue
        name, rest = _unquote(match.group(1)), match.group(2).strip()
        if re.match(r"AS\b", rest, re.I):
            problems.append(f"{name} is a computed column")
            columns.append({"name": name, "type": "computed"})
            continue
        typ = re.match(r"(" + IDENT + r")(?:\s*\(([^)]*)\))?", rest)
        base = _unquote(typ.group(1)).lower() if typ else ""
        args = typ.group(2) if typ else None
        flags = rest[typ.end():] if typ else rest
        column = {"name": name, "type": base, "maxLength": _max_length(base, args),
                  "nullable": not re.search(r"\bNOT\s+NULL\b", flags, re.I),
                  "identity": bool(re.search(r"\bIDENTITY\b", flags, re.I)),
                  "primaryKey": False, "unique": False, "compositeUnique": False, "uniqueConstraint": None}
        if re.search(r"\bPRIMARY\s+KEY\b", flags, re.I):
            primary.append(name)
            column["nullable"] = False
        inline_unique = re.search(r"(?:CONSTRAINT\s+(" + IDENT + r")\s+)?UNIQUE\b", flags, re.I)
        if inline_unique:
            uniques.append((_unquote(inline_unique.group(1)) if inline_unique.group(1) else None, [name]))
        columns.append(column)
    by_name = {c["name"]: c for c in columns}
    for key in primary:
        if key in by_name:
            by_name[key]["primaryKey"] = True
            by_name[key]["nullable"] = False
    for constraint_name, keys in uniques:
        for key in keys:
            if key in by_name:
                by_name[key]["compositeUnique" if len(keys) > 1 else "unique"] = True
                by_name[key]["uniqueConstraint"] = constraint_name
    problems += table_problems(columns, primary)
    return {"schema": schema, "table": table, "primaryKey": primary, "columns": columns, "problems": problems}


def column_kind(column: dict) -> str | None:
    base = column.get("type")
    if base in INTEGER_BYTES:
        return "number"
    if base == "bit":
        return "checkbox"
    if base in TEXT_TYPES:
        return "text"
    if base in DECIMAL_TYPES:
        return "decimal"
    if base == "date":
        return "date"
    if base in ("datetime", "datetime2", "smalldatetime"):
        return "datetime"
    return None


def table_problems(columns: list[dict], primary: list[str]) -> list[str]:
    """Why a table can't be bound yet (empty when it can)."""
    problems = []
    if not primary:
        problems.append("the table has no primary key; a PowerTable needs one to identify rows")
    elif len(primary) > 1:
        problems.append(f"the primary key has {len(primary)} columns {primary}; only a one-column key is verified")
    other = [f"{c['name']} ({c['type']})" for c in columns if c.get("type") != "computed" and column_kind(c) is None]
    if other:
        problems.append("columns of types not verified yet: " + ", ".join(other) +
                        "; verified are int, bigint, smallint, tinyint, bit, varchar, char, nvarchar, nchar, "
                        "decimal, numeric, float, real, date, datetime, datetime2 and smalldatetime")
    return problems


def parse_sqlproj(definition: Any) -> list[dict]:
    """Every table of a SQL database definition in the sqlproj format."""
    parts = ((definition or {}).get("definition") or {}).get("parts")
    if not isinstance(parts, list):
        raise ChartSpecError("the SQL database definition has no parts")
    tables = []
    for part in parts:
        path = str(part.get("path", ""))
        if not re.search(r"(^|/)Tables/[^/]+\.sql$", path, re.I):
            continue
        sql = base64.b64decode(part.get("payload", "")).decode("utf-8-sig")
        if not re.search(r"\bCREATE\s+TABLE\b", sql, re.I):
            continue
        table = parse_create_table(sql)
        table["path"] = path
        tables.append(table)
    if not tables:
        raise ChartSpecError("the SQL database has no tables (no Tables/*.sql in its sqlproj definition)")
    return sorted(tables, key=lambda t: (t["schema"].lower(), t["table"].lower()))


# ---------------------------------------------------------------- Fabric reads (read-only)

def _get(http, token: str, path: str, what: str) -> Any:
    status, _, payload = http("GET", path, token, None)
    if status != 200:
        raise plan_chart._http_error(what, status, payload)
    return payload


def read_tables(workspace_id: str, database_id: str, token: str | None = None, http=None, sleep=time.sleep,
                clock=time.monotonic, timeout: float = plan_chart.POLL_TIMEOUT, progress=None,
                operation_id: str | None = None) -> dict:
    """Database properties plus every table, from public read APIs only."""
    for label, value in (("workspace", workspace_id), ("database", database_id)):
        if not plan_chart.GUID.match(value or ""):
            raise ChartSpecError(f"--{label} must be an id (a GUID), not {value!r}; resolve the name first")
    http = http or plan_chart._fabric_http
    progress = progress or (lambda message: None)
    token = token if token is not None else plan_chart._fabric_token()
    item = _get(http, token, f"/v1/workspaces/{workspace_id}/sqlDatabases/{database_id}", "Get SQL Database")
    workspace = _get(http, token, f"/v1/workspaces/{workspace_id}", "Get Workspace")
    props = item.get("properties") or {}
    host = str(props.get("serverFqdn") or "").split(",")[0]
    if not host or not props.get("databaseName"):
        raise ChartSpecError("the SQL database item has no serverFqdn or databaseName yet; try again later")
    path = f"/v1/workspaces/{workspace_id}/sqlDatabases/{database_id}/getDefinition?format=sqlproj"
    lost = "Do not send it again; wait a few minutes and run tables again."
    if operation_id is not None:
        if not plan_chart.GUID.match(operation_id):
            raise ChartSpecError(f"--operation must be an operation id (a GUID), not {operation_id!r}")
        status, headers, payload = 202, {}, None  # resume: wait on the operation, send nothing
    else:
        status, headers, payload = plan_chart._send_once(http, path, token, {}, "Get SQL Database Definition",
                                                         sleep, lost)
    if status == 202:
        if operation_id is None:
            operation_id = plan_chart._accepted_operation(headers, "Get SQL Database Definition", lost)
        plan_chart._wait_operation(http, token, operation_id, plan_chart._retry_after(headers) if headers else 0,
                                   what="Get SQL Database Definition", command="tables", sleep=sleep, clock=clock,
                                   timeout=timeout, progress=progress)
        payload = _get(http, token, f"/v1/operations/{operation_id}/result", "Fetching the SQL database definition")
    elif status != 200:
        raise plan_chart._http_error("Get SQL Database Definition", status, payload)
    return {"database": {"workspace": workspace_id.lower(), "workspaceName": workspace.get("displayName"),
                         "id": database_id.lower(), "name": item.get("displayName"), "dbHost": host,
                         "dbName": props["databaseName"]},
            "tables": parse_sqlproj(payload)}


def read_connections(token: str | None = None, http=None) -> list[dict]:
    """The caller's FabricSql connections, with their role, following every page."""
    http = http or plan_chart._fabric_http
    token = token if token is not None else plan_chart._fabric_token()
    path, out, pages = "/v1/connections", [], 0
    while path:
        payload = _get(http, token, path, "List Connections")
        for c in (payload or {}).get("value") or []:
            if (c.get("connectionDetails") or {}).get("type") == CONNECTION_TYPE:
                out.append({"id": c.get("id"), "displayName": c.get("displayName"), "myRole": c.get("myRole"),
                            "credentialType": (c.get("credentialDetails") or {}).get("credentialType")})
        nxt = (payload or {}).get("continuationUri")
        pages += 1
        if nxt and (not nxt.startswith(plan_chart.FABRIC_API + "/v1/connections") or pages > 100):
            raise ChartSpecError("List Connections returned an unexpected continuationUri; stopped")
        path = nxt[len(plan_chart.FABRIC_API):] if nxt else None
    return out


# ---------------------------------------------------------------- building the parts

def load_assets(assets_dir: Path = ASSETS) -> dict:
    read = lambda name: json.loads((assets_dir / name).read_text(encoding="utf-8"))  # noqa: E731
    return {"properties": read("properties.json"), "sheet": read("sheet.json")}


def column_config(column: dict, source_id: str) -> dict:
    kind = column_kind(column)
    db = {"isCompositeUnique": column["compositeUnique"], "isIdentity": column["identity"],
          "isNullable": column["nullable"], "isPrimaryKey": column["primaryKey"], "isUnique": column["unique"],
          "maxLength": column["maxLength"], "type": column["type"], "uniqueConstraintName": column["uniqueConstraint"]}
    meta: dict[str, Any] = {"dbMeta": db, "defaultValue": "", "defaultValueType": "NONE",
                            "isPrimaryKey": column["primaryKey"], "resetToDefaultOnRowModify": False,
                            "updateValueOnRowModify": False}
    if kind == "number":
        meta.update(allowNegative=True, largeNumberAbbrevation="", max="", min="", negativeValueFormat="-0",
                    prefix="", suffix="", thousandSeparator="")
    elif kind == "decimal":
        # float/real default to one decimal (an int), decimal/numeric to two (a string), as the editor saves them
        decimals: Any = 1 if column["type"] in ("float", "real") else "2"
        meta.update(allowNegative=True, largeNumberAbbrevation="", max="", min="", negativeValueFormat="-0",
                    noOfDecimals=decimals, prefix="", suffix="", thousandSeparator="")
    elif kind == "date":
        meta.update(format="DEFAULT_LOCALE", max="", min="")
    elif kind == "datetime":
        meta.update(format="DEFAULT_LOCALE_TIME", max="", min="", timeZone="user-local")
    elif kind == "checkbox":
        meta.update(checkboxFormatType="Checkbox", checkedValue="1", unCheckedValue="0")
    else:
        meta.update(maximumAllowedLength="", textFieldColumnType="Any Value")
    return {"allowEdit": 0 if column["identity"] else 1, "columnGuid": column["name"], "columnMeta": meta,
            "columnName": column["name"], "columnType": COLUMN_TYPES[kind], "description": "",
            "displayName": column["name"], "hideColumn": 0,
            "mandatory": 1 if column["primaryKey"] or not column["nullable"] else 0,
            "recordGuid": str(uuid.uuid4()), "sourceId": source_id, "visualColumnType": 1}


def row_setting(action: str, enabled: bool, source_id: str) -> dict:
    """ROW_ADD/ROW_UPDATE always carry the all-users audience (saved that way); ROW_DELETE only when on."""
    settings: dict[str, Any] = {"enabled": enabled}
    if action == "ROW_DELETE" and enabled:
        settings = {"deletionType": "hard", "enabled": True}  # as the editor saves an enabled delete
    setting: dict[str, Any] = {"name": action, "recordGuid": str(uuid.uuid4()), "settings": settings,
                               "sourceId": source_id}
    if action != "ROW_DELETE" or enabled:
        setting = {"filters": [{"filter": {}, "filterType": 1, "name": "all_users",
                                "recordGuid": str(uuid.uuid4())}], **setting}
    return setting


def _resolve_connection(ref: Any, connections: Any) -> dict:
    if not isinstance(ref, str) or not ref.strip():
        raise ChartSpecError("'connection' must be the id or exact name of a FabricSql connection the user chose; "
                             "list them with plan_powertable.py connections and ask")
    if not isinstance(connections, list):
        raise ChartSpecError("--connections must be the output of plan_powertable.py connections")
    wanted = ref.strip().lower()
    hits = [c for c in connections if wanted in (str(c.get("id")).lower(), str(c.get("displayName")).lower())]
    if len(hits) != 1:
        names = [c.get("displayName") for c in connections]
        raise ChartSpecError(f"connection {ref!r} matched {len(hits)} of your FabricSql connections; they are {names}. "
                             "Ask the user which one; never pick one for them")
    return hits[0]


def _resolve_table(spec: dict, tables: Any) -> tuple[dict, dict]:
    if not isinstance(tables, dict) or not isinstance(tables.get("tables"), list):
        raise ChartSpecError("--tables must be the output of plan_powertable.py tables")
    database = spec.get("database")
    if not isinstance(database, dict) or set(database) != {"workspace", "id"}:
        raise ChartSpecError("'database' must be {\"workspace\": <workspace id>, \"id\": <SQL database id>}")
    saved = tables.get("database") or {}
    if (str(database["workspace"]).lower(), str(database["id"]).lower()) != (saved.get("workspace"), saved.get("id")):
        raise ChartSpecError(f"--tables lists database {saved.get('id')!r} in workspace {saved.get('workspace')!r}, "
                             "not the one in the spec; run tables for that database")
    schema, name = spec.get("schema", "dbo"), spec.get("table")
    if not isinstance(name, str) or not name.strip() or not isinstance(schema, str):
        raise ChartSpecError("'table' must name an existing table (and 'schema' its schema, default dbo)")
    hits = [t for t in tables["tables"] if t["schema"].lower() == schema.lower() and t["table"].lower() == name.lower()]
    if len(hits) != 1:
        names = [f"{t['schema']}.{t['table']}" for t in tables["tables"]]
        raise ChartSpecError(f"table {schema}.{name} is not in the database; its tables are {names}. A PowerTable "
                             "binds an existing table: create a new one with the SQL database's own tools first")
    table = hits[0]
    if table.get("problems"):
        raise ChartSpecError(f"table {table['schema']}.{table['table']} can't be bound yet: "
                             + "; ".join(table["problems"]))
    return saved, table


def add_table(envelope: dict, spec: Any, tables: Any, connections: Any,
              assets: dict | None = None) -> tuple[dict, dict]:
    """Return (Update Definition body, report) with one new PowerTable sheet."""
    assets = assets or load_assets()
    if not isinstance(spec, dict) or set(spec) - SPEC_KEYS:
        unknown = sorted(set(spec) - SPEC_KEYS) if isinstance(spec, dict) else []
        raise ChartSpecError(f"unknown PowerTable spec keys {unknown}; allowed: {sorted(SPEC_KEYS)} (forms, "
                             "automations, approvals, row access and imports from files are not supported)")
    parts = [dict(p) for p in plan_chart._parts(envelope)]
    by_path = {p["path"]: p for p in parts}
    definition = plan_chart._decode(by_path["definition.json"])
    name = spec.get("sheet")
    if not isinstance(name, str) or not name.strip():
        raise ChartSpecError("'sheet' must be the new PowerTable sheet's name")
    name = name.strip()
    if name.lower() in {str(s.get("displayName", "")).lower() for s in definition.get("sheets", [])}:
        raise ChartSpecError(f"a sheet named {name!r} already exists; pick another name")
    database, table = _resolve_table(spec, tables)
    connection = _resolve_connection(spec.get("connection"), connections)
    rows = spec.get("rows", {})
    if not isinstance(rows, dict) or set(rows) - set(ROW_ACTIONS) \
            or any(not isinstance(v, bool) for v in rows.values()):
        raise ChartSpecError("'rows' must be {\"add\": bool, \"update\": bool, \"delete\": bool}; all default to false")
    sheet_id, visual_id, source_id = (str(uuid.uuid4()) for _ in range(3))
    base = f"sheets/{sheet_id}/visuals/{visual_id}/"
    names = [c["name"] for c in table["columns"]]
    props = copy.deepcopy(assets["properties"])
    state = props["properties"]["properties"]["visualState"]
    state["columnMeta"] = {n: {"width": COLUMN_WIDTH} for n in names}
    state["manageMeasures"] = [{"id": n, "label": n, "measureType": "data", "name": n, "order": i, "visible": True}
                               for i, n in enumerate(names)]
    source = {"$schema": SCHEMAS["source.json"], "source": {
        "connectionId": connection["id"], "creationMode": CREATION_EXISTING, "dbHost": database["dbHost"],
        "dbName": database["dbName"],
        "meta": {"connectionName": connection.get("displayName"), "databaseId": database["id"],
                 "dbDisplayName": database.get("name"), "workspaceId": database["workspace"],
                 "workspaceName": database.get("workspaceName")},
        "recordGuid": source_id, "schemaName": table["schema"],
        "sqlTargetArtifact": {"artifactId": database["id"], "artifactType": ARTIFACT_TYPE,
                              "workspaceId": database["workspace"]},
        "tableName": table["table"], "tableType": TABLE_TYPE}}
    new = {
        f"sheets/{sheet_id}/sheet.json": copy.deepcopy(assets["sheet"]),
        base + "properties.json": props,
        base + "source.json": source,
        base + "columnConfigs.json": {"$schema": SCHEMAS["columnConfigs.json"],
                                      "columnConfigs": [column_config(c, source_id) for c in table["columns"]]},
        base + "sourceSettings.json": {"$schema": SCHEMAS["sourceSettings.json"], "sourceSettings": [
            row_setting(action, bool(rows.get(key, False)), source_id) for key, action in ROW_ACTIONS.items()]},
    }
    definition.setdefault("sheets", []).append({
        "displayName": name, "isHidden": False, "recordGuid": sheet_id, "sheetType": POWERTABLE,
        "workloadItemEntityVisuals": [{"isEmbedded": False, "visualId": visual_id, "visualType": POWERTABLE}]})
    by_path["definition.json"] = plan_chart._encode("definition.json", definition)
    for path, obj in new.items():
        by_path[path] = plan_chart._encode(path, obj)
    body = plan_chart.with_source({"definition": {"parts": list(by_path.values())}}, envelope)
    problems = check_definition(body)
    if problems:
        raise ChartSpecError("built PowerTable failed its own check: " + "; ".join(problems))
    enabled = [key for key in ROW_ACTIONS if rows.get(key)]
    report = {"sheet": name, "sheetId": sheet_id, "visualId": visual_id,
              "table": f"{table['schema']}.{table['table']}", "database": database.get("name"),
              "connection": connection.get("displayName"), "connectionRole": connection.get("myRole"),
              "columns": {c["name"]: column_kind(c) for c in table["columns"]},
              "rows": {key: bool(rows.get(key, False)) for key in ROW_ACTIONS},
              "readOnly": not enabled}
    if connection.get("myRole") != "Owner":
        report["note"] = (f"the user's role on this connection is {connection.get('myRole')!r}, not Owner: confirm "
                          "the user chose it and may use it for this Plan")
    return body, report


# ---------------------------------------------------------------- check

def check_visual(parts: dict, where: str) -> list[str]:
    """Offline checks of one PowerTable visual's parts (name -> decoded JSON)."""
    problems = [f"{where}: no {name} part" for name in REQUIRED_PARTS if name not in parts]
    if problems:
        return problems
    props = (parts["properties.json"].get("properties") or {}).get("properties") or {}
    if props.get("visualType") != VISUAL_TYPE:
        problems.append(f"{where}: visualType is {props.get('visualType')!r}, expected {VISUAL_TYPE}")
    source = parts["source.json"].get("source") or {}
    for key in ("connectionId", "recordGuid", "schemaName", "tableName", "dbHost", "dbName"):
        if not source.get(key):
            problems.append(f"{where}: source.json has no {key}")
    if source.get("creationMode") not in (1, CREATION_EXISTING):
        problems.append(f"{where}: source creationMode {source.get('creationMode')!r} is not 1 or 2")
    target = source.get("sqlTargetArtifact") or {}
    if not target.get("artifactId") or not target.get("workspaceId") or target.get("artifactType") != ARTIFACT_TYPE:
        problems.append(f"{where}: source.json sqlTargetArtifact must name the database (artifactId, workspaceId, "
                        f"artifactType {ARTIFACT_TYPE})")
    configs = parts["columnConfigs.json"].get("columnConfigs") or []
    names = [c.get("columnName") for c in configs]
    if not configs:
        problems.append(f"{where}: columnConfigs is empty")
    if len(set(names)) != len(names):
        problems.append(f"{where}: columnConfigs repeats a column name")
    if configs and not any((c.get("columnMeta") or {}).get("isPrimaryKey") for c in configs):
        problems.append(f"{where}: no column is the primary key")
    sid = str(source.get("recordGuid", "")).lower()
    for c in configs:
        if "sourceId" in c and str(c["sourceId"]).lower() != sid:
            problems.append(f"{where}: column {c.get('columnName')!r} sourceId is not the source recordGuid")
        if not c.get("recordGuid") or c.get("columnType") is None:
            problems.append(f"{where}: column {c.get('columnName')!r} lacks recordGuid or columnType")
    shown = {m.get("id") for m in (props.get("visualState") or {}).get("manageMeasures") or []}
    missing = [n for n in names if n not in shown]
    if missing:
        problems.append(f"{where}: columns {missing} are not in visualState.manageMeasures")
    seen = set()
    for setting in parts["sourceSettings.json"].get("sourceSettings") or []:
        action = setting.get("name")
        if action not in ROW_ACTIONS.values():
            continue  # other settings (e.g. SCD, COMMENT_SETTINGS from the editor) are left to the service
        if action in seen:
            problems.append(f"{where}: sourceSettings repeats {action}")
        seen.add(action)
        if str(setting.get("sourceId", "")).lower() != sid:
            problems.append(f"{where}: {action} sourceId is not the source recordGuid")
        enabled = (setting.get("settings") or {}).get("enabled")
        if not isinstance(enabled, bool):
            problems.append(f"{where}: {action} settings.enabled is not true or false")
        elif enabled and not setting.get("filters"):
            problems.append(f"{where}: {action} is enabled for no audience (filters is empty)")
    return problems


def _powertable_parts(envelope: dict, sheet_ref: Any) -> tuple[dict, dict, str, str]:
    """(parts by path, the sheet, base path of its visual, where) of one PowerTable sheet with a table."""
    by_path = {p["path"]: dict(p) for p in plan_chart._parts(envelope)}
    definition = plan_chart._decode(by_path["definition.json"])
    hits = [s for s in definition.get("sheets", []) if s.get("sheetType") == POWERTABLE
            and sheet_ref in (s.get("displayName"), s.get("recordGuid"))]
    if len(hits) != 1:
        names = [s.get("displayName") for s in definition.get("sheets", []) if s.get("sheetType") == POWERTABLE]
        raise ChartSpecError(f"'sheet' {sheet_ref!r} matched {len(hits)} PowerTable sheets; PowerTable sheets are {names}")
    visuals = [v for v in hits[0].get("workloadItemEntityVisuals", []) if v.get("visualType") == POWERTABLE]
    if len(visuals) != 1:
        raise ChartSpecError(f"sheet {sheet_ref!r} has no table yet (no PowerTable visual); bind one with `add` first")
    base = f"sheets/{hits[0]['recordGuid']}/visuals/{visuals[0]['visualId']}/"
    lower = {k.lower(): k for k in by_path}
    for name in REQUIRED_PARTS:
        if (base + name).lower() not in lower:
            raise ChartSpecError(f"sheet {sheet_ref!r}: no {name} part")
    base = lower[(base + "source.json").lower()][:-len("source.json")]
    return by_path, hits[0], base, repr(hits[0].get("displayName"))


def set_access(envelope: dict, spec: Any) -> tuple[dict | None, dict]:
    """(Update Definition body, report): turn row add/update/delete on or off on an existing PowerTable,
    with the All users audience on every enabled action; with no 'rows', only repair enabled actions that have
    no audience."""
    if not isinstance(spec, dict) or set(spec) - {"sheet", "rows"} or "sheet" not in spec:
        raise ChartSpecError("the access spec is {\"sheet\": ..., \"rows\": {\"add\": true|false, \"update\": ..., "
                             "\"delete\": ...}}; specific users or groups are not supported")
    rows = spec.get("rows", {})
    if not isinstance(rows, dict) or set(rows) - set(ROW_ACTIONS) or any(not isinstance(v, bool) for v in rows.values()):
        raise ChartSpecError(f"'rows' must map {sorted(ROW_ACTIONS)} to true or false")
    by_path, sheet, base, where = _powertable_parts(envelope, spec["sheet"])
    source = plan_chart._decode(by_path[base + "source.json"]).get("source") or {}
    sid = source.get("recordGuid")
    doc = plan_chart._decode(by_path[base + "sourceSettings.json"])
    settings = doc.setdefault("sourceSettings", [])
    if not isinstance(settings, list) or not all(isinstance(s, dict) for s in settings):
        raise ChartSpecError(f"{where}: sourceSettings must be a list of objects; nothing was changed")
    for action in ROW_ACTIONS.values():
        if sum(s.get("name") == action for s in settings) > 1:
            raise ChartSpecError(f"{where}: sourceSettings repeats {action}; resolve the duplicate before changing access")
    for setting in settings:
        if setting.get("name") in ROW_ACTIONS.values() and not isinstance(setting.get("settings"), dict):
            raise ChartSpecError(f"{where}: {setting['name']} settings is not an object")
    if not sid:
        raise ChartSpecError(f"{where}: source.json has no recordGuid")
    by_name = {s.get("name"): s for s in settings if isinstance(s, dict)}
    changes = []
    for key, action in ROW_ACTIONS.items():
        current = by_name.get(action)
        if key in rows:
            new = row_setting(action, rows[key], sid)
            if current is not None:
                # Preserve editor-owned options and explicit audiences when toggling an action.
                new = {**current, "settings": {**(current.get("settings") or {}), "enabled": rows[key]}}
                if current.get("filters"):
                    new["filters"] = current["filters"]
                elif rows[key]:
                    new["filters"] = row_setting(action, True, sid)["filters"]
                if action == "ROW_DELETE" and rows[key]:
                    new["settings"].setdefault("deletionType", "hard")
                if (current.get("settings") or {}).get("enabled") == rows[key] and (bool(current.get("filters"))
                                                                                    or not rows[key]):
                    continue
                settings[settings.index(current)] = new
            else:
                settings.append(new)
            changes.append({"action": key, "enabled": rows[key]})
        elif not rows and current is not None and (current.get("settings") or {}).get("enabled") \
                and not current.get("filters"):
            current["filters"] = row_setting(action, True, sid)["filters"]
            changes.append({"action": key, "repaired": "All users audience added"})
    report = {"sheet": sheet.get("displayName"), "changes": changes}
    if not changes:
        return None, report
    by_path[base + "sourceSettings.json"] = plan_chart._encode(base + "sourceSettings.json", doc)
    body = plan_chart.with_source({"definition": {"parts": list(by_path.values())}}, envelope)
    problems = check_definition(body)
    if problems:
        raise ChartSpecError("the change failed its own check: " + "; ".join(problems))
    return body, report


def check_definition(envelope: dict) -> list[str]:
    by_path = {p["path"]: p for p in plan_chart._parts(envelope)}
    definition = plan_chart._decode(by_path["definition.json"])
    by_path = {path.lower(): part for path, part in by_path.items()}  # editor ids can differ in case
    problems: list[str] = []
    for sheet in definition.get("sheets", []):
        if sheet.get("sheetType") != POWERTABLE:
            continue
        visuals = [v for v in sheet.get("workloadItemEntityVisuals", []) if v.get("visualType") == POWERTABLE]
        where = repr(sheet.get("displayName"))
        if sheet.get("workloadItemEntityVisuals") == []:
            continue  # An explicitly uninitialized PowerTable opens the product's source setup screen.
        if len(visuals) != 1:
            problems.append(f"{where}: a PowerTable sheet needs exactly one POWERTABLE visual, has {len(visuals)}")
            continue
        base = f"sheets/{sheet['recordGuid']}/visuals/{visuals[0]['visualId']}/".lower()
        found = {name: plan_chart._decode(by_path[base + name.lower()]) for name in REQUIRED_PARTS
                 if base + name.lower() in by_path}
        problems += check_visual(found, where)
        if base + "forms.json" in by_path:
            import plan_powertable_features

            source_id = ((found.get("source.json") or {}).get("source") or {}).get("recordGuid", "")
            configs = (found.get("columnConfigs.json") or {}).get("columnConfigs") or []
            problems += plan_powertable_features.form_problems(
                plan_chart._decode(by_path[base + "forms.json"]), configs, str(source_id), where)
    return problems


def add_shell(envelope: dict, spec: Any) -> tuple[dict, dict]:
    """Append an uninitialized PowerTable sheet, not a configured database table."""
    if not isinstance(spec, dict) or set(spec) != {"sheet"} \
            or not isinstance(spec["sheet"], str) or not spec["sheet"].strip():
        raise ChartSpecError("a deferred sheet spec is {\"sheet\": \"<new name>\"}; no source or columns")
    by_path = {p["path"]: dict(p) for p in plan_chart._parts(envelope)}
    definition = plan_chart._decode(by_path["definition.json"])
    name = spec["sheet"].strip()
    if any(str(s.get("displayName", "")).casefold() == name.casefold() for s in definition.get("sheets", [])):
        raise ChartSpecError(f"a sheet named {name!r} already exists")
    ident = str(uuid.uuid4())
    definition.setdefault("sheets", []).append({
        "recordGuid": ident, "displayName": name, "sheetType": POWERTABLE,
        "isHidden": False, "workloadItemEntityVisuals": [],
    })
    by_path["definition.json"] = plan_chart._encode("definition.json", definition)
    body = plan_chart.with_source({"definition": {"parts": list(by_path.values())}}, envelope)
    return body, {"sheet": name, "id": ident, "state": "uninitialized; choose a source in the editor"}


def add_features(envelope: dict, spec: Any) -> tuple[dict, dict]:
    """Append forms; preserve existing configurations."""
    import plan_powertable_features

    if not isinstance(spec, dict) or set(spec) != {"sheet", "forms"}:
        raise ChartSpecError("the features spec needs sheet and forms; automations are not runtime-verified, "
                             "and approvals need approver assignments outside this definition contract")
    by_path, sheet, base, where = _powertable_parts(envelope, spec["sheet"])
    source = plan_chart._decode(by_path[base + "source.json"]).get("source") or {}
    settings = plan_chart._decode(by_path[base + "sourceSettings.json"]).get("sourceSettings") or []
    report = {"sheet": sheet["displayName"]}
    if "forms" in spec:
        adds = [s for s in settings if s.get("name") == "ROW_ADD"]
        if len(adds) != 1 or (adds[0].get("settings") or {}).get("enabled") is not True or not adds[0].get("filters"):
            raise ChartSpecError(f"{where}: a form needs ROW_ADD enabled for an audience; explicitly set access first")
        configs = plan_chart._decode(by_path[base + "columnConfigs.json"]).get("columnConfigs") or []
        path = base + "forms.json"
        existing = plan_chart._decode(by_path[path]) if path in by_path else None
        doc, report["forms"] = plan_powertable_features.append_forms(existing, configs, source["recordGuid"], spec["forms"])
        by_path[path] = plan_chart._encode(path, doc)
    body = plan_chart.with_source({"definition": {"parts": list(by_path.values())}}, envelope)
    problems = check_definition(body)
    if problems:
        raise ChartSpecError("form failed its own check: " + "; ".join(problems))
    return body, report


def add_lookups(envelope: dict, spec: Any, tables: Any) -> tuple[dict, dict]:
    """Append same-database SQL lookups using catalog-verified keys; never change an existing lookup."""
    if not isinstance(spec, dict) or set(spec) != {"sheet", "lookups"}:
        raise ChartSpecError("the lookup spec must be {\"sheet\": ..., \"lookups\": [...]}")
    requests = spec["lookups"]
    if not isinstance(requests, list) or not requests:
        raise ChartSpecError("'lookups' must be a non-empty list")
    by_path, sheet, base, where = _powertable_parts(envelope, spec["sheet"])
    source = plan_chart._decode(by_path[base + "source.json"]).get("source") or {}
    target = source.get("sqlTargetArtifact") or {}
    database = {"workspace": target.get("workspaceId"), "id": target.get("artifactId")}
    _, local = _resolve_table({"database": database, "schema": source.get("schemaName"),
                               "table": source.get("tableName")}, tables)
    doc = plan_chart._decode(by_path[base + "columnConfigs.json"])
    configs = doc.get("columnConfigs")
    if not isinstance(configs, list) or not all(isinstance(c, dict) for c in configs):
        raise ChartSpecError(f"{where}: columnConfigs must be a list of objects")

    def column(columns: list[dict], name: Any) -> dict:
        hits = [c for c in columns if isinstance(name, str) and c["name"].lower() == name.lower()]
        if len(hits) != 1:
            raise ChartSpecError(f"{where}: column {name!r} must match one of {[c['name'] for c in columns]}")
        return hits[0]

    report, taken = [], set()
    for request in requests:
        if not isinstance(request, dict) or set(request) - {"column", "schema", "table", "key", "label"} \
                or not {"column", "table", "key", "label"} <= set(request):
            raise ChartSpecError("each lookup needs column, table, key, label and optional schema")
        field = column(local["columns"], request["column"])
        if field["name"] in taken:
            raise ChartSpecError(f"lookup column {field['name']!r} was requested twice")
        taken.add(field["name"])
        matches = [c for c in configs if c.get("columnName") == field["name"]]
        if len(matches) != 1:
            raise ChartSpecError(f"{where}: saved column {field['name']!r} is missing or duplicated")
        config = matches[0]
        meta = config.get("columnMeta") or {}
        if meta.get("optionLinking") or config.get("columnType") == 2:
            raise ChartSpecError(f"{where}: {field['name']!r} already has select/lookup settings; they are not replaced")
        if field.get("primaryKey") or field.get("identity"):
            raise ChartSpecError(f"{where}: primary-key and identity columns are not converted to lookups")
        schema, name = request.get("schema", source.get("schemaName")), request["table"]
        remote = [t for t in tables["tables"] if isinstance(schema, str) and isinstance(name, str)
                  and t["schema"].lower() == schema.lower() and t["table"].lower() == name.lower()]
        if len(remote) != 1:
            raise ChartSpecError(f"{where}: lookup table {schema}.{name} was not found uniquely in --tables")
        remote = remote[0]
        key, label = column(remote["columns"], request["key"]), column(remote["columns"], request["label"])
        unique = remote.get("primaryKey") == [key["name"]] or (
            key.get("unique") is True and not key.get("compositeUnique"))
        if not unique:
            raise ChartSpecError(f"{where}: lookup key {key['name']!r} needs a single-column primary or unique key")
        if (field.get("type"), field.get("maxLength")) != (key.get("type"), key.get("maxLength")):
            raise ChartSpecError(f"{where}: lookup key and source column must have matching SQL type and size")
        if key.get("type") not in INTEGER_BYTES and key.get("type") not in TEXT_TYPES:
            raise ChartSpecError(f"{where}: only integer/text lookup keys are supported")
        if column_kind(label) != "text":
            raise ChartSpecError(f"{where}: lookup label must be a text column")
        config["columnType"] = 2
        config["columnMeta"] = {
            "dbMeta": meta["dbMeta"], "defaultValue": None, "defaultValueType": "NONE",
            "isPrimaryKey": False, "resetToDefaultOnRowModify": False, "updateValueOnRowModify": False,
            "fcVisualIdColumnName": None, "fcVisualLabelColumnName": None, "fcVisualName": None,
            "isFilterBasedOnAnotherValue": False, "options": [], "selectionMethod": "LOAD_FROM_DATABASE",
            "optionLinking": {"lookupConfig": [{"id": key["name"], "label": label["name"],
                                               "linkingColumn": field["name"], "order": 0,
                                               "schema": remote["schema"], "table": remote["table"]}]},
        }
        report.append({"column": field["name"], "table": f"{remote['schema']}.{remote['table']}",
                       "key": key["name"], "label": label["name"]})
    by_path[base + "columnConfigs.json"] = plan_chart._encode(base + "columnConfigs.json", doc)
    body = plan_chart.with_source({"definition": {"parts": list(by_path.values())}}, envelope)
    problems = check_definition(body)
    if problems:
        raise ChartSpecError("lookup failed its own check: " + "; ".join(problems))
    return body, {"sheet": sheet["displayName"], "lookups": report}


# ---------------------------------------------------------------- CLI

def _read(path: str) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def cmd_tables(args: argparse.Namespace) -> int:
    try:
        result = read_tables(args.workspace, args.database, timeout=args.timeout, operation_id=args.operation,
                             progress=lambda message: print(message, file=sys.stderr, flush=True))
    except plan_chart.OperationRunning as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 3
    Path(args.out).write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(f"saved {args.out}: database {result['database']['name']!r}")
    for t in result["tables"]:
        state = "can be bound" if not t["problems"] else "can't be bound: " + "; ".join(t["problems"])
        print(f"  {t['schema']}.{t['table']}: {len(t['columns'])} columns, primary key {t['primaryKey']}; {state}")
    return 0


def cmd_connections(args: argparse.Namespace) -> int:
    result = read_connections()
    Path(args.out).write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(f"saved {args.out}: {len(result)} FabricSql connection(s); the user picks one")
    for c in result:
        print(f"  {c['displayName']} ({c['id']}): your role {c['myRole']}, {c['credentialType']}")
    return 0


def cmd_add(args: argparse.Namespace) -> int:
    body, report = add_table(_read(args.definition), _read(args.spec), _read(args.tables), _read(args.connections))
    Path(args.out).write_text(json.dumps(body), encoding="utf-8")
    print(json.dumps({"out": args.out, "powertable": report}, indent=1))
    return 0


def cmd_access(args: argparse.Namespace) -> int:
    body, report = set_access(_read(args.definition), _read(args.spec))
    if body is not None:
        Path(args.out).write_text(json.dumps(body), encoding="utf-8")
    print(json.dumps({"out": args.out if body is not None else None, **report}, indent=1))
    return 0


def cmd_lookup(args: argparse.Namespace) -> int:
    body, report = add_lookups(_read(args.definition), _read(args.spec), _read(args.tables))
    Path(args.out).write_text(json.dumps(body), encoding="utf-8")
    print(json.dumps({"out": args.out, **report}, indent=1))
    return 0


def cmd_features(args: argparse.Namespace) -> int:
    body, report = add_features(_read(args.definition), _read(args.spec))
    Path(args.out).write_text(json.dumps(body), encoding="utf-8")
    print(json.dumps({"out": args.out, **report}, indent=1))
    return 0


def cmd_shell(args: argparse.Namespace) -> int:
    body, report = add_shell(_read(args.definition), _read(args.spec))
    Path(args.out).write_text(json.dumps(body), encoding="utf-8")
    print(json.dumps({"out": args.out, **report}, indent=1))
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    problems = check_definition(_read(args.definition))
    for problem in problems:
        print(f"problem: {problem}")
    print("ok: every PowerTable sheet is consistent" if not problems else f"{len(problems)} problem(s)")
    return 1 if problems else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    tables = sub.add_parser("tables", help="list a Fabric SQL database's tables (read-only)")
    tables.add_argument("--workspace", required=True, help="workspace id of the SQL database (GUID)")
    tables.add_argument("--database", required=True, help="SQL database item id (GUID)")
    tables.add_argument("--out", required=True, help="where to save the table list, e.g. tables.json")
    tables.add_argument("--operation", help="resume waiting on this operation id instead of sending the read")
    tables.add_argument("--timeout", type=float, default=plan_chart.POLL_TIMEOUT, help="seconds to wait (default 600)")
    tables.set_defaults(func=cmd_tables)
    conns = sub.add_parser("connections", help="list your FabricSql connections and your role (read-only)")
    conns.add_argument("--out", required=True, help="where to save the list, e.g. connections.json")
    conns.set_defaults(func=cmd_connections)
    add = sub.add_parser("add", help="add a PowerTable sheet bound to an existing table")
    add.add_argument("--definition", required=True, help="Get Definition result JSON")
    add.add_argument("--tables", required=True, help="output of plan_powertable.py tables")
    add.add_argument("--connections", required=True, help="output of plan_powertable.py connections")
    add.add_argument("--spec", required=True, help="request JSON: {sheet, database, schema, table, connection, rows}")
    add.add_argument("--out", required=True, help="where to write the Update Definition body")
    add.set_defaults(func=cmd_add)
    acc = sub.add_parser("access", help="turn row add/update/delete on or off on an existing PowerTable sheet "
                         "(All users), or repair enabled actions with no audience")
    acc.add_argument("--definition", required=True, help="Get Definition result JSON")
    acc.add_argument("--spec", required=True, help="request JSON: {sheet, rows: {add, update, delete}}")
    acc.add_argument("--out", required=True, help="where to write the Update Definition body")
    acc.set_defaults(func=cmd_access)
    lookup = sub.add_parser("lookup", help="add same-database lookups to existing PowerTable columns")
    lookup.add_argument("--definition", required=True, help="Get Definition result JSON")
    lookup.add_argument("--tables", required=True, help="catalog of the source database from tables")
    lookup.add_argument("--spec", required=True, help="request JSON: {sheet, lookups: [{column, table, key, label}]}")
    lookup.add_argument("--out", required=True, help="where to write the Update Definition body")
    lookup.set_defaults(func=cmd_lookup)
    features = sub.add_parser("features", help="append data-entry forms to a PowerTable with row add enabled")
    features.add_argument("--definition", required=True, help="Get Definition result JSON")
    features.add_argument("--spec", required=True, help="request JSON: {sheet, forms: [{name, columns}]}")
    features.add_argument("--out", required=True, help="where to write the Update Definition body")
    features.set_defaults(func=cmd_features)
    shell = sub.add_parser("shell", help="add an empty, uninitialized PowerTable sheet (no source or columns)")
    shell.add_argument("--definition", required=True, help="Get Definition result JSON")
    shell.add_argument("--spec", required=True, help="request JSON: {sheet: <new name>}")
    shell.add_argument("--out", required=True, help="where to write the Update Definition body")
    shell.set_defaults(func=cmd_shell)
    check = sub.add_parser("check", help="check every PowerTable sheet of a definition offline")
    check.add_argument("--definition", required=True, help="Get Definition result or Update Definition body")
    check.set_defaults(func=cmd_check)
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except ChartSpecError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
