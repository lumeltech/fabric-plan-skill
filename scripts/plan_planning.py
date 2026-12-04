#!/usr/bin/env python3
"""Fill an empty Planning grid of a Fabric Plan with fields from its bound semantic model.

The agent decides which fields go to Rows, Columns and Values. This script writes what
the Planning editor saves for those fields (captured from editor-built grids, November
2026): the pivot assignments, the grid's visual state and the Native Values records in
dataInput.json. It sends no sheet.json or commentSettings.json: the service drops
them from an Update Definition (observed November 2026).

    plan_planning.py add-grid --definition getdef.json --fields fields.json --spec grid.json --out body.json
    plan_planning.py add-column --definition body.json --spec columns.json --out body2.json
    plan_planning.py format --definition body2.json --spec format.json [--fields fields.json] --out body3.json
    plan_planning.py check --definition body.json   (also checks embedded grids, navigators and trees)
    plan_planning.py hash "Sales[Amount]" [--sum]

`--definition` is a Get Definition result; `--fields` is the output of
`plan_chart.py fields`; `--out` is the Update Definition body: every part Get
Definition returned plus the grid's parts. Send it with `plan_chart.py update`.
`add-column` appends input (Number, text, select, date, person, checkbox), formula, Forecast and From Sheets columns to a grid that
already has fields (see plan_grid_columns.py, plan_grid_advanced.py and plan_grid_sources.py; an
input can be editable only where a formula holds, or anchored to parent rows; a From Sheets
column shows a column of another grid with the same rows and columns); pass add-grid's body as `--definition`
to do both in one update. `format` sets the grid's totals, appends conditional formatting rules, and sets
column expansion, measure filter cards, the leaf key and a storage Context (both need
`--fields`), header height and hierarchy icons (see plan_grid_format.py); it also takes add-grid's or add-column's body.
`check` validates every Planning visual offline and sends nothing, including default
formatting and field names that a rename left disagreeing (see plan_grid_integrity.py).
Standard library only.

Field ids are XXH3-64 (seed 0) of the field id: `Table[Column]` for a row or column
field and a model measure, `SUM__Table[Column]` for a summed numeric column.
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
import uuid
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import plan_chart  # noqa: E402  (definition parts, field lookup, errors)
import plan_embed  # noqa: E402  (grids embedded on Intelligence sheets)
import plan_navtree  # noqa: E402  (Page Navigators and decomposition trees on Intelligence sheets)
import plan_grid_advanced  # noqa: E402  (forecast columns, anchors, storage Context)
import plan_grid_columns  # noqa: E402  (input and formula columns)
import plan_grid_format  # noqa: E402  (totals and conditional formatting)
import plan_grid_integrity  # noqa: E402  (default formatting and field-name checks)
import plan_grid_params  # noqa: E402  (page parameters of a Planning sheet)
import plan_grid_repair  # noqa: E402  (repair of missing style defaults and stale field names)
import plan_grid_rules  # noqa: E402  (data input rules: distribute, lock, min/max)
import plan_grid_sources  # noqa: E402  (From Sheets columns: another grid's column)
from plan_chart import ChartSpecError  # noqa: E402

ASSETS = Path(__file__).resolve().parent.parent / "assets" / "planning"
PLANNING_TYPE = "PLANNING"
PLANNING_VISUAL_TYPE = 80
DATA_INPUT_SCHEMA = ("https://developer.microsoft.com/json-schemas/fabric/item/plan/definition/"
                     "Planning/DataInput/1.0.0/schema.json")
WRITEBACK_SCHEMA = ("https://developer.microsoft.com/json-schemas/fabric/item/plan/definition/"
                    "Planning/Writeback/1.0.0/schema.json")
NUMERIC_TYPES = {"int64", "integer", "decimal", "double", "number", "currency"}
BUCKETS = ("rows", "columns", "values")
BUCKET_IDS = {"rows": "rows", "columns": "columns", "values": "ameasure"}
REQUIRED_ASSIGNMENT_KEYS = ("id", "sourceId", "bucketId", "columnName", "dataType")
SPEC_KEYS = {"sheet", "newSheet", "rows", "columns", "values"}
FIELD_KEYS = {"table", "column", "measure", "aggregation", "level", "localTable", "hierarchy"}

# ---------------------------------------------------------------- XXH3-64
# Seed-zero XXH3-64, written from the xxHash v0.8.3 reference
# (https://github.com/Cyan4973/xxHash). The xxHash licence follows.
#
# xxHash Library
# Copyright (c) 2012-2021 Yann Collet
# All rights reserved.
#
# BSD 2-Clause License (https://www.opensource.org/licenses/bsd-license.php)
#
# Redistribution and use in source and binary forms, with or without modification,
# are permitted provided that the following conditions are met:
#
# * Redistributions of source code must retain the above copyright notice, this
#   list of conditions and the following disclaimer.
#
# * Redistributions in binary form must reproduce the above copyright notice, this
#   list of conditions and the following disclaimer in the documentation and/or
#   other materials provided with the distribution.
#
# THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND
# ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED
# WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
# DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE FOR
# ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES
# (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES;
# LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON
# ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
# (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS
# SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

_M = (1 << 64) - 1
_P32_1, _P32_2, _P32_3 = 0x9E3779B1, 0x85EBCA77, 0xC2B2AE3D
_P64_1, _P64_2, _P64_3 = 0x9E3779B185EBCA87, 0xC2B2AE3D27D4EB4F, 0x165667B19E3779F9
_P64_4, _P64_5 = 0x85EBCA77C2B2AE63, 0x27D4EB2F165667C5
_SECRET = bytes.fromhex(
    "b8fe6c3923a44bbe7c01812cf721ad1cded46de9839097db7240a4a4b7b3671f"
    "cb79e64eccc0e578825ad07dccff7221b8084674f743248ee03590e6813a264c"
    "3c2852bb91c300cb88d0658b1b532ea371644897a20df94e3819ef46a9deacd8"
    "a8fa763fe39c343ff9dcbbc7c70b4f1d8a51e04bcdb45931c89f7ec9d9787364"
    "eac5ac8334d3ebc3c581a0fffa1363eb170ddd51b7f0da49d316552629d4689e"
    "2b16be587d47a1fc8ff8b8d17ad031ce45cb3a8f95160428afd7fbcabb4b407e")


def _r64(b: bytes, p: int) -> int:
    return int.from_bytes(b[p:p + 8], "little")


def _r32(b: bytes, p: int) -> int:
    return int.from_bytes(b[p:p + 4], "little")


def _mul128_fold64(a: int, b: int) -> int:
    product = a * b
    return (product ^ (product >> 64)) & _M


def _rotl(x: int, r: int) -> int:
    return ((x << r) | (x >> (64 - r))) & _M


def _avalanche(h: int) -> int:
    h ^= h >> 37
    h = (h * 0x165667919E3779F9) & _M
    return h ^ (h >> 32)


def _xxh64_avalanche(h: int) -> int:
    h ^= h >> 33
    h = (h * _P64_2) & _M
    h ^= h >> 29
    h = (h * _P64_3) & _M
    return h ^ (h >> 32)


def _mix16(data: bytes, p: int, s: int) -> int:
    return _mul128_fold64(_r64(data, p) ^ _r64(_SECRET, s), _r64(data, p + 8) ^ _r64(_SECRET, s + 8))


def _long(data: bytes) -> int:
    n = len(data)
    acc = [_P32_3, _P64_1, _P64_2, _P64_3, _P64_4, _P32_2, _P64_5, _P32_1]

    def accumulate(p: int, s: int) -> None:
        for i in range(8):
            value = _r64(data, p + 8 * i)
            key = value ^ _r64(_SECRET, s + 8 * i)
            acc[i ^ 1] = (acc[i ^ 1] + value) & _M
            acc[i] = (acc[i] + (key & 0xFFFFFFFF) * (key >> 32)) & _M

    stripes_per_block = (len(_SECRET) - 64) // 8  # 16
    block_len = 64 * stripes_per_block  # 1024
    blocks = (n - 1) // block_len
    for b in range(blocks):
        for s in range(stripes_per_block):
            accumulate(b * block_len + s * 64, s * 8)
        for i in range(8):  # scramble
            a = acc[i]
            a ^= a >> 47
            a ^= _r64(_SECRET, len(_SECRET) - 64 + 8 * i)
            acc[i] = (a * _P32_1) & _M
    stripes = ((n - 1) - block_len * blocks) // 64
    for s in range(stripes):
        accumulate(blocks * block_len + s * 64, s * 8)
    accumulate(n - 64, len(_SECRET) - 64 - 7)
    result = (n * _P64_1) & _M
    for i in range(4):
        result += _mul128_fold64(acc[2 * i] ^ _r64(_SECRET, 11 + 16 * i), acc[2 * i + 1] ^ _r64(_SECRET, 19 + 16 * i))
    return _avalanche(result & _M)


def xxh3_64(text: str | bytes) -> int:
    """XXH3-64 with seed 0 and the default secret."""
    data = text.encode("utf-8") if isinstance(text, str) else bytes(text)
    n = len(data)
    if n == 0:
        return _xxh64_avalanche(_r64(_SECRET, 56) ^ _r64(_SECRET, 64))
    if n <= 3:
        combined = (data[0] << 16) | (data[n >> 1] << 24) | data[-1] | (n << 8)
        return _xxh64_avalanche((combined ^ (_r32(_SECRET, 0) ^ _r32(_SECRET, 4))) & _M)
    if n <= 8:
        input64 = (_r32(data, n - 4) + (_r32(data, 0) << 32)) & _M
        h = input64 ^ (_r64(_SECRET, 8) ^ _r64(_SECRET, 16))
        h ^= _rotl(h, 49) ^ _rotl(h, 24)
        h = (h * 0x9FB21C651E98DF25) & _M
        h ^= (h >> 35) + n
        h = (h * 0x9FB21C651E98DF25) & _M
        return h ^ (h >> 28)
    if n <= 16:
        low = _r64(data, 0) ^ (_r64(_SECRET, 24) ^ _r64(_SECRET, 32))
        high = _r64(data, n - 8) ^ (_r64(_SECRET, 40) ^ _r64(_SECRET, 48))
        swapped = int.from_bytes(low.to_bytes(8, "little"), "big")
        return _avalanche((n + swapped + high + _mul128_fold64(low, high)) & _M)
    if n <= 128:
        acc = (n * _P64_1) & _M
        if n > 32:
            if n > 64:
                if n > 96:
                    acc += _mix16(data, 48, 96) + _mix16(data, n - 64, 112)
                acc += _mix16(data, 32, 64) + _mix16(data, n - 48, 80)
            acc += _mix16(data, 16, 32) + _mix16(data, n - 32, 48)
        acc += _mix16(data, 0, 0) + _mix16(data, n - 16, 16)
        return _avalanche(acc & _M)
    if n <= 240:
        acc = (n * _P64_1) & _M
        for i in range(8):
            acc += _mix16(data, 16 * i, 16 * i)
        acc = _avalanche(acc & _M)
        for i in range(8, n // 16):
            acc += _mix16(data, 16 * i, 16 * (i - 8) + 3)
        acc += _mix16(data, n - 16, 136 - 17)
        return _avalanche(acc & _M)
    return _long(data)


plan_grid_advanced.xxh3_64 = xxh3_64  # anchors hash the grid's dimension ids with it


def field_hash(field_id: str, aggregation: str | None = None) -> str:
    """The Planning id of a field: XXH3 of `Table[Column]`, or of `SUM__Table[Column]` when summed."""
    key = f"{aggregation.upper()}__{field_id}" if aggregation else field_id
    return str(xxh3_64(key))


plan_grid_sources.field_hash = field_hash  # a From Sheets column's id is the summed source column id's hash


# ---------------------------------------------------------------- assets

def load_assets(assets_dir: Path = ASSETS) -> dict:
    read = lambda name: json.loads((assets_dir / name).read_text(encoding="utf-8"))  # noqa: E731
    return {"grid": read("grid-state.json"), "properties": read("properties.json")}


# ---------------------------------------------------------------- spec

def _field_id(field: dict) -> str:
    return f"{field['table']}[{field.get('column') or field.get('measure')}]"


def resolve_grid(spec: Any, catalog: dict) -> dict:
    """Check the grid request and fill each field's data type and format from the model."""
    if not isinstance(catalog, dict) or not isinstance(catalog.get("fields"), list):
        raise ChartSpecError("the model's field list (plan_chart.py fields) is required")
    if not isinstance(spec, dict):
        raise ChartSpecError("the grid spec must be a JSON object")
    unknown = set(spec) - SPEC_KEYS
    if unknown:
        raise ChartSpecError(f"unknown grid spec keys {sorted(unknown)}; allowed: {sorted(SPEC_KEYS)}")
    if ("sheet" in spec) == ("newSheet" in spec):
        raise ChartSpecError("give exactly one of 'sheet' (an existing empty Planning sheet) or 'newSheet' "
                             "(the name of a new Planning sheet, or true for the next free 'Planning N')")
    out: dict[str, Any] = {}
    seen: set[str] = set()
    notes: list[str] = []
    for bucket in BUCKETS:
        fields = spec.get(bucket, [])
        if not isinstance(fields, list):
            raise ChartSpecError(f"'{bucket}' must be a list of fields")
        resolved = []
        for i, field in enumerate(fields):
            where = f"{bucket} field {i + 1}"
            if isinstance(field, dict) and "level" in field:
                if bucket == "values":
                    raise ChartSpecError(f"{where}: a date hierarchy level goes in rows or columns")
                item = plan_chart.date_level(field, catalog, where)
                ident = f"{item['table']}[{item['column']}]"
                if ident in seen:
                    raise ChartSpecError(f"{where}: {ident} is already in the grid")
                seen.add(ident)
                resolved.append(item)
                continue
            if not isinstance(field, dict) or set(field) - FIELD_KEYS:
                extra = sorted(set(field) - FIELD_KEYS) if isinstance(field, dict) else []
                hint = "; labels and renames are not supported yet" if "label" in extra else ""
                raise ChartSpecError(f"{where}: must be an object with keys from {sorted(FIELD_KEYS)}{hint}")
            has_col, has_measure = "column" in field, "measure" in field
            table = field.get("table")
            if not isinstance(table, str) or not table or has_col == has_measure:
                raise ChartSpecError(f"{where}: give 'table' and exactly one of 'column' or 'measure'")
            kind = "column" if has_col else "measure"
            name = field[kind]
            if not isinstance(name, str) or not name:
                raise ChartSpecError(f"{where}: '{kind}' must be a non-empty string")
            if bucket != "values" and has_measure:
                raise ChartSpecError(f"{where}: {table}[{name}] is a measure; a measure goes in 'values', "
                                     "never in rows or columns")
            agg = field.get("aggregation")
            if bucket != "values" and agg:
                raise ChartSpecError(f"{where}: rows and columns take a column without 'aggregation'")
            if has_measure and agg:
                raise ChartSpecError(f"{where}: a model measure takes no 'aggregation'; it is never re-aggregated")
            if has_col and bucket == "values" and agg not in (None, "sum"):
                raise ChartSpecError(f"{where}: only 'sum' is supported for a numeric column in Values")
            hit = plan_chart._lookup(catalog, table, name, kind, where)
            table, name = hit["table"], hit["name"]
            if hit.get("hidden"):
                notes.append(f"{hit['table']}[{hit['name']}] is hidden in the model; it works, but readers can't "
                             "pick it in the field list")
            data_type, format_string = hit["dataType"], hit.get("formatString") or ""
            if bucket == "values" and has_col and str(data_type).lower() not in NUMERIC_TYPES:
                raise ChartSpecError(f"{where}: {table}[{name}] is {data_type}; a column in Values must be numeric "
                                     "(it is summed). Use a model measure, or put this column in rows or columns")
            if bucket != "values" and str(data_type).lower() in {"datetime", "date"}:
                raise ChartSpecError(f"{where}: {table}[{name}] is a date column; the editor turns it into a "
                                     "date hierarchy, which is not supported yet. Use a Year, Quarter or Month "
                                     "column of a date table instead")
            ident = f"{table}[{name}]"
            if ident in seen:
                raise ChartSpecError(f"{where}: {ident} is already in the grid")
            seen.add(ident)
            item = {"table": table, kind: name, "dataType": data_type, "formatString": format_string}
            if has_col and bucket == "values":
                item["aggregation"] = "sum"
            resolved.append(item)
        out[bucket] = resolved
    if not out["rows"]:
        raise ChartSpecError("a grid needs at least one field in 'rows'")
    if not out["values"]:
        raise ChartSpecError("a grid needs at least one field in 'values' (a model measure or a numeric column)")
    tables = [item["group"].split("[")[0] if "group" in item else item["table"]
              for item in out["rows"] + out["columns"] + [v for v in out["values"] if "column" in v]]
    for a, b in plan_chart.unrelated_tables(catalog, tables):
        notes.append(f"{a} and {b} have no relationship path in the model, so one does not slice the other: "
                     "values will repeat across its members. Use fields from related tables")
    out["sheet"] = spec.get("sheet")
    out["newSheet"] = spec.get("newSheet")
    out["notes"] = notes
    return out


