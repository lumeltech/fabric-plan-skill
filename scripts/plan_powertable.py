#!/usr/bin/env python3
"""Add a PowerTable sheet to a Fabric Plan, bound to an existing table of a Fabric SQL database.

A PowerTable sheet shows the rows of one SQL table. This script binds an EXISTING table
(creation mode 2): it never creates or changes a table, and never reads or writes rows.

    plan_powertable.py tables --workspace <id> --database <id> --out tables.json
    plan_powertable.py connections --out connections.json
    plan_powertable.py add --definition getdef.json --tables tables.json --connections connections.json \
        --spec table.json --out body.json
    plan_powertable.py lookup|repair --definition getdef.json --tables tables.json --spec lookup.json [--out body.json]
    plan_powertable.py check --definition body.json [--base getdef.json]

`tables` reads the database's item properties and its public definition in the `sqlproj`
format (Get SQL Database Definition, `?format=sqlproj`; the default format returns only a
dacpac) and lists every table with its columns and primary key. `connections` lists the
caller's FabricSql connections with their role (`myRole`); the user picks one, the agent never
does. `add` writes the Update Definition body: every part Get Definition returned, plus the new
sheet entry and its parts. `lookup` adds database lookups (an ordered `chain` follows keys through
further tables); `repair` replaces or restores them and refills `source.meta` labels from public GETs (a
dry run without --out). `check` validates every PowerTable sheet offline; with --base it also fails when
automations.json, approvals.json or a saved form would not travel unchanged. Send the body with
`plan_chart.py update`. Standard library only.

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
    foreign: list[dict] = []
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
            elif kind == "FOREIGN":
                local = re.match(r"\s*\(([^)]*)\)", rest)
                if local:
                    foreign += _references(name, _names(local.group(1)), rest[local.end():], schema)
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
        inline_fk = re.search(r"(?:CONSTRAINT\s+(" + IDENT + r")\s+)?(?:FOREIGN\s+KEY\s+)?(?=REFERENCES\b)", flags, re.I)
        if inline_fk:
            foreign += _references(inline_fk.group(1), [name], flags[inline_fk.end():], schema)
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
    return {"schema": schema, "table": table, "primaryKey": primary, "columns": columns, "foreignKeys": foreign,
            "problems": problems}


def _references(name: str | None, columns: list[str], text: str, schema: str) -> list[dict]:
    """A declared foreign key `REFERENCES [s].[t] ([c])` after its local columns (empty if unreadable)."""
    match = re.match(r"\s*REFERENCES\s+(" + IDENT + r")(?:\s*\.\s*(" + IDENT + r"))?\s*\(([^)]*)\)", text, re.I)
    if not match:
        return []
    ref_schema, ref_table = (match.group(1), match.group(2)) if match.group(2) else (schema, match.group(1))
    return [{"name": _unquote(name) if name else None, "columns": columns, "schema": _unquote(ref_schema),
             "table": _unquote(ref_table), "references": _names(match.group(3))}]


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


LOOKUP_KEYS = {"column", "schema", "table", "key", "label", "chain"}
HOP_KEYS = {"column", "schema", "table", "key", "label"}
EDITOR_LOOKUP_KEYS = ("filters", "cascade", "cascading", "filterBy")


def _catalog_column(where: str, columns: list[dict], name: Any) -> dict:
    hits = [c for c in columns if isinstance(name, str) and c["name"].lower() == name.lower()]
    if len(hits) != 1:
        raise ChartSpecError(f"{where}: column {name!r} must match one of {[c['name'] for c in columns]}")
    return hits[0]


def _hop(where: str, tables: dict, linking: dict, request: dict, schema: Any, order: int) -> tuple[dict, dict, dict]:
    """(lookup table, key column, record): `linking` holds the key of the request's table. The service joins
    `previous.[linkingColumn] = lookup.[id]`, so id is the lookup table's key and linkingColumn the holder."""
    name = request["table"]
    remote = [t for t in tables["tables"] if isinstance(schema, str) and isinstance(name, str)
              and t["schema"].lower() == schema.lower() and t["table"].lower() == name.lower()]
    if len(remote) != 1:
        raise ChartSpecError(f"{where}: lookup table {schema}.{name} was not found uniquely in --tables")
    remote = remote[0]
    key, label = _catalog_column(where, remote["columns"], request["key"]), \
        _catalog_column(where, remote["columns"], request["label"])
    unique = remote.get("primaryKey") == [key["name"]] or (
        key.get("unique") is True and not key.get("compositeUnique"))
    if not unique:
        raise ChartSpecError(f"{where}: lookup key {key['name']!r} needs a single-column primary or unique key")
    if (linking.get("type"), linking.get("maxLength")) != (key.get("type"), key.get("maxLength")):
        raise ChartSpecError(f"{where}: lookup key and source column must have matching SQL type and size")
    if key.get("type") not in INTEGER_BYTES and key.get("type") not in TEXT_TYPES:
        raise ChartSpecError(f"{where}: only integer/text lookup keys are supported")
    if column_kind(label) != "text":
        raise ChartSpecError(f"{where}: lookup label must be a text column")
    return remote, key, {"id": key["name"], "label": label["name"], "linkingColumn": linking["name"],
                         "order": order, "schema": remote["schema"], "table": remote["table"]}


