"""Input and formula columns for a Planning grid (a module of plan_planning.py; no CLI of its own).

A Planning grid keeps one `dataInput.json` record per column. Values from the model are
`Native` records; this module adds two more kinds, in the shapes the Planning editor saves
and that Update Definition kept and the editor rendered (live probe, November 2026):

- a Number **input** column (`measure_type.DataInput`, editable, static or null (blank) default, optional min/max,
  optional distribution of a parent value to its children; totals that sum or average the
  leaves; optional percent display);
- a **formula** column (`measure_type.Formula`), whose formula refers to other columns as
  `M_<column id>`. It may refer to itself only as its previous period, `M_<own id>.RELATIVE(-n)`
  (a roll-forward balance; saved and computed on a probe Plan, December 2026).

Each new column is also registered in `visualState.manage_measures` (its place in the grid)
and `visualState.aggregation_config.measure_aggregation` (Sum or AverageLeaf for an input,
Formula for a formula). A percent input also gets `visualState.formatConfig.measure[id]`
(flag `10` percent, `11` decimals). The grid shows the stored value times 100, so percent
bounds are fractions: default 0.1, min 0, max 1 saved and rendered as 10.0% (December 2026). Column ids are random unsigned 64-bit decimal strings, as the editor makes them.
Text, single-select, date, person and checkbox inputs (`kind`) copy the Number input record with
only the kind fields changed; one Update Definition saved all five exactly, with no
`aggregation_config` entry for them and fractional Number bounds (0..0.15, default 0.05) kept as
sent (probe, December 2026). Their editor render and cell entry were not checked.
Forecast columns and anchored inputs are built by plan_grid_advanced; From Sheets columns (another
grid's column shown here) by plan_grid_sources. An input may also be
editable only where a formula holds (`allow_input.BasedOnFormula`) and carry an on-change
formula (`on_change_formula`); both saved exactly on a probe Plan (December 2026), but the
editing lock was not checked in the editor.
Built from documented shapes only (not yet saved through the API or opened in the editor): a column
listed earlier in a request may read a later one as its previous period (an opening balance that
reads the closing balance); `"once": true` wraps a formula, Number, text or long text column's
`measure_type` in `VisualColumn` (shown once per row; column total `None`); `[attr:Name]` reads a
row attribute registered by plan_grid_attributes. `repair_records` rewrites comparing `=` as `==`
in saved formula text.
Standard library only.
"""

from __future__ import annotations

import copy
import math
import re
import secrets
from typing import Any, Callable

import plan_grid_advanced
import plan_grid_sources
from plan_chart import ChartSpecError

DATA_INPUT_TYPE_NUMBER = 6
BOUND_TO_FILTER_CONTEXT = 10
# input kind -> (dataInputType, columnMeta.data_type, column_type key), as the probe saved them
INPUT_KINDS = {
    "number": (DATA_INPUT_TYPE_NUMBER, "Number", "Number"),
    "text": (1, "Text", "ShortText"),
    "select": (2, "Text", "SingleSelect"),
    "date": (4, "DateTime", "Date"),
    "person": (7, "Text", "Person"),
    "checkbox": (11, "Boolean", "Checkbox"),
    "longtext": (101, "Text", "LongText"),
    "multiselect": (3, "Text", "MultiSelect"),
}
NON_NUMBER_TYPES = {key: code for code, _, key in list(INPUT_KINDS.values())[1:]}
UNSUPPORTED_KINDS: dict[str, str] = {}
NUMBER_ONLY_KEYS = {"default", "min", "max", "distribute", "total", "format", "editableWhen", "onChange", "anchor"}
INPUT_KEYS = {
    "number": {"type", "name", "kind", "once"} | NUMBER_ONLY_KEYS,
    "text": {"type", "name", "kind", "once"},
    "select": {"type", "name", "kind", "options", "default"},
    "date": {"type", "name", "kind"},
    "person": {"type", "name", "kind"},
    "checkbox": {"type", "name", "kind", "default"},
    "longtext": {"type", "name", "kind", "once"},
    "multiselect": {"type", "name", "kind", "options"},
}
# Fallback option colours when none is given (the probe's and an editor-made select column's).
OPTION_COLORS = ("#2E7D32", "#C62828", "#9CD740", "#FF000A")
HEX_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")
COLUMN_KEYS = {
    "input": INPUT_KEYS["number"],
    "formula": {"type", "name", "formula", "columnTimeLevels", "once", "returns"},
    "forecast": plan_grid_advanced.FORECAST_KEYS,
    "fromSheet": plan_grid_sources.FROM_SHEET_KEYS,
}
REFERENCE = re.compile(r"\bM_([0-9]+)\b")
# A column's own previous period, the only self-reference allowed (`[Closing].RELATIVE(-1)`, saved and
# computed as a roll-forward balance on a probe Plan, December 2026).
SELF_PREVIOUS = re.compile(r"\.RELATIVE\(\s*-[1-9][0-9]*\s*\)")
def require_period_axis(state: dict, where: str, explicit: dict | None = None) -> None:
    """Refuse a period formula unless the grid's Columns hold Year, Quarter or Month levels only."""
    dimensions = state.get("columnDimensions") or []
    if not dimensions:
        raise ChartSpecError(f"{where}: this formula steps through periods, but the grid has no column "
                             "fields; put a date hierarchy (such as Year > Quarter) on Columns first")
    try:
        plan_grid_advanced.time_levels(dimensions, where, explicit)
    except ChartSpecError:
        held = " > ".join(str(d.get("externalKey") or d.get("label")) for d in dimensions)
        raise ChartSpecError(f"{where}: this formula steps through periods, but the grid's Columns hold {held}, "
                             "not a date hierarchy; put Year, Year > Quarter, Year > Month or Year > Quarter > "
                             "Month on Columns first") from None


# Formulas that step through periods need the grid's Columns to hold a date hierarchy (Year > Quarter).
TIME_FORMULA = re.compile(r"\b(?:VALUEAT|MOVINGSUM|MOVINGAVERAGE|SHIFT|COLUMN\.CURRENT_PERIOD|QTD|MTD|YTD)\b|"
                          r"SELECT\.BYDATE\b|\.RELATIVE\(", re.I)