# ---------------------------------------------------------------- build

def build_assignments(grid: dict) -> list[dict]:
    out = []
    for bucket in BUCKETS:
        for order, field in enumerate(grid[bucket]):
            ident = _field_id(field)
            is_value = bucket == "values"
            has_col = "column" in field
            name = field.get("column") or field.get("measure")
            a = {
                "bucketId": BUCKET_IDS[bucket],
                "columnName": name,
                "columnType": "Column" if has_col else "Measure",
                "contents": "",
                "dataRoleType": "Measure" if is_value else "Grouping",
                "dataType": field["dataType"],
                "distinctValueCount": 0,
                "formatString": field["formatString"],
                "id": ident,
                "isFlatHierarchy": False,
                "isHierarchyItemInMeasure": is_value,
                "name": name,
                "order": order,
                "sourceId": ident,
                "sourceType": "PowerBI",
                "tableName": field["table"],
            }
            a.update(plan_chart.level_keys(field))
            if is_value:
                agg = field.get("aggregation")
                if agg:
                    a["aggregationType"] = agg
                    a["name"] = f"{agg.capitalize()} of {name}"
                a["customName"] = a["name"]
                a["customSource"] = True  # the service adds it to every Values field on save
                a["measureGuid"] = field_hash(ident, agg)
            out.append(a)
    return out


