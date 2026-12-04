"""Resolve workspace folder paths and move a Plan with public API location readback."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time
from urllib.parse import urlencode

import plan_chart as chart


def _guid(value: str, label: str) -> None:
    if not isinstance(value, str) or not chart.GUID.fullmatch(value):
        raise chart.ChartSpecError(f"{label} must be a GUID")


def _same(a, b) -> bool:
    """Compare two GUIDs (or None) without regard to letter case."""
    if a is None or b is None:
        return a is b
    return isinstance(a, str) and isinstance(b, str) and a.lower() == b.lower()


def folders(workspace: str, token=None, http=None, sleep=time.sleep) -> list[dict]:
    _guid(workspace, "workspace")
    http = http or chart._fabric_http
    token = token if token is not None else chart._fabric_token()
    result, seen, continuation = [], set(), None
    while True:
        query = {"recursive": "true"}
        if continuation is not None:
            query["continuationToken"] = continuation
        path = f"/v1/workspaces/{workspace}/folders?" + urlencode(query)
        status, headers, body = http("GET", path, token)
        if status == 429:
            sleep(chart._retry_after(headers))
            status, _, body = http("GET", path, token)
        if status != 200 or not isinstance(body, dict) or not isinstance(body.get("value"), list):
            raise chart.ChartSpecError(f"List folders failed ({status}): {body}")
        for folder in body["value"]:
            if (not isinstance(folder, dict) or not _same(folder.get("workspaceId"), workspace)
                    or not isinstance(folder.get("displayName"), str)):
                raise chart.ChartSpecError("folder identity or workspace mismatch")
            _guid(folder.get("id"), "folder ID")
        result.extend(body["value"])
        continuation = body.get("continuationToken")
        if continuation is None:
            if body.get("continuationUri"):
                raise chart.ChartSpecError("folder pagination omitted its continuation token")
            break
        if not isinstance(continuation, str) or not continuation or continuation in seen:
            raise chart.ChartSpecError("invalid or repeated folder continuation token")
        seen.add(continuation)
    if len({f["id"] for f in result}) != len(result):
        raise chart.ChartSpecError("duplicate folder identities")
    return result


def resolve_folder(catalog: list[dict], ref: str) -> dict:
    if not isinstance(ref, str) or not ref.strip():
        raise chart.ChartSpecError("supply the folder GUID or exact path, not an empty root fallback")
    if chart.GUID.fullmatch(ref):
        hits = [f for f in catalog if _same(f["id"], ref)]
    else:
        names = ref.split("/")
        if any(not name or name in (".", "..") for name in names):
            raise chart.ChartSpecError("folder path must contain nonempty exact folder names")
        parent = None
        for name in names:
            hits = [f for f in catalog if f["displayName"] == name and _same(f.get("parentFolderId"), parent)]
            if len(hits) != 1:
                raise chart.ChartSpecError(f"folder component {name!r} matched {len(hits)} folders")
            parent = hits[0]["id"]
    if len(hits) != 1:
        raise chart.ChartSpecError(f"folder {ref!r} matched {len(hits)} folders")
    return hits[0]


def move_plan(workspace: str, plan: str, folder_ref: str | None, *, root=False,
              token=None, http=None, sleep=time.sleep) -> dict:
    _guid(workspace, "workspace")
    _guid(plan, "Plan")
    if root == (folder_ref is not None):
        raise chart.ChartSpecError("give exactly one of folder or explicit root")
    http = http or chart._fabric_http
    token = token if token is not None else chart._fabric_token()
    folder = None if root else resolve_folder(folders(workspace, token, http, sleep), folder_ref)
    target = folder["id"] if folder else None
    path = f"/v1/workspaces/{workspace}/items/{plan}"

    def read():
        status, _, item = http("GET", path, token)
        if (status != 200 or not isinstance(item, dict) or not _same(item.get("id"), plan)
                or not _same(item.get("workspaceId"), workspace) or item.get("type") != "Plan"):
            raise chart.ChartSpecError(f"Plan identity/location readback failed ({status}): {item}")
        return item

    before = read()
    if _same(before.get("folderId"), target):
        return {"changed": False, "item": before}
    body = {"targetFolderId": target} if target else {}
    status, _, response = chart._send_once(
        http, path + "/move", token, body, "Move Plan", sleep,
        "The Plan may have moved. Read its location before retrying; do not recreate it.")
    if status != 200:
        raise chart.ChartSpecError(f"Move Plan failed ({status}): {response}")
    after = read()
    if not _same(after.get("folderId"), target):
        raise chart.ChartSpecError("Move acknowledged but requested folder was not confirmed by readback")
    return {"changed": True, "item": after}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    listing = sub.add_parser("folders")
    listing.add_argument("--workspace", required=True)
    listing.add_argument("--out", required=True)
    move = sub.add_parser("move")
    move.add_argument("--workspace", required=True)
    move.add_argument("--plan", required=True)
    target = move.add_mutually_exclusive_group(required=True)
    target.add_argument("--folder")
    target.add_argument("--root", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "folders":
            result = folders(args.workspace)
            Path(args.out).write_text(json.dumps(result), encoding="utf-8")
            print(f"saved {len(result)} folders to {args.out}")
        else:
            print(json.dumps(move_plan(args.workspace, args.plan, args.folder, root=args.root), indent=1))
        return 0
    except (chart.ChartSpecError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