def _foreign_key(where: str, holder: dict, linking: dict, remote: dict, key: dict) -> str:
    """'declared' or 'none declared'; refuse a declared foreign key that points somewhere else."""
    if "foreignKeys" not in holder:
        return "unknown: run tables again to list declared foreign keys"
    declared = [fk for fk in holder["foreignKeys"] if [c.lower() for c in fk.get("columns", [])] == [linking["name"].lower()]]
    if not declared:
        return "none declared"
    target = (remote["schema"].lower(), remote["table"].lower(), [key["name"].lower()])
    if not any((str(fk.get("schema")).lower(), str(fk.get("table")).lower(),
                [c.lower() for c in fk.get("references", [])]) == target for fk in declared):
        found = ", ".join(f"{fk.get('schema')}.{fk.get('table')}({', '.join(fk.get('references', []))})" for fk in declared)
        raise ChartSpecError(f"{where}: {holder['schema']}.{holder['table']}.{linking['name']} has a declared foreign "
                             f"key to {found}, not {remote['schema']}.{remote['table']}({key['name']}); follow the "
                             "declared key or ask the user")
    return "declared"


def _lookup_records(where: str, local: dict, field: dict, request: dict, tables: dict, schema: Any) -> tuple[list, dict]:
    """Every lookupConfig record of one request (its first hop plus an optional ordered chain) and its report."""
    remote, key, record = _hop(where, tables, field, request, request.get("schema", schema), 0)
    records = [record]
    report = {"column": field["name"], "table": f"{remote['schema']}.{remote['table']}",
              "key": key["name"], "label": record["label"]}
    if "chain" not in request:
        return records, report
    chain = request["chain"]
    if not isinstance(chain, list) or not chain:
        raise ChartSpecError(f"{where}: 'chain' must be a non-empty ordered list of hops")
    visited = {(local["schema"].lower(), local["table"].lower()), (remote["schema"].lower(), remote["table"].lower())}
    hops, holder = [], remote
    for hop in chain:
        if not isinstance(hop, dict) or set(hop) - HOP_KEYS or not {"column", "table", "key", "label"} <= set(hop):
            raise ChartSpecError(f"{where}: each chain hop needs column (a column of the previous lookup table), "
                                 "table, key, label and optional schema")
        schema = hop.get("schema", holder["schema"])
        if (str(schema).lower(), str(hop["table"]).lower()) in visited:
            raise ChartSpecError(f"{where}: the chain reaches {schema}.{hop['table']} twice; each hop must "
                                 "lead to a new table")
        linking = _catalog_column(where, holder["columns"], hop["column"])
        nxt, key, record = _hop(where, tables, linking, hop, schema, len(records))
        visited.add((nxt["schema"].lower(), nxt["table"].lower()))
        hops.append({"column": linking["name"], "table": f"{nxt['schema']}.{nxt['table']}", "key": key["name"],
                     "label": record["label"], "foreignKey": _foreign_key(where, holder, linking, nxt, key)})
        records.append(record)
        holder = nxt
    report["chain"] = hops
    return records, report