def build_visual_state(assignments: list[dict], grid_asset: dict) -> dict:
    state = copy.deepcopy(grid_asset["base"])
    for key, value in grid_asset["withFields"].items():
        if isinstance(value, dict) and isinstance(state.get(key), dict) and key in ("globalStyles", "uiSettings"):
            state[key].update(copy.deepcopy(value))
        else:
            state[key] = copy.deepcopy(value)

    def dims(bucket: str) -> list[dict]:
        out = []
        for a in (a for a in assignments if a["bucketId"] == bucket):
            d = {"externalKey": a["id"], "id": field_hash(a["id"]), "isNative": True, "label": a["columnName"]}
            if a.get("columnType") == "Hierarchy Level":
                # The editor saves a date hierarchy level as a time level (December 2026).
                d.pop("isNative")
                d.update(isTimeDimension=True, timeIntervalUnit=a["columnName"])
            out.append(d)
        return out

    state["rowDimensions"] = dims("rows")
    state["columnDimensions"] = dims("columns")
    state["manage_measures"] = [{"id": a["measureGuid"], "label": a["name"], "order": a["order"], "visible": True}
                                for a in assignments if a["bucketId"] == "ameasure"]
    return state


def build_data_input(assignments: list[dict], visual_id: str) -> dict:
    columns = []
    for a in assignments:
        if a["bucketId"] != "ameasure":
            continue
        columns.append({
            "boundToFilterContext": 10,
            "columnMeta": {"data_type": "Number", "description": None, "id": a["measureGuid"], "label": a["name"],
                           "measure_type": {"Native": {"measure_role": "ACMeasure"}}, "name": a["name"]},
            "dataInputType": 6,
            "description": None,
            "measureGuid": a["measureGuid"],
            "name": a["name"],
            "visualId": visual_id,
        })
    return {"$schema": DATA_INPUT_SCHEMA, "columns": columns}


