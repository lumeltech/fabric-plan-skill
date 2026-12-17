#!/usr/bin/env python3
"""Build, switch, read and check a Plan's native Home page; plan_chart.py owns all transport.

Native Home is the Plan's landing page. It is not a sheet: it lives in planProperties.json as
properties.almHomeLayout.roles[] (content) and properties.homeLayout.show (visibility). The only
role this script writes is Everyone ("__everyone__"). Shapes come from public Update Definition
probes (December 2026): an Everyone layout and homeLayout.show were saved and read back unchanged,
the Home displayed with no editor save, an ordinary update that sends the Home back keeps it, and
sending roles [] does not clear it.

  set    --definition getdef.json --spec home.json --out body.json
  show   --definition getdef.json --visible true|false --out body.json
  check  --body body.json --definition readback.json
  read   --definition getdef.json

Every command prints a JSON report. A Home is proven saved only by `check` on a readback; this
script never checks how the Home looks in the Plan editor.
"""

from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
import plan_chart
import plan_definition
import plan_sheet

PROPERTIES_PATH = "planProperties.json"
EVERYONE = "__everyone__"
TEXT, CARDS = "text", "preview-cards"
CARD_COLUMNS = (3, 4)
MAX_ITEMS = 6
MAX_TITLE = 150
MAX_DESCRIPTION = 1500
MIN_TEXT_WIDTH = 240  # px; narrower text blocks wrap badly
REFERENCE_WIDTH = 1920  # px; the reference canvas width plan_chart.py also uses
DISPLAY_NOTE = "display not checked: only the Plan editor shows how the Home looks"

_HIDE = ("Home cards list every visible sheet; a visible sheet cannot be left off through the API. "
         "A hidden sheet is left off the cards automatically: offer to hide the sheet with plan_editor.py "
         "(a hidden sheet can be shown again only in the Plan editor)")
_ROLE = ("a Home for one role, group or audience has no public route; plan-cli writes one Home that "
         "everyone sees")
_IMAGE = "images and logos need an uploaded asset and there is no public upload route; offer text and sheet cards"
_LINK = "links are not supported on Home; put the address in the text if the user wants it shown"
_FONT = "Home text uses the product's default font; fonts, sizes, colours and styles are not set"
_SIZE = "Home rows are flexible and sized to their content; widths and heights are not set"
REFUSED = {
    "exclude": _HIDE, "excludeSheets": _HIDE, "hideSheets": _HIDE, "unSelectedEntityIds": _HIDE,
    "sheets": _HIDE,
    "role": _ROLE, "roles": _ROLE, "roleId": _ROLE, "audience": _ROLE, "audiences": _ROLE,
    "group": _ROLE, "groups": _ROLE, "priority": _ROLE,
    "image": _IMAGE, "images": _IMAGE, "logo": _IMAGE, "imageUrl": _IMAGE,
    "link": _LINK, "links": _LINK, "url": _LINK,
    "font": _FONT, "fontFamily": _FONT, "fontSize": _FONT, "style": _FONT, "color": _FONT,
    "bold": _FONT, "italic": _FONT,
    "width": _SIZE, "widths": _SIZE, "height": _SIZE, "heights": _SIZE, "rows": _SIZE, "layout": _SIZE,
}
REFUSED_KINDS = {"image": _IMAGE, "logo": _IMAGE, "header-image-text": _IMAGE, "link": _LINK}


class HomeSpecError(ValueError):
    """The Home request or readback cannot be used safely."""


def require(condition, message):
    if not condition:
        raise HomeSpecError(message)


# ---------------------------------------------------------------- rich text

def lexical(text: str) -> str:
    """Serialized rich-text state for `text`, one paragraph per line, with no font style."""
    paragraphs = []
    for line in text.split("\n"):
        paragraphs.append({
            "children": [{"detail": 0, "format": 0, "mode": "normal", "style": "", "text": line,
                          "type": "text", "version": 1}],
            "direction": None, "format": "", "indent": 0, "type": "paragraph", "version": 1,
            "textFormat": 0, "textStyle": ""})
    root = {"root": {"children": paragraphs, "direction": None, "format": "", "indent": 0, "type": "root",
                     "version": 1}}
    return json.dumps(root, indent=2, ensure_ascii=False)