AGGREGATION_MAPS = ("row_measure_aggregation", "row_member_measure_aggregation", "row_dimension_aggregation")
TOTALS = {"sum": "Sum", "average": "AverageLeaf"}  # how an input column's parent rows and totals add up
INPUT_RULES = set(TOTALS.values())
# Total methods a Number column may carry per axis (format "aggregation" sets the others; Formula is for formulas).
TOTAL_METHODS = ("Sum", "Min", "Max", "Average", "AverageLeaf", "AverageExclusiveZero", "StandardDeviation",
                 "First", "Last", "None")
PERCENT_FORMAT = {"10": True, "11": 1}  # flag 10 = percent, 11 = decimals (one)


def new_column_id() -> str:
    """A random unsigned 64-bit decimal string, like the ids the editor gives new columns."""
    return str(secrets.randbits(64) or 1)


# ---------------------------------------------------------------- the grid's columns

def value_type(record: dict) -> str:
    """An input's column_type key (Number, ShortText, SingleSelect, ...); 'Number' for any other column."""
    measure_type = (record.get("columnMeta") or {}).get("measure_type") or {}
    if isinstance(measure_type.get("VisualColumn"), dict):
        measure_type = measure_type["VisualColumn"]
    body = measure_type.get("DataInput")
    column_type = body.get("column_type") if isinstance(body, dict) else None
    return next(iter(column_type), "Number") if isinstance(column_type, dict) and column_type else "Number"


def grid_columns(props: dict, data_input: dict | None) -> list[dict]:
    """Every column of a grid, in grid order: [{id, label, kind, valueType}] (kind Native, DataInput or Formula)."""
    kinds, types = {}, {}
    for column in (data_input or {}).get("columns", []):
        measure_type = (column.get("columnMeta") or {}).get("measure_type") or {}
        kinds[str(column.get("measureGuid"))] = next(iter(measure_type), "Unknown")
        types[str(column.get("measureGuid"))] = value_type(column)
    managed = props.get("properties", {}).get("visualState", {}).get("manage_measures", [])
    ordered = sorted(managed, key=lambda m: m.get("order", 0))
    return [{"id": str(m.get("id")), "label": m.get("label"), "kind": kinds.get(str(m.get("id")), "Unknown"),
             "valueType": types.get(str(m.get("id")), "Number")} for m in ordered]


# ---------------------------------------------------------------- formula text

def _tokens(text: str):
    """(kind, value, offset): strings, bracket references and comments are single tokens."""
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c.isspace():
            i += 1
        elif c in "\"'":
            j = i + 1
            while j < n and text[j] != c:
                j += 2 if text[j] == "\\" else 1
            yield "quoted", text[i:j + 1], i
            i = j + 1
        elif c == "{":
            j = text.find("}", i)
            j = n - 1 if j < 0 else j
            yield "parameter", text[i:j + 1], i
            i = j + 1
        elif c == "[":
            j = text.find("]", i)
            j = n - 1 if j < 0 else j
            yield "bracket", text[i:j + 1], i
            i = j + 1
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
        elif text[i:i + 2] in ("==", "!=", ">=", "<=", "&&", "||"):
            yield "operator", text[i:i + 2], i
            i += 2
        elif c.isalnum() or c == "_":
            j = i
            while j < n and (text[j].isalnum() or text[j] in "_."):
                j += 1
            yield "word", text[i:j], i
            i = j
        else:
            yield "operator", c, i
            i += 1


def _references(text: str):
    """(id, offset of its end) for each `M_<id>` in executable text; comments and quoted text are skipped."""
    for kind, value, pos in _tokens(text):
        if kind == "word":
            for found in REFERENCE.finditer(value):
                yield found.group(1), pos + found.end()


def formula_references(text: str) -> list[str]:
    """Column ids (`M_<id>`) the formula uses, ignoring comments and quoted text."""
    return [ident for ident, _ in _references(text)]


def equality_problems(formula: str) -> list[str]:
    """A single `=` compares nothing in a Planning formula: comparison is `==`; `=` only declares a `var`."""
    tokens = list(_tokens(formula))
    problems = []
    for i, (kind, value, pos) in enumerate(tokens):
        if kind != "operator" or value != "=":
            continue
        declaration = (i >= 2 and tokens[i - 2][0] == "word" and tokens[i - 2][1].lower() == "var"
                       and tokens[i - 1][0] in ("word", "quoted"))
        if not declaration:
            problems.append(f"'=' at offset {pos} compares; use '==' (a single '=' only declares a var)")
    return problems


def repair_equality(formula: str) -> str:
    """The formula with every comparing `=` written as `==` (`var x = ...` declarations, text, `[labels]`
    and comments kept). A suggestion to confirm with the user, never applied silently."""
    tokens = list(_tokens(formula))
    fixed = formula
    for i in reversed(range(len(tokens))):
        kind, value, pos = tokens[i]
        if kind != "operator" or value != "=":
            continue
        declaration = (i >= 2 and tokens[i - 2][0] == "word" and tokens[i - 2][1].lower() == "var"
                       and tokens[i - 1][0] in ("word", "quoted"))
        if not declaration:
            fixed = fixed[:pos] + "==" + fixed[pos + 1:]
    return fixed


def self_reference_problems(formula: str, column_id: str) -> list[str]:
    """A column may use only its own previous value, `M_<own id>.RELATIVE(-n)`; anything else is circular."""
    problems = []
    for ident, end in _references(formula):
        if ident == str(column_id) and not SELF_PREVIOUS.match(formula, end):
            start = end - len(f"M_{ident}")
            problems.append(f"refers to itself at offset {start} without .RELATIVE(-n); a column can use "
                            "its own previous value only, as [Name].RELATIVE(-1)")
    return problems


def grid_parameters(state: dict) -> dict[str, str]:
    """The grid's parameters: {lowercase label: CALC_VARIABLE_ id} from visualState.globalVariables."""
    return {str(v.get("label", "")).strip().lower(): str(v.get("id")) for v in state.get("globalVariables") or []
            if isinstance(v, dict) and v.get("id")}