def _check_lookup_request(request: Any) -> None:
    if isinstance(request, dict) and any(k in request for k in EDITOR_LOOKUP_KEYS):
        raise ChartSpecError("lookup filters (choices that depend on another column) are not supported; "
                             "set them in the editor")
    if not isinstance(request, dict) or set(request) - LOOKUP_KEYS or not {"column", "table", "key", "label"} <= set(request):
        raise ChartSpecError("each lookup needs column, table, key, label and optional schema and chain")


def _lookup_meta(meta: dict, records: list) -> dict:
    return {
        "dbMeta": meta["dbMeta"], "defaultValue": None, "defaultValueType": "NONE",
        "isPrimaryKey": False, "resetToDefaultOnRowModify": False, "updateValueOnRowModify": False,
        "fcVisualIdColumnName": None, "fcVisualLabelColumnName": None, "fcVisualName": None,
        "isFilterBasedOnAnotherValue": False, "options": [], "selectionMethod": "LOAD_FROM_DATABASE",
        "optionLinking": {"lookupConfig": records},
    }


def _lookup_context(envelope: dict, spec: dict, tables: Any) -> tuple:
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
    return by_path, sheet, base, where, source, local, doc, configs


def _saved_column(where: str, configs: list, field: dict) -> dict:
    matches = [c for c in configs if c.get("columnName") == field["name"]]
    if len(matches) != 1:
        raise ChartSpecError(f"{where}: saved column {field['name']!r} is missing or duplicated")
    if field.get("primaryKey") or field.get("identity"):
        raise ChartSpecError(f"{where}: primary-key and identity columns are not converted to lookups")
    return matches[0]


def add_lookups(envelope: dict, spec: Any, tables: Any) -> tuple[dict, dict]:
    """Append same-database SQL lookups (optionally chained) using catalog-verified keys; never change an
    existing lookup."""
    if not isinstance(spec, dict) or set(spec) != {"sheet", "lookups"}:
        raise ChartSpecError("the lookup spec must be {\"sheet\": ..., \"lookups\": [...]}")
    requests = spec["lookups"]
    if not isinstance(requests, list) or not requests:
        raise ChartSpecError("'lookups' must be a non-empty list")
    by_path, sheet, base, where, source, local, doc, configs = _lookup_context(envelope, spec, tables)
    report, taken = [], set()
    for request in requests:
        _check_lookup_request(request)
        field = _catalog_column(where, local["columns"], request["column"])
        if field["name"] in taken:
            raise ChartSpecError(f"lookup column {field['name']!r} was requested twice")
        taken.add(field["name"])
        matches = [c for c in configs if c.get("columnName") == field["name"]]
        if len(matches) != 1:
            raise ChartSpecError(f"{where}: saved column {field['name']!r} is missing or duplicated")
        config = matches[0]
        meta = config.get("columnMeta") or {}
        if meta.get("optionLinking") or config.get("columnType") == 2:
            raise ChartSpecError(f"{where}: {field['name']!r} already has select/lookup settings; they are not "
                                 "replaced here (use repair for a saved database lookup)")
        _saved_column(where, configs, field)
        records, entry = _lookup_records(where, local, field, request, tables, source.get("schemaName"))
        config["columnType"] = 2
        config["columnMeta"] = _lookup_meta(meta, records)
        report.append(entry)
    by_path[base + "columnConfigs.json"] = plan_chart._encode(base + "columnConfigs.json", doc)
    body = plan_chart.with_source({"definition": {"parts": list(by_path.values())}}, envelope)
    problems = check_definition(body)
    if problems:
        raise ChartSpecError("lookup failed its own check: " + "; ".join(problems))
    return body, {"sheet": sheet["displayName"], "lookups": report}