def lexical_text(value) -> str | None:
    """Plain text of a serialized rich-text state (paragraphs joined by newlines), or None."""
    if not isinstance(value, str):
        return None
    try:
        root = json.loads(value)["root"]
        return "\n".join("".join(str(n.get("text", "")) for n in p.get("children", []) if isinstance(n, dict))
                         for p in root.get("children", []) if isinstance(p, dict))
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


# ---------------------------------------------------------------- spec

def _refuse_keys(value: dict, where: str) -> None:
    for key in value:
        if key in REFUSED:
            raise HomeSpecError(f"{where}: '{key}' is not supported: {REFUSED[key]}")


def _clean(text, where, limit, multiline):
    require(isinstance(text, str) and text.strip(), f"{where} must be non-empty text")
    lines = [line.strip() for line in text.replace("\r\n", "\n").split("\n")]
    lines = [line for line in lines if line]
    require(multiline or len(lines) == 1, f"{where} must be one line")
    result = "\n".join(lines)
    require(len(result) <= limit, f"{where} is {len(result)} characters; keep it to {limit} or fewer")
    require(not any(ord(c) < 32 and c != "\n" for c in result), f"{where} has control characters")
    return result


def validate_spec(spec) -> dict:
    require(isinstance(spec, dict), "the Home spec must be a JSON object")
    _refuse_keys(spec, "spec")
    unknown = set(spec) - {"show", "items", "replace"}
    require(not unknown, f"unknown spec keys {sorted(unknown)}; use show, items and replace")
    show = spec.get("show", True)
    replace = spec.get("replace", False)
    require(type(show) is bool and type(replace) is bool, "show and replace must be true or false")
    items = spec.get("items")
    require(isinstance(items, list) and 1 <= len(items) <= MAX_ITEMS,
            f"items must list 1 to {MAX_ITEMS} Home blocks")
    out, cards = [], 0
    for index, item in enumerate(items):
        where = f"items[{index}]"
        require(isinstance(item, dict), f"{where} must be an object")
        kind = item.get("kind")
        if kind in REFUSED_KINDS:
            raise HomeSpecError(f"{where}: a '{kind}' block is not supported: {REFUSED_KINDS[kind]}")
        _refuse_keys(item, where)
        if kind == "text":
            require(set(item) <= {"kind", "title", "description"}, f"{where}: a text block has title and description only")
            out.append({"kind": "text",
                        "title": _clean(item.get("title"), f"{where}.title", MAX_TITLE, False),
                        "description": _clean(item.get("description"), f"{where}.description",
                                              MAX_DESCRIPTION, True)})
        elif kind == "cards":
            require(set(item) <= {"kind", "columns"}, f"{where}: a cards block has columns only")
            columns = item.get("columns", 3)
            require(type(columns) is int and columns in CARD_COLUMNS, f"{where}.columns must be 3 or 4")
            cards += 1
            out.append({"kind": "cards", "columns": columns})
        else:
            raise HomeSpecError(f"{where}.kind must be 'text' or 'cards'")
    require(cards <= 1, "a Home has at most one cards block")
    return {"show": show, "items": out, "replace": replace}


def build_layout(spec: dict, new_id=lambda: str(uuid.uuid4())) -> dict:
    """One item per row; every row flexible and content-sized."""
    items, rows = [], []
    for block in spec["items"]:
        ident = new_id()
        if block["kind"] == "text":
            state = {"text": {"title": lexical(block["title"]), "description": lexical(block["description"])}}
            kind = TEXT
        else:
            state = {"previewCards": {"columns": block["columns"], "unSelectedEntityIds": []}}
            kind = CARDS
        items.append({"id": ident, "instanceId": new_id(), "type": kind, "instanceState": state})
        rows.append({"defaultHeightRatio": None, "height": None, "id": new_id(), "itemIds": [ident],
                     "widths": [None]})
    ids = [i["id"] for i in items] + [i["instanceId"] for i in items] + [r["id"] for r in rows]
    require(len(ids) == len(set(ids)) and all(plan_chart.GUID.fullmatch(i) for i in ids),
            "generated Home ids collide or are not GUIDs")
    return {"items": items, "rows": rows}


# ---------------------------------------------------------------- saved Home

