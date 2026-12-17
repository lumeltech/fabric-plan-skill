#!/usr/bin/env python3
"""Add default-styled charts, tables and text boxes to an Intelligence sheet of a Fabric Plan definition.

The agent decides the chart type, the fields and the sheet. This script supplies
everything else: the chart's saved visual state (from bundled assets captured from
UI-made charts), the pivot assignments, the parts and the sheet registration.

    plan_chart.py find --workspace-name <name> [--plan-name <name>]
    plan_chart.py create --workspace <id> --name <name> [--definition definition.json]
    plan_chart.py getdef --workspace <id> --plan <id> --out getdef.json
    plan_chart.py types [--family pie]
    plan_chart.py fields --definition getdef.json --out fields.json [--search sales]
    plan_chart.py add --definition getdef.json --fields fields.json --spec charts.json --out body.json
    plan_chart.py visuals --definition getdef.json [--sheet Overview]
    plan_chart.py edit --definition getdef.json --spec edit.json [--fields fields.json] --out body.json
    plan_chart.py filters --definition getdef.json [--sheet Overview] [--out body.json]
    plan_chart.py update --workspace <id> --plan <id> --body body.json
    plan_chart.py rename --workspace <id> --plan <id> [--name <new name>] [--description <text>]
    plan_chart.py delete --workspace <id> --plan <id>

`edit` moves, resizes, places, retypes or retitles visuals already on an Intelligence
sheet (and can add charts in the same body); it changes only the named visuals'
properties.json (an embedded Planning grid's box lives in the sheet's sheet.json).
`add` also embeds a filled Planning grid ({"type": "PLANNING_GRID", "sheet": <Planning
sheet>, "region": [...]}; see plan_embed.py), a tab Page Navigator ({"type": "PAGE_NAVIGATOR", "region": [...]})
and a decomposition tree ({"type": "DECOMPOSITION_TREE", "levels": [...], "measure": {...}}; see plan_navtree.py),
and takes "newSheet" instead of "sheet". Deleting a visual is refused: Update Definition keeps a visual that is
left out (checked live, November 2026); it is deleted in the Plan editor.

`find` lists workspaces (and that workspace's Plans) read-only and prints the ids whose display
name matches, exactly or else ignoring case; the token stays in memory.
`getdef` sends Get Definition exactly once, waits for the operation (honouring
Retry-After), fetches its /result and saves it; it never sends a second request.
`update` sends Update Definition exactly once and waits for its operation the same way.
`--definition` is the Get Definition result ({"definition": {"parts": [...]}}).
`fields` lists the bound model's columns and measures with one read-only DAX query
each (INFO.VIEW.COLUMNS / INFO.VIEW.MEASURES through Power BI executeQueries), and
marks date columns with their grain from one COLUMNSTATISTICS() query.
`--out` of `add` is the Update Definition body: every part Get Definition returned,
unchanged, plus the new visual parts and the updated definition.json. Standard library
only; `getdef` and `fields` get their tokens from `az account get-access-token`.
"""

from __future__ import annotations

import argparse
import base64
import copy
import datetime
import difflib
import html
import json
import math
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import plan_text  # noqa: E402  (text boxes: titles, callouts, footers)
import plan_embed  # noqa: E402  (Planning grids embedded on an Intelligence sheet)
import plan_navtree  # noqa: E402  (Page Navigators and decomposition trees)

ASSETS = Path(__file__).resolve().parent.parent / "assets" / "charts"
SEP = "_!!!_"
DELETE = {"$delete": True}
PROPERTIES_SCHEMA = (
    "https://developer.microsoft.com/json-schemas/fabric/item/plan/definition/Planning/Properties/1.0.0/schema.json"
)
WRITEBACK_SCHEMA = (
    "https://developer.microsoft.com/json-schemas/fabric/item/plan/definition/Planning/Writeback/1.0.0/schema.json"
)
CHART_VISUAL_TYPE = 50
REGISTRATION_TYPE = "ANALYTICS_PLUS"
AGGREGATIONS = {"sum": "Sum", "average": "Average", "min": "Min", "max": "Max", "count": "Count"}
GROUPING_KINDS = {"category", "group"}
DEFAULT_SIZE = {"width": 0.49, "height": 0.47}
GAP = 0.005
MIN_HEIGHT = 0.15
GRID = 12  # regions are [c1, r1, c2, r2] on a 12x12 grid, like powerbi-report-cli
SHAPE_VISUAL_TYPE = 201  # backdrops and frames; charts may sit on top of them
TABLE_TYPE = "TABLE"  # a flat table: its own visual (registered as TABLE, visualType 15), not a chart type
TABLE_VISUAL_TYPE = 15
# The table engine fills in its own styling and field ids on load (checked live: a table with only these
# fields renders the same as one saved by the UI). It has no column bucket; that is a Matrix.
SLICER_TYPE = "SLICER"  # a Super Filter: its own visual (registered SUPER_FILTER, visualType 60), not a chart type
SLICER_VISUAL_TYPE = 60
SLICER_REGISTRATION = "SUPER_FILTER"
SLICER_STYLES = {"dropdown": "dropdown", "list": "checkbox", "radio": "radio", "tile": "tile"}  # facetViewType
SLICER_KEYS = {"type", "table", "column", "dataType", "style", "multiSelect", "title", "region", "position", "size", "visualState", "mode", "fields"}
SLICER_STATE_SECTIONS = {
    "facetSettings", "categoryStyles", "dateSettings", "toolbarSettings", "sortSettings", "rankSettings",
    "numberFormatting", "categoryCustomizeSettings", "playAxisSettings", "measureFilterSettings",
    "displaySettings", "presetSettings", "hierarchySettings", "varianceSettings", "cfSettings",
    "filterHiddenSettings", "facetTextArea", "alphaNumericFilter", "interactionStateSettings",
    "localizeKeywords", "measureFilter", "minModeSettings",
}
SLICER_SELECTION_KEYS = {"selectedPreset", "selectedDatePreset", "periodFilter", "multiDateRangeFilter",
                         "savedFilters", "categorySelectAllState", "isRegistered", "fabricTheme"}
SLICER_CATEGORY_FIELDS = {
    **dict.fromkeys(("categoryFacetViewType", "categoryBackgroundColor", "categoryTextColor", "categoryIcon",
                     "categoryIconType", "headerTextColor", "headerBackgroundColor", "categoryTileColor",
                     "tagBackgroundColor", "tagFontColor", "tagFontSize"), str),
    **dict.fromkeys(("categorySingleSelect", "categoryBold", "categoryItalic", "categoryUnderline", "headerBold",
                     "headerItalic", "headerUnderline", "autoHeightResize", "enableSelectAll", "hideCategory",
                     "defaultSelection", "defaultSelectionIcon", "displayList", "displayButtonList",
                     "defaultSelectionButton"), bool),
    **dict.fromkeys(("categoryFontSize", "headerFontSize", "resizeHeight", "rowsPerPage", "charCount", "stepCount"), (int, float)),
}
SLICER_COMPARISON_FIELDS = {"compareMeasure1": str, "compareMeasure2": str, "compareType": str, "compareNumber": (int, float)}
SLICER_PRESET_FIELDS = {
    **dict.fromkeys(("id", "type", "key", "label", "icon", "iconColor", "layout", "category", "measure",
                     "range", "period", "priorToPeriod"), str),
    **dict.fromkeys(("isDefault", "isHidden"), bool),
    **dict.fromkeys(("value", "measureValOne", "measureValTwo", "priorToValue"), (str, int, float)),
    "cfPresetRules": [(str, int)], "compare": SLICER_COMPARISON_FIELDS,
}
SLICER_CONDITION_FIELDS = {
    **dict.fromkeys(("id", "source", "operator", "conditionType", "measureValue1", "measureValue2",
                     "formulaOperator", "formulaConditionType", "formulaConditionType2"), str),
    "value1": (str, int, float), "value2": (str, int, float), "rows": [str],
}
SLICER_CLASSIFICATION_FIELDS = {
    "id": str, "cfFrom": (int, float, type(None)), "cfTo": (int, float, type(None)),
    "cfIcon": str, "cfDisplayColor": str, "cfRangeValue": (int, float),
}
SLICER_RULE_FIELDS = {
    **dict.fromkeys(("id", "cfTitle", "cfApplyTo", "cfRuleFor", "cfFormatBy", "cfImpactsOn", "cfBasedOn",
                     "cfColorScaleType", "cfColorScheme", "cfMinColor", "cfMaxColor", "cfMiddleColor",
                     "classificationType", "fontColor", "bgColor", "iconName", "iconColor", "logicalOperator",
                     "cfDisplay", "classificationRatingIconColor"), str),
    **dict.fromkeys(("isEnabled", "isResetDisabled", "isSaveDisabled", "isReverseColor", "isAutoFontColor",
                     "isBold", "isUnderline", "isItalic", "isIconEnabled", "displayOnlyIcon", "customRatingRange"), bool),
    "cfNoOfBands": (int, float), "classificationRatingRange": (int, float), "colors": [str],
    "classificationRanges": [SLICER_CLASSIFICATION_FIELDS], "cfConditions": [SLICER_CONDITION_FIELDS],
    "measureFilter": {"mesMin": (int, float), "mesMax": (int, float)},
}
SLICER_FACET_VIEWS = {"checkbox", "radio", "list", "toggle", "dropdown", "tile", "textArea",
                     "pagination", "button", "textSlicer"}
SLICER_PRESET_TYPES = {"measure", "rank", "comparison", "separator", "logo", "alert", "date", "filter"}
SLICER_MODES = {"FACET", "HIERARCHY", "TREEMAP", "PLAYAXIS", "DATE", "DATE_FACET",
                "DATE_HIERARCHY", "DATE_TREEMAP", "MEASURE", "MEASURE_TREEMAP"}
SLICER_NUMERIC_TYPES = {"int64", "integer", "decimal", "double", "number", "currency"}
SLICER_SPEC = {"requiresCategory": False, "buckets": [
    {"fieldId": "category", "type": "category"}, {"fieldId": "measure", "type": "measure"}]}
SLICER_NATIVE_LIMITS = {
    "visualState.toolbarSettings.titleFontSize": (5, 20),
    "visualState.presetSettings.presetsFontSize": (5, 15),
    "visualState.toolbarSettings.massFilterPopupHeight": (200, 700),
    "visualState.toolbarSettings.massFilterPopupWidth": (300, 1200),
    "visualState.toolbarSettings.massFilterXPosition": (0, 1000),
    "visualState.toolbarSettings.massFilterYPosition": (0, 500),
}
TABLE_SPEC = {"uiName": "Table", "family": "Table", "requiresCategory": False,
              "buckets": [{"fieldId": "rows", "type": "category"}, {"fieldId": "ameasure", "type": "measure"}]}
APPEARANCE_KEY = "hiddenProperties" + SEP + "appearance"
ANALYTICS_KEY = "hiddenProperties" + SEP + "analytics"
TITLE_KEY = "hiddenProperties" + SEP + "chartCustomTitle"
KPI_KEY = "hiddenProperties" + SEP + "kpiControls"
PLAN_COLOR = "#7F7F7F"  # Plan (PL) series; AC stays blue, PY orange
CANVAS_PX = (1920, 1080)  # reference canvas for card container pixels; the card re-lays out on load
CARD_INSET = 25
# Index 0 is AC's blue; AC1 gets the orange the UI gave the second Actual in a captured Column + line.
SERIES_PALETTE = ["#1F77B4", "#FF7F0E", "#2CA02C", "#D62728", "#9467BD", "#8C564B", "#E377C2", "#7F7F7F",
                  "#BCBD22", "#17BECF"]
NUMERIC_OR_DATE = {"int64", "integer", "decimal", "double", "number", "currency", "datetime", "date"}

# ---- model fields (read-only)
PBI_API = "https://api.powerbi.com/v1.0/myorg"
PBI_RESOURCE = "https://analysis.windows.net/powerbi/api"
SKILL_HEADER = {"x-ms-fabric-skill": "plan-cli"}
# INFO.VIEW data type -> the dataType the chart saves in pivotAssignments (from UI-made charts).
UI_DATA_TYPES = {"text": "String", "integer": "Int64", "currency": "Decimal", "decimal": "Decimal",
                 "double": "Double", "date": "DateTime", "datetime": "DateTime", "boolean": "Boolean",
                 "variant": "Double", "number": "Double", "true/false": "Boolean", "whole number": "Int64",
                 "decimal number": "Double", "fixed decimal number": "Decimal", "date/time": "DateTime"}
SUMMARIZE_TO_AGGREGATION = {"sum": "sum", "average": "average", "min": "min", "max": "max", "count": "count"}
AUTO_DATE_TABLE_PREFIXES = ("LocalDateTable_", "DateTableTemplate_")
COLUMNS_QUERY = ('EVALUATE SELECTCOLUMNS(FILTER(INFO.VIEW.COLUMNS(), [Type] <> "RowNumber"), '
                 '"table", [Table], "name", [Name], "dataType", [DataType], "summarizeBy", [SummarizeBy], '
                 '"formatString", [FormatString], "hidden", [IsHidden])')
DATE_STATS_QUERY = 'EVALUATE FILTER(COLUMNSTATISTICS(), {where})'  # read-only: count, min, max per column
RELATIONSHIPS_QUERY = ('EVALUATE SELECTCOLUMNS(INFO.VIEW.RELATIONSHIPS(), "from", [FromTable], '
                       '"fromColumn", [FromColumn], "fromCardinality", [FromCardinality], "to", [ToTable], '
                       '"toColumn", [ToColumn], "toCardinality", [ToCardinality], "active", [IsActive], '
                       '"crossFilter", [CrossFilteringBehavior])')
MEASURES_QUERY = ('EVALUATE SELECTCOLUMNS(INFO.VIEW.MEASURES(), "table", [Table], "name", [Name], '
                  '"dataType", [DataType], "formatString", [FormatString], "hidden", [IsHidden])')


# ---- Get Definition (one request, then the operation)
FABRIC_API = "https://api.fabric.microsoft.com"  # fixed: the token is never sent anywhere else
FABRIC_RESOURCE = "https://api.fabric.microsoft.com"
GUID = re.compile(r"^[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$")
OPERATION_LOCATION = re.compile(r"^https://api\.fabric\.microsoft\.com/v1/operations/([0-9a-fA-F-]{36})/?$")
POLL_DEFAULT = 5
POLL_MAX = 60
POLL_TIMEOUT = 600
THROTTLE_RETRIES = 3


class ChartSpecError(ValueError):
    """The chart request or the definition cannot be used safely."""


class OperationRunning(ChartSpecError):
    """An operation was still running when the script stopped waiting (exit 3)."""

    def __init__(self, operation_id: str, command: str = "getdef", what: str = "Get Definition"):
        target = {"getdef": " --plan <id> --out getdef.json", "update": " --plan <id> --body body.json",
                  "create": " --name <name>"}.get(command, "")
        super().__init__(f"{what} is still running (operation {operation_id}). Do not send another "
                         f"{what}; resume waiting with: {command} --workspace <id>{target} "
                         f"--operation {operation_id}")
        self.operation_id = operation_id


class FabricNetworkError(ChartSpecError):
    """The request never got an HTTP response (DNS, connection or timeout)."""


# ---------------------------------------------------------------- assets

def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def load_assets(assets_dir: Path = ASSETS) -> tuple[dict, dict]:
    """Merge the split asset files (each kept under the 20 KB read limit)."""
    base: dict = {"visualProperties": {}, "visualState": {}}
    parts = sorted(assets_dir.glob("chart-base-*.json"))
    if not parts:
        raise ChartSpecError(f"no chart-base-*.json in {assets_dir}")
    for path in parts:
        part = _read(path)
        base["visualProperties"].update(part.get("visualProperties", {}))
        overlap = set(base["visualState"]) & set(part["visualState"])
        if overlap:
            raise ChartSpecError(f"{path.name} repeats state groups {sorted(overlap)}")
        base["visualState"].update(part["visualState"])
    types = _read(assets_dir / "chart-types.json")
    profiles = _read(assets_dir / "chart-buckets.json")["profiles"]
    for name, entry in types["types"].items():
        if entry["buckets"] not in profiles:
            raise ChartSpecError(f"{name}: unknown bucket profile {entry['buckets']!r}")
        entry["buckets"] = profiles[entry["buckets"]]
    # The editor saves a decomposition tree as its own TREE visual (visualType 25), not an ANALYTICS_PLUS chart;
    # plan_navtree.py builds it, so it is not a chart type here (no retype into or out of it).
    types["types"].pop(plan_navtree.TREE_TYPE, None)
    return base, types


