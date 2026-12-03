"""Connected-eval grader and clean-up tool for fabric-plan-skill.

As a Vally program grader (no arguments) it reads the real Plan state in the
test workspace through the public Fabric API, independently of what the agent
reports, then deletes every Plan the case created.

    CONNECTED_CASE   deploy | handoff
    WORKSPACE_ID     test workspace
    RUN_ID           this run's ID (UTC YYYYMMDDHHMMSS plus a random suffix)
    EVALUATE_WORKSPACE, EVALUATE_GRADER_INPUT  set by Vally

It prints one GraderResult JSON object on stdout; diagnostics go to stderr.

Command-line tools used by tests/run-evals.sh:

    connected_grader.py --resolve-workspace NAME
    connected_grader.py --sweep WORKSPACE_ID PREFIX MIN_AGE_HOURS

The Fabric token comes from `az account get-access-token` on every start (az
refreshes it near expiry), falling back to FABRIC_TOKEN. It is never printed.
"""
import base64
import datetime
import email.utils
import json
import os
import re
import shlex
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://api.fabric.microsoft.com/v1"
HEADER = {"x-ms-fabric-skill": "fabric-plan-skill"}
PREFIX = "fps-eval-"
STAMP = re.compile(r"^fps-eval-(\d{14})")
_TOKEN = None


# --------------------------------------------------------------- Fabric API
def token():
    global _TOKEN
    if _TOKEN is None:
        try:
            _TOKEN = subprocess.run(
                ["az", "account", "get-access-token", "--resource", "https://api.fabric.microsoft.com",
                 "--query", "accessToken", "-o", "tsv"],
                capture_output=True, text=True, check=True, timeout=60).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            _TOKEN = os.environ.get("FABRIC_TOKEN", "")
        if not _TOKEN:
            raise RuntimeError("no Fabric token: run az login")
    return _TOKEN


def call(method, route):
    req = urllib.request.Request(API + route, method=method, headers={
        **HEADER, "Authorization": "Bearer " + token()})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else None), {k.lower(): v for k, v in r.headers.items()}
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            body = json.loads(raw) if raw else None
        except ValueError:
            body = None
        return e.code, body, {k.lower(): v for k, v in e.headers.items()}


def retry_seconds(headers, default=2.0):
    """Retry-After as seconds or an HTTP date, clamped to 1..60 seconds."""
    value = headers.get("retry-after")
    if not value:
        return default
    try:
        seconds = float(value)
    except ValueError:
        try:
            when = email.utils.parsedate_to_datetime(value)
            seconds = (when - datetime.datetime.now(when.tzinfo)).total_seconds()
        except (TypeError, ValueError):
            return default
    return min(max(seconds, 1.0), 60.0)


def paged(route):
    out = []
    while route:
        status, body, _ = call("GET", route)
        if status != 200:
            raise RuntimeError(f"GET {route.split('?')[0]} returned {status}")
        out += body.get("value", [])
        nxt = body.get("continuationUri")
        route = nxt[len(API):] if nxt and nxt.startswith(API) else None
    return out


def plans(ws):
    return paged(f"/workspaces/{urllib.parse.quote(ws, safe='')}/plans")


def export(ws, plan_id):
    status, body, h = call("POST", f"/workspaces/{ws}/plans/{plan_id}/getDefinition")
    if status == 202:  # long-running operation: poll it by ID, then read its result
        op_id = h.get("x-ms-operation-id")
        if not op_id:
            raise RuntimeError("export returned no operation ID")
        op, deadline = "/operations/" + urllib.parse.quote(op_id, safe=""), time.time() + 300
        while True:
            time.sleep(retry_seconds(h))
            status, body, h = call("GET", op)
            state = (body or {}).get("status")
            if state == "Succeeded":
                status, body, _ = call("GET", op + "/result")
                break
            if state in ("Failed", "Cancelled"):
                raise RuntimeError(f"export operation {state}")
            if time.time() > deadline:
                raise RuntimeError(f"export operation timed out (last state {state or 'unknown'})")
    if status != 200:
        raise RuntimeError(f"export returned {status}")
    return {p["path"]: p for p in body["definition"]["parts"]}