def home_of(doc) -> dict:
    """Visibility and role entries of a decoded planProperties.json."""
    props = doc.get("properties") if isinstance(doc, dict) else None
    require(isinstance(props, dict), "planProperties.json has no properties object")
    alm = props.get("almHomeLayout")
    roles = alm.get("roles") if isinstance(alm, dict) else None
    require(roles is None or isinstance(roles, list), "almHomeLayout.roles is not a list")
    roles = roles or []
    everyone = [r for r in roles if isinstance(r, dict) and r.get("roleId") == EVERYONE]
    require(len(everyone) <= 1, "almHomeLayout has more than one Everyone entry")
    others = [r.get("roleId") if isinstance(r, dict) else None for r in roles
              if not (isinstance(r, dict) and r.get("roleId") == EVERYONE)]
    switch = props.get("homeLayout")
    show = switch.get("show") if isinstance(switch, dict) else None
    return {"everyone": everyone[0] if everyone else None, "otherRoles": others, "show": show}


def _layout(role):
    data = role.get("layoutData") if isinstance(role, dict) else None
    return data if isinstance(data, dict) else None


def has_content(role) -> bool:
    data = _layout(role)
    return bool(data and data.get("items"))


def summarize(layout) -> list[dict]:
    out = []
    for item in (layout or {}).get("items") or []:
        if not isinstance(item, dict):
            out.append({"type": None})
            continue
        state = item.get("instanceState") if isinstance(item.get("instanceState"), dict) else {}
        if item.get("type") == TEXT:
            text = state.get("text") if isinstance(state.get("text"), dict) else {}
            out.append({"type": "text", "title": lexical_text(text.get("title")),
                        "description": lexical_text(text.get("description"))})
        elif item.get("type") == CARDS:
            cards = state.get("previewCards") if isinstance(state.get("previewCards"), dict) else {}
            out.append({"type": "cards", "columns": cards.get("columns"),
                        "leftOut": cards.get("unSelectedEntityIds")})
        else:
            out.append({"type": item.get("type")})
    return out


def _content(layout):
    """The layout without ids: what a reader sees, for a no-change test."""
    return [(s.get("type"), s.get("title"), s.get("description"), s.get("columns"), s.get("leftOut"))
            for s in summarize(layout)]


def fit_problems(layout) -> dict:
    """Static fit audit of a layout: errors would show broken or cut-off blocks; warnings may."""
    errors, warnings = [], []
    if not isinstance(layout, dict):
        return {"errors": ["the Home has no layout"], "warnings": []}
    items = {i.get("id"): i for i in layout.get("items") or [] if isinstance(i, dict)}
    placed = []
    for index, row in enumerate(layout.get("rows") or []):
        where = f"row {index + 1}"
        if not isinstance(row, dict):
            errors.append(f"{where} is not an object")
            continue
        ids, widths = row.get("itemIds") or [], row.get("widths") or []
        if len(ids) != len(widths):
            errors.append(f"{where} has {len(ids)} blocks but {len(widths)} widths")
        placed.extend(ids)
        missing = [i for i in ids if i not in items]
        if missing:
            errors.append(f"{where} names blocks that do not exist: {missing}")
        fixed = [w for w in widths if isinstance(w, (int, float)) and not isinstance(w, bool)]
        texts = [items[i] for i in ids if i in items and items[i].get("type") == TEXT]
        for ident, width in zip(ids, widths):
            if ident in items and items[ident].get("type") == TEXT and isinstance(width, (int, float)) \
                    and width < MIN_TEXT_WIDTH:
                errors.append(f"{where}: a text block is {width} px wide (under {MIN_TEXT_WIDTH} px); widths are "
                              "pixels, not percentages")
        flexible_text = sum(1 for ident, width in zip(ids, widths)
                            if width is None and ident in items and items[ident].get("type") == TEXT)
        if sum(fixed) + MIN_TEXT_WIDTH * flexible_text > REFERENCE_WIDTH:
            errors.append(f"{where} is wider than {REFERENCE_WIDTH} px")
        if texts and row.get("height") is not None:
            warnings.append(f"{where} has a fixed height; its text may be cut off")
        if len(texts) > 1 and any(w is None for w in widths):
            warnings.append(f"{where} puts text blocks side by side with a flexible width; they may wrap")
    unplaced = sorted(set(items) - set(placed))
    if unplaced:
        errors.append(f"blocks in no row: {unplaced}")
    if len(placed) != len(set(placed)):
        errors.append("a block is placed in more than one row")
    return {"errors": errors, "warnings": warnings}