def resolve_formula(formula: Any, columns: list[dict], where: str, own: tuple[str, str] | None = None,
                    parameters: dict[str, str] | None = None, ahead: dict[str, str] | None = None,
                    attributes: dict[str, list[str]] | None = None) -> str:
    """Turn `[Column label]` references into `M_<id>`, `{Parameter label}` into `VR_<id>`,
    `[attr:Name]` into a registered row attribute's `Attr_<n>`, and check them.

    `own` is the new column's (label, id): its header may appear only as `[Own].RELATIVE(-n)`,
    the previous period of the column itself (a roll-forward balance). `ahead` maps the headers of
    columns added later in the same request to their ids; they too may appear only as their
    previous period (an opening balance that reads the closing balance defined after it).
    """
    if not isinstance(formula, str) or not formula.strip():
        raise ChartSpecError(f"{where}: 'formula' must be a non-empty string, e.g. \"[Actuals] - [Target]\"")
    by_label: dict[str, list[str]] = {}
    for column in columns:
        by_label.setdefault(str(column["label"]).strip().lower(), []).append(column["id"])
    known_ids = {column["id"] for column in columns}
    labels = [column["label"] for column in columns]
    non_number = {c["id"]: (c["label"], c["valueType"]) for c in columns if c.get("valueType", "Number") != "Number"}
    if own:
        by_label.setdefault(own[0].strip().lower(), []).append(own[1])
        known_ids.add(own[1])
    known_ids.update((ahead or {}).values())
    out, last = [], 0
    used_parameters = used_attributes = 0
    for kind, value, pos in _tokens(formula):
        if kind == "parameter":
            label = value[1:-1].strip()
            ident = (parameters or {}).get(label.lower())
            if not ident:
                raise ChartSpecError(f"{where}: {{{label}}} is not a parameter of this grid; parameters are "
                                     f"{sorted((parameters or {}))} (add one with format 'parameters')")
            out.append(formula[last:pos])
            out.append(f"VR_{ident}")
            last = pos + len(value)
            used_parameters += 1
            continue
        if kind != "bracket":
            continue
        label = value[1:-1].strip()
        if label.lower().startswith("attr:"):
            name = label[5:].strip()
            tokens = (attributes or {}).get(name.lower(), [])
            if len(tokens) != 1:
                what = (f"names {len(tokens)} registered attributes" if tokens else
                        "is not a registered attribute of this grid; register it with add-column 'attributes'")
                raise ChartSpecError(f"{where}: [attr:{name}] {what}; registered attributes are "
                                     f"{sorted(attributes or {})}")
            out.append(formula[last:pos])
            out.append(tokens[0])
            last = pos + len(value)
            used_attributes += 1
            continue
        ids = by_label.get(label.lower(), [])
        if not ids and label.lower() in (ahead or {}):
            if not SELF_PREVIOUS.match(formula, pos + len(value)):
                raise ChartSpecError(f"{where}: [{label}] is added later in this request; a column can use a later "
                                     f"one only as its previous period, [{label}].RELATIVE(-1) (an opening balance "
                                     f"read from the closing balance), otherwise list [{label}] first")
            ids = [ahead[label.lower()]]
        if own and ids == [own[1]] and not SELF_PREVIOUS.match(formula, pos + len(value)):
            raise ChartSpecError(f"{where}: [{label}] is this column itself; a column can use its own previous "
                                 f"value only, as [{label}].RELATIVE(-1)")
        if not ids:
            raise ChartSpecError(f"{where}: [{label}] is not a column of this grid; columns are {labels}")
        if len(ids) > 1:
            raise ChartSpecError(f"{where}: [{label}] names {len(ids)} columns; rename one first")
        out.append(formula[last:pos])
        out.append(f"M_{ids[0]}")
        last = pos + len(value)
    out.append(formula[last:])
    resolved = "".join(out).strip()
    refs = formula_references(resolved)
    unknown = sorted({ref for ref in refs if ref not in known_ids})
    if unknown:
        raise ChartSpecError(f"{where}: M_{unknown[0]} is not a column of this grid; refer to columns as "
                             f"[label], one of {labels}")
    if not refs and not used_parameters and not used_attributes:
        raise ChartSpecError(f"{where}: the formula refers to no column; use [label] for one of {labels}")
    for ref in refs:
        if ref in non_number:
            label, kind = non_number[ref]
            raise ChartSpecError(f"{where}: [{label}] is a {kind} input; formulas can use Number columns only "
                                 "(formulas over text, select, date, person or checkbox columns are not supported "
                                 "yet)")
    if own and refs and all(ref == own[1] for ref in refs):
        raise ChartSpecError(f"{where}: the formula uses only its own previous value; add another column, "
                             f"e.g. IFNA([{own[0]}].RELATIVE(-1), 0) + [{labels[0]}]")
    problems = equality_problems(resolved)
    if problems:
        raise ChartSpecError(f"{where}: {problems[0]}; ask the user to confirm the repaired formula "
                             f"{repair_equality(formula)!r}")
    return resolved


# ---------------------------------------------------------------- records

def _number(value: Any, key: str, where: str) -> int | float:
    if type(value) is bool or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ChartSpecError(f"{where}: '{key}' must be a number (got {value!r})")
    return int(value) if value == int(value) else value


def _fraction(value: Any, key: str, where: str) -> float | int:
    if type(value) is bool or not isinstance(value, (int, float)) or not math.isfinite(value) \
            or not 0 <= value <= 1:
        raise ChartSpecError(f"{where}: '{key}' of a percent input must be a fraction from 0 to 1, such as 0.1 "
                             f"for 10% (the grid shows the stored value times 100); got {value!r}")
    return value


def input_options(spec: dict, where: str) -> tuple[str, bool]:
    """(aggregation rule, percent?) from an input's optional 'total' and 'format'."""
    total = spec.get("total", "sum")
    if total not in TOTALS:
        raise ChartSpecError(f"{where}: 'total' must be 'sum' or 'average'; got {total!r}")
    fmt = spec.get("format")
    if fmt not in (None, "percent"):
        raise ChartSpecError(f"{where}: 'format' must be 'percent' (other number formats are not supported yet); "
                             f"got {fmt!r}")
    return TOTALS[total], fmt == "percent"