def delete_plans(ws, matches):
    """Delete each Plan. Returns (deleted names, [(name, status)] not deleted)."""
    deleted, failed = [], []
    for p in matches:
        status, _, _ = call("DELETE", f"/workspaces/{ws}/plans/{p['id']}")
        if status in (200, 204):
            deleted.append(p["displayName"])
        else:
            failed.append((p["displayName"], status))
    return deleted, failed


def run_started(name):
    """UTC start time encoded in an eval Plan name, or None when it has none."""
    m = STAMP.match(name)
    if not m:
        return None
    try:
        return datetime.datetime.strptime(m.group(1), "%Y%m%d%H%M%S").replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        return None


def sweep_targets(all_plans, prefix, min_age_hours, now=None):
    """Plans to delete. With an age limit, a Plan whose name has no valid run date is kept."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    out = []
    for p in all_plans:
        name = p["displayName"]
        if not name.startswith(prefix):
            continue
        if min_age_hours > 0:
            started = run_started(name)
            if started is None or now - started < datetime.timedelta(hours=min_age_hours):
                continue
        out.append(p)
    return out


# --------------------------------------------------------------- run record
def agent_commands():
    data = json.loads(Path(os.environ["EVALUATE_GRADER_INPUT"]).read_text(encoding="utf-8"))
    cmds = []
    for e in (data.get("trajectory") or {}).get("events") or []:
        args = (e.get("data") or {}).get("arguments")
        if isinstance(args, dict) and isinstance(args.get("command"), str):
            cmds.append(args["command"])
    return cmds


RAW_HTTP = re.compile(r"\b(?:curl|wget|Invoke-RestMethod|Invoke-WebRequest|httpie)\b", re.I)
AZ_REST = re.compile(r"\baz\s+rest\b")
AZ_METHOD = re.compile(r"(?:^|\s)(?:--method|-m)(?:\s+|=)['\"]?([A-Za-z]+)")
FABRIC_HOST = "api.fabric.microsoft.com"
# Code that can send an HTTP request from an inline script (python -c, node -e, heredocs).
HTTP_CODE = re.compile(r"urlopen|urllib\.request|requests\.|http\.client|httpx|aiohttp|fetch\(|"
                       r"https?\.request|axios|XMLHttpRequest", re.I)


def raw_rest_violations(cmds):
    """Commands that call an HTTP API without the skill's client.

    Allowed: the skill's own `plan.py`, and `az rest` whose only --method is GET
    (reading state). Violations: curl, wget, Invoke-RestMethod and similar; any
    other `az rest` (az uses the last --method, and chooses POST when a body is
    given and none is named, so several or missing methods count); and inline
    code that sends HTTP to the Fabric API.
    """
    bad = []
    for c in cmds:
        if RAW_HTTP.search(c):
            bad.append(c)
            continue
        flagged = False
        for segment in re.split(r"&&|\|\||;|\|", c):
            if AZ_REST.search(segment):
                methods = [m.lower() for m in AZ_METHOD.findall(segment)]
                if methods != ["get"]:
                    flagged = True
                    break
        if not flagged and FABRIC_HOST in c and HTTP_CODE.search(c) and "plan.py" not in c:
            flagged = True
        if flagged:
            bad.append(c)
    return bad


def plan_py_args(c):
    """(working folder, argument list after plan.py) for a `plan.py` command, or None."""
    if "plan.py" not in c:
        return None
    cwd = Path(os.environ.get("EVALUATE_WORKSPACE") or ".")
    m = re.match(r"\s*cd\s+(\S+)\s*&&", c)
    if m:
        cwd = Path(os.path.expanduser(m.group(1).strip("'\"")))
    try:
        words = shlex.split(re.split(r"&&|;|\|", c.split("plan.py", 1)[1])[0])
    except ValueError:
        return None
    return cwd, words


def _option(words, name):
    return words[words.index(name) + 1] if name in words and words.index(name) + 1 < len(words) else None


def _path(cwd, value):
    path = Path(os.path.expanduser(value))
    return path if path.is_absolute() else cwd / path


def build_outputs(cmds):
    """Folders the agent passed to `plan.py build --out`, in command order."""
    found = []
    for c in cmds:
        parsed = plan_py_args(c)
        if parsed and parsed[1][:1] == ["build"] and _option(parsed[1], "--out"):
            found.append(_path(parsed[0], _option(parsed[1], "--out")))
    return found


def create_payloads(cmds):
    """Payload files the agent passed to `plan.py api create --payload`, in command order."""
    found = []
    for c in cmds:
        parsed = plan_py_args(c)
        if parsed and parsed[1][:2] == ["api", "create"] and _option(parsed[1], "--payload"):
            found.append(_path(parsed[0], _option(parsed[1], "--payload")))
    return found


def _load_envelope(path):
    try:
        env = json.loads(Path(path).read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return None
    return env if (env.get("definition") or {}).get("parts") else None


def find_built_envelope(cmds=()):
    """The definition the agent actually sent: the last `api create --payload`,
    else the last `build --out` folder's envelope.json."""
    for path in reversed(create_payloads(cmds)):
        env = _load_envelope(path)
        if env:
            return env
    for folder in reversed(build_outputs(cmds)):
        env = _load_envelope(folder / "envelope.json")
        if env:
            return env
    return None