def _next_planning_name(definition: dict) -> str:
    names = {s.get("displayName") for s in definition.get("sheets", [])}
    n = 1
    while f"Planning {n}" in names:
        n += 1
    return f"Planning {n}"


def _planning_target(definition: dict, by_path: dict, sheet_ref: str) -> tuple[dict, str]:
    matches = [s for s in definition.get("sheets", []) if sheet_ref in (s.get("displayName"), s.get("recordGuid"))]
    if len(matches) != 1:
        names = [s.get("displayName") for s in definition.get("sheets", [])]
        raise ChartSpecError(f"sheet {sheet_ref!r} matched {len(matches)} sheets; sheets are {names}")
    sheet = matches[0]
    if sheet.get("sheetType") != PLANNING_TYPE:
        raise ChartSpecError(f"sheet {sheet_ref!r} is {sheet.get('sheetType')}; a grid goes on a Planning sheet")
    visuals = [v for v in sheet.get("workloadItemEntityVisuals", []) if v.get("visualType") == PLANNING_TYPE]
    if len(visuals) != 1:
        raise ChartSpecError(f"sheet {sheet_ref!r} has {len(visuals)} Planning visuals; expected exactly one")
    visual_id = visuals[0]["visualId"]
    path = f"sheets/{sheet['recordGuid']}/visuals/{visual_id}/properties.json"
    if path not in by_path:
        raise ChartSpecError(f"sheet {sheet_ref!r}: the Planning visual has no properties.json part")
    props = plan_chart._decode(by_path[path]).get("properties", {})
    if props.get("pivotAssignments"):
        raise ChartSpecError(f"sheet {sheet_ref!r}: the grid already has fields; changing a grid that has fields "
                             "is not supported. Add a new Planning sheet instead")
    if f"sheets/{sheet['recordGuid']}/visuals/{visual_id}/dataInput.json" in by_path:
        raise ChartSpecError(f"sheet {sheet_ref!r}: the grid already has a dataInput.json; it is not empty")
    return sheet, visual_id


def add_grid(envelope: dict, spec: Any, catalog: dict, assets: dict | None = None) -> tuple[dict, dict]:
    """Return (Update Definition body, report) with one grid filled in."""
    assets = assets or load_assets()
    parts = [dict(p) for p in plan_chart._parts(envelope)]
    by_path = {p["path"]: p for p in parts}
    definition = plan_chart._decode(by_path["definition.json"])
    plan_chart.model_reference(envelope)  # refuses a Plan with no model
    grid = resolve_grid(plan_chart.fill_local_tables(spec, envelope, catalog), catalog)
    if grid["sheet"] is not None:
        if not isinstance(grid["sheet"], str) or not grid["sheet"]:
            raise ChartSpecError("'sheet' must be the name or id of an existing Planning sheet")
        sheet, visual_id = _planning_target(definition, by_path, grid["sheet"])
        sheet_id = sheet["recordGuid"]
        name = sheet.get("displayName")
        props_path = f"sheets/{sheet_id}/visuals/{visual_id}/properties.json"
        props = plan_chart._decode(by_path[props_path])
    else:
        new = grid["newSheet"]
        if new is True:
            name = _next_planning_name(definition)
        elif isinstance(new, str) and new.strip():
            name = new.strip()
            if any(s.get("displayName") == name for s in definition.get("sheets", [])):
                raise ChartSpecError(f"a sheet named {name!r} already exists; use 'sheet' to fill it or pick another name")
        else:
            raise ChartSpecError("'newSheet' must be a sheet name or true")
        sheet_id, visual_id = str(uuid.uuid4()), str(uuid.uuid4())
        definition.setdefault("sheets", []).append({
            "recordGuid": sheet_id, "displayName": name, "sheetType": PLANNING_TYPE, "isHidden": False,
            "workloadItemEntityVisuals": [{"visualType": PLANNING_TYPE, "visualId": visual_id, "isEmbedded": False}]})
        props_path = f"sheets/{sheet_id}/visuals/{visual_id}/properties.json"
        props = copy.deepcopy(assets["properties"])
        writeback = f"sheets/{sheet_id}/visuals/{visual_id}/writeback.json"
        by_path[writeback] = plan_chart._encode(writeback, {"$schema": WRITEBACK_SCHEMA, "destinations": []})
        by_path["definition.json"] = plan_chart._encode("definition.json", definition)
    assignments = build_assignments(grid)
    props.setdefault("properties", {})
    props["properties"]["pivotAssignments"] = assignments
    props["properties"]["visualState"] = build_visual_state(assignments, assets["grid"])
    by_path[props_path] = plan_chart._encode(props_path, props)
    data_path = f"sheets/{sheet_id}/visuals/{visual_id}/dataInput.json"
    by_path[data_path] = plan_chart._encode(data_path, build_data_input(assignments, visual_id))
    body = plan_chart.with_source({"definition": {"parts": list(by_path.values())}}, envelope)
    problems, existing = new_problems(envelope, body)
    if problems:
        raise ChartSpecError("built grid failed its own check: " + "; ".join(problems))
    report = {"sheet": name, "sheetId": sheet_id, "visualId": visual_id, "newSheet": grid["sheet"] is None,
              "rows": [a["id"] for a in assignments if a["bucketId"] == "rows"],
              "columns": [a["id"] for a in assignments if a["bucketId"] == "columns"],
              "values": [a["name"] for a in assignments if a["bucketId"] == "ameasure"]}
    if grid["notes"]:
        report["notes"] = grid["notes"]
    if existing:
        report["existingProblems"] = existing
    return body, report