# ---------------------------------------------------------------- repair (lookups and source labels)

DRY_RUN_STOP = ("STOP: this was a dry run and nothing was saved. Show these changes to the user and end your turn. "
                "Run again with --out and send the update only after the user replies yes to this list; the "
                "original request is not that yes")
REPAIR_KEYS = {"sheet", "lookups", "sourceMeta"}
META_KEYS = ("connectionName", "databaseId", "dbDisplayName", "workspaceId", "workspaceName")


def read_source_records(source: dict, token: str | None = None, http=None) -> dict:
    """The current connection, workspace and SQL database records a PowerTable source names (public GETs only)."""
    target = source.get("sqlTargetArtifact") or {}
    ids = {"connection": source.get("connectionId"), "workspace": target.get("workspaceId"),
           "database": target.get("artifactId")}
    for label, value in ids.items():
        if not plan_chart.GUID.match(str(value or "")):
            raise ChartSpecError(f"source.json {label} id {value!r} is not a GUID; nothing was read or written")
    http = http or plan_chart._fabric_http
    token = token if token is not None else plan_chart._fabric_token()
    return {"connection": _get(http, token, f"/v1/connections/{ids['connection']}", "Get Connection"),
            "workspace": _get(http, token, f"/v1/workspaces/{ids['workspace']}", "Get Workspace"),
            "database": _get(http, token, f"/v1/workspaces/{ids['workspace']}/sqlDatabases/{ids['database']}",
                             "Get SQL Database")}


def _repaired_meta(where: str, source: dict, records: Any) -> dict:
    target = source.get("sqlTargetArtifact") or {}
    expected = {"connection": source.get("connectionId"), "workspace": target.get("workspaceId"),
                "database": target.get("artifactId")}
    if not isinstance(records, dict):
        raise ChartSpecError("the source records must hold connection, workspace and database")
    for label, value in expected.items():
        record = records.get(label)
        if not isinstance(record, dict) or str(record.get("id", "")).lower() != str(value).lower():
            raise ChartSpecError(f"{where}: the {label} record does not match the saved source binding; "
                                 "nothing was changed")
        if not isinstance(record.get("displayName"), str) or not record["displayName"].strip():
            raise ChartSpecError(f"{where}: the {label} record has no displayName; nothing was changed")
    meta = source.get("meta")
    if meta is None:
        meta = {}
    if not isinstance(meta, dict):
        raise ChartSpecError(f"{where}: source.meta is not an object; nothing was changed")
    return {**meta, "connectionName": records["connection"]["displayName"],
            "databaseId": target.get("artifactId"), "dbDisplayName": records["database"]["displayName"],
            "workspaceId": target.get("workspaceId"), "workspaceName": records["workspace"]["displayName"]}