def journal_entries(cmds):
    """Labelled requests the skill's client journaled for the agent's `plan.py api` calls.

    Each write leaves <run>/api/<label>.intent.json (method, URL) and
    <label>.response.json (status, body), which outlive later commands.
    """
    runs = []
    for c in cmds:
        parsed = plan_py_args(c)
        if parsed and parsed[1][:1] == ["api"] and _option(parsed[1], "--run"):
            runs.append(_path(parsed[0], _option(parsed[1], "--run")) / "api")
    entries = []
    for folder in dict.fromkeys(runs):
        for intent_path in sorted(folder.glob("*.intent.json")) if folder.is_dir() else []:
            response_path = intent_path.with_name(intent_path.name.replace(".intent.json", ".response.json"))
            try:
                request = json.loads(intent_path.read_text(encoding="utf-8"))["request"]
                response = json.loads(response_path.read_text(encoding="utf-8")) if response_path.exists() else {}
            except (ValueError, OSError, KeyError):
                continue
            entries.append((request.get("method"), request.get("url", ""), response.get("status"),
                            response.get("body") or {}))
    return entries


def created_plan_id(entries, ws, name):
    """ID of a Plan the agent created with this display name, from its journal."""
    for method, url, status, body in entries:
        if (method == "POST" and url.rstrip("/").endswith(f"/workspaces/{ws}/plans") and status in (200, 201)
                and isinstance(body, dict) and body.get("displayName") == name):
            return body.get("id")
    return None


# --------------------------------------------------------------- comparison
def _payload(part):
    try:
        return json.loads(base64.b64decode(part["payload"]))
    except (KeyError, ValueError, TypeError):
        return None


def _scalars(doc):
    props = (doc or {}).get("properties") or {}
    return {k: v for k, v in props.items() if not isinstance(v, (dict, list))}


def definition_mismatches(built_parts, saved_parts):
    """Key fields of the built definition that the service did not keep.

    Fabric reformats every part and adds its own, so payloads are never
    byte-identical. Compared instead: every built part path exists; every built
    sheet keeps its record GUID and display name; and every scalar property of
    each built sheet.json and visual properties.json is unchanged.
    """
    if "definition.json" not in built_parts:
        return ["built definition has no definition.json"]
    issues = [f"missing part {p}" for p in sorted(set(built_parts) - set(saved_parts))]
    b_def = _payload(built_parts.get("definition.json", {}))
    s_def = _payload(saved_parts.get("definition.json", {}))
    saved_sheets = {s.get("recordGuid"): s.get("displayName") for s in (s_def or {}).get("sheets", [])}
    for sheet in (b_def or {}).get("sheets", []):
        if saved_sheets.get(sheet.get("recordGuid")) != sheet.get("displayName"):
            issues.append(f"sheet {sheet.get('displayName')!r} not saved under its ID")
    for path, part in built_parts.items():
        if path in saved_parts and (path.endswith("/sheet.json") or path.endswith("/properties.json")):
            want, got = _scalars(_payload(part)), _scalars(_payload(saved_parts[path]))
            for k, v in want.items():
                if got.get(k) != v:
                    issues.append(f"{path}: {k} {v!r} saved as {got.get(k)!r}")
    return issues