def _sheets(decoded):
    sheets = decoded["definition.json"].get("sheets") or []
    return ([s.get("displayName") for s in sheets if isinstance(s, dict) and s.get("isHidden") is not True],
            [s.get("displayName") for s in sheets if isinstance(s, dict) and s.get("isHidden") is True])


def _properties(decoded):
    require(PROPERTIES_PATH in decoded,
            "saved planProperties.json is missing; read the Plan again with getdef (no defaults are invented)")
    return copy.deepcopy(decoded[PROPERTIES_PATH])


def _body(envelope, doc):
    body = copy.deepcopy(envelope)
    for part in body["definition"]["parts"]:
        if part["path"] == PROPERTIES_PATH:
            part["payload"] = plan_chart._encode(PROPERTIES_PATH, doc)["payload"]
    plan_definition.decode_parts(body)
    return plan_chart.with_source(body, envelope)


# ---------------------------------------------------------------- commands

def set_home(envelope: dict, spec, new_id=lambda: str(uuid.uuid4())) -> tuple[dict | None, dict]:
    """Write a new Everyone Home and homeLayout.show; every other part is sent back unchanged."""
    spec = validate_spec(spec)
    decoded = plan_definition.decode_parts(envelope)
    doc = _properties(decoded)
    saved = home_of(doc)
    require(not saved["otherRoles"],
            f"this Plan has Home entries for other roles {saved['otherRoles']}; plan-cli does not change a Home "
            "that has role entries (keep them in the Plan editor)")
    replaced = has_content(saved["everyone"])
    if replaced and not spec["replace"]:
        raise HomeSpecError("this Plan already has a Home; show it with `read` and ask the user before replacing it "
                            "(set \"replace\": true only after the user says yes)")
    layout = build_layout(spec, new_id)
    visible, hidden = _sheets(decoded)
    report = {"home": summarize(layout), "show": spec["show"], "replaced": replaced,
              "visibleSheets": visible, "hiddenSheets": hidden, "fit": fit_problems(layout),
              "persisted": False, "display": DISPLAY_NOTE}
    if replaced and _content(_layout(saved["everyone"])) == _content(layout) and saved["show"] is spec["show"] \
            and saved["everyone"].get("homeLayoutEnabled") is True:
        return None, {**report, "replaced": False, "unchanged": "this Home is already saved"}
    require(not report["fit"]["errors"], f"built layout failed its own fit check: {report['fit']['errors']}")
    props = doc["properties"]
    alm = props.get("almHomeLayout")
    if not isinstance(alm, dict):
        alm = props["almHomeLayout"] = {"roles": []}
    roles = alm.setdefault("roles", [])
    entry = {"homeLayoutEnabled": True, "layoutData": layout, "roleId": EVERYONE}
    index = next((i for i, r in enumerate(roles) if isinstance(r, dict) and r.get("roleId") == EVERYONE), None)
    if index is None:
        roles.append(entry)
    else:
        roles[index] = entry
    switch = props.get("homeLayout")
    props["homeLayout"] = {**(switch if isinstance(switch, dict) else {}), "show": spec["show"]}
    return _body(envelope, doc), report


def show_home(envelope: dict, visible: bool) -> tuple[dict | None, dict]:
    """Flip homeLayout.show only; the Home content is kept."""
    require(type(visible) is bool, "--visible must be true or false")
    decoded = plan_definition.decode_parts(envelope)
    doc = _properties(decoded)
    saved = home_of(doc)
    report = {"show": visible, "home": summarize(_layout(saved["everyone"])), "persisted": False,
              "display": DISPLAY_NOTE}
    if visible:
        require(has_content(saved["everyone"]), "this Plan has no Home content to show; add one with `set`")
    if saved["show"] is visible or (not visible and saved["show"] is None):
        return None, {**report, "unchanged": f"Home visibility is already {str(visible).lower()}"}
    switch = doc["properties"].get("homeLayout")
    doc["properties"]["homeLayout"] = {**(switch if isinstance(switch, dict) else {}), "show": visible}
    return _body(envelope, doc), report