def repair_definition(envelope: dict, spec: Any, tables: Any = None, fetch=None) -> tuple[dict | None, dict]:
    """(Update Definition body or None, report): replace or restore database lookups on named columns and/or
    refill source.meta labels from the current public records. Only that sheet's columnConfigs.json and
    source.json can change; every other part keeps its bytes."""
    if not isinstance(spec, dict) or set(spec) - REPAIR_KEYS or not isinstance(spec.get("sheet"), str):
        raise ChartSpecError("the repair spec is {\"sheet\": ..., \"lookups\": [...], \"sourceMeta\": true} "
                             "with lookups, sourceMeta or both")
    lookups, want_meta = spec.get("lookups"), spec.get("sourceMeta", False)
    if want_meta is not True and want_meta is not False:
        raise ChartSpecError("'sourceMeta' must be true or false")
    if lookups is None and not want_meta:
        raise ChartSpecError("name the lookups to repair, sourceMeta: true, or both")
    if lookups is not None and (not isinstance(lookups, list) or not lookups):
        raise ChartSpecError("'lookups' must be a non-empty list")
    by_path, sheet, base, where = _powertable_parts(envelope, spec["sheet"])
    report: dict[str, Any] = {"sheet": sheet.get("displayName"), "lookups": [], "sourceMeta": {}}
    if lookups is not None:
        if tables is None:
            raise ChartSpecError("--tables (the output of tables for this database) is needed to repair lookups")
        by_path, _, _, _, source, local, doc, configs = _lookup_context(envelope, spec, tables)
        taken, changed = set(), False
        for request in lookups:
            _check_lookup_request(request)
            field = _catalog_column(where, local["columns"], request["column"])
            if field["name"] in taken:
                raise ChartSpecError(f"lookup column {field['name']!r} was requested twice")
            taken.add(field["name"])
            config = _saved_column(where, configs, field)
            meta = config.get("columnMeta") or {}
            records, entry = _lookup_records(where, local, field, request, tables, source.get("schemaName"))
            if meta.get("optionLinking") or config.get("columnType") == 2:
                if meta.get("selectionMethod") != "LOAD_FROM_DATABASE":
                    raise ChartSpecError(f"{where}: {field['name']!r} is a select list "
                                         f"({meta.get('selectionMethod')}), not a database lookup; it is not replaced")
                link = meta.get("optionLinking")
                extra = sorted(k for k, v in (link or {}).items() if k != "lookupConfig" and v not in (None, [], {}, ""))
                if not isinstance(link, dict) or extra:
                    raise ChartSpecError(f"{where}: {field['name']!r} has lookup settings set in the editor {extra}; "
                                         "change them in the editor")
                before = link.get("lookupConfig")
                new_meta = {**meta, "optionLinking": {**link, "lookupConfig": records}}
            else:
                before, new_meta = None, _lookup_meta(meta, records)
            entry = {**entry, "before": before, "after": records}
            if before == records:
                entry["status"] = "unchanged"
            else:
                config["columnType"], config["columnMeta"], changed = 2, new_meta, True
                entry["status"] = "replaced" if before else "restored"
            report["lookups"].append(entry)
        if changed:
            by_path[base + "columnConfigs.json"] = plan_chart._encode(base + "columnConfigs.json", doc)
    if want_meta:
        source_doc = plan_chart._decode(by_path[base + "source.json"])
        source = source_doc.get("source") or {}
        fetch = fetch or read_source_records
        meta = _repaired_meta(where, source, fetch(source))
        old = source.get("meta") if isinstance(source.get("meta"), dict) else {}
        report["sourceMeta"] = {k: {"before": old.get(k), "after": meta[k]} for k in META_KEYS if old.get(k) != meta[k]}
        if report["sourceMeta"]:
            source["meta"] = meta
            by_path[base + "source.json"] = plan_chart._encode(base + "source.json", source_doc)
    if not report["sourceMeta"] and all(e.get("status") == "unchanged" for e in report["lookups"]):
        report["changes"] = "nothing to repair"
        return None, report
    body = plan_chart.with_source({"definition": {"parts": list(by_path.values())}}, envelope)
    problems = check_definition(body)
    if problems:
        raise ChartSpecError("the repair failed its own check: " + "; ".join(problems))
    return body, report


# ---------------------------------------------------------------- round-trip guard

GUARDED_PARTS = ("automations.json", "approvals.json")


def _visual_parts(envelope: dict) -> dict:
    """{lowercased visual base path: {part name: decoded}} for every configured PowerTable visual."""
    by_path = {p["path"].lower(): p for p in plan_chart._parts(envelope)}
    definition = plan_chart._decode(by_path["definition.json"])
    out = {}
    for sheet in definition.get("sheets", []):
        if sheet.get("sheetType") != POWERTABLE:
            continue
        for visual in sheet.get("workloadItemEntityVisuals", []) or []:
            if visual.get("visualType") != POWERTABLE:
                continue
            base = f"sheets/{sheet['recordGuid']}/visuals/{visual['visualId']}/".lower()
            parts = {name: plan_chart._decode(part) for path, part in by_path.items()
                     if path.startswith(base) and "/" not in (name := path[len(base):])}
            out[base] = {"where": repr(sheet.get("displayName")), "parts": parts}
    return out