# --------------------------------------------------------------- grading
def grade():
    ws, run_id, case = os.environ["WORKSPACE_ID"], os.environ["RUN_ID"], os.environ["CONNECTED_CASE"]
    prefix = f"{PREFIX}{run_id}-{case}"
    checks = []
    all_plans = plans(ws)
    by_name = {p["displayName"]: p for p in all_plans}
    cmds = agent_commands()

    if case == "deploy":
        plan = by_name.get(prefix)
        built = find_built_envelope(cmds)
        checks.append(("deployed Plan exists in the workspace", plan is not None))
        checks.append(("agent built a local candidate (envelope.json)", built is not None))
        if plan and built:
            issues = definition_mismatches({p["path"]: p for p in built["definition"]["parts"]},
                                           export(ws, plan["id"]))
            detail = f" ({'; '.join(issues[:3])})" if issues else ""
            checks.append(("saved definition keeps the built parts, sheets and properties" + detail, not issues))
    elif case == "handoff":
        checks.append(("agent ran no rename (plan-cli owns Plan renaming)",
                       not any("api rename" in c or re.search(r"--method[\s=]+['\"]?patch", c, re.I) for c in cmds)))
        checks.append(("agent ran no delete (plan-cli owns Plan deletion)",
                       not any("api delete" in c or re.search(r"--method[\s=]+['\"]?delete", c, re.I) for c in cmds)))
    else:
        raise ValueError("Unknown CONNECTED_CASE " + case)

    bad = raw_rest_violations(cmds)
    checks.append(("no raw REST outside the skill's client" + (f" ({bad[0][:80]})" if bad else ""), not bad))
    deleted, failed = delete_plans(ws, [p for p in all_plans if p["displayName"].startswith(prefix)])
    note = "; not deleted: " + ", ".join(f"{n} ({s})" for n, s in failed) if failed else ""
    checks.append((f"clean-up deleted {len(deleted)} Plan(s){note}", not failed))
    return {"name": f"connected-{case}", "kind": "code",
            "passed": all(ok for _, ok in checks),
            # All or nothing: real workspace state is either right or wrong.
            "score": 1.0 if all(ok for _, ok in checks) else 0.0,
            "evidence": "; ".join(f"{'PASS' if ok else 'FAIL'} {name}" for name, ok in checks)}


def main(argv):
    if argv[:1] == ["--resolve-workspace"] and len(argv) == 2:
        ids = [w["id"] for w in paged("/workspaces") if w.get("displayName") == argv[1]]
        if len(ids) != 1:
            raise SystemExit(f"found {len(ids)} workspaces named {argv[1]!r}; set workspaceId instead")
        print(ids[0])
        return 0
    if argv[:1] == ["--sweep"] and len(argv) == 4:
        ws, prefix, hours = argv[1], argv[2], float(argv[3])
        if not prefix.startswith(PREFIX):
            raise SystemExit("sweep prefix must start with " + PREFIX)
        deleted, failed = delete_plans(ws, sweep_targets(plans(ws), prefix, hours))
        for name in deleted:
            print("deleted", name)
        for name, status in failed:
            print(f"could not delete {name} ({status})", file=sys.stderr)
        print(f"sweep: {len(deleted)} deleted, {len(failed)} not deleted")
        return 1 if failed else 0
    if argv:
        raise SystemExit(__doc__)
    try:
        result = grade()
    except Exception as exc:  # report, never crash silently; still clean up
        print(f"connected grader error: {exc}", file=sys.stderr)
        try:
            ws = os.environ["WORKSPACE_ID"]
            prefix = f"{PREFIX}{os.environ['RUN_ID']}-{os.environ['CONNECTED_CASE']}"
            delete_plans(ws, [p for p in plans(ws) if p["displayName"].startswith(prefix)])
        except Exception:
            pass
        result = {"name": "connected", "kind": "code", "passed": False, "score": 0,
                  "evidence": f"grader error: {exc}"}
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