def input_record(spec: dict, column_id: str, visual_id: str, where: str, columns: list[dict] | None = None,
                 attributes: dict[str, list[str]] | None = None) -> dict:
    """The dataInput.json record of a Number input column (`columns` resolves editableWhen/onChange)."""
    _, percent = input_options(spec, where)
    if percent:
        if "min" not in spec or "max" not in spec or "default" not in spec:
            raise ChartSpecError(f"{where}: a percent input needs 'min', 'max' and 'default' as fractions "
                                 "(0.1 for 10%)")
        low, high, default = (_fraction(spec[k], k, where) for k in ("min", "max", "default"))
    else:
        # No range given = no limit: the service saves null bounds and keeps them (live 2026-12-10).
        low = _number(spec["min"], "min", where) if spec.get("min") is not None else None
        high = _number(spec["max"], "max", where) if spec.get("max") is not None else None
        # "default": null = cells start blank (live 2026-12-10); left out = 0, as before.
        default = None if "default" in spec and spec["default"] is None \
            else _number(spec.get("default", 0), "default", where)
    if default is not None and ((low is not None and default < low) or (high is not None and default > high)):
        raise ChartSpecError(f"{where}: needs min <= default <= max (got {low} <= {default} <= {high})")
    distribute = spec.get("distribute", True)
    if not isinstance(distribute, bool):
        raise ChartSpecError(f"{where}: 'distribute' must be true or false")
    name = spec["name"]
    allow: Any = "ReadAndEdit"
    on_change = ""
    if "editableWhen" in spec:
        allow = {"BasedOnFormula": resolve_formula(spec["editableWhen"], columns or [], f"{where} editableWhen",
                                                   attributes=attributes)}
    if "onChange" in spec:
        on_change = resolve_formula(spec["onChange"], columns or [], f"{where} onChange", attributes=attributes)
    return {
        "columnMeta": {
            "data_type": "Number", "description": "", "id": column_id, "label": name,
            "measure_type": {"DataInput": {
                "allow_input": allow,
                "bound_to_filter_context": True,
                "column_type": {"Number": {
                    "default_value": None if default is None else {"Static": default},
                    "min_value": None if low is None else {"Static": low},
                    "max_value": None if high is None else {"Static": high},
                    "distribute_parent_value_to_children": distribute}},
                "id": "", "on_change_formula": on_change, "title": name}}},
        "dataInputType": DATA_INPUT_TYPE_NUMBER,
        "description": None,
        "measureGuid": column_id,
        "name": name,
        "visualId": visual_id,
        "boundToFilterContext": BOUND_TO_FILTER_CONTEXT,
    }


def input_kind(spec: dict, where: str) -> str:
    """The input's kind ('number' unless given); unknown kinds are refused ("long text" folds to longtext)."""
    kind = spec.get("kind", "number")
    if not isinstance(kind, str):
        raise ChartSpecError(f"{where}: 'kind' must be one of {sorted(INPUT_KINDS)}; got {kind!r}")
    folded = re.sub(r"[\s_-]", "", kind.lower())
    if folded in UNSUPPORTED_KINDS:
        raise ChartSpecError(f"{where}: {UNSUPPORTED_KINDS[folded]} input columns are not supported yet; "
                             f"'kind' may be {sorted(INPUT_KINDS)}")
    if kind not in INPUT_KINDS and folded in INPUT_KINDS:
        kind = folded
    if kind not in INPUT_KINDS:
        raise ChartSpecError(f"{where}: 'kind' must be one of {sorted(INPUT_KINDS)}; got {kind!r}")
    extra = set(spec) - INPUT_KEYS[kind]
    if extra:
        number_only = sorted(extra & NUMBER_ONLY_KEYS)
        hint = f"; {number_only} apply to number inputs only" if number_only and kind != "number" else ""
        raise ChartSpecError(f"{where}: unknown keys {sorted(extra)} for a {kind} input{hint}; "
                             f"allowed: {sorted(INPUT_KEYS[kind])}")
    return kind


def select_options(spec: dict, where: str) -> tuple[list[dict], dict | None]:
    """(options, default option or None) of a select input; options are labels or {label, color}."""
    raw = spec.get("options")
    if not isinstance(raw, list) or not raw:
        raise ChartSpecError(f"{where}: a select input needs 'options', a non-empty list such as "
                             "[\"Open\", \"Closed\"] or [{\"label\": \"Open\", \"color\": \"#2E7D32\"}]; options "
                             "from a model column are not supported yet")
    options, seen = [], set()
    for i, item in enumerate(raw):
        entry = {"label": item} if isinstance(item, str) else item
        if not isinstance(entry, dict) or set(entry) - {"label", "color"} or "label" not in entry:
            raise ChartSpecError(f"{where}: option {i + 1} must be a label or {{\"label\": ..., \"color\": "
                                 f"\"#RRGGBB\"}}; got {item!r}")
        label = entry["label"].strip() if isinstance(entry["label"], str) else ""
        if not label:
            raise ChartSpecError(f"{where}: option {i + 1} has an empty label")
        if label.lower() in seen:
            raise ChartSpecError(f"{where}: option {label!r} is listed twice")
        seen.add(label.lower())
        color = entry.get("color", OPTION_COLORS[i % len(OPTION_COLORS)])
        if not isinstance(color, str) or not HEX_COLOR.match(color):
            raise ChartSpecError(f"{where}: option {label!r} color must be \"#RRGGBB\"; got {color!r}")
        options.append({"display_name": label, "value": label.lower(), "color": color, "icon": "", "order": i})
    default = None
    if "default" in spec and spec["default"] is not None:
        wanted = spec["default"]
        hits = [o for o in options if isinstance(wanted, str) and o["display_name"].lower() == wanted.strip().lower()]
        if not hits:
            raise ChartSpecError(f"{where}: default {wanted!r} is not one of the options "
                                 f"{[o['display_name'] for o in options]}")
        default = copy.deepcopy(hits[0])
    return options, default