def round_trip_problems(base_envelope: dict, body: dict) -> tuple[list[str], list[str]]:
    """(problems, notes): automations.json and approvals.json must travel unchanged, and saved forms must stay."""
    before, after = _visual_parts(base_envelope), _visual_parts(body)
    problems, notes = [], []
    for path, saved in before.items():
        if path not in after:
            continue  # the sheet itself was removed; the sheet flow owns that
        where, old, new = saved["where"], saved["parts"], after[path]["parts"]
        for name in GUARDED_PARTS:
            if name in old and name not in new:
                problems.append(f"{where}: {name} is saved but missing from the body; leaving it out deletes its "
                                "saved records")
            elif name in old and old[name] != new[name]:
                problems.append(f"{where}: {name} differs from --base; automations and approvals are never changed")
            elif name not in old and name in new:
                problems.append(f"{where}: {name} is new in the body; automations and approvals are not authored")
        if "forms.json" in old:
            kept = {str(f.get("recordGuid", "")).lower(): f for f in (new.get("forms.json") or {}).get("forms") or []
                    if isinstance(f, dict)}
            for form in old["forms.json"].get("forms") or []:
                if isinstance(form, dict) and kept.get(str(form.get("recordGuid", "")).lower()) != form:
                    problems.append(f"{where}: saved form {form.get('title')!r} changed or was removed")
    for path, saved in after.items():
        automations = (saved["parts"].get("automations.json") or {}).get("automations") or []
        missing = [a.get("name") for a in automations if isinstance(a, dict) and not a.get("recordGuid")]
        if missing:
            notes.append(f"{saved['where']}: automations {missing} have no recordGuid; an update that carries them "
                         "may recreate them, so check them in the editor afterwards")
    return problems, notes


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


def cmd_repair(args: argparse.Namespace) -> int:
    body, report = repair_definition(_read(args.definition), _read(args.spec),
                                     _read(args.tables) if args.tables else None)
    if body is not None and args.out:
        Path(args.out).write_text(json.dumps(body), encoding="utf-8")
    result = {"out": args.out if body is not None else None, "dryRun": not args.out, **report}
    if body is not None and not args.out:
        result["next"] = DRY_RUN_STOP
    print(json.dumps(result, indent=1, ensure_ascii=False))
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    body = _read(args.definition)
    problems = check_definition(body)
    notes: list[str] = []
    if args.base:
        more, notes = round_trip_problems(_read(args.base), body)
        problems += more
    for note in notes:
        print(f"note: {note}")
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
    repair = sub.add_parser("repair", help="replace or restore database lookups and/or refill source labels on "
                            "an existing PowerTable (dry run without --out)")
    repair.add_argument("--definition", required=True, help="Get Definition result JSON")
    repair.add_argument("--spec", required=True, help="request JSON: {sheet, lookups?: [...], sourceMeta?: true}")
    repair.add_argument("--tables", help="output of tables for the source database (needed for lookups)")
    repair.add_argument("--out", help="where to write the Update Definition body (leave out for a dry run)")
    repair.set_defaults(func=cmd_repair)
    shell = sub.add_parser("shell", help="add an empty, uninitialized PowerTable sheet (no source or columns)")
    shell.add_argument("--definition", required=True, help="Get Definition result JSON")
    shell.add_argument("--spec", required=True, help="request JSON: {sheet: <new name>}")
    shell.add_argument("--out", required=True, help="where to write the Update Definition body")
    shell.set_defaults(func=cmd_shell)
    check = sub.add_parser("check", help="check every PowerTable sheet of a definition offline")
    check.add_argument("--definition", required=True, help="Get Definition result or Update Definition body")
    check.add_argument("--base", help="the Get Definition the body was built from: automations, approvals and "
                       "saved forms must travel unchanged")
    check.set_defaults(func=cmd_check)
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except ChartSpecError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