def _planning_grid(definition: dict, by_path: dict, sheet_ref: Any) -> tuple[dict, str, str]:
    """The one Planning visual of a Planning sheet whose grid already has fields."""
    if not isinstance(sheet_ref, str) or not sheet_ref:
        raise ChartSpecError("'sheet' must be the name or id of a Planning sheet whose grid has fields")
    matches = [s for s in definition.get("sheets", []) if sheet_ref in (s.get("displayName"), s.get("recordGuid"))]
    if len(matches) != 1:
        names = [s.get("displayName") for s in definition.get("sheets", [])]
        raise ChartSpecError(f"sheet {sheet_ref!r} matched {len(matches)} sheets; sheets are {names}")
    sheet = matches[0]
    if sheet.get("sheetType") != PLANNING_TYPE:
        raise ChartSpecError(f"sheet {sheet_ref!r} is {sheet.get('sheetType')}; columns go on a Planning sheet's grid")
    visuals = [v for v in sheet.get("workloadItemEntityVisuals", []) if v.get("visualType") == PLANNING_TYPE]
    if len(visuals) != 1:
        raise ChartSpecError(f"sheet {sheet_ref!r} has {len(visuals)} Planning visuals; expected exactly one")
    base = f"sheets/{sheet['recordGuid']}/visuals/{visuals[0]['visualId']}/"
    if base + "properties.json" not in by_path or base + "dataInput.json" not in by_path:
        raise ChartSpecError(f"sheet {sheet_ref!r}: the grid has no fields yet; fill it with add-grid first "
                             "(its body can be this command's --definition)")
    return sheet, visuals[0]["visualId"], base


def add_columns(envelope: dict, spec: Any, new_id=plan_grid_columns.new_column_id) -> tuple[dict, dict]:
    """Return (Update Definition body, report) with input/formula columns appended to one grid."""
    if not isinstance(spec, dict) or set(spec) - {"sheet", "columns"}:
        raise ChartSpecError("the column spec must be {\"sheet\": ..., \"columns\": [...]}")
    parts = [dict(p) for p in plan_chart._parts(envelope)]
    by_path = {p["path"]: p for p in parts}
    definition = plan_chart._decode(by_path["definition.json"])
    sheet, visual_id, base = _planning_grid(definition, by_path, spec.get("sheet"))
    props = plan_chart._decode(by_path[base + "properties.json"])
    if not props.get("properties", {}).get("pivotAssignments"):
        raise ChartSpecError(f"sheet {spec.get('sheet')!r}: the grid has no fields yet; fill it with add-grid first")
    data_input = plan_chart._decode(by_path[base + "dataInput.json"])
    grids = [g for g in planning_grids(definition, by_path) if g["props"].get("properties", {}).get("pivotAssignments")]

    def sources(request: dict, dest_props: dict, where: str) -> dict:
        return plan_grid_sources.resolve_source(grids, visual_id, dest_props, request, where)
    props, data_input, added = plan_grid_columns.add_columns(props, data_input, spec.get("columns"), visual_id,
                                                             new_id=new_id, sources=sources)
    by_path[base + "properties.json"] = plan_chart._encode(base + "properties.json", props)
    by_path[base + "dataInput.json"] = plan_chart._encode(base + "dataInput.json", data_input)
    body = plan_chart.with_source({"definition": {"parts": list(by_path.values())}}, envelope)
    problems, existing = new_problems(envelope, body)
    if problems:
        raise ChartSpecError("built columns failed their own check: " + "; ".join(problems))
    report = {"sheet": sheet.get("displayName"), "sheetId": sheet["recordGuid"], "visualId": visual_id,
              "added": added,
              "columns": [c["label"] for c in plan_grid_columns.grid_columns(props, data_input)]}
    if existing:
        report["existingProblems"] = existing
    return body, report


FORMAT_OPTIONS = ("totals", "rules", "columnStyles", "inputRules", "parameters", "expandColumns", "measureCards", "leafKey", "context", "header",
                  "icons")
FORMAT_KEYS = {"sheet", *FORMAT_OPTIONS}