def non_number_record(spec: dict, kind: str, column_id: str, visual_id: str, where: str) -> dict:
    """The dataInput.json record of a text, select, date, person or checkbox input (shapes saved on a probe)."""
    if kind in ("text", "longtext"):
        column_type = {INPUT_KINDS[kind][2]: {"default_value": None, "allow_entry_on_totals_or_subtotals": False,
                                              "prevent_null": None, "field_validation": "AnyValue",
                                              "minimum_length": None, "maximum_length": None}}
    elif kind in ("select", "multiselect"):
        options, default = select_options(spec, where)
        column_type = {INPUT_KINDS[kind][2]: {"options": [], "options_source": {"Static": options},
                                              "option_style": "Chip", "advanced": None,
                                              "default_value": {"Static": default} if default else None,
                                              "allow_user_to_add_new_option": False,
                                              "allow_entry_on_totals_or_subtotals": False, "prevent_null": None,
                                              "icon_position": None}}
    elif kind == "date":
        column_type = {"Date": {"format": "DEFAULT_LOCALE", "min_date": None, "max_date": None,
                                "allow_entry_on_totals_or_subtotals": False, "default_value": None}}
    elif kind == "person":
        column_type = {"Person": {"allow_entry_on_totals_or_subtotals": False}}
    else:
        default = spec.get("default", False)
        if not isinstance(default, bool):
            raise ChartSpecError(f"{where}: a checkbox 'default' must be true or false; got {default!r}")
        column_type = {"Checkbox": {"default_value": {"Static": default}, "edit_on_total": None}}
    record = input_record({"name": spec["name"], "min": 0, "max": 0}, column_id, visual_id, where)
    code, data_type, _ = INPUT_KINDS[kind]
    record["dataInputType"] = code
    record["columnMeta"]["data_type"] = data_type
    record["columnMeta"]["measure_type"]["DataInput"]["column_type"] = column_type
    return record


def formula_record(name: str, formula: str, column_id: str, visual_id: str, text: bool = False) -> dict:
    """The dataInput.json record of a formula column; `formula` already uses M_<id> references.

    A formula that returns text ("Understaffed") needs data_type Text: typed Number it showed #VALUE! in
    every cell, typed Text it showed its labels (editor 2026-12-10)."""
    return {
        "columnMeta": {"data_type": "Text" if text else "Number", "description": "", "id": column_id, "label": name,
                       "measure_type": {"Formula": {"formula": formula}}},
        "dataInputType": DATA_INPUT_TYPE_NUMBER,
        "description": None,
        "measureGuid": column_id,
        "name": name,
        "visualId": visual_id,
    }


def register(state: dict, column_id: str, label: str, kind: str, existing: list[dict],
             rule: str | None = "Sum") -> None:
    """Add a column to manage_measures and aggregation_config, as the editor does (rule None: no totals entry)."""
    managed = state.setdefault("manage_measures", [])
    managed.append({"id": column_id, "label": label, "order": len(managed), "visible": True})
    if rule is None:  # non-number inputs: the probe sent no aggregation entry and the service added none
        return
    config = state.setdefault("aggregation_config", {})
    measures = config.setdefault("measure_aggregation", {})
    for name in AGGREGATION_MAPS:
        config.setdefault(name, {})
    for column in existing:  # columns from before the first registration get Sum, as the probe saved
        if column["id"] not in measures and column["kind"] in ("Native", "DataInput") \
                and column.get("valueType", "Number") == "Number":
            measures[column["id"]] = {"row": "Sum", "column": "Sum"}
    rule = "Formula" if kind == "Formula" else rule
    measures[column_id] = {"row": rule, "column": rule}


def set_percent(state: dict, column_id: str, where: str) -> None:
    """Show a column as a percent with one decimal: formatConfig.measure[id], as the probe saved it."""
    config = state.get("formatConfig")
    if config is not None and not isinstance(config, dict):
        raise ChartSpecError(f"{where}: the grid's saved formatConfig is not an object; it is not changed here")
    config = state["formatConfig"] = dict(config or {})
    measures = config.get("measure")
    if measures is not None and not isinstance(measures, dict):
        raise ChartSpecError(f"{where}: the grid's saved formatConfig.measure is not an object")
    measures = config["measure"] = dict(measures or {})
    measures[column_id] = [{"format": dict(PERCENT_FORMAT), "order": 0}]


# ---------------------------------------------------------------- the whole request

ONCE_TYPES = {"formula", "number", "text", "longtext"}
VISUAL_FORMULA_BOUND = 20  # boundToFilterContext of the documented one-time (visual) formula column


def make_once(record: dict, state: dict, column_id: str, where: str) -> None:
    """Show the column once per row beside the grid, not under every column member: the record's
    measure_type is wrapped in `VisualColumn` and its column total is `None` (documented shape)."""
    meta = record["columnMeta"]
    meta["measure_type"] = {"VisualColumn": meta["measure_type"]}
    if "Formula" in meta["measure_type"]["VisualColumn"]:
        record["boundToFilterContext"] = VISUAL_FORMULA_BOUND
    entry = ((state.get("aggregation_config") or {}).get("measure_aggregation") or {}).get(column_id)
    if isinstance(entry, dict):
        entry["column"] = "None"


def _plan_ids(columns: list[dict], requests: list, new_id: Callable[[], str]) -> list[str]:
    """One new id per request, in request order, none equal to a grid column's or each other."""
    known = {c["id"] for c in columns}
    planned = []
    for _ in requests:
        column_id = new_id()
        while column_id in known:
            column_id = new_id()
        known.add(column_id)
        planned.append(column_id)
    return planned


def _ahead(requests: list, planned: list[str], i: int) -> dict[str, str]:
    """{lower header: id} of the formula and Number input columns listed after request i."""
    out = {}
    for request, column_id in zip(requests[i + 1:], planned[i + 1:]):
        if not isinstance(request, dict) or not isinstance(request.get("name"), str):
            continue
        number_input = request.get("type") == "input" and request.get("kind", "number") == "number"
        if request.get("type") == "formula" or number_input:
            out.setdefault(request["name"].strip().lower(), column_id)
    return out