def apply_patch(target: Any, patch: dict) -> Any:
    out = copy.deepcopy(target)
    for key, value in patch.items():
        if value == DELETE:
            out.pop(key, None)
        elif isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = apply_patch(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def _replace(value: Any, old: str, new: str) -> Any:
    if isinstance(value, dict):
        return {k: _replace(v, old, new) for k, v in value.items()}
    if isinstance(value, list):
        return [_replace(v, old, new) for v in value]
    return new if value == old else value


def _recolor(value: Any, old: str, new: str) -> Any:
    if isinstance(value, dict):
        return {k: _recolor(v, old, new) for k, v in value.items()}
    if isinstance(value, list):
        return [_recolor(v, old, new) for v in value]
    return new if isinstance(value, str) and value.upper() == old.upper() else value


def add_series_styles(groups: dict, extra_actuals: int) -> None:
    """Give the 2nd, 3rd... Actual measure (roles AC1, AC2...) a style, as the UI does.

    Series colours are keyed by role. The base holds AC and PY only; without an AC1 entry a second
    Actual is drawn with no fill (Column + area showed no area)."""
    if extra_actuals <= 0:
        return
    styles = groups.get(APPEARANCE_KEY, {}).get("charts", {}).get("measuresStyle", {})
    template = styles.get("PY")
    if not isinstance(template, dict):
        return
    for i in range(1, extra_actuals + 1):
        role = f"AC{i}"
        if role not in styles:
            styles[role] = _recolor(template, template.get("fillColor", ""), SERIES_PALETTE[i % len(SERIES_PALETTE)])


def clean_defaults(groups: dict) -> None:
    """Switch off overlays the captured base carries but nobody asked for.

    The base was saved with an average reference line ("Avg") and line markers that show the minimum and
    maximum (marker display "limited", red/green). Saved-chart evidence: an inherited average line is
    switched off by saving enabled false and keeping the entry; line charts carry no markers by default.
    The base also has no style for the Plan role (PL), so a Plan line got a legend entry and no stroke:
    give PL the PY style in its own colour, as a confirmed fix did for a missing comparison stroke."""
    for line in groups.get(ANALYTICS_KEY, {}).get("referenceLine", []) or []:
        if isinstance(line, dict) and line.get("id") == "default-average-line":
            line["enabled"] = False
    charts = groups.get(APPEARANCE_KEY, {}).get("charts", {})
    marker = charts.get("lineArea", {}).get("marker")
    if isinstance(marker, dict):
        marker["enabled"] = False
    styles = charts.get("measuresStyle", {})
    for style in styles.values():
        role_marker = style.get("lineArea", {}).get("marker") if isinstance(style, dict) else None
        if isinstance(role_marker, dict):
            role_marker["enabled"] = False
    template = styles.get("PY")
    if "PL" not in styles and isinstance(template, dict):
        styles["PL"] = _recolor(template, template.get("fillColor", ""), PLAN_COLOR)


def set_title(groups: dict, title: str, subtitle: str | None = None) -> None:
    """Show the chart's own title (and subtitle) instead of the generated "<measures> by <axis>".

    The base saves an empty customTitle with isTitleEdited false, so the chart writes its own. The
    edited-title keys follow a builder whose cards and column charts rendered their titles."""
    lines = [f'<p style="font-family:Arial;font-size:13px;color:#36546A"><strong>{html.escape(title)}</strong></p>']
    if subtitle:
        lines.append(f'<p style="font-family:Arial;font-size:11px;color:#6B7B88"><em>{html.escape(subtitle)}</em></p>')
    groups[TITLE_KEY] = {**groups.get(TITLE_KEY, {}), "showTitle": True, "editTitle": False, "customTitle": title,
                         "formattedTitle": "".join(lines), "height": 21 if not subtitle else 38,
                         "isTitleEdited": True, "isTitleFormatEdited": True, "isDefaultPreset": False,
                         "isTitleModified": True}


def card_layout(groups: dict, size: dict, canvas_px: tuple = CANVAS_PX) -> None:
    """Lay out a one-measure card as a short title over a large value, with no generated variance line.

    The base card has no layout (gridLayout null), so it lays itself out sparsely. These keys follow a
    card builder whose single-measure cards rendered as expected; containers are the card size minus
    25px. A card with a comparison (PL) is left alone: its comparison mention is not captured yet."""
    width = max(60, round(size["width"] * canvas_px[0]) - CARD_INSET)
    height = max(40, round(size["height"] * canvas_px[1]) - CARD_INSET)

    def mention(token: str) -> str:
        value = html.escape(json.dumps({"name": f"[${token}]", "id": f"[${token}]", "label": f"[${token}]"}),
                            quote=True)
        return f'<span class="mention" data-id="{token.upper()}" data-value="{value}">[${token}]</span>'

    content = (f'<p><span style="font-family:Arial;font-size:14px">{mention("Title")}</span></p>'
               f'<p><b><span style="font-family:Arial;font-size:28px">{mention("Value")}</span></b></p>')
    groups[KPI_KEY] = apply_patch(groups.get(KPI_KEY, {}), {
        "layout": 1, "previousLayout": 1, "preset": 0, "kpiFitMode": "Content", "isLayoutEdited": True,
        "isResponsiveTrellis": True,
        "title": {"enabled": True, "style": {"fontSize": 14, "fontWeight": "bold", "color": "#333333"}},
        "total": {"enabled": True, "showBlankAsLabel": True, "showCategoryLabel": True,
                  "value": {"measure": None, "type": "total", "isDefaultType": True},
                  "style": {"fontSize": 28, "fontWeight": "bold", "color": "#333333"}},
        "variance": {"showVariance": False},
        "gridLayout": [{"id": "staticId_TopBottom", "type": "text", "name": "Value", "padding": 0, "groupIds": [],
                        "isHidden": False, "format": None, "measureKey": "AC", "staticText": content, "dataType": 4,
                        "position": {"x": 0, "y": 0}, "dimension": {"width": width, "height": height},
                        "initialHeight": max(30, height - 20),
                        "percentageDimension": {"width": 100, "height": 100},
                        "percentagePosition": {"x": 0, "y": 0},
                        "layoutStyle": {"alignment": "center", "bgColor": None, "justifyContent": "center"}}],
        "gridContainer": {"width": width, "height": height},
        "coreContainer": {"width": width, "height": height + 26},
        "isSimplePreset": True, "isAutoLayout": True, "isDefaultPreset": True, "isDefaultLayout": True,
        "responsiveFontSize": True,
    })


def build_visual_state(chart_type: str, first_measure_key: str, base: dict, types: dict,
                       actual_count: int = 1, *, title: str | None = None, subtitle: str | None = None,
                       size: dict | None = None, roles: tuple = (), canvas_px: tuple = CANVAS_PX) -> dict[str, str]:
    # The base is a column chart; a different chartType makes the chart switch type on load and apply that
    # type's own defaults, the same as picking it in the UI. statePatch is only for types that need more.
    groups = apply_patch(base["visualState"], types["types"][chart_type].get("statePatch", {}))
    groups = _replace(groups, types["measureKeyPlaceholder"], first_measure_key)
    add_series_styles(groups, actual_count - 1)
    clean_defaults(groups)
    if title:
        set_title(groups, title, subtitle)
    if chart_type == "CARD" and size and set(roles) == {"AC"}:
        card_layout(groups, size, canvas_px)
    state: dict[str, str] = {"chartType": chart_type}
    for key, value in groups.items():
        if isinstance(value, dict) and list(value) == ["raw"]:
            state[key] = value["raw"]
        else:
            state[key] = json.dumps(value, separators=(",", ":"), ensure_ascii=False)
    return state


# ---------------------------------------------------------------- model fields

def model_reference(envelope: dict) -> dict:
    """The semantic model bound to the Plan, from definition.json."""
    definition = _decode(next(p for p in _parts(envelope) if p["path"] == "definition.json"))
    ref = definition.get("semanticModelReference")
    if not isinstance(ref, dict) or not ref.get("semanticModelId") or not ref.get("semanticModelWorkspaceId"):
        raise ChartSpecError("the Plan has no semantic model bound; connect one before adding charts")
    return {"id": ref["semanticModelId"], "name": ref.get("semanticModelName", ""),
            "workspaceId": ref["semanticModelWorkspaceId"], "workspaceName": ref.get("semanticModelWorkspaceName", "")}


def _az_output(arguments: list[str]) -> str:
    if sys.platform == "win32":
        executable = shutil.which("az")
        if not executable:
            raise FileNotFoundError("Azure CLI executable 'az' was not found on PATH")
        if Path(executable).suffix.lower() in (".bat", ".cmd"):
            return subprocess.check_output(
                subprocess.list2cmdline([executable, *arguments]), text=True, shell=True
            )
        command = [executable, *arguments]
    else:
        command = ["az", *arguments]
    return subprocess.check_output(command, text=True)


def _az_token() -> str:
    try:
        return _az_output(["account", "get-access-token", "--resource", PBI_RESOURCE,
                           "--query", "accessToken", "-o", "tsv"]).strip()
    except FileNotFoundError as exc:
        raise ChartSpecError(f"Azure CLI executable was not found ({exc}); install Azure CLI and ensure it is on PATH") from None
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ChartSpecError(f"could not get a Power BI token from az ({exc}); ask the user to sign in to the Azure CLI") from None


def _execute_query(model: dict, query: str, token: str) -> list[dict]:
    url = f"{PBI_API}/groups/{model['workspaceId']}/datasets/{model['id']}/executeQueries"
    body = json.dumps({"queries": [{"query": query}], "serializerSettings": {"includeNulls": True}}).encode()
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json", **SKILL_HEADER})
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=120) as resp:
            payload = json.loads(resp.read().decode("utf-8-sig"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        hint = (" The caller needs Read and Build permission on the model, and the tenant setting "
                "'Dataset Execute Queries REST API' must be enabled." if exc.code in (401, 403) else "")
        raise ChartSpecError(f"model query failed with HTTP {exc.code}.{hint} {detail}") from None
    except urllib.error.URLError as exc:
        raise ChartSpecError(f"model query failed before a response ({exc.reason}); check the network") from None
    except json.JSONDecodeError:
        raise ChartSpecError("model query returned a body that is not JSON") from None
    if not isinstance(payload, dict):
        raise ChartSpecError("model query returned an invalid response")
    if payload.get("error"):
        raise ChartSpecError(f"model query returned an incomplete response: {json.dumps(payload['error'])[:300]}")
    results = payload.get("results")
    if not isinstance(results, list) or len(results) != 1 or not isinstance(results[0], dict):
        raise ChartSpecError("model query returned an invalid number of result sets")
    first = results[0]
    if first.get("error"):
        raise ChartSpecError(f"model query was refused: {json.dumps(first['error'])[:300]}")
    tables = first.get("tables")
    if not isinstance(tables, list) or len(tables) != 1:
        raise ChartSpecError("model query returned no table")
    table = tables[0]
    if not isinstance(table, dict):
        raise ChartSpecError("model query returned an invalid table")
    if table.get("error"):
        raise ChartSpecError(f"model query returned an incomplete table: {json.dumps(table['error'])[:300]}")
    rows = table.get("rows", [])
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ChartSpecError("model query returned invalid rows")
    return [{k.strip("[]"): v for k, v in row.items()} for row in rows]


def read_fields(model: dict, query=None, token: str | None = None) -> dict:
    """List the model's columns and measures (hidden ones flagged); auto date tables are left out."""
    query = query or _execute_query
    token = token if token is not None else _az_token()
    fields = []
    for kind, q in (("column", COLUMNS_QUERY), ("measure", MEASURES_QUERY)):
        for row in query(model, q, token):
            table = row.get("table") or ""
            if table.startswith(AUTO_DATE_TABLE_PREFIXES):
                continue
            raw_type = str(row.get("dataType") or "")
            field = {"table": table, "name": row.get("name"), "kind": kind,
                     "dataType": UI_DATA_TYPES.get(raw_type.lower(), raw_type or "String"),
                     "formatString": row.get("formatString") or "", "hidden": bool(row.get("hidden"))}
            agg = SUMMARIZE_TO_AGGREGATION.get(str(row.get("summarizeBy") or "").lower())
            if kind == "column" and agg:
                field["defaultAggregation"] = agg
            fields.append(field)
    fields.sort(key=lambda f: (f["table"].lower(), f["kind"], f["name"].lower()))
    catalog = {"model": model, "fields": fields}
    add_date_grain(catalog, query, token)
    add_relationships(catalog, query, token)
    return catalog


def add_relationships(catalog: dict, query, token: str) -> None:
    """Record the model's relationships and which LocalDateTable each date column's hierarchy uses.

    Read-only (INFO.VIEW.RELATIONSHIPS, December 2026). If the model refuses the query, the catalog
    says so and nothing else changes."""
    try:
        rows = query(catalog["model"], RELATIONSHIPS_QUERY, token)
    except ChartSpecError as exc:
        catalog["relationships"] = None
        catalog["relationshipsNote"] = f"relationships could not be read: {exc}"
        return
    relationships, hierarchies = [], {}
    for row in rows:
        if not all(isinstance(row.get(k), str) for k in ("from", "fromColumn", "to", "toColumn")):
            continue
        if row["to"].startswith(AUTO_DATE_TABLE_PREFIXES):
            if row["to"].startswith("LocalDateTable_"):
                hierarchies[f"{row['from']}[{row['fromColumn']}]"] = row["to"]
            continue
        relationships.append({k: row.get(k) for k in ("from", "fromColumn", "fromCardinality", "to", "toColumn",
                                                      "toCardinality", "active", "crossFilter")})
    catalog["relationships"] = relationships
    catalog["dateHierarchies"] = hierarchies


def unrelated_tables(catalog: dict, tables: list[str]) -> list[tuple[str, str]]:
    """Pairs of the given tables with no relationship path between them (either direction).

    Empty when the catalog has no relationship list (not read), so callers only warn on evidence."""
    rels = catalog.get("relationships")
    if not isinstance(rels, list):
        return []
    links: dict[str, set] = {}
    for r in rels:
        if r.get("active") is False:
            continue
        links.setdefault(r["from"], set()).add(r["to"])
        links.setdefault(r["to"], set()).add(r["from"])
    def reach(start):
        seen, todo = {start}, [start]
        while todo:
            for nxt in links.get(todo.pop(), ()):
                if nxt not in seen:
                    seen.add(nxt)
                    todo.append(nxt)
        return seen
    unique = list(dict.fromkeys(tables))
    return [(a, b) for i, a in enumerate(unique) for b in unique[i + 1:] if b not in reach(a)]


def _dax_text(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _as_date(value: Any) -> datetime.datetime | None:
    try:
        return datetime.datetime.fromisoformat(str(value).replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def date_grain(points: int, low: Any, high: Any) -> dict | None:
    """Grain of a date column from its distinct count and range: month, year, finer, time of day, unknown."""
    lo, hi = _as_date(low), _as_date(high)
    if not isinstance(points, int) or points < 1 or lo is None or hi is None:
        return None
    months = (hi.year - lo.year) * 12 + hi.month - lo.month + 1
    midnight = all(d.time() == datetime.time() for d in (lo, hi))
    if lo.date() == hi.date() and points > 1:
        grain = "time of day"  # a time-only column: every value on one date
    elif points > months or not midnight:
        grain = "finer than month"
    elif lo.day == hi.day == 1 and points == months:
        grain = "month"
    elif lo.day == hi.day == 1 and lo.month == hi.month == 1 and points == hi.year - lo.year + 1:
        grain = "year"
    else:
        grain = "unknown"
    return {"grain": grain, "points": points, "from": lo.date().isoformat(), "to": hi.date().isoformat()}


def add_date_grain(catalog: dict, query, token: str) -> None:
    """Mark each date column with its grain, from one read-only COLUMNSTATISTICS() query.

    Only distinct counts and the date range are kept, never other values. A model that refuses the
    query (some DirectQuery models) leaves the columns unmarked and sets catalog["dateGrain"]."""
    dates = [f for f in catalog["fields"] if f["kind"] == "column" and f["dataType"] == "DateTime"]
    if not dates:
        return
    where = " || ".join(f'([Table Name] = {_dax_text(f["table"])} && [Column Name] = {_dax_text(f["name"])})'
                        for f in dates)
    try:
        rows = query(catalog["model"], DATE_STATS_QUERY.format(where=where), token)
    except (ChartSpecError, KeyError, IndexError, TypeError) as exc:
        catalog["dateGrain"] = f"unavailable: {str(exc)[:120]}"
        return
    stats = {(r.get("Table Name"), r.get("Column Name")): r for r in rows}
    for f in dates:
        row = stats.get((f["table"], f["name"]))
        grain = row and date_grain(row.get("Cardinality"), row.get("Min"), row.get("Max"))
        if grain:
            f["dateGrain"] = grain


def _lookup(catalog: dict, table: str, name: str, kind: str, where: str) -> dict:
    """Exact match first, then a single case-insensitive match; otherwise fail with suggestions."""
    fields = catalog["fields"]
    hits = [f for f in fields if f["table"] == table and f["name"] == name]
    if not hits:
        hits = [f for f in fields if f["table"].lower() == table.lower() and f["name"].lower() == name.lower()]
    if len(hits) != 1:
        names = [f"{f['table']}[{f['name']}]" for f in fields]
        near = difflib.get_close_matches(f"{table}[{name}]", names, n=3, cutoff=0.6)
        hint = f"; did you mean {', '.join(near)}?" if near else ""
        raise ChartSpecError(f"{where}: {table}[{name}] is not in model {catalog['model'].get('name', '')!r}{hint}")
    hit = hits[0]
    if hit["kind"] != kind:
        raise ChartSpecError(f"{where}: {table}[{name}] is a model {hit['kind']}, use '{hit['kind']}' not '{kind}'")
    return hit


# Levels of Power BI's automatic date hierarchy (its hidden LocalDateTable_<guid>), with the data
# types the editor saved for them (captured December 2026: Year Int64, Quarter "Qtr n" String).
DATE_LEVELS = {"Year": "Int64", "Quarter": "String", "Month": "String", "Day": "Int64"}
LEVEL_KEYS = {"table", "column", "level", "localTable", "hierarchy"}


def date_level(field: dict, catalog: dict, where: str) -> dict:
    """A level of a date column's automatic hierarchy, resolved to the editor's saved identity."""
    extra = set(field) - LEVEL_KEYS - {"bucket", "label"}
    if extra:
        raise ChartSpecError(f"{where}: a date hierarchy level takes {sorted(LEVEL_KEYS)}; not {sorted(extra)}")
    level, local = field.get("level"), field.get("localTable")
    if level not in DATE_LEVELS:
        raise ChartSpecError(f"{where}: 'level' must be one of {list(DATE_LEVELS)}")
    if not isinstance(local, str) or not local.startswith("LocalDateTable_") or "[" in local:
        raise ChartSpecError(f"{where}: 'localTable' must name the date column's hidden LocalDateTable_<guid>. "
                             "The model's field list does not say which one belongs to which date column: "
                             "read it from a grid where the hierarchy was picked in the editor")
    hit = _lookup(catalog, field.get("table", ""), field.get("column", ""), "column", where)
    if str(hit["dataType"]).lower() not in ("datetime", "date"):
        raise ChartSpecError(f"{where}: {hit['table']}[{hit['name']}] is not a date column, so it has no date hierarchy")
    return {"table": local, "column": level, "dataType": DATE_LEVELS[level], "formatString": None,
            "group": f"{hit['table']}[{hit['name']}]", "groupDataType": "DateTime",
            "hierarchyName": field.get("hierarchy") or hit["name"]}


def local_tables(envelope: dict) -> dict[str, set]:
    """Date column -> the LocalDateTable names its hierarchy levels use anywhere in this Plan."""
    found: dict[str, set] = {}
    for p in _parts(envelope):
        if not p["path"].endswith("properties.json"):
            continue
        for a in (_decode(p).get("properties") or {}).get("pivotAssignments") or []:
            if a.get("columnType") == "Hierarchy Level" and a.get("group") and a.get("tableName"):
                found.setdefault(a["group"], set()).add(a["tableName"])
    return found


def fill_local_tables(spec: Any, envelope: dict, catalog: dict | None = None) -> Any:
    """Copy of the spec where each date level without 'localTable' gets its LocalDateTable: from the model's
    relationships in the field catalog when read, else the one this Plan already uses."""
    known = None
    from_model = (catalog or {}).get("dateHierarchies") or {}

    def walk(o):
        nonlocal known
        if isinstance(o, list):
            return [walk(x) for x in o]
        if not isinstance(o, dict):
            return o
        o = {k: walk(v) for k, v in o.items()}
        if ("level" in o and "localTable" not in o and isinstance(o.get("table"), str)
                and f"{o['table']}[{o.get('column')}]" in from_model):
            o["localTable"] = from_model[f"{o['table']}[{o.get('column')}]"]
        elif "level" in o and "localTable" not in o and isinstance(o.get("table"), str):
            known = local_tables(envelope) if known is None else known
            names = known.get(f"{o['table']}[{o.get('column')}]", set())
            if len(names) == 1:
                o["localTable"] = next(iter(names))
            else:
                raise ChartSpecError(f"{o['table']}[{o.get('column')}] level {o['level']!r}: give 'localTable'. "
                                     + ("This Plan uses more than one for it" if names else
                                        "The model has no date hierarchy for this column, or its relationships "
                                        "could not be read (see the fields catalog note)"))
        return o
    return walk(spec)


def level_keys(field: dict) -> dict:
    """The extra saved keys of a hierarchy-level assignment (empty for an ordinary field)."""
    if "group" not in field:
        return {}
    return {"columnType": "Hierarchy Level", "group": field["group"], "groupDataType": field["groupDataType"],
            "hierarchyName": field["hierarchyName"], "isHierarchyItemInMeasure": False, "formatString": None}


def resolve_fields(chart_type: str, fields: Any, catalog: dict, types: dict) -> tuple[list, list[str]]:
    """Check each requested field against the model and fill dataType, formatString and a default aggregation."""
    if not isinstance(fields, list):
        return fields, []
    buckets = {b["fieldId"]: b for b in types["types"][chart_type]["buckets"]}
    out, notes = [], []
    for i, field in enumerate(fields):
        if isinstance(field, dict) and "level" in field:
            bucket = buckets.get(field.get("bucket"), {})
            if bucket.get("type") not in GROUPING_KINDS:
                raise ChartSpecError(f"{chart_type} field {i + 1}: a date hierarchy level goes in a grouping bucket")
            out.append({"bucket": field.get("bucket"), **date_level(field, catalog, f"{chart_type} field {i + 1}")})
            continue
        if not isinstance(field, dict) or ("column" in field) == ("measure" in field):
            out.append(field)  # build_assignments reports the shape error
            continue
        kind = "column" if "column" in field else "measure"
        hit = _lookup(catalog, field.get("table", ""), field[kind], kind, f"{chart_type} field {i + 1}")
        resolved = {**field, "table": hit["table"], kind: hit["name"], "dataType": hit["dataType"]}
        resolved.setdefault("formatString", hit["formatString"])
        bucket = buckets.get(field.get("bucket"), {})
        if chart_type == TABLE_TYPE and kind == "column" and bucket.get("type") == "measure":
            raise ChartSpecError(f"{chart_type} field {i + 1}: " + "a Table value must be a model measure: an aggregated column (count, sum ...) in a Table leaves it empty "
                                 "(\"No rows to display\", observed November 2026). Use a measure, or show that count in a chart")
        if kind == "column" and bucket.get("type") == "measure" and not field.get("aggregation"):
            if not hit.get("defaultAggregation"):
                raise ChartSpecError(f"{chart_type} field {i + 1}: {hit['table']}[{hit['name']}] has no default "
                                     f"summarization; give 'aggregation' from {sorted(AGGREGATIONS)}")
            resolved["aggregation"] = hit["defaultAggregation"]
        if hit["hidden"]:
            notes.append(f"{hit['table']}[{hit['name']}] is hidden in the model")
        out.append(resolved)
    return out, notes


# ---------------------------------------------------------------- fields

def measure_key(assignment: dict) -> str:
    """Key the chart uses for a measure series: SUM__Table[Col] or the measure id."""
    agg = assignment.get("aggregationType")
    return f"{agg.upper()}__{assignment['id']}" if agg else assignment["id"]


def load_slicer_asset(assets_dir: Path = ASSETS) -> dict:
    return _read(assets_dir / "slicer-base.json")["part"]


def _validate_slicer_value(value: object, definition: object, path: str) -> None:
    if isinstance(definition, dict):
        if not isinstance(value, dict) or set(value) - set(definition):
            raise ChartSpecError(f"{path} contains unsupported native fields")
        for key, child in value.items():
            _validate_slicer_value(child, definition[key], f"{path}.{key}")
    elif isinstance(definition, list):
        if not isinstance(value, list):
            raise ChartSpecError(f"{path} must be a native list")
        for index, child in enumerate(value):
            _validate_slicer_value(child, definition[0], f"{path}[{index}]")
    else:
        types = definition if isinstance(definition, tuple) else (definition,)
        if type(value) not in types or (type(value) in (int, float) and not math.isfinite(value)):
            raise ChartSpecError(f"{path} has an invalid native value type")


def merge_slicer_state(current: dict, patch: dict, properties: dict, allow_mode_change: bool = False) -> dict:
    """Merge evidenced native settings, adding only explicitly requested missing fields."""
    defaults = load_slicer_asset()["properties"]["visualState"]
    defaults["categoryCustomizeSettings"]["commonTileBackgroundColor"] = ""
    defaults["hierarchySettings"]["enableNodeCustomize"] = False
    if not isinstance(current, dict):
        raise ChartSpecError("slicer visualState must be a native settings object")
    if not isinstance(patch, dict) or not patch or set(patch) - SLICER_STATE_SECTIONS:
        raise ChartSpecError("slicer visualState needs supported native configuration sections")
    hidden = patch.get("filterHiddenSettings", {})
    if not isinstance(hidden, dict) or set(hidden) & SLICER_SELECTION_KEYS:
        raise ChartSpecError("slicer visualState cannot save browser selections or runtime state")
    for section in ("measureFilter", "alphaNumericFilter", "facetTextArea"):
        if section in patch and patch[section] != defaults.get(section):
            raise ChartSpecError(f"slicer visualState.{section} cannot save an active selection")

    def merge_native(saved: object, requested: object, evidence: object, path: str) -> object:
        if path in {"visualState.categoryStyles", "visualState.filterHiddenSettings.customCategoryLabels"}:
            if not isinstance(requested, dict) or not isinstance(saved, dict):
                raise ChartSpecError(f"{path} must be a field-keyed native map")
            assigned = {field.get("id") for field in properties.get("pivotAssignments", []) if field.get("bucketId") == "category"}
            result = copy.deepcopy(saved)
            for field_id, values in requested.items():
                if field_id not in assigned:
                    raise ChartSpecError(f"{path}.{field_id} is not an assigned category field")
                if path.endswith("categoryStyles"):
                    _validate_slicer_value(values, SLICER_CATEGORY_FIELDS, f"{path}.{field_id}")
                    if "categoryFacetViewType" in values and values["categoryFacetViewType"] not in SLICER_FACET_VIEWS:
                        raise ChartSpecError(f"{path}.{field_id}.categoryFacetViewType is not a native Facet view")
                    for font_key in ("categoryFontSize", "headerFontSize"):
                        if font_key in values and not 5 <= values[font_key] <= 25:
                            raise ChartSpecError(f"{path}.{field_id}.{font_key} must be between 5 and 25")
                    for integer_key, maximum in (("rowsPerPage", 1000), ("charCount", None), ("stepCount", 20)):
                        if integer_key in values:
                            value = values[integer_key]
                            if type(value) is not int or value < 1 or (maximum is not None and value > maximum):
                                raise ChartSpecError(f"{path}.{field_id}.{integer_key} is outside its native integer range")
                    if "resizeHeight" in values and values["resizeHeight"] < -1:
                        raise ChartSpecError(f"{path}.{field_id}.resizeHeight must be at least -1")
                    if "tagFontSize" in values and not re.fullmatch(r"(?:(?:[89]|1[0-9])(?:\.[0-9]+)?|20(?:\.0+)?)", values["tagFontSize"]):
                        raise ChartSpecError(f"{path}.{field_id}.tagFontSize must be native size text between 8 and 20")
                elif not isinstance(values, dict) or not all(isinstance(key, str) and isinstance(label, str) for key, label in values.items()):
                    raise ChartSpecError(f"{path}.{field_id} must map value IDs to text labels")
                result[field_id] = {**result.get(field_id, {}), **copy.deepcopy(values)}
            return result
        if isinstance(requested, dict):
            if not isinstance(saved, dict) or not isinstance(evidence, dict) or not requested:
                raise ChartSpecError(f"{path} needs a nonempty native settings object")
            result = copy.deepcopy(saved)
            for key, value in requested.items():
                if "holiday" in key.lower():
                    raise ChartSpecError(f"{path}.{key}: holiday styling is not an authored Super Filter setting")
                if key in {"aiState", "$delete", "toBeApplied", "schemaRequest", "__proto__", "constructor", "prototype"}:
                    raise ChartSpecError(f"{path}.{key} is not a native configuration property")
                if key not in evidence:
                    raise ChartSpecError(f"{path}.{key} has no supported native property definition")
                result[key] = merge_native(saved.get(key, evidence[key]), value, evidence[key], f"{path}.{key}")
            return result
        if isinstance(requested, list):
            if not isinstance(evidence, list):
                raise ChartSpecError(f"{path} must retain its native type")
            if path == "visualState.filterHiddenSettings.customPresets":
                _validate_slicer_value(requested, [SLICER_PRESET_FIELDS], path)
                keys = [item.get("key") for item in requested]
                if any(not isinstance(key, str) or not key for key in keys) or len(set(keys)) != len(keys):
                    raise ChartSpecError(f"{path} needs unique nonempty native preset keys")
                if any(item.get("type") not in SLICER_PRESET_TYPES or not isinstance(item.get("label"), str) for item in requested):
                    raise ChartSpecError(f"{path} needs native preset types and labels")
                if any(not {"isDefault", "isHidden"} <= set(item) for item in requested):
                    raise ChartSpecError(f"{path} needs explicit native isDefault and isHidden flags")
            elif path == "visualState.filterHiddenSettings.groupedPresets":
                _validate_slicer_value(requested, [str], path)
            elif path == "visualState.cfSettings.rules":
                _validate_slicer_value(requested, [SLICER_RULE_FIELDS], path)
                identifiers = [item.get("id") for item in requested]
                if any(not isinstance(identifier, str) or not identifier for identifier in identifiers) or len(set(identifiers)) != len(identifiers):
                    raise ChartSpecError(f"{path} needs unique nonempty rule IDs")
                if any(item.get("cfFormatBy") not in {"rules", "colorScheme", "classification"}
                       or not isinstance(item.get("cfTitle"), str) or not item["cfTitle"].strip() for item in requested):
                    raise ChartSpecError(f"{path} needs a native title and cfFormatBy discriminator")
                for item in requested:
                    for bounds in item.get("classificationRanges", []):
                        if not {"cfDisplayColor", "cfIcon"} <= set(bounds):
                            raise ChartSpecError(f"{path} classification ranges require native color and icon fields")
                        lower, upper = bounds.get("cfFrom"), bounds.get("cfTo")
                        if lower is not None and upper is not None and lower > upper:
                            raise ChartSpecError(f"{path} classification range lower bound exceeds its upper bound")
            elif requested:
                raise ChartSpecError(f"{path} entries need supported native item definitions")
        elif type(evidence) in (int, float):
            if type(requested) not in (int, float) or not math.isfinite(requested):
                raise ChartSpecError(f"{path} must be a finite number, not boolean")
        elif type(requested) is not type(evidence):
            raise ChartSpecError(f"{path} must retain its native type")
        if path in SLICER_NATIVE_LIMITS:
            minimum, maximum = SLICER_NATIVE_LIMITS[path]
            if not minimum <= requested <= maximum:
                raise ChartSpecError(f"{path} must be between {minimum} and {maximum}")
        return copy.deepcopy(requested)

    state = copy.deepcopy(current)
    for section, settings in patch.items():
        state[section] = merge_native(state.get(section, {}), settings, defaults[section], f"visualState.{section}")
    sort = state.get("sortSettings", {})
    if "sortAs" in patch.get("sortSettings", {}) and sort.get("sortAs") not in {"ascending", "descending"}:
        raise ChartSpecError("visualState.sortSettings.sortAs must use native ascending or descending")
    facet = state.get("facetSettings", {})
    if "facetViewType" in patch.get("facetSettings", {}) and facet.get("facetViewType") not in SLICER_FACET_VIEWS:
        raise ChartSpecError("visualState.facetSettings.facetViewType must be a native Facet view")
    facet_changed = bool({"facetViewType", "singleSelect"} & set(patch.get("facetSettings", {})))
    if facet_changed and facet.get("facetViewType") == "radio" and not facet.get("singleSelect"):
        raise ChartSpecError("a radio slicer must retain native singleSelect=true")
    hierarchy = state.get("hierarchySettings", {})
    hierarchy_changed = bool({"enableCategoryCustomize", "enableNodeCustomize"} & set(patch.get("hierarchySettings", {})))
    if hierarchy_changed and hierarchy.get("enableCategoryCustomize") and hierarchy.get("enableNodeCustomize"):
        raise ChartSpecError("category and node customization cannot both be enabled")
    mode = slicer_mode({**properties, "visualState": state})
    mode_controls = {
        "facetSettings": ("enableFacetMode",), "hierarchySettings": ("hierarchyViewType",),
        "dateSettings": ("enableDateRange",), "playAxisSettings": ("enablePlayAxis",),
        "measureFilterSettings": ("enableMeasureFilter", "enableAlphaNumericFilter", "enableNumericCategorySlider"),
    }
    changed_mode_flags = any(
        key in patch.get(section, {}) and patch[section][key] != current.get(section, {}).get(key, defaults[section].get(key))
        for section, keys in mode_controls.items() for key in keys)
    if not allow_mode_change and (changed_mode_flags or mode != slicer_mode({**properties, "visualState": current})):
        raise ChartSpecError("native mode flags conflict with the current mode; use explicit mode or slicerMode, not an appearance patch")
    date_fields = set(patch.get("dateSettings", {})) - {"enableDateRange"}
    numeric_fields = set(patch.get("measureFilterSettings", {})) - {
        "enableMeasureFilter", "enableAlphaNumericFilter", "enableNumericCategorySlider"}
    play_fields = set(patch.get("playAxisSettings", {})) - {"enablePlayAxis"}
    if date_fields and not mode.startswith("DATE"):
        raise ChartSpecError("dateSettings appearance requires a date mode")
    if numeric_fields and mode not in {"MEASURE", "MEASURE_TREEMAP"}:
        raise ChartSpecError("numeric appearance requires MEASURE or MEASURE_TREEMAP")
    if play_fields and mode != "PLAYAXIS":
        raise ChartSpecError("playAxisSettings appearance requires PLAYAXIS")
    detail_fields = {"enableDetailView", "sideDetailView", "bottomDetailView"} & set(patch.get("displaySettings", {}))
    if detail_fields and mode in {"DATE", "MEASURE", "MEASURE_TREEMAP"}:
        raise ChartSpecError("measure detail mapping does not apply to DATE or numeric modes")
    toolbar = patch.get("toolbarSettings", {})
    if {"massFilterXPosition", "massFilterYPosition"} & set(toolbar) and state.get("toolbarSettings", {}).get("massFilterCenterAligned", True):
        raise ChartSpecError("bulk copy/paste position requires massFilterCenterAligned=false")
    if "localizeKeywords" in patch and mode.endswith("TREEMAP"):
        raise ChartSpecError("localized keywords do not apply to treemap modes")
    definitions = patch.get("filterHiddenSettings", {}).get("customPresets")
    if mode == "PLAYAXIS" and (definitions or patch.get("presetSettings", {}).get("enablePreset")):
        raise ChartSpecError("PLAYAXIS does not support presets")
    for preset in definitions or []:
        kind = preset["type"]
        if kind == "date" and not mode.startswith("DATE"):
            raise ChartSpecError("date presets require a date mode")
        if kind in {"rank", "measure"} and mode.startswith("DATE"):
            raise ChartSpecError("rank and measure presets do not apply to date modes")
        rule_ids = {rule.get("id") for rule in state.get("cfSettings", {}).get("rules", [])}
        if any(str(identifier) not in rule_ids for identifier in preset.get("cfPresetRules", [])):
            raise ChartSpecError("formatting presets must reference saved conditional-formatting rule IDs")
    grouping = patch.get("filterHiddenSettings", {}).get("groupedPresets")
    if grouping is not None:
        preset_ids = {preset.get("key") for preset in state.get("filterHiddenSettings", {}).get("customPresets", [])}
        if len(set(grouping)) != len(grouping) or any(identifier not in preset_ids for identifier in grouping):
            raise ChartSpecError("groupedPresets must contain unique saved preset keys")
    return state


def slicer_mode(properties: dict) -> str:
    state = properties.get("visualState", {})
    date_enabled = state.get("dateSettings", {}).get("enableDateRange", False)
    if state.get("facetSettings", {}).get("enableFacetMode", False):
        if date_enabled:
            return "DATE_FACET"
        if state.get("playAxisSettings", {}).get("enablePlayAxis", False):
            return "PLAYAXIS"
        return "FACET"
    categories = [field for field in properties.get("pivotAssignments", []) if field.get("bucketId") == "category"]
    if date_enabled and categories and all(str(field.get("dataType", "")).lower() in {"date", "datetime"} for field in categories):
        return "DATE"
    tree_mode = "HIERARCHY"
    if state.get("hierarchySettings", {}).get("hierarchyViewType") == "map":
        tree_mode = "TREEMAP"
    if date_enabled:
        return f"DATE_{tree_mode}"
    if state.get("measureFilterSettings", {}).get("enableMeasureFilter", False):
        return "MEASURE_TREEMAP" if tree_mode == "TREEMAP" else "MEASURE"
    return tree_mode


def configure_slicer_mode(properties: dict, mode: str) -> dict:
    if properties.get("visualType") != SLICER_VISUAL_TYPE:
        raise ChartSpecError("slicerMode requires an existing Super Filter")
    if not isinstance(mode, str) or mode not in SLICER_MODES:
        raise ChartSpecError(f"slicerMode must be one of {sorted(SLICER_MODES)}; ALPHANUMERIC is not an authored mode")
    fields = properties.get("pivotAssignments", [])
    categories = [field for field in fields if field.get("bucketId") == "category"]
    measures = [field for field in fields if field.get("bucketId") == "measure"]
    dates = [field for field in categories if str(field.get("dataType", "")).lower() in {"date", "datetime"}]
    numeric = [field for field in fields if str(field.get("dataType", "")).lower() in SLICER_NUMERIC_TYPES]
    date_mode = mode.startswith("DATE")
    measure_mode = mode in {"MEASURE", "MEASURE_TREEMAP"}
    if not categories and not measure_mode:
        raise ChartSpecError(f"{mode} requires an assigned category column")
    if date_mode and not dates:
        raise ChartSpecError(f"{mode} requires an assigned DateTime category column")
    if not date_mode and dates:
        raise ChartSpecError(f"{mode} cannot discard date bindings implicitly; rebind verified fields explicitly")
    if mode == "DATE" and (len(dates) != 1 or len(categories) != 1):
        raise ChartSpecError("DATE requires exactly one DateTime category; use a composite date mode for additional categories")
    if mode in {"DATE_HIERARCHY", "DATE_TREEMAP"} and len(categories) == len(dates):
        raise ChartSpecError(f"{mode} requires a non-date category as well as a DateTime category; date-only bindings resolve to DATE")
    if measure_mode and not numeric:
        raise ChartSpecError(f"{mode} requires a numeric category or numeric measure")
    if measures and any(str(field.get("dataType", "")).lower() not in SLICER_NUMERIC_TYPES for field in measures):
        raise ChartSpecError("Super Filter measures must be numeric")
    if mode == "MEASURE_TREEMAP" and (not categories or not measures):
        raise ChartSpecError("MEASURE_TREEMAP requires category columns and a numeric measure")
    if mode == "PLAYAXIS" and not categories:
        raise ChartSpecError("PLAYAXIS requires a category to animate")
    assignments = properties.get("superFilterAssignments")
    if not isinstance(assignments, list) or not assignments or any(
            not isinstance(item, dict) or not isinstance(item.get("configuration"), dict) for item in assignments):
        raise ChartSpecError("mode switching requires native saved filter assignments with configuration")
    previous_mode = slicer_mode(properties)
    patch = {
        "facetSettings": {"enableFacetMode": mode in {"FACET", "PLAYAXIS", "DATE_FACET"}},
        "playAxisSettings": {"enablePlayAxis": mode == "PLAYAXIS"},
        "measureFilterSettings": {"enableMeasureFilter": measure_mode,
                                  "enableAlphaNumericFilter": mode == "MEASURE",
                                  "enableNumericCategorySlider": mode == "MEASURE"},
        "dateSettings": {"enableDateRange": date_mode},
        "hierarchySettings": {"hierarchyViewType": "map" if mode.endswith("TREEMAP") else "tree"},
    }
    if mode == "PLAYAXIS":
        patch["playAxisSettings"]["playAxisCategory"] = categories[0]["id"]
    result = copy.deepcopy(properties)
    result["visualState"] = merge_slicer_state(result.get("visualState", {}), patch, result, allow_mode_change=True)
    if previous_mode != mode:
        state = result["visualState"]
        hidden = state.setdefault("filterHiddenSettings", {})
        for key in ("selectedPreset", "selectedDatePreset", "periodFilter", "multiDateRangeFilter"):
            hidden[key] = []
        hidden["categorySelectAllState"] = {}
        hidden["isResetAllEnabled"] = True
        for section in ("measureFilter", "alphaNumericFilter"):
            state[section] = {"minValue": None, "maxValue": None}
        state["facetTextArea"] = {}
    for assignment in result["superFilterAssignments"]:
        assignment["configuration"]["visualType"] = mode
        if previous_mode != mode:
            assignment["filter"] = []
            for key in ("selectedPreset", "selectedDatePreset"):
                if key in assignment["configuration"]:
                    assignment["configuration"][key] = []
    return result


def rebind_slicer_fields(properties: dict, assignments: list[dict]) -> dict:
    old_fields = properties.get("pivotAssignments", [])
    if len(old_fields) == len(assignments):
        for bucket in ("category", "measure"):
            old_bucket = [field for field in old_fields if field.get("bucketId") == bucket]
            new_bucket = [field for field in assignments if field.get("bucketId") == bucket]
            if len(old_bucket) != len(new_bucket):
                continue
            old_ids = {field["id"] for field in old_bucket}
            new_ids = {field["id"] for field in new_bucket}
            removed = [field for field in old_bucket if field["id"] not in new_ids]
            added = [field for field in new_bucket if field["id"] not in old_ids]
            for before, after in zip(removed, added):
                state = properties.get("visualState", {})
                hidden = state.get("filterHiddenSettings", {})
                selected = any(item.get("filter") for item in properties.get("superFilterAssignments", []))
                selected = selected or any(hidden.get(key) for key in (
                    "selectedPreset", "selectedDatePreset", "periodFilter", "multiDateRangeFilter", "categorySelectAllState"))
                selected = selected or bool(state.get("facetTextArea"))
                selected = selected or any(value is not None for key in ("measureFilter", "alphaNumericFilter")
                                           for value in state.get(key, {}).values())
                if selected:
                    raise ChartSpecError("clear the saved selection before replacing Super Filter fields")
                properties = _replace(properties, before["id"], after["id"])
    current = properties.get("superFilterAssignments")
    if not isinstance(current, list) or not current:
        raise ChartSpecError("Super Filter rebinding requires saved native filter assignments")
    old_fields = properties.get("pivotAssignments", [])
    old_ids = {field["id"] for field in old_fields}
    new_ids = {field["id"] for field in assignments}
    result = copy.deepcopy(properties)
    result["pivotAssignments"] = copy.deepcopy(assignments)
    retained = []
    for saved in current:
        nested = saved.get("pivotAssignments", [])
        identifiers = {field.get("id") for field in nested}
        if identifiers & (old_ids - new_ids):
            if not saved.get("isDefault") or len(nested) != 1 or saved.get("filter"):
                raise ChartSpecError("removing a referenced field requires clearing its saved filter explicitly first")
            continue
        retained.append(copy.deepcopy(saved))
    state_text = json.dumps(properties.get("visualState", {}))
    for identifier in old_ids - new_ids:
        if identifier in state_text:
            raise ChartSpecError("removed fields still have saved visual settings; edit or clear those references first")
    for field in assignments:
        matching = [item for item in retained if any(
            nested.get("id") == field["id"] and nested.get("aggregationType") == field.get("aggregationType")
            for nested in item.get("pivotAssignments", []))]
        if matching:
            for item in matching:
                before = next(nested for nested in item["pivotAssignments"] if nested.get("id") == field["id"])
                if item["configuration"].get("name") == before.get("columnName"):
                    item["configuration"]["name"] = field["name"]
                for sorting in item["configuration"].get("sort", []):
                    if sorting.get("columnId") == field["id"]:
                        sorting["columnName"] = field["columnName"]
                item["pivotAssignments"] = [copy.deepcopy(field) if nested.get("id") == field["id"] else nested
                                            for nested in item.get("pivotAssignments", [])]
            continue
        if field.get("dataRoleType") != "Grouping":
            raise ChartSpecError("adding a measure filter requires a matching native measure assignment template")
        template = next((item for item in current if item.get("isDefault") and not item.get("isDefaultMeasure")
                         and len(item.get("pivotAssignments", [])) == 1
                         and item["pivotAssignments"][0].get("dataRoleType") == "Grouping"), None)
        if template is None:
            raise ChartSpecError("adding a category requires a native single-category assignment template")
        item = copy.deepcopy(template)
        before = item["pivotAssignments"][0]
        item = _replace(item, before["id"], field["id"])
        for sorting in item["configuration"].get("sort", []):
            if sorting.get("columnName") == before.get("columnName"):
                sorting["columnName"] = field["columnName"]
        item["id"] = new_filter_id()
        item["pivotAssignments"] = [copy.deepcopy(field)]
        item["filter"] = []
        item["configuration"]["name"] = field["name"]
        retained.append(item)
    result["superFilterAssignments"] = retained
    return result


def build_slicer(where: str, chart: dict, catalog: dict | None, template: dict, layer: int,
                 position: dict, size: dict, filter_id: str) -> tuple[dict, str, str]:
    """A Super Filter on one text or number column, from the bundled template (an editor-saved slicer that
    rendered and filtered every visual on its sheet when written through Update Definition, Nov 2026)."""
    extra = set(chart) - SLICER_KEYS
    if extra:
        raise ChartSpecError(f"{where}: a slicer takes {sorted(SLICER_KEYS - {'type'})}, not {sorted(extra)}; "
                             "it filters on one column ('table' + 'column'), never a measure")
    mode = chart.get("mode", "FACET")
    if not isinstance(mode, str) or mode not in SLICER_MODES:
        raise ChartSpecError(f"unsupported Super Filter mode {mode!r}; choose from {sorted(SLICER_MODES)}")
    assignments = None
    if "mode" in chart and mode not in {"FACET", "DATE_FACET"} and "style" in chart:
        raise ChartSpecError("style is a Facet option; use native hierarchySettings or dateSettings for this mode")
    if "fields" in chart:
        if "mode" not in chart or {"table", "column", "dataType"} & set(chart):
            raise ChartSpecError("slicer fields require an explicit mode, instead of table/column/dataType")
        types = {"types": {"SUPER_FILTER": SLICER_SPEC}}
        fields = chart["fields"]
        if catalog is not None:
            fields, _ = resolve_fields("SUPER_FILTER", fields, catalog, types)
        assignments = build_assignments("SUPER_FILTER", fields, types)
        categories = [field for field in assignments if field["bucketId"] == "category"]
        if not categories:
            raise ChartSpecError("fresh Super Filters require a category; measure-only creation needs a native template")
        first = categories[0]
        table, column, data_type = first["tableName"], first["columnName"], first["dataType"]
    else:
        table, column = chart.get("table"), chart.get("column")
    if not isinstance(table, str) or not table or not isinstance(column, str) or not column:
        raise ChartSpecError(f"{where}: a slicer needs 'table' and 'column' (one model column)")
    if assignments is None:
        if catalog is not None:
            hit = _lookup(catalog, table, column, "column", where)
            table, column, data_type = hit["table"], hit["name"], hit["dataType"]
        else:
            data_type = chart.get("dataType")
            if not isinstance(data_type, str) or not data_type:
                raise ChartSpecError(f"{where}: give the column's 'dataType' (or pass --fields)")
    if data_type.lower() in ("datetime", "date") and not (isinstance(mode, str) and mode.startswith("DATE")):
        raise ChartSpecError(f"{where}: {table}[{column}] is a date column; date slicers require an explicit date mode "
                     "such as mode='DATE', rather than the default Facet")
    style = chart.get("style", "dropdown")
    if style not in SLICER_STYLES:
        raise ChartSpecError(f"{where}: slicer style {style!r} is not one of {sorted(SLICER_STYLES)}")
    multi = chart.get("multiSelect", style != "radio")
    if not isinstance(multi, bool):
        raise ChartSpecError(f"{where}: 'multiSelect' must be true or false")
    if style == "radio" and multi:
        raise ChartSpecError(f"{where}: a radio slicer picks one value; use style 'list' for several")
    title = chart.get("title") or column
    if not isinstance(title, str) or len(title) > 60:
        raise ChartSpecError(f"{where}: 'title' must be text of 60 characters or fewer")
    obj = copy.deepcopy(template)
    for old, new in (("__FIELD_ID__", f"{table}[{column}]"), ("__TABLE__", table), ("__COLUMN__", column),
                     ("__DATA_TYPE__", data_type), ("__FILTER_ID__", filter_id), ("__TITLE__", title)):
        obj = _replace(obj, old, new)
    props = obj["properties"]
    props["superFilterAssignments"][0]["configuration"]["name"] = title
    if chart.get("title"):  # the header shows toolbarSettings.customTitleText, else the field name (UI Toolbar.tsx)
        props["visualState"]["toolbarSettings"]["customTitleText"] = title
    facet = props["visualState"]["facetSettings"]
    facet["facetViewType"] = SLICER_STYLES[style]
    facet["singleSelect"] = not multi
    if assignments is not None:
        props = rebind_slicer_fields(props, assignments)
    if "mode" in chart:
        props = configure_slicer_mode(props, mode)
    if "visualState" in chart:
        props["visualState"] = merge_slicer_state(props["visualState"], chart["visualState"], props)
    if "mode" in chart and slicer_mode(props) != mode:
        raise ChartSpecError("native visualState settings conflict with the requested slicer mode")
    props["position"], props["dimension"] = position, size
    props["layerProperties"]["order"] = layer
    obj["properties"] = props
    return obj, title, f"category: {column}"


def new_filter_id() -> str:
    """The editor's filter id shape: filter_<epoch ms>_<9 random characters>."""
    return f"filter_{int(time.time() * 1000)}_{uuid.uuid4().hex[:9]}"


def build_assignments(chart_type: str, fields: list, types: dict) -> list[dict]:
    spec = types["types"][chart_type]
    buckets = {b["fieldId"]: b for b in spec["buckets"]}
    if not isinstance(fields, list) or not fields:
        raise ChartSpecError(f"{chart_type}: 'fields' must be a non-empty list")
    out: list[dict] = []
    counts: dict[str, int] = {}
    seen: set[tuple[str, str]] = set()
    for i, field in enumerate(fields):
        where = f"{chart_type} field {i + 1}"
        if not isinstance(field, dict):
            raise ChartSpecError(f"{where}: must be an object")
        bucket_id = field.get("bucket")
        if chart_type == TABLE_TYPE and bucket_id == "columns":
            raise ChartSpecError(f"{where}: a Table has no column bucket; put every column in 'rows' "
                                 "(a cross-tab needs a Matrix, which is not supported)")
        if bucket_id not in buckets:
            raise ChartSpecError(f"{where}: bucket {bucket_id!r} is not one of {sorted(buckets)}")
        bucket = buckets[bucket_id]
        table = field.get("table")
        has_col, has_measure = "column" in field, "measure" in field
        if not isinstance(table, str) or not table or has_col == has_measure:
            raise ChartSpecError(f"{where}: give 'table' and exactly one of 'column' or 'measure'")
        name = field["column"] if has_col else field["measure"]
        data_type = field.get("dataType")
        if not isinstance(name, str) or not name or not isinstance(data_type, str) or not data_type:
            raise ChartSpecError(f"{where}: 'column'/'measure' and 'dataType' must be non-empty strings")
        grouping = bucket["type"] in GROUPING_KINDS
        if chart_type == TABLE_TYPE and not grouping and has_col:
            raise ChartSpecError(f"{where}: " + "a Table value must be a model measure: an aggregated column (count, sum ...) in a Table leaves it empty "
                                 "(\"No rows to display\", observed November 2026). Use a measure, or show that count in a chart")
        agg = field.get("aggregation")
        if grouping and (has_measure or agg):
            raise ChartSpecError(f"{where}: bucket {bucket_id!r} takes a column without aggregation")
        if not grouping and has_col and agg not in AGGREGATIONS:
            raise ChartSpecError(f"{where}: a column in measure bucket {bucket_id!r} needs 'aggregation' "
                                 f"from {sorted(AGGREGATIONS)}")
        if has_measure and agg:
            raise ChartSpecError(f"{where}: a model measure takes no 'aggregation'")
        if (bucket_id, f"{table}[{name}]") in seen:
            raise ChartSpecError(f"{where}: {table}[{name}] is already in bucket {bucket_id!r}")
        seen.add((bucket_id, f"{table}[{name}]"))
        order = counts.get(bucket_id, 0)
        counts[bucket_id] = order + 1
        ident = f"{table}[{name}]"
        a = {
            "bucketId": bucket_id,
            "columnName": name,
            "columnType": "Column" if has_col else "Measure",
            "contents": "",
            "dataRoleType": "Grouping" if grouping else "Measure",
            "dataType": data_type,
            "formatString": field.get("formatString", ""),
            "id": ident,
            "isFlatHierarchy": False,
            "name": name,
            "order": order,
            "sourceId": ident,
            "sourceType": "PowerBI",
            "tableName": table,
        }
        a.update(level_keys(field))
        if agg:
            a["aggregationType"] = agg
            a["customName"] = a["name"] = f"{AGGREGATIONS[agg]} of {name}"
        label = field.get("label")
        if label is not None:
            if not isinstance(label, str) or not label.strip() or len(label) > 60:
                raise ChartSpecError(f"{where}: 'label' must be non-empty text of 60 characters or fewer")
            # The editor's own rename: customName holds the shown text, isRenamed keeps it on later edits.
            a["customName"], a["isRenamed"] = label.strip(), True
        out.append(a)
    for bucket_id, bucket in buckets.items():
        n = counts.get(bucket_id, 0)
        if n < bucket.get("min", 0):
            raise ChartSpecError(f"{chart_type}: bucket {bucket_id!r} needs at least {bucket['min']} field(s)")
        if "max" in bucket and n > bucket["max"]:
            raise ChartSpecError(f"{chart_type}: bucket {bucket_id!r} takes at most {bucket['max']} field(s)")
    if spec.get("requiresCategory", True) and counts.get("axis", 0) < 1:
        raise ChartSpecError(f"{chart_type}: needs a category field in bucket 'axis'")
    if spec.get("numericCategory"):
        for a in out:
            if a["bucketId"] == "axis" and a["dataType"].lower() not in NUMERIC_OR_DATE:
                raise ChartSpecError(f"{chart_type}: the category must be a numeric or date column, "
                                     f"not {a['columnName']} ({a['dataType']})")
    return out


# ---------------------------------------------------------------- definition

def _decode(part: dict) -> Any:
    return json.loads(base64.b64decode(part["payload"]).decode("utf-8"))


def _encode(path: str, obj: Any) -> dict:
    raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    return {"path": path, "payload": base64.b64encode(raw).decode("ascii"), "payloadType": "InlineBase64"}


def _parts(envelope: dict) -> list[dict]:
    parts = envelope.get("definition", envelope).get("parts")
    if not isinstance(parts, list):
        raise ChartSpecError("--definition must be a Get Definition result with definition.parts")
    paths = [p.get("path") for p in parts]
    if len(paths) != len(set(paths)):
        raise ChartSpecError("--definition has duplicate part paths")
    if "definition.json" not in paths:
        raise ChartSpecError("--definition has no definition.json part")
    return parts


def _find_sheet(definition: dict, sheet_ref: str) -> dict:
    matches = [s for s in definition.get("sheets", [])
               if sheet_ref in (s.get("displayName"), s.get("recordGuid"))]
    if len(matches) != 1:
        names = [s.get("displayName") for s in definition.get("sheets", [])]
        raise ChartSpecError(f"sheet {sheet_ref!r} matched {len(matches)} sheets; sheets are {names}")
    sheet = matches[0]
    if sheet.get("sheetType") != "REPORTING":
        raise ChartSpecError(f"sheet {sheet_ref!r} is {sheet.get('sheetType')}; charts go on an Intelligence "
                             "(REPORTING) sheet")
    return sheet


FRACTION_CANVAS = {"unit": "fraction", "sx": 1.0, "sy": 1.0, "px": CANVAS_PX}


def sheet_canvas(parts: list[dict], sheet_id: str) -> dict:
    """How the sheet stores positions. A sheet saved by the editor with a fixed canvas (sheet.json
    canvasStyle.dimension.elementScalingUnit "pixel", e.g. SLIDE_2K 1920x1080) stores every visual's
    position and dimension in pixels; otherwise they are 0-1 fractions of the canvas (observed Nov 2026)."""
    part = next((p for p in parts if p["path"] == f"sheets/{sheet_id}/sheet.json"), None)
    if part is None:
        return FRACTION_CANVAS
    try:
        doc = _decode(part)
    except ValueError:
        return FRACTION_CANVAS
    style = ((doc.get("properties") or doc).get("canvasStyle") or {}) if isinstance(doc, dict) else {}
    dim = style.get("dimension") or {}
    if dim.get("elementScalingUnit") == "pixel":
        try:
            width, height = float(dim["width"]), float(dim["height"])
        except (KeyError, TypeError, ValueError):
            raise ChartSpecError(f"sheet {sheet_id}: the canvas is in pixels but has no width and height") from None
        if width <= 0 or height <= 0:
            raise ChartSpecError(f"sheet {sheet_id}: the canvas size {width}x{height} is not valid")
        return {"unit": "pixel", "sx": width, "sy": height, "px": (width, height)}
    return FRACTION_CANVAS


def to_fraction(position: dict, size: dict, canvas: dict) -> tuple[dict, dict]:
    """A saved box (pixels or fractions) as canvas fractions."""
    return ({"x": float(position.get("x", 0)) / canvas["sx"], "y": float(position.get("y", 0)) / canvas["sy"]},
            {"width": float(size.get("width", 0)) / canvas["sx"], "height": float(size.get("height", 0)) / canvas["sy"]})


def to_saved(position: dict, size: dict, canvas: dict) -> tuple[dict, dict]:
    """A box in canvas fractions as the sheet saves it (unchanged for a fraction sheet)."""
    if canvas["unit"] != "pixel":
        return ({"x": position["x"], "y": position["y"]},
                {"height": size["height"], "width": size["width"]})
    return ({"x": round(float(position["x"]) * canvas["sx"], 2), "y": round(float(position["y"]) * canvas["sy"], 2)},
            {"height": round(float(size["height"]) * canvas["sy"], 2),
             "width": round(float(size["width"]) * canvas["sx"], 2)})


def _existing_boxes(parts: list[dict], sheet_id: str, canvas: dict | None = None) -> list[dict]:
    """Boxes of the visuals already on the sheet, as {name, x, y, w, h, backdrop}, in canvas fractions."""
    canvas = canvas or sheet_canvas(parts, sheet_id)
    boxes = []
    prefix = f"sheets/{sheet_id}/visuals/"
    for part in parts:
        if part["path"].startswith(prefix) and part["path"].endswith("/properties.json"):
            props = _decode(part).get("properties", {})
            pos, dim = to_fraction(props.get("position") or {}, props.get("dimension") or {}, canvas)
            name = ((props.get("layerProperties") or {}).get("layerProperties") or {}).get("name")
            boxes.append({"name": f"existing visual {name or part['path'].split('/')[3]!r}",
                          "id": part["path"].split("/")[3].lower(),
                          "x": float(pos.get("x", 0)), "y": float(pos.get("y", 0)),
                          "w": float(dim.get("width", 0)), "h": float(dim.get("height", 0)),
                          "backdrop": props.get("visualType") == SHAPE_VISUAL_TYPE})
    # An embedded Planning grid's box is in the sheet's sheet.json (reactiveVisualProperties), not a visual part.
    sheet_part = next((p for p in parts if p["path"] == f"sheets/{sheet_id}/sheet.json"), None)
    if sheet_part is not None:
        def_part = next((p for p in parts if p["path"] == "definition.json"), None)
        names = plan_embed.owner_names(_decode(def_part)) if def_part else {}
        for box in plan_embed.boxes(_decode(sheet_part), names):
            pos, dim = to_fraction({"x": box["x"], "y": box["y"]}, {"width": box["w"], "height": box["h"]}, canvas)
            boxes.append({**box, "x": pos["x"], "y": pos["y"], "w": dim["width"], "h": dim["height"]})
    return boxes


def _next_free_y(boxes: list[dict]) -> float:
    bottom = max((b["y"] + b["h"] for b in boxes if not b["backdrop"]), default=0.0)
    return bottom + GAP if bottom else GAP


def region_box(where: str, region: Any) -> tuple[dict, dict]:
    """Turn a 12x12 grid region [c1, r1, c2, r2] (1-based, inclusive) into a canvas position and size."""
    if (not isinstance(region, list) or len(region) != 4
            or not all(isinstance(v, int) and not isinstance(v, bool) for v in region)):
        raise ChartSpecError(f"{where}: region must be four whole numbers [c1, r1, c2, r2] on the "
                             f"{GRID}x{GRID} grid")
    c1, r1, c2, r2 = region
    if not (1 <= c1 <= c2 <= GRID and 1 <= r1 <= r2 <= GRID):
        raise ChartSpecError(f"{where}: region {region} must have 1 <= c1 <= c2 <= {GRID} and "
                             f"1 <= r1 <= r2 <= {GRID}")
    cell = (1.0 - GAP) / GRID
    position = {"x": round(GAP + (c1 - 1) * cell, 6), "y": round(GAP + (r1 - 1) * cell, 6)}
    size = {"width": round((c2 - c1 + 1) * cell - GAP, 6), "height": round((r2 - r1 + 1) * cell - GAP, 6)}
    return position, size


def check_no_overlap(where: str, box: dict, others: list[dict]) -> None:
    for other in others:
        if other["backdrop"]:
            continue
        if (box["x"] + box["w"] > other["x"] + 1e-6 and other["x"] + other["w"] > box["x"] + 1e-6 and
                box["y"] + box["h"] > other["y"] + 1e-6 and other["y"] + other["h"] > box["y"] + 1e-6):
            raise ChartSpecError(f"{where} overlaps {other['name']}; choose another region or position, "
                                 "or leave both out to place the chart in the free space")


def layout_grid(count: int, top: float) -> dict:
    """Tile `count` charts in the free band [top, 1] of the canvas (positions are canvas fractions)."""
    cols = 1 if count == 1 else 2 if count <= 4 else 3 if count <= 9 else 4
    rows = math.ceil(count / cols)
    avail = 1.0 - top - GAP
    width = min(DEFAULT_SIZE["width"], (1.0 - GAP * (cols + 1)) / cols)
    height = min(DEFAULT_SIZE["height"], (avail - GAP * (rows - 1)) / rows)
    if height < MIN_HEIGHT:
        raise ChartSpecError(
            f"no room for {count} chart(s) below the existing visuals on this sheet (free height {max(avail, 0):.2f}); "
            "pass 'position' and 'size' for each chart, or add them to a new sheet")
    slots = [{"x": round(GAP + (i % cols) * (width + GAP), 6), "y": round(top + (i // cols) * (height + GAP), 6)}
             for i in range(count)]
    return {"size": {"width": round(width, 6), "height": round(height, 6)}, "slots": slots}


def check_on_canvas(where: str, position: dict, size: dict) -> None:
    try:
        x, y = float(position["x"]), float(position["y"])
        w, h = float(size["width"]), float(size["height"])
    except (KeyError, TypeError, ValueError):
        raise ChartSpecError(f"{where}: position needs numeric x, y and size numeric width, height") from None
    if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > 1 + 1e-9 or y + h > 1 + 1e-9:
        raise ChartSpecError(f"{where}: position and size are canvas fractions and must stay within 0-1 "
                             f"(x={x}, y={y}, width={w}, height={h})")


def add_charts(envelope: dict, spec: dict, assets: tuple[dict, dict] | None = None,
               new_id=lambda: str(uuid.uuid4()), catalog: dict | None = None) -> tuple[dict, list[dict]]:
    """Build the Update Definition body. With `catalog` (from `fields`), every field is checked against
    the bound model first and its dataType/formatString come from the model."""
    base, types = assets or load_assets()
    types = {**types, "types": {**types["types"], TABLE_TYPE: TABLE_SPEC}}
    if catalog is not None:
        bound = model_reference(envelope)["id"]
        if catalog.get("model", {}).get("id") != bound:
            raise ChartSpecError("--fields was read from a different model than the one bound to this Plan; "
                                 "run fields again")
    parts = _parts(envelope)
    def_index = next(i for i, p in enumerate(parts) if p["path"] == "definition.json")
    definition = _decode(parts[def_index])
    if not isinstance(spec, dict) or ("sheet" in spec) == ("newSheet" in spec):
        raise ChartSpecError("spec needs 'sheet' (the sheet displayName or recordGuid) or 'newSheet' (a new "
                             "Intelligence sheet's name), not both")
    spec = fill_local_tables(spec, envelope, catalog)
    charts = spec.get("charts")
    if not isinstance(charts, list) or not charts:
        raise ChartSpecError("spec needs a non-empty 'charts' list")
    embeds = any(isinstance(c, dict) and c.get("type") == plan_embed.EMBED_TYPE for c in charts)
    if "newSheet" in spec:
        name = spec["newSheet"]
        if not isinstance(name, str) or not name.strip():
            raise ChartSpecError("'newSheet' must be the new Intelligence sheet's name")
        name = name.strip()
        if any(str(s.get("displayName", "")).lower() == name.lower() for s in definition.get("sheets", [])):
            raise ChartSpecError(f"a sheet named {name!r} already exists; use 'sheet' to add to it or pick another name")
        sheet = {"recordGuid": new_id(), "displayName": name, "sheetType": "REPORTING", "isHidden": False,
                 "workloadItemEntityVisuals": []}
        definition.setdefault("sheets", []).append(sheet)
    elif not isinstance(spec["sheet"], str):
        raise ChartSpecError("'sheet' must be the sheet displayName or recordGuid")
    else:
        try:
            sheet = _find_sheet(definition, spec["sheet"])
        except ChartSpecError as exc:
            if embeds and "REPORTING" in str(exc):
                raise ChartSpecError(f"{exc}; a Planning grid is embedded on an Intelligence sheet, and 'sheet' "
                                     "inside the PLANNING_GRID item names its own Planning sheet") from None
            raise
    sheet_id = sheet["recordGuid"]
    registry = sheet.setdefault("workloadItemEntityVisuals", [])
    layer = len(registry)
    if not all(isinstance(c, dict) for c in charts):
        raise ChartSpecError(f"chart {next(n for n, c in enumerate(charts) if not isinstance(c, dict)) + 1}: "
                             "must be an object")
    canvas = sheet_canvas(parts, sheet_id)
    slicer_template = load_slicer_asset() if any(isinstance(c, dict) and c.get("type") == SLICER_TYPE
                                                 for c in charts) else None
    occupied = _existing_boxes(parts, sheet_id, canvas)
    boxes = {}
    for n, chart in enumerate(charts):  # placed charts first: region or position
        where = f"chart {n + 1}"
        if "region" in chart:
            if "position" in chart or "size" in chart:
                raise ChartSpecError(f"{where}: give either 'region' or 'position'/'size', not both")
            position, size = region_box(where, chart["region"])
        elif "position" in chart:
            position, size = chart["position"], {**DEFAULT_SIZE, **(chart.get("size") or {})}
        elif chart.get("type") == plan_text.TEXT_TYPE:
            raise ChartSpecError(f"{where}: a text box needs a 'region' (or 'position' and 'size')")
        elif chart.get("type") == SLICER_TYPE:
            raise ChartSpecError(f"{where}: a slicer needs a 'region' (or 'position' and 'size'), "
                                 "e.g. a filter strip [1, 1, 4, 1]")
        elif chart.get("type") == plan_embed.EMBED_TYPE:
            raise ChartSpecError(f"{where}: an embedded Planning grid needs a 'region' (or 'position' and 'size'), "
                                 "e.g. the lower half [1, 7, 12, 12]")
        elif chart.get("type") == plan_navtree.NAVIGATOR_TYPE:
            raise ChartSpecError(f"{where}: a Page Navigator needs a 'region' (or 'position' and 'size'), "
                                 "e.g. a strip across the top [1, 1, 12, 1]")
        elif chart.get("type") in plan_navtree.REFUSED_TYPES:
            raise ChartSpecError(f"{where}: {plan_navtree.REFUSED_TYPES[chart['type']]}")
        else:
            continue
        check_on_canvas(where, position, size)
        box = {"name": where, "x": float(position["x"]), "y": float(position["y"]),
               "w": float(size["width"]), "h": float(size["height"]), "backdrop": False}
        check_no_overlap(where, box, occupied)
        occupied.append(box)
        boxes[n] = (position, size)
    auto = [i for i in range(len(charts)) if i not in boxes]
    grid = layout_grid(len(auto), _next_free_y(occupied)) if auto else {}
    for n, slot in zip(auto, grid.get("slots", [])):
        boxes[n] = (slot, {**grid["size"], **(charts[n].get("size") or {})})
        check_on_canvas(f"chart {n + 1}", *boxes[n])
    new_parts, report = [], []
    by_path = {p["path"]: p for p in parts}
    sheet_path = f"sheets/{sheet_id}/sheet.json"
    sheet_doc = _decode(by_path[sheet_path]) if sheet_path in by_path else None
    sheet_doc_changed = False
    for n, chart in enumerate(charts):
        chart_type = chart.get("type")
        if set(chart) & CONTEXT_SCOPE_KEYS:
            import plan_chart_links
            raise ChartSpecError(f"chart {n + 1}: {plan_chart_links.CONTEXT_SCOPE_REFUSAL}")
        if chart_type == plan_embed.EMBED_TYPE:
            if canvas["unit"] == "pixel":
                raise ChartSpecError(f"chart {n + 1}: this sheet's canvas is in pixels; an embedded grid was observed "
                                     "only on a percentage canvas, so it is not written")
            try:
                sheet_doc, entry = plan_embed.add_embed(definition, by_path, sheet, chart,
                                                        *to_saved(*boxes[n], canvas), sheet_doc, f"chart {n + 1}")
            except plan_embed.EmbedError as exc:
                raise ChartSpecError(str(exc)) from None
            sheet_doc_changed = True
            report.append(entry)
            continue
        if chart_type == plan_text.TEXT_TYPE:
            position, size = boxes[n]
            visual_id = new_id()
            layer += 1
            title = chart.get("title") or f"Text ({chart.get('style', 'title')})"
            try:
                properties = plan_text.text_properties(chart, position, size, layer, title)
            except plan_text.TextSpecError as exc:
                raise ChartSpecError(f"chart {n + 1}: {exc}") from None
            properties["position"], properties["dimension"] = to_saved(position, size, canvas)
            folder = f"sheets/{sheet_id}/visuals/{visual_id}"
            new_parts.append(_encode(f"{folder}/properties.json",
                                     {"$schema": PROPERTIES_SCHEMA, "eventTriggers": [], "properties": properties}))
            new_parts.append(_encode(f"{folder}/writeback.json", {"$schema": WRITEBACK_SCHEMA}))
            registry.append({"isEmbedded": False, "visualId": visual_id, "visualType": plan_text.TEXT_REGISTRATION})
            report.append({"visualId": visual_id, "type": chart_type, "title": title,
                           "text": plan_text.plain_text(properties["visualState"]["text"])})
            continue
        if chart_type == SLICER_TYPE:
            position, size = boxes[n]
            visual_id = new_id()
            layer += 1
            obj, title, field = build_slicer(f"chart {n + 1}", chart, catalog, slicer_template, layer,
                                             *to_saved(position, size, canvas), new_filter_id())
            folder = f"sheets/{sheet_id}/visuals/{visual_id}"
            new_parts.append(_encode(f"{folder}/properties.json", obj))
            new_parts.append(_encode(f"{folder}/writeback.json", {"$schema": WRITEBACK_SCHEMA}))
            registry.append({"isEmbedded": False, "visualId": visual_id, "visualType": SLICER_REGISTRATION})
            report.append({"visualId": visual_id, "type": SLICER_TYPE, "title": title, "fields": [field],
                           "style": chart.get("style", "dropdown")})
            continue
        if chart_type in plan_navtree.REFUSED_TYPES:
            raise ChartSpecError(f"chart {n + 1}: {plan_navtree.REFUSED_TYPES[chart_type]}")
        if chart_type in plan_navtree.TYPES:
            position, size = boxes[n]
            visual_id = new_id()
            layer += 1
            where = f"chart {n + 1}"
            saved_position, saved_size = to_saved(position, size, canvas)
            try:
                if chart_type == plan_navtree.NAVIGATOR_TYPE:
                    properties, title = plan_navtree.navigator_properties(where, chart, saved_position, saved_size,
                                                                          layer)
                    labels, notes, registration = [], [], plan_navtree.NAVIGATOR_REGISTRATION
                else:
                    properties, title, labels, notes = plan_navtree.tree_properties(
                        where, chart, saved_position, saved_size, layer, catalog, _lookup, new_filter_id)
                    registration = plan_navtree.TREE_REGISTRATION
            except plan_navtree.NavTreeError as exc:
                raise ChartSpecError(str(exc)) from None
            folder = f"sheets/{sheet_id}/visuals/{visual_id}"
            new_parts.append(_encode(f"{folder}/properties.json",
                                     {"$schema": PROPERTIES_SCHEMA, "eventTriggers": [], "properties": properties}))
            new_parts.append(_encode(f"{folder}/writeback.json", {"$schema": WRITEBACK_SCHEMA}))
            registry.append({"isEmbedded": False, "visualId": visual_id, "visualType": registration})
            entry = {"visualId": visual_id, "type": chart_type, "title": title, "fields": labels}
            if notes:
                entry["notes"] = notes
            report.append(entry)
            continue
        if chart_type not in types["types"]:
            known = sorted([*types["types"], plan_text.TEXT_TYPE, SLICER_TYPE, plan_embed.EMBED_TYPE,
                            *plan_navtree.TYPES])
            raise ChartSpecError(f"chart {n + 1}: type {chart_type!r} is not one of {known}")
        linked = isinstance(chart.get("fields"), list) and any(
            isinstance(f, dict) and ({"sheet", "blend"} & f.keys()) for f in chart["fields"])
        blend_ids = []
        if linked:
            import plan_chart_links
            try:
                assignments, blend_ids = plan_chart_links.prepare(
                    envelope, chart_type, chart["fields"], catalog, types)
            except ValueError as exc:
                raise ChartSpecError(str(exc)) from None
            notes = []
        else:
            fields, notes = (resolve_fields(chart_type, chart.get("fields"), catalog, types)
                             if catalog is not None else (chart.get("fields"), []))
            assignments = build_assignments(chart_type, fields, types)
        title = chart.get("title") or types["types"][chart_type]["uiName"]
        position, size = boxes[n]
        visual_id = new_id()
        layer += 1
        saved_position, saved_size = to_saved(position, size, canvas)
        properties = {
            "advanceLookup": [],
            "dimension": saved_size,
            "layerProperties": {"layerProperties": {"groupIds": [], "isHidden": False, "name": title},
                                "order": layer},
            "pivotAssignments": assignments,
            "position": saved_position,
            "superFilterAssignments": [],
            "visualType": TABLE_VISUAL_TYPE,
        }
        if chart_type != TABLE_TYPE:
            measures = ([a for a in assignments if a["bucketId"] == "AC"]
                        or [a for a in assignments if a["dataRoleType"] == "Measure"])
            properties = {**copy.deepcopy(base["visualProperties"]), **properties, "chartType": chart_type,
                          "visualType": CHART_VISUAL_TYPE,
                          "visualState": build_visual_state(chart_type, measure_key(measures[0]) if measures else "",
                                                            base, types,
                                                            sum(1 for a in assignments if a["bucketId"] == "AC"),
                                                            title=chart.get("title"), subtitle=chart.get("subtitle"),
                                                            size=size, canvas_px=canvas["px"],
                                                            roles=tuple(a["bucketId"] for a in assignments))}
        if chart_type != TABLE_TYPE:
            # One visible filter card per field on every chart and KPI card, as the editor saves them.
            import plan_chart_links
            groupings = [a for a in assignments if a["dataRoleType"] == "Grouping"]
            properties["superFilterAssignments"] = [
                plan_chart_links.field_filter(a, groupings, new_filter_id) for a in assignments]
        if linked:
            if blend_ids:
                import plan_blend
                blend_doc = plan_blend._document(by_path)
                plan_chart_links.map_blends(blend_doc, blend_ids, visual_id, assignments)
                by_path[plan_blend.BLEND_PATH] = _encode(plan_blend.BLEND_PATH, blend_doc)
        folder = f"sheets/{sheet_id}/visuals/{visual_id}"
        new_parts.append(_encode(f"{folder}/properties.json",
                                 {"$schema": PROPERTIES_SCHEMA, "eventTriggers": [], "properties": properties}))
        new_parts.append(_encode(f"{folder}/writeback.json", {"$schema": WRITEBACK_SCHEMA}))
        registry.append({"isEmbedded": False, "visualId": visual_id,
                         "visualType": TABLE_TYPE if chart_type == TABLE_TYPE else REGISTRATION_TYPE})
        entry = {"visualId": visual_id, "type": chart_type, "title": title,
                 "fields": [f"{a['bucketId']}: {a.get('customName', a['name'])}" for a in assignments]}
        if notes:
            entry["notes"] = notes
        report.append(entry)
    _refuse_context_slicers(definition, {**by_path, **{p["path"]: p for p in new_parts}}, sheet, new_parts)
    out_parts = [by_path[p["path"]] for p in parts if p["path"] != "definition.json"
                 and not (sheet_doc_changed and p["path"] == sheet_path)] + new_parts
    if sheet_doc_changed:
        out_parts.append(_encode(sheet_path, sheet_doc))
        problems = plan_embed.embed_problems(definition, {p["path"]: p for p in out_parts})
        if problems:
            raise ChartSpecError("built embed failed its own check: " + "; ".join(problems))
    out_parts.append(_encode("definition.json", definition))
    if any(e.get("type") in plan_navtree.TYPES for e in report):
        # Check only the navigators and trees this call built: an existing visual elsewhere in the Plan
        # (for example an editor-made navigator over chosen pages) must not block a new one.
        new_ids = {str(e["visualId"]) for e in report if e.get("type") in plan_navtree.TYPES}
        problems = [p for p in plan_navtree.problems(definition, {p["path"]: p for p in out_parts})
                    if any(i in p for i in new_ids)]
        if problems:
            raise ChartSpecError("built navigator or tree failed its own check: " + "; ".join(problems))
    return with_source({"definition": {"parts": out_parts}}, envelope), report


def _refuse_context_slicers(definition: dict, by_path: dict, sheet: dict, new_parts: list[dict]) -> None:
    """A new Super Filter on the storage Context field of a grid shown on the sheet is refused: the Context is
    set on the grid. Charts get only their own filter cards: a grid's Context is never copied to them."""
    import plan_grid_advanced
    fields = plan_grid_advanced.dashboard_context_fields(definition, by_path, sheet)
    if not fields:
        return
    for part in new_parts:
        if not part["path"].endswith("/properties.json"):
            continue
        props = _decode(part).get("properties") or {}
        if props.get("visualType") != SLICER_VISUAL_TYPE:
            continue
        clash = [a.get("id") for a in props.get("pivotAssignments") or [] if str(a.get("id")) in fields]
        if clash:
            raise ChartSpecError(f"{clash[0]} is the storage Context of the Planning grid on this sheet; it is "
                                 "set on the grid (plan_planning.py format 'context'), not added as an ordinary "
                                 "Super Filter. Offer a Super Filter on another field")


def chart_filters(envelope: dict, sheet_ref: str | None = None, repair: bool = False,
                  new_id=None) -> tuple[dict | None, list[dict], list[str]]:
    """Check (repair=False) or reconcile (repair=True) the filter cards of every chart and KPI card, and list
    Super Filters on a Context field of a grid shown on the same sheet (changed in the editor, never here).

    Returns (Update Definition body or None, one report per chart, slicer problems). Only the charts'
    properties.json change; a grid's storage Context is never copied to a chart.
    """
    import plan_chart_links
    import plan_grid_advanced
    new_id = new_id or new_filter_id
    parts = [dict(p) for p in _parts(envelope)]
    by_path = {p["path"]: p for p in parts}
    definition = _decode(by_path["definition.json"])
    try:
        found = list(plan_chart_links.chart_parts(definition, by_path, sheet_ref))
    except ValueError as exc:
        raise ChartSpecError(str(exc)) from None
    sheets = [s for s in definition.get("sheets") or [] if s.get("sheetType") == "REPORTING"
              and (sheet_ref is None or sheet_ref in (s.get("displayName"), s.get("recordGuid")))]
    slicers = [p for s in sheets for p in plan_chart_links.context_slicer_problems(
        definition, by_path, s, plan_grid_advanced.dashboard_context_fields(definition, by_path, s))]
    report, changed = [], {}
    for sheet, visual_id, path, doc in found:
        props = doc.setdefault("properties", {})
        entry = {"sheet": sheet.get("displayName"), "visualId": visual_id, "type": props.get("chartType"),
                 "title": _custom_title(props) or _layer_name(props),
                 "problems": plan_chart_links.filter_problems(props)}
        if repair and entry["problems"]:
            before = json.dumps(doc, sort_keys=True)
            try:
                entry["cards"] = plan_chart_links.reconcile_cards(props, new_id)
            except ValueError as exc:
                raise ChartSpecError(f"{sheet.get('displayName')!r} visual {visual_id}: {exc}") from None
            entry["remaining"] = plan_chart_links.filter_problems(props)
            if json.dumps(doc, sort_keys=True) != before:
                changed[path] = _encode(path, doc)
        report.append(entry)
    if not repair or not changed:
        return None, report, slicers
    out = [changed.get(p["path"], p) for p in parts]
    return with_source({"definition": {"parts": out}}, envelope), report, slicers


# ---------------------------------------------------------------- existing visuals (brownfield)

EDIT_OPS = {"move", "resize", "place", "type", "title", "style", "field", "font"}
CONTEXT_SCOPE_KEYS = {"context", "scope", "embeddedSuperFilter", "followContext"}  # declined: see plan_chart_links
CHART_FONT_REFUSAL = ("a chart's or KPI card's font is part of its chart style settings, which the chart rebuilds "
                      "when it loads, so fonts on charts and KPI cards are not changed; text boxes, Planning grids "
                      "and tab navigators can use Arial")
REMOVE_WORDS = {"remove", "delete"}


def _layer_name(props: dict) -> str | None:
    return ((props.get("layerProperties") or {}).get("layerProperties") or {}).get("name")


def _custom_title(props: dict) -> str | None:
    raw = (props.get("visualState") or {}).get(TITLE_KEY)
    try:
        group = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return None
    if isinstance(group, dict) and group.get("isTitleEdited") and group.get("customTitle"):
        # The editor can save a formatted title as HTML (<p><span ...><b>Sales by Region</b>...); show its text.
        text = html.unescape(re.sub(r"<[^>]+>", " ", str(group["customTitle"])))
        return " ".join(text.split()) or None
    return None


def _nearest_region(position: dict, size: dict) -> list[int]:
    cell = (1.0 - GAP) / GRID
    clamp = lambda v: max(1, min(GRID, v))  # noqa: E731
    c1 = clamp(round((float(position.get("x", 0)) - GAP) / cell) + 1)
    r1 = clamp(round((float(position.get("y", 0)) - GAP) / cell) + 1)
    c2 = clamp(c1 + max(1, round((float(size.get("width", 0)) + GAP) / cell)) - 1)
    r2 = clamp(r1 + max(1, round((float(size.get("height", 0)) + GAP) / cell)) - 1)
    return [c1, r1, c2, r2]


def sheet_visuals(envelope: dict, sheet_ref: str | None = None) -> list[dict]:
    """Every visual on the Intelligence sheets (or one sheet): id, registration, type, titles, fields, box."""
    parts = _parts(envelope)
    definition = _decode(next(p for p in parts if p["path"] == "definition.json"))
    sheets = [_find_sheet(definition, sheet_ref)] if sheet_ref else [
        s for s in definition.get("sheets", []) if s.get("sheetType") == "REPORTING"]
    by_path = {p["path"]: p for p in parts}
    names = plan_embed.owner_names(definition)
    out = []
    for sheet in sheets:
        canvas = sheet_canvas(parts, sheet["recordGuid"])
        sheet_part = by_path.get(f"sheets/{sheet['recordGuid']}/sheet.json")
        for entry in sheet.get("workloadItemEntityVisuals") or []:
            vid = entry["visualId"]
            if entry.get("isEmbedded"):  # a Planning grid shown here; its box is in sheet.json
                found = plan_embed.placement(_decode(sheet_part) if sheet_part else None, vid)
                props = (found or {}).get("properties") or {}
                owner = names.get(str(vid).lower())
                position, size = props.get("position") or {}, props.get("dimension") or {}
                out.append({
                    "sheet": sheet.get("displayName"), "sheetId": sheet["recordGuid"], "visualId": vid,
                    "registration": entry.get("visualType"), "chartType": None, "embedded": True,
                    "name": f"Planning grid from {owner}", "title": owner, "fields": [f"embedded from: {owner}"],
                    "position": position, "size": size, "unit": canvas["unit"],
                    "region": _nearest_region(*to_fraction(position, size, canvas)) if position and size else None,
                })
                continue
            part = by_path.get(f"sheets/{sheet['recordGuid']}/visuals/{vid}/properties.json")
            props = _decode(part).get("properties", {}) if part else {}
            position, size = props.get("position") or {}, props.get("dimension") or {}
            out.append({
                "sheet": sheet.get("displayName"), "sheetId": sheet["recordGuid"], "visualId": vid,
                "registration": entry.get("visualType"),
                "chartType": props.get("chartType") if props.get("visualType") == CHART_VISUAL_TYPE
                else plan_navtree.kind_of(entry.get("visualType"), props),
                "name": _layer_name(props), "title": _custom_title(props),
                "fields": [f"{a.get('bucketId')}: {a.get('customName') or a.get('name')}"
                           for a in props.get("pivotAssignments") or []],
                "position": position, "size": size, "unit": canvas["unit"],
                "region": _nearest_region(*to_fraction(position, size, canvas)) if position and size else None,
            })
    return out


def _resolve_visual(where: str, ref: Any, visuals: list[dict]) -> dict:
    if not isinstance(ref, str) or not ref.strip():
        raise ChartSpecError(f"{where}: 'visual' must be a visual id or the visual's title on the sheet")
    hits = [v for v in visuals if v["visualId"] == ref]
    if not hits:
        hits = [v for v in visuals if ref in (v["name"], v["title"])]
    if not hits:
        low = ref.strip().lower()
        hits = [v for v in visuals if low in ((v["name"] or "").lower(), (v["title"] or "").lower())]
    if len(hits) != 1:
        listed = ", ".join(f"{v['visualId']} ({v['title'] or v['name']}, {v['chartType'] or v['registration']})"
                           for v in (hits or visuals))
        raise ChartSpecError(f"{where}: visual {ref!r} matched {len(hits)} visuals on the sheet; "
                             f"name one by id. Visuals: {listed}")
    return hits[0]


def _fields_of(assignments: list[dict]) -> list[dict]:
    """Turn saved pivot assignments back into field specs, to check them against another chart type."""
    fields = []
    for a in assignments:
        kind = "column" if a.get("columnType") == "Column" else "measure"
        field = {"bucket": a.get("bucketId"), "table": a.get("tableName"), kind: a.get("columnName"),
                 "dataType": a.get("dataType") or "String"}
        if a.get("aggregationType"):
            field["aggregation"] = a["aggregationType"]
        fields.append(field)
    return fields


def _patch_state(state: dict, patch: dict) -> dict:
    """Apply a type's statePatch to a saved visualState whose groups are JSON strings."""
    out = dict(state)
    for key, value in patch.items():
        raw = out.get(key)
        try:
            current = json.loads(raw) if isinstance(raw, str) else (raw or {})
        except ValueError:
            current = {}
        merged = apply_patch(current, value) if isinstance(value, dict) and isinstance(current, dict) else value
        out[key] = json.dumps(merged, separators=(",", ":"), ensure_ascii=False)
    return out


def _change_type(where: str, props: dict, new_type: str, reset: bool, base: dict, types: dict,
                 canvas: dict = FRACTION_CANVAS) -> str:
    old_type = props.get("chartType")
    if props.get("visualType") != CHART_VISUAL_TYPE or not old_type:
        raise ChartSpecError(f"{where}: only a chart's type can change; a table or text box is a different "
                             "visual. Offer to add the new chart beside it (deleting the old one is done in "
                             "the Plan editor)")
    if new_type in plan_navtree.TYPES or new_type in plan_navtree.REFUSED_TYPES:
        raise ChartSpecError(f"{where}: a chart can't become a {new_type}; it is a different visual. Offer to "
                             "add it beside the chart")
    if new_type not in types["types"]:
        raise ChartSpecError(f"{where}: type {new_type!r} is not a chart type; run `plan_chart.py types`")
    assignments = props.get("pivotAssignments") or []
    if new_type != "COLUMN_VERTICAL" and any(
            a.get("sourceType") in ("Visual", "BlendMeasure") for a in assignments):
        raise ChartSpecError(f"{where}: linked Planning-value charts are verified only as COLUMN_VERTICAL")
    new_buckets = {b["fieldId"] for b in types["types"][new_type]["buckets"]}
    for a in assignments:
        if a.get("bucketId") not in new_buckets:
            raise ChartSpecError(f"{where}: field {a.get('customName') or a.get('name')!r} is in bucket "
                                 f"{a.get('bucketId')!r}, which {new_type} does not have (buckets "
                                 f"{sorted(new_buckets)}); changing its fields is not supported")
    try:
        build_assignments(new_type, _fields_of(assignments), types)
    except ChartSpecError as exc:
        raise ChartSpecError(f"{where}: the chart's fields do not fit {new_type}: {exc}") from None
    if reset or "CARD" in (old_type, new_type):
        measures = ([a for a in assignments if a.get("bucketId") == "AC"]
                    or [a for a in assignments if a.get("dataRoleType") == "Measure"])
        props["visualState"] = build_visual_state(
            new_type, measure_key(measures[0]) if measures else "", base, types,
            sum(1 for a in assignments if a.get("bucketId") == "AC"), title=_custom_title(props),
            size=to_fraction(props.get("position") or {}, props.get("dimension") or {}, canvas)[1],
            canvas_px=canvas["px"], roles=tuple(a.get("bucketId") for a in assignments))
        mode = "rebuilt with the new type's defaults"
    else:
        # What the editor's type switch does: keep the saved formatting, the chart applies the new type on load.
        state = _patch_state(props.get("visualState") or {}, types["types"][new_type].get("statePatch", {}))
        state["chartType"] = new_type
        props["visualState"] = state
        mode = "formatting kept"
    props["chartType"] = new_type
    return f"type {old_type} -> {new_type} ({mode})"


def _slicer_style(where: str, props: dict, edit: dict) -> str:
    """Change a Super Filter's look: style (facetViewType) and/or single vs multi-select."""
    if "style" not in edit and "multiSelect" not in edit:
        raise ChartSpecError(f"{where}: 'style' needs 'style' and/or 'multiSelect'")
    facet = props["visualState"]["facetSettings"]
    style = edit.get("style")
    if style is not None and style not in SLICER_STYLES:
        raise ChartSpecError(f"{where}: slicer style {style!r} is not one of {sorted(SLICER_STYLES)}")
    view = SLICER_STYLES[style] if style else facet.get("facetViewType")
    multi = edit.get("multiSelect", False if view == "radio" else not facet.get("singleSelect", False))
    if not isinstance(multi, bool):
        raise ChartSpecError(f"{where}: 'multiSelect' must be true or false")
    if view == "radio" and multi:
        raise ChartSpecError(f"{where}: a radio slicer picks one value; use style 'list' for several")
    old = (facet.get("facetViewType"), not facet.get("singleSelect", False))
    facet["facetViewType"], facet["singleSelect"] = view, not multi
    return f"style {old[0]} -> {view}, multi-select {old[1]} -> {multi}"


def _slicer_field(where: str, props: dict, edit: dict, catalog: dict | None) -> dict:
    """Point a Super Filter at another model column: every place that names its field changes (the same exact-value
    swap that re-pointed the captured slicer to other columns, Nov 2026); any saved selection is cleared."""
    table, column = edit.get("table"), edit.get("column")
    if not isinstance(table, str) or not table or not isinstance(column, str) or not column:
        raise ChartSpecError(f"{where}: 'field' needs 'table' and 'column'")
    if catalog is not None:
        hit = _lookup(catalog, table, column, "column", where)
        table, column, data_type = hit["table"], hit["name"], hit["dataType"]
    else:
        data_type = edit.get("dataType")
        if not isinstance(data_type, str) or not data_type:
            raise ChartSpecError(f"{where}: give the column's 'dataType' (or pass --fields)")
    if data_type.lower() in ("datetime", "date"):
        raise ChartSpecError(f"{where}: {table}[{column}] is a date column; date slicers are not supported yet")
    current = (props.get("pivotAssignments") or [{}])[0]
    old_id, old_table, old_column = current.get("id"), current.get("tableName"), current.get("columnName")
    if not (old_id and old_table and old_column):
        raise ChartSpecError(f"{where}: the slicer has no field to replace")
    swapped = _replace(_replace(_replace(props, old_id, f"{table}[{column}]"), old_table, table), old_column, column)
    for a in swapped["pivotAssignments"] + swapped["superFilterAssignments"][0].get("pivotAssignments", []):
        a["dataType"] = data_type
        if "distinctValueCount" in a:
            a["distinctValueCount"] = 0
    swapped["superFilterAssignments"][0]["filter"] = []
    return swapped


def _new_box(where: str, edit: dict, op: str, position: dict, size: dict) -> tuple[dict, dict]:
    """The new box in canvas fractions, from the current box (fractions) and the edit."""
    position, size = dict(position), dict(size)
    if op == "place":
        if "region" not in edit:
            raise ChartSpecError(f"{where}: 'place' needs 'region' [c1, r1, c2, r2]")
        return region_box(where, edit["region"])
    if op == "move":
        if "region" in edit:
            target, _ = region_box(where, edit["region"])
        elif isinstance(edit.get("position"), dict):
            target = {**position, **edit["position"]}
        else:
            raise ChartSpecError(f"{where}: 'move' needs 'position' {{x, y}} or a 'region' (its top-left cell)")
        return {"x": target["x"], "y": target["y"]}, size
    if not isinstance(edit.get("size"), dict) or not set(edit["size"]) & {"width", "height"}:
        raise ChartSpecError(f"{where}: 'resize' needs 'size' with 'width' and/or 'height' (canvas fractions)")
    return position, {**size, **{k: edit["size"][k] for k in ("width", "height") if k in edit["size"]}}


def edit_visuals(envelope: dict, spec: dict, assets: tuple[dict, dict] | None = None,
                 new_id=lambda: str(uuid.uuid4()), catalog: dict | None = None) -> tuple[dict, list[dict]]:
    """Move, resize, place, retype or retitle visuals already on an Intelligence sheet, then add any new
    charts, in one Update Definition body. Only the named visuals' properties.json change."""
    base, types = assets or load_assets()
    if not isinstance(spec, dict) or not isinstance(spec.get("sheet"), str):
        raise ChartSpecError("spec needs 'sheet' (the sheet displayName or recordGuid)")
    edits = spec.get("edits") or []
    if not isinstance(edits, list) or not all(isinstance(e, dict) for e in edits):
        raise ChartSpecError("'edits' must be a list of objects")
    if not edits and not spec.get("charts"):
        raise ChartSpecError("spec needs 'edits' and/or 'charts'")
    if catalog is not None and catalog.get("model", {}).get("id") != model_reference(envelope)["id"]:
        raise ChartSpecError("--fields was read from a different model than the one bound to this Plan; run fields again")
    parts = [dict(p) for p in _parts(envelope)]
    visuals = sheet_visuals(envelope, spec["sheet"])
    index = {p["path"]: i for i, p in enumerate(parts)}
    sheet_id = _find_sheet(_decode(parts[index["definition.json"]]), spec["sheet"])["recordGuid"]
    canvas = sheet_canvas(parts, sheet_id)
    changed: dict[str, dict] = {}
    moved: set[str] = set()
    report = []
    for n, edit in enumerate(edits):
        where = f"edit {n + 1}"
        op = edit.get("op")
        if op in REMOVE_WORDS:
            raise ChartSpecError(f"{where}: deleting a visual is not supported: the Plan API keeps a visual that "
                                 "is left out of an update. Delete it in the Plan editor")
        if op not in EDIT_OPS:
            raise ChartSpecError(f"{where}: op {op!r} is not one of {sorted(EDIT_OPS)}")
        visual = _resolve_visual(where, edit.get("visual"), visuals)
        if visual.get("embedded"):
            # An embedded Planning grid: only its box on this sheet changes (sheet.json reactiveVisualProperties).
            if op not in {"move", "resize", "place"}:
                raise ChartSpecError(f"{where}: an embedded Planning grid can only be moved, resized or re-placed "
                                     "here; its columns and formatting change on its own Planning sheet")
            if canvas["unit"] == "pixel":
                raise ChartSpecError(f"{where}: this sheet's canvas is in pixels; an embedded grid was observed only "
                                     "on a percentage canvas, so it is not moved")
            path = f"sheets/{visual['sheetId']}/sheet.json"
            if path not in index:
                raise ChartSpecError(f"{where}: the sheet has no sheet.json holding the embedded grid's box")
            obj = changed.get(path) or _decode(parts[index[path]])
            found = plan_embed.placement(obj, visual["visualId"])
            if found is None:
                raise ChartSpecError(f"{where}: sheet.json has no single placement for embedded grid "
                                     f"{visual['visualId']}")
            props = found.setdefault("properties", {})
        else:
            path = f"sheets/{visual['sheetId']}/visuals/{visual['visualId']}/properties.json"
            if path not in index:
                raise ChartSpecError(f"{where}: visual {visual['visualId']} has no properties.json in the definition")
            obj = changed.get(path) or _decode(parts[index[path]])
            props = obj.setdefault("properties", {})
            kind = plan_navtree.kind_of(visual["registration"], props)
            if kind == plan_navtree.NAVIGATOR_TYPE and op in ("font", "style"):
                raise ChartSpecError(f"{where}: a Page Navigator can only be moved, resized or re-placed here; its "
                                     "colours and font change with `plan_navtree.py style`")
            if kind and op not in {"move", "resize", "place"}:
                what = "a Page Navigator" if kind == plan_navtree.NAVIGATOR_TYPE else f"a {kind} tree visual"
                raise ChartSpecError(f"{where}: {what} can only be moved, resized or re-placed here; its levels, "
                                     "measure, pages and look are not changed by this skill")
        current = to_fraction(props.get("position") or {}, props.get("dimension") or {}, canvas)
        before = {"type": props.get("chartType") or visual["registration"], "title": visual["title"] or visual["name"],
                  "region": _nearest_region(*current)}
        if op in {"move", "resize", "place"}:
            position, size = _new_box(where, edit, op, *current)
            check_on_canvas(where, position, size)
            props["position"], props["dimension"] = to_saved(position, size, canvas)
            note = f"{op} to region {_nearest_region(position, size)}"
            state = props.get("visualState")
            roles = {a.get("bucketId") for a in props.get("pivotAssignments") or []}
            if props.get("chartType") == "CARD" and isinstance(state, dict) and roles == {"AC"} and KPI_KEY in state:
                groups = {KPI_KEY: json.loads(state[KPI_KEY])}
                card_layout(groups, size, canvas["px"])
                state[KPI_KEY] = json.dumps(groups[KPI_KEY], separators=(",", ":"), ensure_ascii=False)
        elif op == "type":
            note = _change_type(where, props, edit.get("type"), bool(edit.get("reset")), base, types, canvas)
        elif op == "font":
            if props.get("visualType") != plan_text.TEXT_VISUAL_TYPE:
                if props.get("visualType") == CHART_VISUAL_TYPE:
                    raise ChartSpecError(f"{where}: {CHART_FONT_REFUSAL}")
                raise ChartSpecError(f"{where}: 'font' changes a text box; this visual's font is not changed here")
            try:
                props["visualState"]["text"], runs = plan_text.set_font(
                    (props.get("visualState") or {}).get("text"), edit.get("font"))
            except plan_text.TextSpecError as exc:
                raise ChartSpecError(f"{where}: {exc}") from None
            note = f"font -> {edit.get('font')} ({runs} text runs)"
        elif op in ("style", "field"):
            if props.get("visualType") != SLICER_VISUAL_TYPE:
                raise ChartSpecError(f"{where}: '{op}' changes a Super Filter (slicer); this visual is not one")
            if op == "style":
                note = _slicer_style(where, props, edit)
            else:
                old = (props.get("pivotAssignments") or [{}])[0].get("id")
                obj["properties"] = props = _slicer_field(where, props, edit, catalog)
                note = f"field {old} -> {props['pivotAssignments'][0]['id']} (selection cleared)"
        elif props.get("visualType") == SLICER_VISUAL_TYPE:  # title of a Super Filter: the header it shows
            title = edit.get("title")
            if not isinstance(title, str) or not title.strip() or len(title) > 60:
                raise ChartSpecError(f"{where}: 'title' must be non-empty text of 60 characters or fewer")
            props["superFilterAssignments"][0]["configuration"]["name"] = title.strip()
            props["visualState"].setdefault("toolbarSettings", {})["customTitleText"] = title.strip()  # what shows
            props.setdefault("layerProperties", {}).setdefault("layerProperties", {})["name"] = title.strip()
            note = f"header -> {title.strip()!r}"
        else:
            title = edit.get("title")
            if not isinstance(title, str) or not title.strip() or len(title) > 120:
                raise ChartSpecError(f"{where}: 'title' must be non-empty text of 120 characters or fewer")
            if props.get("visualType") != CHART_VISUAL_TYPE:
                raise ChartSpecError(f"{where}: only a chart, card or Super Filter has a title; a text box's words "
                                     "are its text")
            groups = {TITLE_KEY: json.loads(props["visualState"][TITLE_KEY])} if TITLE_KEY in (
                props.get("visualState") or {}) else {}
            set_title(groups, title.strip(), edit.get("subtitle"))
            props.setdefault("visualState", {})[TITLE_KEY] = json.dumps(groups[TITLE_KEY], separators=(",", ":"),
                                                                        ensure_ascii=False)
            props.setdefault("layerProperties", {}).setdefault("layerProperties", {})["name"] = title.strip()
            note = f"title -> {title.strip()!r}"
        changed[path] = obj
        moved.add(str(visual["visualId"]).lower())
        if op in ("title", "field"):  # later edits in the same spec may name the visual by its new header
            layer = ((props.get("layerProperties") or {}).get("layerProperties") or {}).get("name")
            visual["name"], visual["title"] = layer, _custom_title(props)
        report.append({"visualId": visual["visualId"], "op": op, "before": before, "change": note})
    for path, obj in changed.items():
        parts[index[path]] = _encode(path, obj)
    # No visual may overlap another once every edit is applied (shape backdrops excepted); embedded grids count.
    every = _existing_boxes(parts, sheet_id, canvas)
    for ident in moved:
        mine = next((b for b in every if b["id"] == ident), None)
        if mine is None or mine["backdrop"]:
            continue
        others = [b for b in every if b["id"] != ident]
        try:
            check_no_overlap(f"visual {mine['name'].split(' ', 2)[-1]}", mine, others)
        except ChartSpecError as exc:
            raise ChartSpecError(str(exc).split(";")[0] + " after the edits; choose a free region, or move "
                                 "the other visual in the same edit") from None
    # Safety: nothing outside the named visuals' properties.json may differ from what Get Definition returned.
    original = {p["path"]: p["payload"] for p in _parts(envelope)}
    for p in parts:
        if p["path"] not in changed and original.get(p["path"]) != p["payload"]:
            raise ChartSpecError(f"internal check: {p['path']} changed although no edit names it; nothing written")
    edited = {"definition": {"parts": parts}}
    if spec.get("charts"):
        body, added = add_charts(edited, {"sheet": spec["sheet"], "charts": spec["charts"]}, (base, types),
                                 new_id=new_id, catalog=catalog)
        report.extend({"op": "add", **a} for a in added)
    else:
        body = edited
    return with_source({"definition": body["definition"]}, envelope), report


# ---------------------------------------------------------------- get definition

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # never forward the token to another URL
        return None


def _fabric_http(method: str, path: str, token: str, body: dict | None = None) -> tuple[int, dict, Any]:
    """One request to the public Fabric API. Returns (status, lower-cased headers, JSON body or None)."""
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Authorization": f"Bearer {token}", **SKILL_HEADER}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(FABRIC_API + path, data=data, method=method, headers=headers)
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(req, timeout=120) as resp:
            status, hdrs, raw = resp.status, resp.headers, resp.read()
    except urllib.error.HTTPError as exc:
        status, hdrs, raw = exc.code, exc.headers, exc.read()
    except urllib.error.URLError as exc:
        raise FabricNetworkError(f"{method} {path} got no response ({exc.reason})") from None
    text = raw.decode("utf-8-sig", "replace").strip() if raw else ""
    try:
        payload = json.loads(text) if text else None
    except json.JSONDecodeError:
        payload = {"raw": text[:300]}
    return status, {k.lower(): v for k, v in (hdrs or {}).items()}, payload


def _fabric_token() -> str:
    try:
        return _az_output(["account", "get-access-token", "--resource", FABRIC_RESOURCE,
                           "--query", "accessToken", "-o", "tsv"]).strip()
    except FileNotFoundError as exc:
        raise ChartSpecError(f"Azure CLI executable was not found ({exc}); install Azure CLI and ensure it is on PATH") from None
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ChartSpecError(f"could not get a Fabric token from az ({exc}); ask the user to sign in to the Azure CLI") from None


def _retry_after(headers: dict) -> float:
    try:
        return min(max(float(headers.get("retry-after", POLL_DEFAULT)), 1.0), POLL_MAX)
    except ValueError:
        return POLL_DEFAULT


def _http_error(what: str, status: int, payload: Any) -> ChartSpecError:
    detail = json.dumps(payload)[:300] if payload else ""
    hint = {401: " Ask the user to sign in to the Azure CLI.", 403: " Get Definition needs write access to the Plan (Item.ReadWrite.All).",
            404: " Check the workspace and Plan ids."}.get(status, "")
    return ChartSpecError(f"{what} failed with HTTP {status}.{hint} {detail}".rstrip())


def _check_definition(payload: Any) -> dict:
    if not isinstance(payload, dict) or not isinstance((payload.get("definition") or {}).get("parts"), list):
        raise ChartSpecError("Get Definition returned no definition parts")
    return payload


def _check_ids(workspace_id: str, plan_id: str, operation_id: str | None) -> None:
    for label, value in (("workspace", workspace_id), ("plan", plan_id)):
        if not GUID.match(value or ""):
            raise ChartSpecError(f"--{label} must be an id (a GUID), not {value!r}; resolve the name first")
    if operation_id is not None and not GUID.match(operation_id):
        raise ChartSpecError(f"--operation must be an operation id (a GUID), not {operation_id!r}")


def _send_once(http, path: str, token: str, body: dict, what: str, sleep, on_lost: str) -> tuple[int, dict, Any]:
    """POST once. A throttled request (429) was not accepted, so only that is sent again."""
    for attempt in range(THROTTLE_RETRIES + 1):
        try:
            status, headers, payload = http("POST", path, token, body)
        except FabricNetworkError as exc:
            raise ChartSpecError(f"{what} got no response ({exc}). {on_lost}") from None
        if status != 429:
            return status, headers, payload
        if attempt == THROTTLE_RETRIES:
            raise ChartSpecError(f"{what} was throttled (HTTP 429) every time; try again later")
        sleep(_retry_after(headers))
    raise AssertionError("unreachable")


def _accepted_operation(headers: dict, what: str, on_lost: str) -> str:
    operation_id = headers.get("x-ms-operation-id")
    if not operation_id:
        match = OPERATION_LOCATION.match(headers.get("location", ""))
        operation_id = match.group(1) if match else None
    if not operation_id or not GUID.match(operation_id):
        raise ChartSpecError(f"{what} was accepted (202) without an operation id. {on_lost}")
    return operation_id


def _wait_operation(http, token: str, operation_id: str, wait: float, *, what: str, command: str,
                    sleep, clock, timeout: float, progress) -> None:
    """Poll /v1/operations/{id} until it succeeds; never re-sends the original request."""
    started = clock()
    deadline = started + timeout
    while True:
        if wait:
            if clock() + wait > deadline:
                raise OperationRunning(operation_id, command, what)
            sleep(wait)
        try:
            status, headers, payload = http("GET", f"/v1/operations/{operation_id}", token, None)
        except FabricNetworkError as exc:
            raise ChartSpecError(f"lost contact while waiting on {what} operation {operation_id} ({exc}). "
                                 f"Do not send another {what}; resume with --operation {operation_id}") from None
        if status == 429:
            wait = _retry_after(headers)
            continue
        if status != 200:
            raise _http_error(f"Polling the {what} operation", status, payload)
        state = str((payload or {}).get("status", "")).lower()
        if state == "succeeded":
            return
        if state in ("failed", "cancelled", "canceled"):
            raise ChartSpecError(f"{what} operation {operation_id} ended {payload.get('status')}: "
                                 f"{json.dumps(payload.get('error') or {})[:300]}")
        progress(f"operation {operation_id}: {payload.get('status') or 'unknown'} after "
                 f"{int(clock() - started)}s; still waiting")
        wait = _retry_after(headers)


def get_definition(workspace_id: str, plan_id: str, token: str | None = None, http=None, sleep=time.sleep,
                   timeout: float = POLL_TIMEOUT, operation_id: str | None = None,
                   clock=time.monotonic, progress=None) -> dict:
    """Send Get Definition once (or resume an operation) and return {"definition": {"parts": [...]}}."""
    _check_ids(workspace_id, plan_id, operation_id)
    http = http or _fabric_http
    progress = progress or (lambda message: None)
    token = token if token is not None else _fabric_token()
    lost = "Do not send it again; wait a few minutes before reading the Plan."
    if operation_id is None:
        status, headers, payload = _send_once(http, f"/v1/workspaces/{workspace_id}/plans/{plan_id}/getDefinition",
                                              token, {}, "Get Definition", sleep, lost)
        if status == 200:
            return _check_definition(payload)
        if status != 202:
            raise _http_error("Get Definition", status, payload)
        operation_id = _accepted_operation(headers, "Get Definition", lost)
        wait = _retry_after(headers)
        progress(f"Get Definition accepted, operation {operation_id}. Waiting; this can take several minutes. "
                 f"Do not stop this command or send another Get Definition. If it is stopped, resume with "
                 f"--operation {operation_id}.")
    else:
        wait = 0
        progress(f"Resuming Get Definition operation {operation_id} (no new request sent).")
    _wait_operation(http, token, operation_id, wait, what="Get Definition", command="getdef", sleep=sleep,
                    clock=clock, timeout=timeout, progress=progress)
    try:
        status, _, payload = http("GET", f"/v1/operations/{operation_id}/result", token, None)
    except FabricNetworkError as exc:
        raise ChartSpecError(f"lost contact fetching the Get Definition result ({exc}); resume with "
                             f"--operation {operation_id}") from None
    if status != 200:
        raise _http_error("Fetching the Get Definition result", status, payload)
    return _check_definition(payload)


SOURCE_KEY = "source"  # which Plan a saved getdef file (and a body built from it) came from; never sent


def source_of(workspace_id: str, plan_id: str) -> dict:
    return {"workspaceId": workspace_id.lower(), "planId": plan_id.lower()}


def with_source(body: dict, envelope: dict) -> dict:
    """Carry the source Plan of a getdef file into the Update Definition body built from it."""
    source = envelope.get(SOURCE_KEY) if isinstance(envelope, dict) else None
    if isinstance(source, dict):
        body[SOURCE_KEY] = dict(source)
    return body


def check_body_source(body: dict, workspace_id: str, plan_id: str) -> str | None:
    """Refuse a body built from another Plan's definition; return a warning when it names no source.

    Two runs that share file names in one folder can overwrite each other's getdef.json; an update
    built from that file would replace this Plan's definition with another Plan's (eval run
    2026-11-24, PS-ADD-INTEL lost its model binding this way)."""
    source = body.get(SOURCE_KEY)
    if source is None:
        return ("the body names no source Plan (it was not built from a getdef file by add or add-grid); "
                "make sure it came from this Plan's own getdef")
    if not isinstance(source, dict) or (str(source.get("planId", "")).lower(), str(source.get("workspaceId", "")).lower()) \
            != (plan_id.lower(), workspace_id.lower()):
        raise ChartSpecError(f"the body was built from Plan {source.get('planId') if isinstance(source, dict) else source!r} "
                             f"in workspace {source.get('workspaceId') if isinstance(source, dict) else '?'}, not Plan "
                             f"{plan_id}; nothing was sent. Run getdef for this Plan into a fresh folder and rebuild")
    return None


def update_definition(workspace_id: str, plan_id: str, body: dict | None, token: str | None = None, http=None,
                      sleep=time.sleep, timeout: float = POLL_TIMEOUT, operation_id: str | None = None,
                      clock=time.monotonic, progress=None) -> str:
    """Send Update Definition once (or resume its operation) and wait until it succeeds.

    An update operation has no /result; success of the operation is the outcome. Returns how it ended."""
    _check_ids(workspace_id, plan_id, operation_id)
    http = http or _fabric_http
    progress = progress or (lambda message: None)
    token = token if token is not None else _fabric_token()
    lost = ("The update may have been applied: read the Plan back with getdef before sending anything "
            "again.")
    if operation_id is None:
        if not isinstance(body, dict) or not isinstance((body.get("definition") or {}).get("parts"), list) \
                or not body["definition"]["parts"]:
            raise ChartSpecError("--body must be the Update Definition body: {\"definition\": {\"parts\": [...]}}")
        warning = check_body_source(body, workspace_id, plan_id)
        if warning:
            progress(f"warning: {warning}")
        status, headers, payload = _send_once(http, f"/v1/workspaces/{workspace_id}/plans/{plan_id}/updateDefinition",
                                              token, {"definition": body["definition"]}, "Update Definition", sleep, lost)
        if status == 200:
            return "applied (200)"
        if status != 202:
            raise _http_error("Update Definition", status, payload)
        operation_id = _accepted_operation(headers, "Update Definition", lost)
        wait = _retry_after(headers)
        progress(f"Update Definition accepted, operation {operation_id}. Waiting. Do not stop this command or "
                 f"send the update again. If it is stopped, resume with --operation {operation_id}.")
    else:
        wait = 0
        progress(f"Resuming Update Definition operation {operation_id} (no new request sent).")
    _wait_operation(http, token, operation_id, wait, what="Update Definition", command="update", sleep=sleep,
                    clock=clock, timeout=timeout, progress=progress)
    return f"applied (operation {operation_id} succeeded)"


def create_plan(workspace_id: str, name: str, description: str | None = None, definition: dict | None = None,
                token: str | None = None, http=None, sleep=time.sleep, timeout: float = POLL_TIMEOUT,
                operation_id: str | None = None, clock=time.monotonic, progress=None) -> dict:
    """Create a Plan once (optionally with its definition.json, e.g. a model binding) and return the item."""
    if not GUID.match(workspace_id or ""):
        raise ChartSpecError(f"--workspace must be an id (a GUID), not {workspace_id!r}; resolve the name first")
    if operation_id is not None and not GUID.match(operation_id):
        raise ChartSpecError(f"--operation must be an operation id (a GUID), not {operation_id!r}")
    http = http or _fabric_http
    progress = progress or (lambda message: None)
    token = token if token is not None else _fabric_token()
    lost = ("The Plan may have been created: list the workspace's Plans and filter on the exact name before "
            "sending anything again.")
    if operation_id is None:
        if not isinstance(name, str) or not name.strip():
            raise ChartSpecError("--name must be the new Plan's display name")
        body: dict = {"displayName": name}
        if description:
            body["description"] = description
        if definition is not None:
            if not isinstance(definition, dict):
                raise ChartSpecError("--definition must be the Plan's definition.json object")
            payload = base64.b64encode(json.dumps(definition, ensure_ascii=False).encode("utf-8")).decode()
            body["definition"] = {"parts": [{"path": "definition.json", "payload": payload,
                                             "payloadType": "InlineBase64"}]}
        status, headers, payload = _send_once(http, f"/v1/workspaces/{workspace_id}/plans", token, body,
                                              "Create Plan", sleep, lost)
        if status in (200, 201):
            return _check_item(payload)
        if status != 202:
            raise _http_error("Create Plan", status, payload)
        operation_id = _accepted_operation(headers, "Create Plan", lost)
        wait = _retry_after(headers)
        progress(f"Create Plan accepted, operation {operation_id}. Waiting. Do not stop this command or send "
                 f"the create again. If it is stopped, resume with --operation {operation_id}.")
    else:
        wait = 0
        progress(f"Resuming Create Plan operation {operation_id} (no new request sent).")
    _wait_operation(http, token, operation_id, wait, what="Create Plan", command="create", sleep=sleep,
                    clock=clock, timeout=timeout, progress=progress)
    try:
        status, _, payload = http("GET", f"/v1/operations/{operation_id}/result", token, None)
    except FabricNetworkError as exc:
        raise ChartSpecError(f"lost contact fetching the created Plan ({exc}); resume with "
                             f"--operation {operation_id}") from None
    if status != 200:
        raise _http_error("Fetching the created Plan", status, payload)
    return _check_item(payload)


def _check_item(payload: Any) -> dict:
    if not isinstance(payload, dict) or not GUID.match(str(payload.get("id", ""))):
        raise ChartSpecError("Create Plan returned no item id")
    return payload


def _item_call(method: str, workspace_id: str, plan_id: str, what: str, token: str | None, http,
               body: dict | None = None) -> tuple[int, Any]:
    """One item-level call (no LRO). The token stays in memory; it is never printed or written."""
    _check_ids(workspace_id, plan_id, None)
    http = http or _fabric_http
    token = token if token is not None else _fabric_token()
    try:
        status, _, payload = http(method, f"/v1/workspaces/{workspace_id}/plans/{plan_id}", token, body)
    except FabricNetworkError as exc:
        raise ChartSpecError(f"{what} got no response ({exc}). Read the Plan back before sending it again") from None
    return status, payload


def rename_plan(workspace_id: str, plan_id: str, name: str | None, description: str | None = None,
                token: str | None = None, http=None) -> dict:
    """Rename a Plan (and/or set its description) once, then read the item back."""
    if not (name and name.strip()) and description is None:
        raise ChartSpecError("give --name and/or --description")
    body: dict = {}
    if name and name.strip():
        body["displayName"] = name
    if description is not None:
        body["description"] = description
    token = token if token is not None else _fabric_token()
    status, payload = _item_call("PATCH", workspace_id, plan_id, "Rename Plan", token, http, body)
    if status != 200:
        raise _http_error("Rename Plan", status, payload)
    status, item = _item_call("GET", workspace_id, plan_id, "Reading the Plan back", token, http)
    if status != 200 or not isinstance(item, dict):
        raise _http_error("Reading the renamed Plan back", status, item)
    for key, value in body.items():
        if item.get(key) != value:
            raise ChartSpecError(f"the readback shows {key} {item.get(key)!r}, not {value!r}")
    return item


def delete_plan(workspace_id: str, plan_id: str, token: str | None = None, http=None) -> str:
    """Delete a Plan once (no query parameters; Plans have no recovery), then confirm it is gone."""
    token = token if token is not None else _fabric_token()
    status, payload = _item_call("DELETE", workspace_id, plan_id, "Delete Plan", token, http)
    if status not in (200, 204):
        raise _http_error("Delete Plan", status, payload)
    status, payload = _item_call("GET", workspace_id, plan_id, "Checking the deleted Plan", token, http)
    if status != 404:
        raise ChartSpecError(f"the Plan still reads back after the delete (HTTP {status}); do not send the delete "
                             f"again, list the workspace's Plans and report what you see")
    return "deleted (readback 404)"


def _list_all(http, path: str, token: str, what: str, max_pages: int = 200) -> list[dict]:
    """Every item of a paged public list, following continuationToken on the same host."""
    items: list[dict] = []
    url = path
    for _ in range(max_pages):
        try:
            status, _, payload = http("GET", url, token)
        except FabricNetworkError as exc:
            raise ChartSpecError(f"{what} got no response ({exc}); try again") from None
        if status != 200:
            raise _http_error(what, status, payload)
        if not isinstance(payload, dict) or not isinstance(payload.get("value"), list):
            raise ChartSpecError(f"{what} returned no list")
        items += [v for v in payload["value"] if isinstance(v, dict)]
        cont = payload.get("continuationToken")
        if not cont:
            return items
        url = f"{path}{'&' if '?' in path else '?'}continuationToken={urllib.parse.quote(str(cont), safe='')}"
    raise ChartSpecError(f"{what} has more than {max_pages} pages; give a more exact name")


def _by_name(items: list[dict], name: str) -> list[dict]:
    """Exact displayName matches; if none, case-insensitive ones."""
    exact = [i for i in items if i.get("displayName") == name]
    return exact or [i for i in items if str(i.get("displayName", "")).strip().lower() == name.strip().lower()]


def find_items(workspace_name: str, plan_name: str | None = None, token: str | None = None, http=None) -> dict:
    """Resolve a workspace name (and a Plan name in it) to ids with read-only list calls.

    The token stays in memory. Returns {workspaces, plans, found} where `found` is true only when exactly one
    workspace (and, when asked, exactly one Plan) matched.
    """
    if not isinstance(workspace_name, str) or not workspace_name.strip():
        raise ChartSpecError("give --workspace-name")
    http = http or _fabric_http
    token = token if token is not None else _fabric_token()
    spaces = _by_name(_list_all(http, "/v1/workspaces", token, "Listing workspaces"), workspace_name)
    result: dict = {"workspaces": [{"id": w.get("id"), "displayName": w.get("displayName")} for w in spaces],
                    "plans": [], "found": False}
    if len(spaces) != 1:
        result["note"] = ("no workspace has that name; check the spelling or ask the user" if not spaces else
                          "more than one workspace has that name; ask the user which id")
        return result
    ws = str(spaces[0].get("id"))
    if not GUID.match(ws):
        raise ChartSpecError("Listing workspaces returned an item without a valid id")
    plans = _list_all(http, f"/v1/workspaces/{ws}/plans", token, "Listing Plans")
    if plan_name is not None:
        plans = _by_name(plans, plan_name)
    result["plans"] = [{"id": p.get("id"), "displayName": p.get("displayName")} for p in plans]
    if plan_name is None:
        result["found"] = True
    elif len(plans) == 1:
        result["found"] = True
    else:
        result["note"] = ("no Plan in that workspace has that name; the list above is empty" if not plans else
                          "more than one Plan has that name; ask the user which id")
    return result


def describe_definition(envelope: dict) -> list[str]:
    """Short lines about the Plan for the agent: model binding and sheets."""
    parts = _parts(envelope)
    lines = [f"{len(parts)} parts"]
    main = next((p for p in parts if p.get("path") == "definition.json"), None)
    if main is None:
        return lines + ["no definition.json (an empty Plan): no semantic model bound, no sheets"]
    definition = _decode(main)
    ref = definition.get("semanticModelReference")
    if isinstance(ref, dict) and ref.get("semanticModelId"):
        lines.append(f"semantic model: {ref.get('semanticModelName') or ref['semanticModelId']}")
    else:
        lines.append("semantic model: none bound (charts need one connected first)")
    for sheet in definition.get("sheets") or []:
        visuals = len(sheet.get("workloadItemEntityVisuals") or [])
        lines.append(f"sheet {sheet.get('displayName')!r} ({sheet.get('sheetType')}, {visuals} visuals)")
    return lines


# ---------------------------------------------------------------- cli

def cmd_find(args: argparse.Namespace) -> int:
    result = find_items(args.workspace_name, args.plan_name)
    print(json.dumps(result, indent=1))
    return 0 if result["found"] else 1


def cmd_getdef(args: argparse.Namespace) -> int:
    try:
        envelope = get_definition(args.workspace, args.plan, operation_id=args.operation, timeout=args.timeout,
                                  progress=lambda message: print(message, file=sys.stderr, flush=True))
    except OperationRunning as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 3
    envelope[SOURCE_KEY] = source_of(args.workspace, args.plan)
    Path(args.out).write_text(json.dumps(envelope), encoding="utf-8")
    print(f"saved {args.out}: " + "; ".join(describe_definition(envelope)))
    return 0


def _load_json_file(path: str, what: str):
    """Read a JSON file named on the command line, as a ChartSpecError when it is missing or invalid."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise ChartSpecError(f"cannot read {what} {path}: {exc.strerror or exc}") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ChartSpecError(f"{what} {path} is not valid JSON: {exc}") from exc


def cmd_create(args: argparse.Namespace) -> int:
    definition = _load_json_file(args.definition, "--definition") if args.definition else None
    try:
        item = create_plan(args.workspace, args.name, args.description, definition, operation_id=args.operation,
                           timeout=args.timeout,
                           progress=lambda message: print(message, file=sys.stderr, flush=True))
    except OperationRunning as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 3
    if args.out:
        Path(args.out).write_text(json.dumps(item, indent=1), encoding="utf-8")
    print(f"created Plan {item.get('displayName')!r} id {item['id']}. Read it back with getdef to confirm.")
    return 0


def cmd_rename(args: argparse.Namespace) -> int:
    item = rename_plan(args.workspace, args.plan, args.name, args.description)
    print(f"renamed: Plan {item['id']} is now {item.get('displayName')!r}"
          + (f", description {item.get('description')!r}" if args.description is not None else "")
          + " (read back)")
    return 0


def cmd_delete(args: argparse.Namespace) -> int:
    print(f"Plan {args.plan}: {delete_plan(args.workspace, args.plan)}")
    return 0


def cmd_update(args: argparse.Namespace) -> int:
    body = None
    if args.operation is None:
        if not args.body:
            raise ChartSpecError("pass --body (the file add wrote), or --operation to resume waiting")
        body = _load_json_file(args.body, "--body")
    try:
        outcome = update_definition(args.workspace, args.plan, body, operation_id=args.operation,
                                    timeout=args.timeout,
                                    progress=lambda message: print(message, file=sys.stderr, flush=True))
    except OperationRunning as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 3
    print(f"Update Definition {outcome}. Read the Plan back with getdef to confirm.")
    return 0


def cmd_types(args: argparse.Namespace) -> int:
    _, types = load_assets()
    family = None
    for name, t in {**types["types"], TABLE_TYPE: TABLE_SPEC}.items():
        if args.family and args.family.lower() not in f"{t['family']} {name} {t['uiName']}".lower():
            continue
        if t["family"] != family:
            family = t["family"]
            print(f"\n## {family}")
        buckets = []
        for b in t["buckets"]:
            rng = f"{b.get('min', 0)}-{b['max']}" if "max" in b else f"{b.get('min', 0)}+"
            buckets.append(f"{b['fieldId']}({b['type']} {rng})")
        note = "" if t.get("requiresCategory", True) else "  (category optional)"
        print(f"{name}  [{t['uiName']}]  " + ", ".join(buckets) + note)
    if not args.family or args.family.lower() in "text box title callout footer":
        print(f"\n## Text\n{plan_text.TEXT_TYPE}  [Text box]  no fields; 'text', 'style' "
              f"({'|'.join(plan_text.STYLES)}); needs 'region' or 'position'")
    if not args.family or args.family.lower() in "navigation navigator page tabs decomposition tree hierarchy":
        print(f"\n## Navigation and trees\n{plan_navtree.NAVIGATOR_TYPE}  [Page Navigator]  no fields; tabs for "
              "every sheet; needs 'region' or 'position'\n"
              f"{plan_navtree.TREE_TYPE}  [Decomposition Tree]  'levels' (1-{plan_navtree.MAX_LEVELS} columns, "
              "drill order), 'measure' (a model measure or a summed column)")
    return 0


def cmd_fields(args: argparse.Namespace) -> int:
    envelope = json.loads(Path(args.definition).read_text(encoding="utf-8"))
    catalog = read_fields(model_reference(envelope))
    Path(args.out).write_text(json.dumps(catalog, indent=1, ensure_ascii=False), encoding="utf-8")
    shown = [f for f in catalog["fields"]
             if (args.include_hidden or not f["hidden"])
             and (not args.search or args.search.lower() in f"{f['table']} {f['name']}".lower())]
    print(f"model {catalog['model']['name']!r}: {len(catalog['fields'])} fields saved to {args.out}; "
          f"showing {len(shown)}")
    if catalog.get("dateGrain"):
        print(f"date grain {catalog['dateGrain']}")
    table = None
    for f in shown:
        if f["table"] != table:
            table = f["table"]
            print(f"\n{table}")
        extra = f", {f['defaultAggregation']}" if f.get("defaultAggregation") else ""
        if f.get("dateGrain"):
            g = f["dateGrain"]
            extra += f", {g['grain']} grain, {g['points']} points {g['from']}..{g['to']}"
        print(f"  {f['kind']:7s} {f['name']}  ({f['dataType']}{extra}){'  [hidden]' if f['hidden'] else ''}")
    rels = catalog.get("relationships")
    if rels is None:
        print(f"\n{catalog.get('relationshipsNote', 'relationships not read')}")
    else:
        print(f"\nrelationships ({len(rels)}; a row/column field only slices values of tables it relates to)")
        for r in rels:
            print(f"  {r['from']}[{r['fromColumn']}] -> {r['to']}[{r['toColumn']}]"
                  f"{'' if r.get('active') is not False else '  [inactive]'}")
    return 0


MODEL_FREE_TYPES = {plan_text.TEXT_TYPE, plan_embed.EMBED_TYPE, plan_navtree.NAVIGATOR_TYPE}  # items that read no model field


def cmd_add(args: argparse.Namespace) -> int:
    envelope = json.loads(Path(args.definition).read_text(encoding="utf-8"))
    spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    text_only = isinstance(spec, dict) and isinstance(spec.get("charts"), list) and spec["charts"] and all(
        isinstance(c, dict) and c.get("type") in MODEL_FREE_TYPES for c in spec["charts"])
    if not args.fields and not args.no_model_check and not text_only:
        raise ChartSpecError("pass --fields (the output of the fields command) so every field is checked "
                             "against the model")
    catalog = json.loads(Path(args.fields).read_text(encoding="utf-8")) if args.fields else None
    body, report = add_charts(envelope, spec, catalog=catalog)
    Path(args.out).write_text(json.dumps(body), encoding="utf-8")
    print(json.dumps({"out": args.out, "charts": report}, indent=1))
    return 0


def cmd_visuals(args: argparse.Namespace) -> int:
    envelope = json.loads(Path(args.definition).read_text(encoding="utf-8"))
    found = sheet_visuals(envelope, args.sheet)
    if not found:
        print("no visuals on " + (f"sheet {args.sheet!r}" if args.sheet else "any Intelligence sheet"))
    for v in found:
        region = "r{1}c{0}:r{3}c{2}".format(*v["region"]) if v["region"] else "no position"
        label = v["title"] or v["name"] or "(untitled)"
        print(f"{v['sheet']!r} {v['visualId']} {v['chartType'] or v['registration']} {label!r} {region} "
              f"fields: {', '.join(v['fields']) or '-'}")
    return 0


def cmd_edit(args: argparse.Namespace) -> int:
    envelope = json.loads(Path(args.definition).read_text(encoding="utf-8"))
    spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    adds = isinstance(spec, dict) and spec.get("charts")
    needs_model = (adds and not all(isinstance(c, dict) and c.get("type") in MODEL_FREE_TYPES for c in spec["charts"])) \
        or any(isinstance(e, dict) and e.get("op") == "field" for e in (spec.get("edits") or []) if isinstance(spec, dict))
    if needs_model and not args.fields and not args.no_model_check:
        raise ChartSpecError("pass --fields (the output of the fields command) so every added or changed field is "
                             "checked against the model")
    catalog = json.loads(Path(args.fields).read_text(encoding="utf-8")) if args.fields else None
    body, report = edit_visuals(envelope, spec, catalog=catalog)
    Path(args.out).write_text(json.dumps(body), encoding="utf-8")
    print(json.dumps({"out": args.out, "changes": report}, indent=1))
    return 0


def cmd_filters(args: argparse.Namespace) -> int:
    envelope = json.loads(Path(args.definition).read_text(encoding="utf-8"))
    body, report, slicers = chart_filters(envelope, args.sheet, repair=bool(args.out))
    if body is not None:
        Path(args.out).write_text(json.dumps(body), encoding="utf-8")
    open_problems = [e for e in report if (e.get("remaining") if args.out else e["problems"])]
    print(json.dumps({"out": args.out if body is not None else None, "dryRun": not args.out, "charts": report,
                      "contextSlicers": slicers}, indent=1))
    return 1 if open_problems or slicers else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    find = sub.add_parser("find", help="read-only: resolve a workspace name, and a Plan name in it, to ids "
                                       "(lists the workspace's Plans when no Plan name is given)")
    find.add_argument("--workspace-name", required=True, help="the workspace's display name")
    find.add_argument("--plan-name", help="the Plan's display name")
    find.set_defaults(func=cmd_find)
    getdef = sub.add_parser("getdef", help="Get Definition of a Plan, sent once, and save the result")
    getdef.add_argument("--workspace", required=True, help="workspace id (GUID)")
    getdef.add_argument("--plan", required=True, help="Plan id (GUID)")
    getdef.add_argument("--out", required=True, help="where to save the result, e.g. getdef.json")
    getdef.add_argument("--operation", help="resume waiting on this operation id instead of sending a request")
    getdef.add_argument("--timeout", type=float, default=POLL_TIMEOUT, help="seconds to wait (default 600)")
    getdef.set_defaults(func=cmd_getdef)
    create = sub.add_parser("create", help="create a Plan, sent once, optionally with its definition.json")
    create.add_argument("--workspace", required=True, help="workspace id (GUID)")
    create.add_argument("--name", help="the new Plan's display name")
    create.add_argument("--description", help="optional description")
    create.add_argument("--definition", help="path to a definition.json file to send, e.g. the semantic model binding")
    create.add_argument("--out", help="where to save the created item (JSON)")
    create.add_argument("--operation", help="resume waiting on this operation id instead of sending the create")
    create.add_argument("--timeout", type=float, default=POLL_TIMEOUT, help="seconds to wait (default 600)")
    create.set_defaults(func=cmd_create)
    update = sub.add_parser("update", help="Update Definition of a Plan with the body add wrote, sent once")
    update.add_argument("--workspace", required=True, help="workspace id (GUID)")
    update.add_argument("--plan", required=True, help="Plan id (GUID)")
    update.add_argument("--body", help="the Update Definition body, e.g. body.json from add")
    update.add_argument("--operation", help="resume waiting on this operation id instead of sending the update")
    update.add_argument("--timeout", type=float, default=POLL_TIMEOUT, help="seconds to wait (default 600)")
    update.set_defaults(func=cmd_update)
    rename = sub.add_parser("rename", help="rename a Plan and/or set its description, sent once, then read back")
    rename.add_argument("--workspace", required=True, help="workspace id (GUID)")
    rename.add_argument("--plan", required=True, help="Plan id (GUID)")
    rename.add_argument("--name", help="the new display name")
    rename.add_argument("--description", help="the new description")
    rename.set_defaults(func=cmd_rename)
    delete = sub.add_parser("delete", help="delete a Plan (permanent), sent once, then confirm it reads back 404")
    delete.add_argument("--workspace", required=True, help="workspace id (GUID)")
    delete.add_argument("--plan", required=True, help="Plan id (GUID)")
    delete.set_defaults(func=cmd_delete)
    types_cmd = sub.add_parser("types", help="list chart types and their buckets")
    types_cmd.add_argument("--family", help="only types whose family, id or name contains this text, e.g. 'pie' or 'card'")
    types_cmd.set_defaults(func=cmd_types)
    add = sub.add_parser("add", help="add charts to a sheet and write the Update Definition body")
    fields = sub.add_parser("fields", help="list the bound model's columns and measures (read-only)")
    fields.add_argument("--definition", required=True, help="Get Definition result JSON")
    fields.add_argument("--out", required=True, help="where to save the full field list (JSON)")
    fields.add_argument("--search", help="only show fields whose table or name contains this text")
    fields.add_argument("--include-hidden", action="store_true", help="also show hidden fields")
    fields.set_defaults(func=cmd_fields)
    add.add_argument("--definition", required=True, help="Get Definition result JSON")
    add.add_argument("--fields", help="output of the fields command; every field is checked against it")
    add.add_argument("--no-model-check", action="store_true",
                     help="skip the model check (only when the model cannot be queried and the user named exact fields)")
    add.add_argument("--spec", required=True, help="chart request JSON")
    add.add_argument("--out", required=True, help="where to write the Update Definition body")
    add.set_defaults(func=cmd_add)
    visuals_cmd = sub.add_parser("visuals", help="list the visuals on the Intelligence sheets (offline)")
    visuals_cmd.add_argument("--definition", required=True, help="Get Definition result JSON")
    visuals_cmd.add_argument("--sheet", help="only this sheet (displayName or recordGuid)")
    visuals_cmd.set_defaults(func=cmd_visuals)
    edit = sub.add_parser("edit", help="move, resize, retype or retitle existing visuals (and add charts) "
                                       "and write the Update Definition body")
    edit.add_argument("--definition", required=True, help="Get Definition result JSON")
    edit.add_argument("--spec", required=True, help="edit request JSON: sheet, edits, optional charts")
    edit.add_argument("--fields", help="output of the fields command; needed when the spec adds charts")
    edit.add_argument("--no-model-check", action="store_true",
                      help="skip the model check for added charts (only when the model cannot be queried)")
    edit.add_argument("--out", required=True, help="where to write the Update Definition body")
    edit.set_defaults(func=cmd_edit)
    flt = sub.add_parser("filters", help="check every chart's and KPI card's filter cards (offline); with "
                                         "--out, add missing cards, drop stale generated ones and write the body")
    flt.add_argument("--definition", required=True, help="Get Definition result JSON")
    flt.add_argument("--sheet", help="only this Intelligence sheet (displayName or recordGuid)")
    flt.add_argument("--out", help="where to write the Update Definition body (leave out to only check)")
    flt.set_defaults(func=cmd_filters)
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except ChartSpecError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