def format_grid(envelope: dict, spec: Any, template: dict | None = None,
                new_id=plan_grid_format.new_hex, catalog: dict | None = None) -> tuple[dict, dict]:
    """Return (Update Definition body, report) with the requested format options applied to one grid."""
    if not isinstance(spec, dict) or set(spec) - FORMAT_KEYS:
        unknown = sorted(set(spec) - FORMAT_KEYS) if isinstance(spec, dict) else []
        raise ChartSpecError(f"unknown format spec keys {unknown}; the spec is {{\"sheet\": ...}} plus any of "
                             f"{list(FORMAT_OPTIONS)}")
    if not set(spec) & set(FORMAT_OPTIONS):
        raise ChartSpecError(f"give at least one of {list(FORMAT_OPTIONS)}")
    parts = [dict(p) for p in plan_chart._parts(envelope)]
    by_path = {p["path"]: p for p in parts}
    definition = plan_chart._decode(by_path["definition.json"])
    sheet, visual_id, base = _planning_grid(definition, by_path, spec.get("sheet"))
    props = plan_chart._decode(by_path[base + "properties.json"])
    if not props.get("properties", {}).get("pivotAssignments"):
        raise ChartSpecError(f"sheet {spec.get('sheet')!r}: the grid has no fields yet; fill it with add-grid first")
    data_input = plan_chart._decode(by_path[base + "dataInput.json"])
    state = props.setdefault("properties", {}).setdefault("visualState", {})
    report: dict[str, Any] = {"sheet": sheet.get("displayName"), "sheetId": sheet["recordGuid"],
                              "visualId": visual_id}
    if "totals" in spec:
        report["totals"] = plan_grid_format.apply_totals(state, spec["totals"])
        report["totals_config"] = state["totals_config"]
    if "rules" in spec:
        report["rules"] = plan_grid_format.append_rules(props, data_input, spec["rules"], template, new_id)
    if "columnStyles" in spec:
        report["columnStyles"] = plan_grid_format.add_column_styles(props, data_input, spec["columnStyles"])
    if "parameters" in spec:
        sheet_path = f"sheets/{sheet['recordGuid']}/sheet.json"
        sheet_json = plan_chart._decode(by_path[sheet_path]) if sheet_path in by_path else None
        texts = [json.dumps(plan_chart._decode(p)) for p in by_path.values() if p["path"].endswith(".json")]
        sheet_json, report["parameters"] = plan_grid_params.add_parameters(
            sheet_json, props, spec["parameters"], plan_grid_params.parameter_ids(texts))
        by_path[sheet_path] = plan_chart._encode(sheet_path, sheet_json)
    if "inputRules" in spec:
        report["inputRules"] = plan_grid_rules.append_input_rules(props, data_input, spec["inputRules"])
    if "expandColumns" in spec:
        report["expandColumns"] = plan_grid_format.expand_columns(state, spec["expandColumns"])
    if "icons" in spec:
        report["icons"] = plan_grid_format.set_icons(state, spec["icons"])
    if "header" in spec:
        report["header"] = plan_grid_format.set_header(state, spec["header"])
    if "measureCards" in spec:
        report["measureCards"] = plan_grid_format.add_measure_cards(props, spec["measureCards"])
    if "leafKey" in spec:
        report["leafKey"] = plan_grid_format.set_leaf_key(props, spec["leafKey"], catalog)
    if "context" in spec:
        report["context"] = plan_grid_advanced.add_context(props, data_input, spec["context"], catalog)
    by_path[base + "properties.json"] = plan_chart._encode(base + "properties.json", props)
    body = plan_chart.with_source({"definition": {"parts": list(by_path.values())}}, envelope)
    problems, existing = new_problems(envelope, body)
    if problems:
        raise ChartSpecError("built format failed its own check: " + "; ".join(problems))
    if existing:
        report["existingProblems"] = existing
    return body, report


# ---------------------------------------------------------------- check

def check_grid(props: dict, data_input: dict | None, writeback: dict | None, where: str) -> list[str]:
    problems: list[str] = []
    p = props.get("properties", {})
    assignments = p.get("pivotAssignments", [])
    state = p.get("visualState", {})
    if p.get("visualType") != PLANNING_VISUAL_TYPE:
        problems.append(f"{where}: visualType is {p.get('visualType')!r}, expected {PLANNING_VISUAL_TYPE}")
    if writeback and writeback.get("destinations"):
        problems.append(f"{where}: writeback has destinations; this skill never sets writeback")
    if not assignments:
        if data_input and data_input.get("columns"):
            problems.append(f"{where}: dataInput.json has columns but the grid has no fields")
        return problems
    for a in assignments:
        missing = [k for k in REQUIRED_ASSIGNMENT_KEYS if not a.get(k)]
        if missing:
            problems.append(f"{where}: assignment {a.get('id')!r} lacks {missing}")
        bucket = a.get("bucketId")
        if bucket not in BUCKET_IDS.values():
            continue  # other buckets (e.g. editor-only ones) are left to the service
        if bucket in ("rows", "columns") and a.get("columnType") == "Measure":
            problems.append(f"{where}: measure {a.get('id')!r} is in {bucket}; measures belong in Values")
        if bucket == "ameasure":
            agg = a.get("aggregationType")
            if a.get("columnType") == "Measure" and agg:
                problems.append(f"{where}: measure {a.get('id')!r} has aggregationType {agg!r}")
            if a.get("columnType") == "Column" and not agg:
                problems.append(f"{where}: column {a.get('id')!r} in Values has no aggregationType")
            expected = field_hash(a.get("id", ""), agg)
            if a.get("measureGuid") != expected:
                problems.append(f"{where}: {a.get('id')!r} measureGuid {a.get('measureGuid')!r} is not XXH3 "
                                f"{expected}")
    values = [a for a in assignments if a.get("bucketId") == "ameasure"]
    value_ids = [a.get("measureGuid") for a in values]
    added = [c.get("measureGuid") for c in (data_input or {}).get("columns", [])
             if "Native" not in (c.get("columnMeta", {}).get("measure_type") or {})]
    managed = [m.get("id") for m in state.get("manage_measures", [])]
    if sorted(map(str, managed)) != sorted(map(str, value_ids + added)):
        problems.append(f"{where}: manage_measures ids {managed} do not match the Values {value_ids} "
                        f"plus the input/formula columns {added}")
    problems += plan_grid_columns.check_columns(state, data_input, where)
    problems += plan_grid_format.totals_problems(state, where)
    problems += plan_grid_format.rule_problems(state, where)
    problems += plan_grid_rules.input_rule_problems(state, where)
    problems += plan_grid_format.presentation_problems(props, where)
    problems += plan_grid_integrity.integrity_problems(props, where)
    problems += plan_grid_advanced.forecast_problems(state, (data_input or {}).get("columns", []), where)
    problems += plan_grid_advanced.anchor_problems(state, where)
    problems += plan_grid_advanced.context_problems(props, data_input, where)
    if values:
        if data_input is None:
            problems.append(f"{where}: the grid has Values but no dataInput.json")
        else:
            native = [c.get("measureGuid") for c in data_input.get("columns", [])
                      if "Native" in (c.get("columnMeta", {}).get("measure_type") or {})]
            if sorted(map(str, native)) != sorted(map(str, value_ids)):
                problems.append(f"{where}: dataInput.json Native records {native} do not match the Values {value_ids}")
    for key, bucket in (("rowDimensions", "rows"), ("columnDimensions", "columns")):
        expected = {a["id"]: field_hash(a["id"]) for a in assignments if a.get("bucketId") == bucket
                    and a.get("columnType") in ("Column", "Hierarchy Level")}
        found = {d.get("externalKey"): d.get("id") for d in state.get(key, [])}
        for ext, ident in expected.items():
            if ext not in found:
                problems.append(f"{where}: {key} has no entry for {ext!r}")
            elif str(found[ext]) != ident:
                problems.append(f"{where}: {key} id for {ext!r} is {found[ext]!r}, not XXH3 {ident}")
    return problems