def add_columns(props: dict, data_input: dict, requests: Any, visual_id: str,
                new_id: Callable[[], str] = new_column_id,
                sources: Callable[[dict, dict, str], dict] | None = None,
                attributes: dict[str, list[str]] | None = None) -> tuple[dict, dict, list[dict]]:
    """Return (properties, dataInput, report) with the requested columns appended, in request order.

    `sources(request, props, where)` resolves a fromSheet request to its source grid column
    (plan_planning passes one that sees the whole definition). `attributes` are the grid's
    registered row attributes for `[attr:Name]` references.
    """
    if not isinstance(requests, list) or not requests:
        raise ChartSpecError("'columns' must be a non-empty list of input or formula columns")
    props, data_input = copy.deepcopy(props), copy.deepcopy(data_input)
    state = props.setdefault("properties", {}).setdefault("visualState", {})
    columns = grid_columns(props, data_input)
    if not columns:
        raise ChartSpecError("the grid has no columns yet; fill it with plan_planning.py add-grid first")
    planned = _plan_ids(columns, requests, new_id)
    report = []
    for i, request in enumerate(requests):
        where = f"column {i + 1}"
        kind = request.get("type") if isinstance(request, dict) else None
        if kind not in COLUMN_KEYS:
            raise ChartSpecError(f"{where}: 'type' must be 'input', 'formula', 'forecast' or 'fromSheet'; for a "
                                 "text, select, date, person or checkbox column use type 'input' with 'kind'")
        input_type = input_kind(request, where) if kind == "input" else None
        extra = set(request) - (INPUT_KEYS[input_type] if input_type else COLUMN_KEYS[kind])
        if extra:
            raise ChartSpecError(f"{where}: unknown keys {sorted(extra)} for a {kind} column; "
                                 f"allowed: {sorted(COLUMN_KEYS[kind])}")
        once = request.get("once", False)
        if not isinstance(once, bool):
            raise ChartSpecError(f"{where}: 'once' must be true or false")
        if once and "anchor" in request:
            raise ChartSpecError(f"{where}: a column shown once per row can't also be anchored to parent rows")
        name = request.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ChartSpecError(f"{where}: 'name' must be a non-empty string")
        name = name.strip()
        if any(str(c["label"]).strip().lower() == name.lower() for c in columns):
            raise ChartSpecError(f"{where}: the grid already has a column named {name!r}")
        known = {c["id"] for c in columns}
        column_id = planned[i]
        rule, percent, extras = "Sum", False, {}
        if kind == "fromSheet":
            if sources is None:
                raise ChartSpecError(f"{where}: a fromSheet column needs the whole definition (plan_planning.py)")
            source = sources(request, props, where)
            column_id = plan_grid_sources.add_from_sheet(props, data_input, source, name, visual_id, known, where)
            register(state, column_id, name, "Native", columns)
            columns.append({"id": column_id, "label": name, "kind": "Native", "valueType": "Number"})
            report.append({"name": name, "id": column_id, "type": kind, "sheet": source["sheet"],
                           "column": source["label"], "sourceKind": source["kind"]})
            continue
        if input_type and input_type != "number":
            record = non_number_record({**request, "name": name}, input_type, column_id, visual_id, where)
            data_input.setdefault("columns", []).append(record)
            register(state, column_id, name, "DataInput", columns, None)
            if once:
                make_once(record, state, column_id, where)
            value = INPUT_KINDS[input_type][2]
            columns.append({"id": column_id, "label": name, "kind": "VisualColumn" if once else "DataInput",
                            "valueType": value})
            entry = {"name": name, "id": column_id, "type": kind, "kind": input_type,
                     "verified": "saved exactly on a probe Plan; not yet checked in the editor"}
            if once:
                entry.update(once=True, verified=ONCE_STATUS)
            body = record["columnMeta"]["measure_type"]
            body = (body.get("VisualColumn") or body)["DataInput"]["column_type"][value]
            if input_type in ("select", "multiselect"):
                entry["options"] = [o["display_name"] for o in body["options_source"]["Static"]]
                entry["default"] = (body["default_value"] or {}).get("Static", {}).get("display_name")
            elif input_type == "checkbox":
                entry["default"] = body["default_value"]["Static"]
            report.append(entry)
            continue
        if kind == "input":
            record = input_record({**request, "name": name}, column_id, visual_id, where, columns, attributes)
            rule, percent = input_options(request, where)
            measure_kind = "DataInput"
        elif kind == "forecast":
            record, extras = plan_grid_advanced.forecast_record(
                {**request, "name": name}, columns, column_id, visual_id, state, where,
                resolve=lambda text, w: resolve_formula(text, columns, w, parameters=grid_parameters(state),
                                                        attributes=attributes))
            measure_kind = "Forecast"
        else:
            formula = resolve_formula(request.get("formula"), columns, where, own=(name, column_id),
                                      parameters=grid_parameters(state), ahead=_ahead(requests, planned, i),
                                      attributes=attributes)
            if TIME_FORMULA.search(formula):
                require_period_axis(state, where,
                                    plan_grid_advanced.explicit_levels(request.get("columnTimeLevels"), where))
            returns = request.get("returns", "number")
            if returns not in ("number", "text"):
                raise ChartSpecError(f"{where}: 'returns' must be 'number' or 'text'; got {returns!r}")
            record = formula_record(name, formula, column_id, visual_id, text=returns == "text")
            measure_kind = "Formula"
        data_input.setdefault("columns", []).append(record)
        anchor = None
        if kind == "input" and "anchor" in request:
            anchor, extras["anchor"] = plan_grid_advanced.anchor_config(state, state.get("manage_measures") or [],
                                                                        request["anchor"], where)
        register(state, column_id, name, measure_kind, columns, rule)
        if anchor is not None:
            state["manage_measures"][-1]["anchor_config"] = anchor
        if percent:
            set_percent(state, column_id, where)
        if once:
            make_once(record, state, column_id, where)
        columns.append({"id": column_id, "label": name, "kind": "VisualColumn" if once else measure_kind,
                        "valueType": "Number"})
        entry = {"name": name, "id": column_id, "type": kind}
        if kind == "input":
            entry["total"] = "average" if rule == "AverageLeaf" else "sum"
            if percent:
                entry["format"] = "percent"
            body = record["columnMeta"]["measure_type"]
            body = (body.get("VisualColumn") or body)["DataInput"]
            if isinstance(body["allow_input"], dict):
                entry["editableWhen"] = body["allow_input"]["BasedOnFormula"]
            if body["on_change_formula"]:
                entry["onChange"] = body["on_change_formula"]
            if "editableWhen" in entry or "onChange" in entry:
                entry["verified"] = "saved on a probe Plan; the editing behaviour was not checked"
        entry.update(extras)
        if kind == "formula":
            body = record["columnMeta"]["measure_type"]
            entry["formula"] = (body.get("VisualColumn") or body)["Formula"]["formula"]
            if "Attr_" in entry["formula"]:
                entry["verified"] = ATTRIBUTE_STATUS
            if record["columnMeta"]["data_type"] == "Number" and TEXT_RESULT.search(entry["formula"]):
                entry["note"] = ("this formula looks like it returns text; give \"returns\": \"text\" or every "
                                 "cell shows #VALUE!")
            later = [label for label, ident in _ahead(requests, planned, i).items() if f"M_{ident}" in entry["formula"]]
            if later:
                entry["readsPrevious"] = later
                entry.setdefault("verified", PAIR_STATUS)
        if once:
            entry.update(once=True, verified=ONCE_STATUS)
        report.append(entry)
    return props, data_input, report