def read_home(envelope: dict) -> dict:
    decoded = plan_definition.decode_parts(envelope)
    visible, hidden = _sheets(decoded)
    if PROPERTIES_PATH not in decoded:
        return {"home": None, "show": None, "note": "the definition has no planProperties.json",
                "visibleSheets": visible, "hiddenSheets": hidden}
    saved = home_of(decoded[PROPERTIES_PATH])
    role = saved["everyone"]
    return {"home": summarize(_layout(role)) if has_content(role) else None,
            "enabled": role.get("homeLayoutEnabled") if isinstance(role, dict) else None,
            "show": saved["show"], "otherRoles": saved["otherRoles"],
            "fit": fit_problems(_layout(role)) if has_content(role) else None,
            "visibleSheets": visible, "hiddenSheets": hidden, "display": DISPLAY_NOTE}


def check_home(body: dict, readback: dict) -> dict:
    """The readback keeps the Home the body sent (values, not formatting) and every other part."""
    sent = plan_definition.decode_parts(body)
    saved_parts = plan_definition.decode_parts(readback)
    require(PROPERTIES_PATH in sent, "the body has no planProperties.json; it was not built by plan_home.py")
    require(PROPERTIES_PATH in saved_parts, "the readback has no planProperties.json; the Home was not saved")
    want, got = home_of(sent[PROPERTIES_PATH]), home_of(saved_parts[PROPERTIES_PATH])
    if has_content(want["everyone"]):
        require(has_content(got["everyone"]),
                "the readback has no Home: the service did not save it (Home may be turned off for this tenant). "
                "Do not resend; report it")
        require(got["everyone"].get("homeLayoutEnabled") is True, "the saved Home is not enabled")
        require(_layout(got["everyone"]) == _layout(want["everyone"]),
                "the saved Home differs from the Home that was sent; do not claim it was saved")
    if want["show"] is not None:
        require(got["show"] is want["show"],
                f"Home visibility is {got['show']!r} in the readback, not {want['show']!r}")
    try:
        parts = plan_sheet.check(body, readback)
    except plan_sheet.SheetSpecError as exc:
        raise HomeSpecError(str(exc)) from exc
    role = got["everyone"]
    return {"verified": True, "parts": parts["parts"], "show": got["show"],
            "home": summarize(_layout(role)) if has_content(role) else None,
            "fit": fit_problems(_layout(role)) if has_content(role) else None, "display": DISPLAY_NOTE}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("set", help="add (or, with replace, replace) the Everyone Home")
    build.add_argument("--definition", type=Path, required=True)
    build.add_argument("--spec", type=Path, required=True)
    build.add_argument("--out", type=Path, required=True)
    switch = commands.add_parser("show", help="turn Home visibility on or off; the content is kept")
    switch.add_argument("--definition", type=Path, required=True)
    switch.add_argument("--visible", choices=("true", "false"), required=True)
    switch.add_argument("--out", type=Path, required=True)
    verify = commands.add_parser("check", help="compare a readback with the body that was sent")
    verify.add_argument("--body", type=Path, required=True)
    verify.add_argument("--definition", type=Path, required=True)
    show = commands.add_parser("read", help="print the saved Home (read-only)")
    show.add_argument("--definition", type=Path, required=True)
    args = parser.parse_args(argv)
    load = lambda path: plan_definition.load_json(path.read_text(encoding="utf-8"))
    try:
        envelope = load(args.definition)
        if args.command == "read":
            print(json.dumps(read_home(envelope), ensure_ascii=False, indent=1))
            return 0
        if args.command == "check":
            print(json.dumps(check_home(load(args.body), envelope), ensure_ascii=False, indent=1))
            return 0
        if args.command == "set":
            body, report = set_home(envelope, load(args.spec))
        else:
            body, report = show_home(envelope, args.visible == "true")
        if body is not None:
            args.out.write_text(json.dumps(body, ensure_ascii=False) + "\n", encoding="utf-8")
        print(json.dumps({"out": str(args.out) if body is not None else None, **report}, ensure_ascii=False,
                         indent=1))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
