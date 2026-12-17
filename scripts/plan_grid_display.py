"""How a Planning grid displays: number scaling, header text and height, typography, sizing and measure
cards at All (a module of plan_planning.py ``format``).

Everything here is Planning grid state in the grid visual's ``properties.json``:

- scaling: one ``{"format": {"13": "auto"}, "order": n}`` operation per numeric column in
  ``visualState.formatConfig.measure[<column id>]`` (the editor's per-column Auto). ``autoFixed`` is the
  grid-wide ``numberFormatting.scalingFactor`` and is never written here.
- header: one TEXT element in ``visualState.chartCustomTitle.customTitle.elements`` with the title, an
  optional description and an optional legend of column roles; ``showHeaderFooter`` true. Its height is
  fitted to the text and kept equal in all four places (``customTitleHeight``, ``containerMeta.height``,
  the element's ``dimension.height`` as a string and ``layout.h`` = height / 10). The role colours are
  text-colour operations (``"3"``) per column. ``headerFooterConfig`` is never written.
- typography: merged into a complete ``globalStyles`` (never a fragment).
- sizing: ``measureAttributes[<id>].width``, ``layoutSizes``, ``globalStyles.rowHeight``,
  ``row_height_config``, ``auto_fit_options.wrapCols`` and ``gridStyles.indentSpacing``.

The header height uses Arial character widths (assets/planning/arial-metrics.json), so it is an estimate:
check the rendered header. Standard library only.
"""

from __future__ import annotations

import copy
import html
import json
import math
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from plan_chart import ChartSpecError
import plan_grid_format

ASSETS = Path(__file__).resolve().parent.parent / "assets" / "planning"
METRICS_ASSET = ASSETS / "arial-metrics.json"
GRID_ASSET = ASSETS / "grid-state.json"
SCALING, PERCENT, TEXT_COLOR = "13", "10", "3"
HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")
FONTS = {"Arial": "Arial"}  # "Segoe UI" maps to the editor's own default stack (read from the asset)
HEADER_KEYS = {"title", "description", "legend", "width", "font"}
HEADER_REFUSED = {"image", "logo", "picture", "chart", "kpi", "card", "headerFooterConfig", "footer"}
HEADER_REFUSAL = ("the header holds one text element here; images, logos, charts, KPI cards and footers in the "
                  "header are not supported")
TYPOGRAPHY_KEYS = {"font", "size", "headerSize", "headerColor", "textColor"}
SIZING_KEYS = {"measureWidths", "columnWidth", "labelWidth", "widthPreference", "rowHeight", "subtotalHeight",
               "wrap", "indent"}
DEFAULT_SIZE = 13.0  # px of header text with no font-size of its own
EDGE = 32  # px the header keeps free on the left and right
MIN_HEIGHT, MAX_HEIGHT = 30, 400
# Column roles in the header legend and their text colours (this skill's own palette).
ROLES = {
    "input": ("Input", "#9A5B00"),
    "formula": ("Formula", "#6A3D9A"),
    "model": ("Model value", "#1F4E79"),
    "linked": ("From another sheet", "#00695C"),
}


def load_metrics(path: Path = METRICS_ASSET) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _base_state() -> dict:
    return json.loads(GRID_ASSET.read_text(encoding="utf-8"))["base"]


def _state(props: dict) -> dict:
    return props.setdefault("properties", {}).setdefault("visualState", {})


def _object(state: dict, key: str) -> dict:
    value = state.get(key)
    if value is not None and not isinstance(value, dict):
        raise ChartSpecError(f"the grid's saved {key} is not an object; it is not changed by this script")
    return dict(value or {})