# An IF branch that is a text literal: IF(x, "Over", ...) or IF(x, 1, "Over").
TEXT_RESULT = re.compile(r'\bIF\s*\((?:[^(),]|\([^()]*\))*,\s*"[^"]*"\s*[,)]')
ONCE_STATUS = "built from documented shapes; not yet saved through the API or checked in the editor"
ATTRIBUTE_STATUS = ("the Attr_ token saved on a probe Plan but returned 0 without a saved view; the view is "
                    "built from documented shapes and not yet checked in the editor")
PAIR_STATUS = ("built from documented shapes; a pair of columns reading each other's previous period is not yet "
               "saved through the API or checked in the editor")


def non_number_problems(record: dict, value: str) -> list[str]:
    """Shape checks for a text, select, date, person or checkbox input record (short or long, single or multi)."""
    problems = []
    code = record.get("dataInputType")
    if code is not None and code != NON_NUMBER_TYPES[value]:
        problems.append(f"is a {value} input with dataInputType {code!r}, expected {NON_NUMBER_TYPES[value]}")
    measure_type = record["columnMeta"]["measure_type"]
    body = (measure_type.get("VisualColumn") or measure_type)["DataInput"]["column_type"][value]
    if not isinstance(body, dict):
        return problems + [f"{value} settings are not an object"]
    if value in ("SingleSelect", "MultiSelect"):
        source = body.get("options_source")
        static = source.get("Static") if isinstance(source, dict) else None
        options = static if isinstance(static, list) else body.get("options")
        if not isinstance(options, list) or not options:
            return problems + ["has no select options"]
        if not all(isinstance(o, dict) and isinstance(o.get("display_name"), str) and isinstance(o.get("value"), str)
                   for o in options):
            return problems + ["has an option without a display_name and value"]
        values = [o["value"] for o in options]
        if len(set(values)) != len(values):
            problems.append(f"repeats an option value in {values}")
        default = (body.get("default_value") or {}).get("Static") if isinstance(body.get("default_value"), dict) \
            else None
        if default is not None and (not isinstance(default, dict) or default.get("value") not in values):
            problems.append(f"default {default!r} is not one of its options")
    elif value == "Checkbox":
        default = body.get("default_value")
        if default is not None and not (isinstance(default, dict) and isinstance(default.get("Static"), bool)):
            problems.append(f"checkbox default {default!r} is not {{\"Static\": true|false}}")
    return problems


def check_columns(state: dict, data_input: dict | None, where: str) -> list[str]:
    """Offline checks for input and formula columns (Native Values are checked by plan_planning)."""
    problems: list[str] = []
    records = (data_input or {}).get("columns", [])
    all_ids = {str(r.get("measureGuid")) for r in records}
    managed = {str(m.get("id")) for m in state.get("manage_measures", [])}
    measures = (state.get("aggregation_config") or {}).get("measure_aggregation") or {}
    formulas: dict[str, str] = {}
    for record in records:
        measure_type = (record.get("columnMeta") or {}).get("measure_type") or {}
        kind = next(iter(measure_type), None)
        if kind == "Native":
            continue
        ident = str(record.get("measureGuid"))
        label = record.get("name")
        visual = kind == "VisualColumn"
        if visual:
            inner = measure_type["VisualColumn"]
            if not isinstance(inner, dict) or len(inner) != 1 or next(iter(inner)) not in ("Formula", "DataInput"):
                problems.append(f"{where}: column {label!r} VisualColumn must hold one Formula or DataInput")
                continue
            measure_type, kind = inner, next(iter(inner))
        if str((record.get("columnMeta") or {}).get("id")) != ident:
            problems.append(f"{where}: column {label!r} columnMeta.id differs from its measureGuid")
        if ident not in managed:
            problems.append(f"{where}: column {label!r} ({kind}) is not in manage_measures")
        rule = (measures.get(ident) or {}).get("row")
        if kind == "Forecast" and rule is None:
            problems.append(f"{where}: forecast {label!r} has no aggregation_config entry")
        if kind == "Formula":
            formula = str(measure_type["Formula"].get("formula", ""))
            missing = sorted({ref for ref in formula_references(formula) if ref not in all_ids})
            if missing:
                problems.append(f"{where}: formula {label!r} refers to M_{missing[0]}, which is not a column")
            problems += [f"{where}: formula {label!r} {p}" for p in self_reference_problems(formula, ident)]
            formulas[ident] = formula
            # register() writes Formula on both axes; `format` aggregation may set Sum etc. instead. A column shown
            # once per row (VisualColumn) has no column total, so only its row axis is checked.
            for axis in (("row",) if visual else ("row", "column")):
                found = (measures.get(ident) or {}).get(axis)
                if found != "Formula" and found not in TOTAL_METHODS:
                    problems.append(f"{where}: formula {label!r} has {axis} aggregation {found!r}, expected "
                                    f"'Formula' or one of {list(TOTAL_METHODS)}")
            problems += [f"{where}: formula {label!r}: {p}" for p in equality_problems(formula)]
        elif kind == "DataInput":
            body = measure_type["DataInput"] if isinstance(measure_type["DataInput"], dict) else {}
            allow = body.get("allow_input")
            texts = [("on-change formula", body.get("on_change_formula") or "")]
            if isinstance(allow, dict):
                if set(allow) != {"BasedOnFormula"} or not isinstance(allow["BasedOnFormula"], str):
                    problems.append(f"{where}: input {label!r} allow_input {allow!r} is not a BasedOnFormula")
                else:
                    texts.append(("editable-when formula", allow["BasedOnFormula"]))
            for what, text in texts:
                if not isinstance(text, str):
                    problems.append(f"{where}: input {label!r} {what} is not text")
                    continue
                missing = sorted({ref for ref in formula_references(text) if ref not in all_ids or ref == ident})
                if missing:
                    problems.append(f"{where}: input {label!r} {what} refers to M_{missing[0]}, which is not "
                                    "another column")
                problems += [f"{where}: input {label!r} {what}: {p}" for p in equality_problems(text)]
            number = ((measure_type["DataInput"].get("column_type") or {}).get("Number")) or {}
            bounds = [(number.get(k) or {}).get("Static") for k in ("min_value", "default_value", "max_value")]
            known = [b for b in bounds if b is not None]
            if known != sorted(known):
                problems.append(f"{where}: input {label!r} needs min <= default <= max, got {bounds}")
            value = value_type(record)
            if value != "Number":  # no totals entry for other kinds; only the kinds this skill writes are shaped
                if value in NON_NUMBER_TYPES:
                    problems += [f"{where}: input {label!r} {p}" for p in non_number_problems(record, value)]
                continue
            if rule is None:
                problems.append(f"{where}: input {label!r} has no aggregation_config entry")
            elif rule not in TOTAL_METHODS or (measures.get(ident) or {}).get("column") not in TOTAL_METHODS:
                problems.append(f"{where}: input {label!r} has aggregation {measures.get(ident)!r}; expected "
                                f"one of {list(TOTAL_METHODS)} on row and on column")
    problems += cycle_problems(formulas, {str(r.get("measureGuid")): r.get("name") for r in records}, where)
    return problems


