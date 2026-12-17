"""Build Plan text box visuals (titles, callouts, footers) for an Intelligence sheet.

A text box is registered on the sheet as BI_TEXT and saved with visualType 202. Its words are a
serialized rich-text editor state in visualState.text, the same form the Plan editor saves (checked
live against UI-saved text boxes). It has no model fields.

Used by plan_chart.py (spec entries with "type": "TEXT"); importable on its own.
"""

from __future__ import annotations

import json
import re
from typing import Any

TEXT_TYPE = "TEXT"
TEXT_VISUAL_TYPE = 202
TEXT_REGISTRATION = "BI_TEXT"
MAX_CHARS = 400
HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")

# style -> one entry per line: (font px, bold, colour). The last entry repeats for extra lines.
STYLES = {
    "title": [(24, True, "#252423"), (14, False, "#605E5C")],  # insight title, then an optional subtitle
    "callout": [(14, False, "#252423")],
    "footer": [(11, False, "#605E5C")],
}
MAX_LINES = {"title": 2, "callout": 4, "footer": 2}

# The editor's own text box styling: white background, no border, no padding.
VISUAL_STYLES = {
    "background": {"backgroundColor": "#FFFFFF", "isEnabled": True},
    "border": {"color": "#DDDDDD", "isEnabled": False, "side": "all", "width": 1},
    "cornerRadius": {"isCustomCornerRadius": False, "isEnabled": True, "radiusBottomLeft": 0,
                     "radiusBottomRight": 0, "radiusTopLeft": 0, "radiusTopRight": 0},
    "isTooltipEnabled": True,
    "padding": {"bottomPadding": 0, "isCustomPaddingSize": False, "isEnabled": True, "leftPadding": 0,
                "rightPadding": 0, "topPadding": 0},
    "rotation": {"isEnabled": False, "transform": 0},
    "shadow": {"angle": 135, "blur": 12, "color": "#000000", "distance": 10, "isEnabled": False,
               "opacity": 16, "placement": "outer", "side": "bottom", "width": 3},
    "tooltipPageId": "auto",
    "tooltipStyle": {"backgroundColor": "#FFFFFF", "bold": False, "fontFamily": "Segoe UI", "fontSize": 12,
                     "italic": False, "labelColor": "#252423", "underline": False, "valueColor": "#252423"},
    "tooltipType": "default",
}


class TextSpecError(ValueError):
    pass


FONTS = ("Arial",)  # opt-in; without a font the text box uses the editor's own font
FONT_CSS = re.compile(r"font-family\s*:[^;]*;?\s*", re.I)


def _font_css(font: str | None) -> str:
    if font is None:
        return ""
    if font not in FONTS:
        raise TextSpecError(f"font {font!r} is not supported; only {list(FONTS)} (leave it out for the editor's font)")
    return f"font-family: {font};"


def text_content(text: str, style: str = "title", color: str | None = None, font: str | None = None) -> str:
    """Serialized editor state for `text`; each line of `text` is one paragraph."""
    if style not in STYLES:
        raise TextSpecError(f"text style {style!r} is not one of {sorted(STYLES)}")
    if not isinstance(text, str) or not text.strip():
        raise TextSpecError("a text box needs non-empty 'text'")
    if len(text) > MAX_CHARS:
        raise TextSpecError(f"text is {len(text)} characters; keep a text box to {MAX_CHARS} or fewer")
    if color is not None and not (isinstance(color, str) and HEX.match(color)):
        raise TextSpecError(f"color {color!r} must be a hex colour like #1F2937")
    lines = [line.strip() for line in text.split("\n") if line.strip()]
    if len(lines) > MAX_LINES[style]:
        raise TextSpecError(f"a {style} takes at most {MAX_LINES[style]} lines; got {len(lines)}")
    blocks = []
    for i, line in enumerate(lines):
        px, bold, default_color = STYLES[style][min(i, len(STYLES[style]) - 1)]
        css = (f"{_font_css(font)}font-size: {px}px;color: {color if color and i == 0 else default_color};"
               "line-height: 1.5;")
        run = {"detail": 0, "format": 1 if bold else 0, "mode": "normal", "style": css, "text": line,
               "type": "text", "version": 1}
        blocks.append({"children": [run], "direction": None, "format": "", "indent": 0, "type": "paragraph",
                       "version": 1, "textFormat": 1 if bold else 0, "textStyle": css})
    root = {"children": blocks, "direction": None, "format": "", "indent": 0, "type": "root", "version": 1}
    return json.dumps({"root": root}, separators=(",", ":"), ensure_ascii=False)


def text_properties(spec: dict, position: dict, size: dict, layer: int, title: str) -> dict:
    """The `properties` object of a text box's properties.json."""
    extra = set(spec) - {"type", "text", "style", "color", "font", "title", "region", "position", "size"}
    if extra:
        raise TextSpecError(f"a text box takes no {sorted(extra)} (text boxes have no model fields)")
    return {
        "advanceLookup": [],
        "dimension": {"height": size["height"], "width": size["width"]},
        "layerProperties": {"layerProperties": {"groupIds": [], "isHidden": False, "name": title}, "order": layer},
        "pivotAssignments": [],
        "position": {"x": position["x"], "y": position["y"]},
        "splitByCategory": {"pivotValueAssignments": [], "splitByCategoryAssignments": [],
                            "splitByCategoryItems": [], "splitByDelimiter": "-"},
        "superFilterAssignments": [],
        "visualState": {"text": text_content(spec.get("text"), spec.get("style", "title"), spec.get("color"),
                                             spec.get("font"))},
        "visualStyles": json.loads(json.dumps(VISUAL_STYLES)),
        "visualType": TEXT_VISUAL_TYPE,
    }


def plain_text(content: Any) -> str:
    """Read the words back out of a serialized editor state (for readback checks)."""
    root = json.loads(content)["root"] if isinstance(content, str) else content["root"]
    return "\n".join("".join(r.get("text", "") for r in b.get("children", [])) for b in root.get("children", []))


def set_font(content: Any, font: str) -> tuple[str, int]:
    """Give every run and paragraph of a saved text box `font` (other style settings kept).
    Returns (new serialized state, number of runs changed). A missing or unsupported font is refused, so an
    edit without one never strips the saved font."""
    if font not in FONTS:
        raise TextSpecError(f"font {font!r} is not supported; 'font' needs one of {list(FONTS)}")
    css = _font_css(font)
    state = json.loads(content) if isinstance(content, str) else None
    if not isinstance(state, dict) or not isinstance(state.get("root"), dict):
        raise TextSpecError("the text box's saved text is not the editor's rich-text state; it is not changed")
    changed = 0

    def visit(node: Any) -> None:
        nonlocal changed
        if isinstance(node, dict):
            for key in ("style", "textStyle"):
                if isinstance(node.get(key), str) and (key == "textStyle" or node.get("type") == "text"):
                    restyled = css + FONT_CSS.sub("", node[key])
                    if restyled != node[key]:
                        node[key] = restyled
                        changed += key == "style"
            for child in node.get("children") or []:
                visit(child)

    visit(state["root"])
    return json.dumps(state, separators=(",", ":"), ensure_ascii=False), changed