def _whole(where: str, value: Any, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        raise ChartSpecError(f"{where} must be a whole number from {low} to {high}; got {value!r}")
    return value


# ---------------------------------------------------------------- formatConfig operations

def _operations(state: dict) -> tuple[dict, dict, int]:
    """(formatConfig, its measure map, next free order), with every existing operation kept."""
    config = _object(state, "formatConfig")
    orders = [e.get("order") for scope in config.values() if isinstance(scope, dict)
              for entries in scope.values() if isinstance(entries, list) for e in entries if isinstance(e, dict)]
    if any(type(n) is not int or n < 0 for n in orders):
        raise ChartSpecError("the grid's formatConfig has an operation without a whole-number order")
    size = config.get("formatSize", 0)
    if type(size) is not int or size < 0:
        raise ChartSpecError("the grid's formatConfig.formatSize is not a whole number")
    measures = config.get("measure")
    if measures is not None and not isinstance(measures, dict):
        raise ChartSpecError("the grid's saved formatConfig.measure is not an object")
    config["measure"] = {k: list(v) for k, v in (measures or {}).items()}
    state["formatConfig"] = config
    return config, config["measure"], max([size, *[n + 1 for n in orders]])


def _has(entries: list, key: str) -> Any:
    found = [e["format"][key] for e in sorted((e for e in entries if isinstance(e, dict)
                                               and isinstance(e.get("format"), dict) and key in e["format"]),
                                              key=lambda e: e.get("order", 0))]
    return found[-1] if found else None


# ---------------------------------------------------------------- scaling (F22)

def set_scaling(props: dict, data_input: dict | None, value: Any) -> dict:
    """Per-column Auto scaling (operation 13 'auto') on numeric columns; existing scaling and percent kept."""
    if value == "autoFixed":
        raise ChartSpecError("'scaling': autoFixed is the grid-wide setting and is not written; this option sets "
                             "each numeric column to Auto ('auto')")
    columns = plan_grid_format._numeric_columns(props, data_input)
    if value == "auto":
        targets = [c for c in columns if c["numeric"]]
    elif isinstance(value, list) and value and all(isinstance(v, str) for v in value):
        targets = [plan_grid_format._resolve(columns, v, "scaling", "'scaling'") for v in value]
    else:
        raise ChartSpecError("'scaling' must be \"auto\" (every numeric column) or a list of column headers")
    state = _state(props)
    config, measures, order = _operations(state)
    report = {"auto": [], "kept": []}
    for column in targets:
        entries = measures.setdefault(column["id"], [])
        if _has(entries, SCALING) is not None:
            report["kept"].append({"column": column["label"], "scaling": _has(entries, SCALING)})
        elif _has(entries, PERCENT):
            report["kept"].append({"column": column["label"], "scaling": "percent"})
        else:
            entries.append({"format": {SCALING: "auto"}, "order": order})
            order += 1
            report["auto"].append(column["label"])
        if not entries:
            del measures[column["id"]]
    config["formatSize"] = order
    return report


# ---------------------------------------------------------------- measure cards at All (F22)

def reset_measure_cards(props: dict) -> dict:
    """Add missing measure cards, then clear every measure card's selection to All; Context and other cards kept."""
    added = plan_grid_format.add_measure_cards(props, True)
    cleared = []
    for card in props["properties"].get("superFilterAssignments") or []:
        if not isinstance(card, dict) or not card.get("isDefaultMeasure") or card.get("isContextDimension"):
            continue
        configuration = card.setdefault("configuration", {})
        bounds = configuration.get("alphaNumericValues") or {}
        if card.get("filter") or any(bounds.get(k) is not None for k in ("minValue", "maxValue", "equalValue")):
            cleared.append(configuration.get("name"))
        card["filter"] = []
        configuration["alphaNumericValues"] = {"equalValue": None, "maxValue": None, "minValue": None}
    return {"added": added["added"], "cleared": cleared}


# ---------------------------------------------------------------- typography and sizing (F22)

def set_typography(props: dict, request: Any) -> dict:
    """Grid font, size, header size and colours, merged into a complete globalStyles."""
    if not isinstance(request, dict) or not request or set(request) - TYPOGRAPHY_KEYS:
        raise ChartSpecError(f"'typography' takes any of {sorted(TYPOGRAPHY_KEYS)}")
    base = _base_state()["globalStyles"]
    fonts = {**FONTS, "Segoe UI": base["fontFamily"]}
    changes: dict[str, Any] = {}
    if "font" in request:
        if request["font"] not in fonts:
            raise ChartSpecError(f"'typography' font must be one of {sorted(fonts)}; got {request['font']!r}")
        changes["fontFamily"] = fonts[request["font"]]
    if "size" in request:
        changes["fontSize"] = str(_whole("'typography' size", request["size"], 8, 32))
    if "headerSize" in request:
        size = _whole("'typography' headerSize", request["headerSize"], 8, 32)
        changes["headerFontSize"] = f"{size}px"
    for key, wire in (("headerColor", "headerFontColor"), ("textColor", "textColor")):
        if key in request:
            if not isinstance(request[key], str) or not HEX.match(request[key]):
                raise ChartSpecError(f"'typography' {key} must be a hex colour like #1F4E79; got {request[key]!r}")
            changes[wire] = request[key]
    state = _state(props)
    current = _object(state, "globalStyles")
    state["globalStyles"] = {**base, **current, **changes}
    report = {k: {"from": current.get(k, base.get(k)), "to": v} for k, v in changes.items()}
    own = [m for m, entries in ((state.get("formatConfig") or {}).get("measure") or {}).items()
           if isinstance(entries, list) and _has(entries, "4") is not None]
    if "fontFamily" in changes and own:
        report["note"] = f"columns {own} have their own font, which is kept and shows instead"
    return report


def set_sizing(props: dict, data_input: dict | None, request: Any) -> dict:
    if not isinstance(request, dict) or not request or set(request) - SIZING_KEYS:
        raise ChartSpecError(f"'sizing' takes any of {sorted(SIZING_KEYS)}")
    state = _state(props)
    base = _base_state()
    report: dict[str, Any] = {}
    if "measureWidths" in request:
        widths = request["measureWidths"]
        if not isinstance(widths, dict) or not widths:
            raise ChartSpecError("'sizing' measureWidths must map column headers to pixel widths")
        columns = plan_grid_format._numeric_columns(props, data_input)
        attributes = _object(state, "measureAttributes")
        for header, width in widths.items():
            hits = [c for c in columns if str(c["label"]).strip().lower() == str(header).strip().lower()]
            if len(hits) != 1:
                raise ChartSpecError(f"'sizing' measureWidths: {header!r} is not one column of this grid; columns "
                                     f"are {[c['label'] for c in columns]}")
            entry = attributes.get(hits[0]["id"])
            attributes[hits[0]["id"]] = {**(entry if isinstance(entry, dict) else {}),
                                         "width": _whole(f"'sizing' width of {header!r}", width, 20, 1000)}
        state["measureAttributes"] = attributes
        report["measureWidths"] = widths
    layout = {}
    if "columnWidth" in request:
        layout["tableWidth"] = _whole("'sizing' columnWidth", request["columnWidth"], 20, 1000)
    if "labelWidth" in request:
        layout["labelWidth"] = _whole("'sizing' labelWidth", request["labelWidth"], 20, 1000)
    if "widthPreference" in request:
        if request["widthPreference"] not in ("measure", "column"):
            raise ChartSpecError("'sizing' widthPreference must be 'measure' or 'column'")
        layout["preferedWidthSelection"] = request["widthPreference"]
    if layout:
        state["layoutSizes"] = {**base["layoutSizes"], **_object(state, "layoutSizes"), **layout}
        report["layoutSizes"] = layout
    heights = {}
    if "rowHeight" in request:
        heights["default_row_height"] = _whole("'sizing' rowHeight", request["rowHeight"], 16, 200)
        state["globalStyles"] = {**base["globalStyles"], **_object(state, "globalStyles"),
                                 "rowHeight": heights["default_row_height"]}
    if "subtotalHeight" in request:
        heights["sub_total_row_height"] = _whole("'sizing' subtotalHeight", request["subtotalHeight"], 16, 200)
    if heights:
        config = _object(state, "row_height_config")
        config.setdefault("row_level_height", [])
        state["row_height_config"] = {**config, **heights}
        report["rowHeights"] = heights
    if "wrap" in request:
        if not isinstance(request["wrap"], bool):
            raise ChartSpecError("'sizing' wrap must be true or false")
        state["auto_fit_options"] = {**_object(state, "auto_fit_options"), "wrapCols": request["wrap"]}
        report["wrap"] = request["wrap"]
    if "indent" in request:
        state["gridStyles"] = {**base["gridStyles"], **_object(state, "gridStyles"),
                               "indentSpacing": _whole("'sizing' indent", request["indent"], 0, 60)}
        report["indent"] = request["indent"]
    return report


# ---------------------------------------------------------------- header text and fitted height (F22, F23)

class _Runs(HTMLParser):
    """Paragraphs of (text, px, bold) runs from a header's HTML."""
    BLOCKS = {"p", "div", "li", "h1", "h2", "h3", "h4", "ul", "ol"}
    VOID = {"br", "img", "hr", "input", "meta", "link"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack = [(DEFAULT_SIZE, False)]
        self.paragraphs: list[list] = [[]]

    def _break(self) -> None:
        if self.paragraphs[-1]:
            self.paragraphs.append([])

    def handle_starttag(self, tag, attrs):
        if tag == "br":
            self._break()
            return
        if tag in self.VOID:
            return
        if tag in self.BLOCKS:
            self._break()
        size, bold = self.stack[-1]
        style = dict(attrs).get("style") or ""
        found = re.search(r"font-size\s*:\s*([\d.]+)px", style)
        if found:
            size = float(found.group(1))
        weight = re.search(r"font-weight\s*:\s*(bold|[6-9]00)", style)
        self.stack.append((size, bold or tag in ("strong", "b") or bool(weight)))

    def handle_endtag(self, tag):
        if tag in self.VOID:
            return
        if len(self.stack) > 1:
            self.stack.pop()
        if tag in self.BLOCKS:
            self._break()

    def handle_data(self, data):
        if data:
            self.paragraphs[-1].append((data, *self.stack[-1]))


def _advance(text: str, size: float, bold: bool, metrics: dict) -> float:
    table = metrics["bold" if bold else "regular"]
    units = sum(table.get(ch, metrics["wide"] if ord(ch) >= 0x2E80 else metrics["fallback"]) for ch in text)
    return units * size / metrics["unitsPerEm"]


def fitted_height(content: str, width: float, metrics: dict | None = None) -> dict:
    """The header height for `content` at `width` pixels: wrapped lines x largest size x line height per
    paragraph, plus max(8, 8%) and rounded up to the 10-pixel grid."""
    metrics = metrics or load_metrics()
    usable = width - EDGE
    if usable <= 0:
        raise ChartSpecError(f"the header is {width} px wide; it needs more than {EDGE} px")
    parser = _Runs()
    parser.feed(content)
    parser.close()
    lines_per, height = [], 0.0
    for paragraph in parser.paragraphs:
        if not "".join(t for t, _, _ in paragraph).strip():
            continue
        lines, x = 1, 0.0
        for text, size, bold in paragraph:
            for token in re.findall(r"\s+|\S+", text):
                if token.isspace():
                    x += _advance(" ", size, bold, metrics) if x else 0.0
                    continue
                w = _advance(token, size, bold, metrics)
                if x and x + w > usable:
                    lines, x = lines + 1, 0.0
                if w > usable:  # one long word breaks across lines
                    lines += int(w // usable)
                    w = w % usable
                x += w
        size_ = max(size for _, size, _ in paragraph)
        lines_per.append(lines)
        height += lines * size_ * metrics["lineHeight"]
    content_height = math.ceil(height)
    total = math.ceil((content_height + max(8, math.ceil(content_height * 0.08))) / 10) * 10
    return {"height": max(MIN_HEIGHT, total), "contentHeight": content_height, "lines": lines_per,
            "width": width, "estimate": "Arial character widths; check the rendered header"}


def _title(state: dict) -> tuple[dict, dict]:
    title = state.get("chartCustomTitle")
    canvas = title.get("customTitle") if isinstance(title, dict) else None
    if not isinstance(canvas, dict) or not isinstance(canvas.get("elements"), list):
        raise ChartSpecError("the grid has no saved header (chartCustomTitle.customTitle); fill the grid with "
                             "add-grid first")
    return title, canvas


def _single_element(canvas: dict) -> dict | None:
    elements = canvas.get("elements") if isinstance(canvas.get("elements"), list) else []
    if len(elements) > 1 or (elements and (not isinstance(elements[0], dict)
                                           or elements[0].get("type") not in ("TEXT", "DEFAULT_TITLE"))):
        kinds = [e.get("type") if isinstance(e, dict) else type(e).__name__ for e in elements]
        raise ChartSpecError(f"the saved header has elements {kinds} (an image, chart or several boxes); only a "
                             "header with one text element is changed here, so change this one in the editor")
    return elements[0] if elements else None


def sync_heights(title: dict, canvas: dict, height: int, strict: bool = True) -> dict:
    """Write one height in all four places; returns the old values. With strict=False a header of several
    elements (made in the editor) keeps its elements' own heights and only the outer two change."""
    try:
        element = _single_element(canvas)
    except ChartSpecError:
        if strict:
            raise
        element = None
    meta = canvas.setdefault("containerMeta", {})
    before = {"customTitleHeight": title.get("customTitleHeight"), "containerMeta": meta.get("height")}
    title["customTitleHeight"] = height
    meta["height"] = height
    if element is not None:
        before["element"] = (element.get("dimension") or {}).get("height")
        element.setdefault("dimension", {})["height"] = str(height)
        element.setdefault("layout", {})["h"] = height // 10
    return before


def _width(canvas: dict, element: dict | None, request: Any) -> int:
    if request is not None:
        return _whole("the header width", request, 100, 4000)
    candidates = [(canvas.get("containerMeta") or {}).get("width")]
    try:
        candidates.append(int(float((element or {}).get("dimension", {}).get("width"))))
    except (TypeError, ValueError):
        pass
    sizes = [int(c) for c in candidates if isinstance(c, (int, float)) and not isinstance(c, bool) and c > 0]
    return max(sizes) if sizes else 1552


def fit_header(props: dict, request: dict) -> dict:
    """Fit the saved TEXT header's height to its text (header {"fit": true, "width": optional px})."""
    if set(request) - {"fit", "width"} or request.get("fit") is not True:
        raise ChartSpecError("'header' fit takes {\"fit\": true} and an optional 'width' in pixels")
    state = _state(props)
    title, canvas = _title(state)
    element = _single_element(canvas)
    if element is None or element.get("type") != "TEXT" or not isinstance(element.get("content"), str):
        raise ChartSpecError("'header' fit: the header is the editor's default title, which shows field names when "
                             "the grid loads; write the header text with 'headerText' (it is fitted then)")
    sizing = fitted_height(element["content"], _width(canvas, element, request.get("width")))
    if sizing["height"] > MAX_HEIGHT:
        raise ChartSpecError(f"the header text needs {sizing['height']} px, more than {MAX_HEIGHT}; shorten it")
    before = sync_heights(title, canvas, sizing["height"])
    return {"from": before, "to": sizing["height"], "sizing": sizing}


def column_roles(props: dict, data_input: dict | None) -> dict:
    """Column id -> role (input, formula, model, linked) from the saved column kinds and value sources."""
    linked = {str(a.get("measureGuid")) for a in props.get("properties", {}).get("pivotAssignments") or []
              if a.get("sourceType") in ("Visual", "BlendMeasure", "InfoBridge")}
    records = {str(c.get("measureGuid")): c for c in (data_input or {}).get("columns", [])}
    roles = {}
    for column in plan_grid_format.grid_columns(props, data_input):
        kind = ((records.get(column["id"]) or {}).get("columnMeta") or {}).get("measure_type") or {}
        if "VisualColumn" in kind and isinstance(kind["VisualColumn"], dict):
            kind = kind["VisualColumn"]
        if column["id"] in linked:
            roles[column["id"]] = "linked"
        elif "Formula" in kind:
            roles[column["id"]] = "formula"
        elif "DataInput" in kind or "Forecast" in kind:
            roles[column["id"]] = "input"
        else:
            roles[column["id"]] = "model"
    return roles


def header_html(title: str, description: str | None, roles: list[str], font: str | None) -> str:
    family = "font-family: Arial; " if font == "Arial" else ""

    def span(text: str, px: int, extra: str = "") -> str:
        return f'<span style="{family}font-size: {px}px;{extra}">{text}</span>'

    out = [f"<p>{span('<strong>' + html.escape(title) + '</strong>', 18)}</p>"]
    if description:
        out.append(f"<p>{span(html.escape(description), 13)}</p>")
    if roles:
        keys = " &nbsp; ".join(
            f'<span style="color: {ROLES[r][1]};"><strong>{html.escape(ROLES[r][0])}</strong></span>' for r in roles)
        out.append(f"<p>{span(keys, 12)}</p>")
    return "".join(out)


def header_text(props: dict, data_input: dict | None, request: Any) -> dict:
    """One TEXT header (title, optional description and role legend), its fitted height and role colours."""
    if not isinstance(request, dict):
        raise ChartSpecError("'headerText' must be {\"title\": ..., \"description\": ..., \"legend\": true}")
    refused = set(request) & HEADER_REFUSED
    if refused:
        raise ChartSpecError(f"'headerText' {sorted(refused)}: {HEADER_REFUSAL}")
    if set(request) - HEADER_KEYS:
        raise ChartSpecError(f"'headerText' takes {sorted(HEADER_KEYS)}")
    title_text = request.get("title")
    if not isinstance(title_text, str) or not title_text.strip() or len(title_text) > 120:
        raise ChartSpecError("'headerText' title must be non-empty text of 120 characters or fewer")
    description = request.get("description")
    if description is not None and (not isinstance(description, str) or len(description) > 400):
        raise ChartSpecError("'headerText' description must be text of 400 characters or fewer")
    legend = request.get("legend", False)
    if not isinstance(legend, bool):
        raise ChartSpecError("'headerText' legend must be true or false")
    font = request.get("font")
    if font not in (None, "Arial"):
        raise ChartSpecError("'headerText' font takes only \"Arial\"; leave it out for the grid's own font")
    state = _state(props)
    title, canvas = _title(state)
    element = copy.deepcopy(_single_element(canvas) or {})
    roles = column_roles(props, data_input) if legend else {}
    used = [r for r in ROLES if r in roles.values()]
    content = header_html(title_text.strip(), (description or "").strip() or None, used, font)
    width = _width(canvas, element, request.get("width"))
    sizing = fitted_height(content, width)
    if sizing["height"] > MAX_HEIGHT:
        raise ChartSpecError(f"the header text needs {sizing['height']} px, more than {MAX_HEIGHT}; shorten it")
    ident = element.get("id") or "left-col"
    layout = element.get("layout") if isinstance(element.get("layout"), dict) else {}
    element.update(type="TEXT", id=ident, content=content, align="left", verticalAlign="TOP",
                   position={"left": 0, "top": 0}, dimension={"width": str(width), "height": "0"},
                   layout={**layout, "i": ident, "x": 0, "y": 0, "w": layout.get("w", 32), "static": False})
    canvas.update(elements=[element], layout=ident, layoutType="CUSTOM", containerPosition="top")
    canvas["containerMeta"] = {**(canvas.get("containerMeta") or {}), "width": width}
    sync_heights(title, canvas, sizing["height"])
    state["showHeaderFooter"] = True
    colours = []
    if legend:
        _, measures, order = _operations(state)
        labels = {c["id"]: c["label"] for c in plan_grid_format.grid_columns(props, data_input)}
        for ident_, role in roles.items():
            entries = measures.setdefault(ident_, [])
            if _has(entries, TEXT_COLOR) is not None:
                colours.append({"column": labels.get(ident_), "role": role, "kept": _has(entries, TEXT_COLOR)})
            else:
                entries.append({"format": {TEXT_COLOR: ROLES[role][1]}, "order": order})
                order += 1
                colours.append({"column": labels.get(ident_), "role": role, "color": ROLES[role][1]})
            if not entries:
                del measures[ident_]
        state["formatConfig"]["formatSize"] = order
    return {"title": title_text.strip(), "description": description, "legend": used, "height": sizing["height"],
            "sizing": sizing, "roleColors": colours,
            "status": "saved; the height is an estimate from Arial widths, so look at the header in the editor"}


def header_problems(state: dict, where: str) -> list[str]:
    """A one-element TEXT header whose text box is taller than the header clips its last lines.

    (customTitleHeight against containerMeta.height is checked in plan_grid_format; editor-made headers keep
    their element heights smaller than the container, so only a taller element is a problem.)"""
    title = state.get("chartCustomTitle")
    canvas = title.get("customTitle") if isinstance(title, dict) else None
    elements = canvas.get("elements") if isinstance(canvas, dict) else None
    if not isinstance(elements, list) or len(elements) != 1 or "customTitleHeight" not in title:
        return []
    element = elements[0]
    if not isinstance(element, dict) or element.get("type") != "TEXT":
        return []
    outer = title["customTitleHeight"]
    try:
        inner = float((element.get("dimension") or {}).get("height"))
    except (TypeError, ValueError):
        return []
    if isinstance(outer, (int, float)) and not isinstance(outer, bool) and inner > outer:
        return [f"{where}: header text box is {inner:g} px tall but customTitleHeight is {outer!r}; the last lines "
                "are clipped (refit with header {\"fit\": true})"]
    return []