def _same_period(formula: str) -> set[str]:
    """Column ids a formula reads in the same period (not as `.RELATIVE(-n)`)."""
    return {ident for ident, end in _references(formula) if not SELF_PREVIOUS.match(formula, end)}


def cycle_problems(formulas: dict[str, str], labels: dict[str, Any], where: str) -> list[str]:
    """Formula columns that read each other in the same period (a loop). Reading another column's
    previous period (`.RELATIVE(-n)`), as an opening balance reads the closing balance, is no loop."""
    edges = {ident: {r for r in _same_period(text) if r in formulas and r != ident} for ident, text in formulas.items()}
    problems, done, stack = [], set(), []

    def visit(node: str) -> None:
        if node in stack:
            loop = stack[stack.index(node):]
            names = " -> ".join(repr(labels.get(n, n)) for n in loop + [node])
            problems.append(f"{where}: formulas read each other in the same period ({names}); one of them must "
                            "read the other's previous period, [Name].RELATIVE(-1)")
            return
        if node in done:
            return
        stack.append(node)
        for nxt in sorted(edges.get(node, ())):
            visit(nxt)
        stack.pop()
        done.add(node)

    for ident in sorted(edges):
        visit(ident)
    return problems


# ---------------------------------------------------------------- formula text of existing columns

def formula_slots(record: dict) -> list[tuple[str, dict, str]]:
    """(what, container, key) of every formula text a column record holds: a formula column's formula,
    an input's editable-when and on-change formulas, a Forecast's open/closed-period and edit formulas
    (also inside a VisualColumn)."""
    measure_type = (record.get("columnMeta") or {}).get("measure_type") or {}
    if isinstance(measure_type.get("VisualColumn"), dict):
        measure_type = measure_type["VisualColumn"]
    slots: list[tuple[str, dict, str]] = []

    def add(what: str, container: Any, key: str) -> None:
        if isinstance(container, dict) and isinstance(container.get(key), str) and container[key].strip():
            slots.append((what, container, key))
    add("formula", measure_type.get("Formula"), "formula")
    body = measure_type.get("DataInput")
    if isinstance(body, dict):
        add("editable-when formula", body.get("allow_input"), "BasedOnFormula")
        add("on-change formula", body, "on_change_formula")
    forecast = measure_type.get("Forecast")
    if isinstance(forecast, dict):
        open_method = ((forecast.get("open_period_config") or {}).get("method") or {})
        add("open-period formula", open_method.get("DataInput") if isinstance(open_method, dict) else None, "Formula")
        add("closed-period formula", (forecast.get("closed_period_config") or {}).get("method"), "Formula")
        edit = forecast.get("edit_config")
        if isinstance(edit, dict):
            add("editable-when formula", edit.get("allow_input"), "BasedOnFormula")
            add("on-change formula", edit, "on_change_formula")
    return slots


def formula_texts(records: list[dict]) -> list[str]:
    return [container[key] for r in records for _, container, key in formula_slots(r)]


def repair_records(records: list[dict]) -> list[dict]:
    """Rewrite, in place, every comparing `=` as `==` in the formula texts of the records; `var x = ...`
    declarations, `==`, `!=`, `<=`, `>=`, quoted text, `[labels]` and comments are kept. Returns one
    change per rewritten text: {column, id, what, before, after, offsets}."""
    changes = []
    for record in records:
        for what, container, key in formula_slots(record):
            before = container[key]
            problems = equality_problems(before)
            if not problems:
                continue
            after = repair_equality(before)
            if equality_problems(after):  # pragma: no cover  (repair_equality rewrites every flagged '=')
                continue
            container[key] = after
            offsets = [int(re.search(r"offset (\d+)", p).group(1)) for p in problems]
            changes.append({"column": record.get("name"), "id": str(record.get("measureGuid")), "what": what,
                            "before": before, "after": after, "offsets": offsets})
    return changes