def planning_grids(definition: dict, by_path: dict) -> list[dict]:
    """Every Planning grid with saved properties: [{sheet, visualId, props, dataInput}]."""
    grids = []
    for sheet in definition.get("sheets", []):
        if sheet.get("sheetType") != PLANNING_TYPE:
            continue
        for visual in sheet.get("workloadItemEntityVisuals", []):
            base = f"sheets/{sheet['recordGuid']}/visuals/{visual['visualId']}/"
            if visual.get("visualType") == PLANNING_TYPE and base + "properties.json" in by_path:
                data_path = base + "dataInput.json"
                data = plan_chart._decode(by_path[data_path]) if data_path in by_path else None
                grids.append({"sheet": sheet, "visualId": visual["visualId"],
                              "props": plan_chart._decode(by_path[base + "properties.json"]), "dataInput": data})
    return grids


def _dax_ref(a: dict) -> str:
    table, column = a["tableName"].replace("'", "''"), a["columnName"].replace("]", "]]")
    ref = f"'{table}'[{column}]"
    return f"SUM({ref})" if a.get("columnType") != "Measure" else ref


def value_queries(envelope: dict) -> list[dict]:
    """One read-only query per Planning grid axis: its model values grouped by that axis's fields."""
    by_path = {p["path"]: p for p in plan_chart._parts(envelope)}
    definition = plan_chart._decode(by_path["definition.json"])
    out = []
    for grid in planning_grids(definition, by_path):
        fields = (grid["props"].get("properties") or {}).get("pivotAssignments") or []
        values = [a for a in fields if a.get("bucketId") == "ameasure" and a.get("sourceType") == "PowerBI"]
        for axis in ("rows", "columns"):
            group = [a for a in fields if a.get("bucketId") == axis and a.get("sourceType") == "PowerBI"]
            if not group or not values:
                continue
            names = [f'"v{i}", {_dax_ref(a)}' for i, a in enumerate(values)]
            query = ("EVALUATE SUMMARIZECOLUMNS(" + ", ".join(
                f"'{g['tableName'].replace(chr(39), chr(39) * 2)}'[{g['columnName']}]" for g in group)
                + ", " + ", ".join(names) + ")")
            out.append({"sheet": grid["sheet"]["displayName"], "axis": axis,
                        "axisFields": [f"{g['tableName']}[{g['columnName']}]" for g in group],
                        "values": [f"{a['tableName']}[{a['columnName']}]" for a in values], "query": query})
    return out


def flat_values(rows: list[dict], count: int) -> list[int]:
    """Indexes of values that are the same on every member of the axis (more than one member)."""
    if len(rows) < 2:
        return []
    flat = []
    for i in range(count):
        seen = {json.dumps(r.get(f"v{i}")) for r in rows if r.get(f"v{i}") is not None}
        if len(seen) == 1:
            flat.append(i)
    return flat


def check_values(envelope: dict, query=None, token: str | None = None) -> list[str]:
    """Warn when a model value does not change across a grid's rows or columns: the axis table is
    probably not related to the value's table, so every member shows the same number."""
    query = query or plan_chart._execute_query
    model = plan_chart.model_reference(envelope)
    token = token if token is not None else plan_chart._az_token()
    warnings = []
    for q in value_queries(envelope):
        rows = query(model, q["query"], token)
        rows = [{k.split("[")[-1].strip("]") if "[" in k else k: v for k, v in r.items()} for r in rows]
        for i in flat_values(rows, len(q["values"])):
            warnings.append(f"{q['sheet']}: {q['values'][i]} is the same on every {' > '.join(q['axisFields'])} "
                            f"member ({len(rows)} members); check that the tables are related")
    return warnings


def new_problems(before: dict, body: dict) -> tuple[list[str], list[str]]:
    """(problems this change introduced, problems the definition already had).

    A self-check blocks only on the first list: an unrelated visual elsewhere in the Plan that
    already fails a check (for example an editor-made navigator) must not block a new grid.
    """
    try:
        existing = set(check_definition(before))
    except (ChartSpecError, KeyError, TypeError, ValueError):
        existing = set()
    after = check_definition(body)
    return [p for p in after if p not in existing], sorted(p for p in existing if p in after)


def check_definition(envelope: dict) -> list[str]:
    parts = plan_chart._parts(envelope)
    by_path = {p["path"]: p for p in parts}
    definition = plan_chart._decode(by_path["definition.json"])
    problems: list[str] = []
    blend = plan_chart._decode(by_path["connectedPlanning/blend.json"]) if "connectedPlanning/blend.json" in by_path \
        else None
    problems += plan_grid_sources.source_problems(planning_grids(definition, by_path), blend)
    problems += plan_embed.embed_problems(definition, by_path)
    problems += plan_navtree.problems(definition, by_path)
    for sheet in definition.get("sheets", []):
        if sheet.get("sheetType") != PLANNING_TYPE:
            continue
        for visual in sheet.get("workloadItemEntityVisuals", []):
            if visual.get("visualType") != PLANNING_TYPE:
                continue
            base = f"sheets/{sheet['recordGuid']}/visuals/{visual['visualId']}/"
            where = f"{sheet.get('displayName')!r}"
            if base + "properties.json" not in by_path:
                problems.append(f"{where}: no properties.json part")
                continue
            get = lambda name: plan_chart._decode(by_path[base + name]) if base + name in by_path else None  # noqa: E731
            problems += check_grid(get("properties.json"), get("dataInput.json"), get("writeback.json"), where)
            sheet_path = f"sheets/{sheet['recordGuid']}/sheet.json"
            sheet_json = plan_chart._decode(by_path[sheet_path]) if sheet_path in by_path else None
            state = (get("properties.json") or {}).get("properties", {}).get("visualState", {})
            problems += plan_grid_params.parameter_problems(sheet_json, state, where)
    return problems


def repair_definition(envelope: dict, sheet_ref: str | None = None) -> tuple[dict | None, dict]:
    """(Update Definition body or None when nothing changes, report) repairing each Planning grid with fields."""
    parts = [dict(p) for p in plan_chart._parts(envelope)]
    by_path = {p["path"]: p for p in parts}
    definition = plan_chart._decode(by_path["definition.json"])
    grids = planning_grids(definition, by_path)
    if sheet_ref is not None:
        grids = [g for g in grids if sheet_ref in (g["sheet"].get("displayName"), g["sheet"].get("recordGuid"))]
        if not grids:
            raise ChartSpecError(f"sheet {sheet_ref!r} has no Planning grid")
    changes: list[dict] = []
    left: list[str] = []
    defaults = plan_grid_repair.style_defaults()
    for grid in grids:
        if not grid["props"].get("properties", {}).get("pivotAssignments"):
            continue
        path = f"sheets/{grid['sheet']['recordGuid']}/visuals/{grid['visualId']}/properties.json"
        fixed, done, remaining = plan_grid_repair.repair_grid(grid["props"], repr(grid["sheet"].get("displayName")),
                                                              defaults)
        changes += done
        left += remaining
        if done:
            by_path[path] = plan_chart._encode(path, fixed)
    report = {"changes": changes, "notRepaired": left}
    if not changes:
        return None, report
    body = plan_chart.with_source({"definition": {"parts": list(by_path.values())}}, envelope)
    report["check"] = check_definition(body)
    return body, report


# ---------------------------------------------------------------- CLI

def cmd_add_grid(args: argparse.Namespace) -> int:
    envelope = json.loads(Path(args.definition).read_text(encoding="utf-8"))
    spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    if not args.fields:
        raise ChartSpecError("pass --fields (the output of plan_chart.py fields) so every field is checked "
                             "against the model")
    catalog = json.loads(Path(args.fields).read_text(encoding="utf-8"))
    body, report = add_grid(envelope, spec, catalog=catalog)
    Path(args.out).write_text(json.dumps(body), encoding="utf-8")
    print(json.dumps({"out": args.out, "grid": report}, indent=1))
    return 0


def cmd_add_column(args: argparse.Namespace) -> int:
    envelope = json.loads(Path(args.definition).read_text(encoding="utf-8"))
    spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    body, report = add_columns(envelope, spec)
    Path(args.out).write_text(json.dumps(body), encoding="utf-8")
    print(json.dumps({"out": args.out, "grid": report}, indent=1))
    return 0


def cmd_format(args: argparse.Namespace) -> int:
    envelope = json.loads(Path(args.definition).read_text(encoding="utf-8"))
    spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    catalog = json.loads(Path(args.fields).read_text(encoding="utf-8")) if args.fields else None
    body, report = format_grid(envelope, spec, catalog=catalog)
    Path(args.out).write_text(json.dumps(body), encoding="utf-8")
    print(json.dumps({"out": args.out, "grid": report}, indent=1))
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    envelope = json.loads(Path(args.definition).read_text(encoding="utf-8"))
    problems = check_definition(envelope)
    for problem in problems:
        print(f"problem: {problem}")
    print("ok: every Planning grid is consistent" if not problems else f"{len(problems)} problem(s)")
    return 1 if problems else 0


def cmd_repair(args: argparse.Namespace) -> int:
    envelope = json.loads(Path(args.definition).read_text(encoding="utf-8"))
    body, report = repair_definition(envelope, args.sheet)
    if body is not None:
        Path(args.out).write_text(json.dumps(body), encoding="utf-8")
    print(json.dumps({"out": args.out if body is not None else None, **report}, indent=1))
    return 0


def cmd_hash(args: argparse.Namespace) -> int:
    print(field_hash(args.field, "sum" if args.sum else None))
    return 0


def cmd_check_values(args) -> int:
    envelope = json.loads(Path(args.definition).read_text(encoding="utf-8"))
    warnings = check_values(envelope)
    print(json.dumps({"warnings": warnings}, indent=1))
    return 1 if warnings else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add-grid", help="fill an empty Planning grid and write the Update Definition body")
    add.add_argument("--definition", required=True, help="Get Definition result JSON")
    add.add_argument("--fields", help="output of plan_chart.py fields; every field is checked against it")
    add.add_argument("--spec", required=True, help="grid request JSON")
    add.add_argument("--out", required=True, help="where to write the Update Definition body")
    add.set_defaults(func=cmd_add_grid)
    col = sub.add_parser("add-column", help="append input/formula/forecast/fromSheet columns to a grid that has fields")
    col.add_argument("--definition", required=True, help="Get Definition result, or add-grid's body")
    col.add_argument("--spec", required=True, help="column request JSON: {sheet, columns: [...]}")
    col.add_argument("--out", required=True, help="where to write the Update Definition body")
    col.set_defaults(func=cmd_add_column)
    fmt = sub.add_parser("format", help="set a grid's totals, rules, input rules, page parameters, expansion, "
                         "cards, leaf key, Context, header, icons")
    fmt.add_argument("--definition", required=True, help="Get Definition result, or add-grid's/add-column's body")
    fmt.add_argument("--spec", required=True, help="format request JSON: {sheet, totals, rules, columnStyles, inputRules, parameters, "
                     "expandColumns, measureCards, leafKey, context, header, icons}")
    fmt.add_argument("--fields", help="output of plan_chart.py fields; required for leafKey and context")
    fmt.add_argument("--out", required=True, help="where to write the Update Definition body")
    fmt.set_defaults(func=cmd_format)
    check = sub.add_parser("check", help="check every Planning grid of a definition offline")
    check.add_argument("--definition", required=True, help="Get Definition result or Update Definition body")
    check.set_defaults(func=cmd_check)
    rep = sub.add_parser("repair", help="fill missing grid style defaults and fix stale saved field names "
                         "(writes a body only when something changes)")
    rep.add_argument("--definition", required=True, help="Get Definition result")
    rep.add_argument("--sheet", help="only this Planning sheet (name or id)")
    rep.add_argument("--out", required=True, help="where to write the Update Definition body")
    rep.set_defaults(func=cmd_repair)
    val = sub.add_parser("check-values", help="read-only model query: warn when a grid's model value is the "
                         "same on every row or column member (a missing relationship)")
    val.add_argument("--definition", required=True, help="Get Definition result (readback)")
    val.set_defaults(func=cmd_check_values)
    hsh = sub.add_parser("hash", help="print the Planning id of a field")
    hsh.add_argument("field", help="Table[Column] or Table[Measure]")
    hsh.add_argument("--sum", action="store_true", help="the id of the column summed in Values")
    hsh.set_defaults(func=cmd_hash)
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except ChartSpecError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
