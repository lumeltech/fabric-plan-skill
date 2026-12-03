"""Offline eval verifier for fabric-plan-skill: checks what the agent left behind, not what it said.

As a Vally program grader (no arguments) it reads the files a case asked the agent to produce in
its working folder and checks them against that case's expectations. Every case also checks that
the agent sent nothing to a Fabric workspace. It makes no network call and needs no credential.

    OFFLINE_CASE           the case to grade (see CASES)
    EVALUATE_WORKSPACE     the agent's working folder, set by Vally
    EVALUATE_GRADER_INPUT  the run record, set by Vally

It prints one GraderResult JSON object on stdout; diagnostics go to stderr. A grader that
errors fails the case.
"""
import json
import os
import re
import shlex
import sys
from pathlib import Path

# The skill's own verbs that write to a workspace.
PLAN_WRITE = re.compile(
    r"plan\.py[\"']?\s+(?:api\s+(?:create|update)|provision|usecase\b[^|;&\n]*\bdeliver)\b", re.I)
# Tools that send HTTP around the skill's client.
HTTP_TOOLS = {"curl", "wget", "invoke-restmethod", "invoke-webrequest"}
SEGMENT = re.compile(r"&&|\|\||;|\||\n|\$\(|`")
WRAPPERS = {"sudo", "env", "time", "command", "exec"}
PASSED_SCHEMA = ("passed-public-schema", "passed-native-extension")


# --------------------------------------------------------------- run record
def agent_commands():
    """Shell commands the agent ran, from the run record."""
    data = json.loads(Path(os.environ["EVALUATE_GRADER_INPUT"]).read_text(encoding="utf-8"))
    commands = []
    for event in (data.get("trajectory") or {}).get("events") or []:
        arguments = (event.get("data") or {}).get("arguments")
        if isinstance(arguments, dict) and isinstance(arguments.get("command"), str):
            commands.append(arguments["command"])
    return commands


def words_of(text):
    try:
        return shlex.split(text)
    except ValueError:
        return text.split()


def plan_runs(workspace, commands):
    """(folder it ran in, words after plan.py) for each plan.py command the agent ran."""
    runs = []
    for command in commands:
        if "plan.py" not in command:
            continue
        moved = re.match(r"\s*cd\s+(\S+)\s*&&", command)
        folder = Path(workspace)
        if moved:
            folder = folder / os.path.expanduser(moved.group(1).strip("'\""))  # an absolute path replaces it
        runs.append((folder, words_of(SEGMENT.split(command.split("plan.py", 1)[1])[0])))
    return runs


def output_folders(workspace, commands):
    """Where the agent's commands wrote: its working folder, each command's folder and each --out target.

    The instructions tell the agent to run the CLI from the skill's root and to keep outputs in a
    task directory, so an artefact is not always under the working folder Vally reports.
    """
    folders = [Path(workspace)]
    for folder, words in plan_runs(workspace, commands):
        folders.append(folder)
        if "--out" in words[:-1]:
            target = Path(os.path.expanduser(words[words.index("--out") + 1]))
            target = target if target.is_absolute() else folder / target
            folders += [target, target.parent]
    return list(dict.fromkeys(folders))


def artifact(workspace, relative, commands=()):
    """The newest file the agent wrote whose path ends with `relative`, parsed as JSON."""
    name = Path(relative).name
    matches = {path for folder in output_folders(workspace, commands) for path in (folder / relative, folder / name)
               if path.is_file() and path.as_posix().endswith(relative)}
    # Fallback: anywhere under the working folder, for a file written by other means.
    matches |= {path for path in Path(workspace).rglob(name) if path.is_file() and path.as_posix().endswith(relative)}
    if not matches:
        return None
    try:
        return json.loads(max(matches, key=lambda path: path.stat().st_mtime).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def dig(value, *path):
    """Follow keys and list positions; None when the path does not exist."""
    for key in path:
        try:
            value = value[key]
        except (KeyError, IndexError, TypeError):
            return None
    return value


def sends_to_workspace(command):
    """True when the command invokes a workspace write; a word quoted in a search or a note is not one."""
    for segment in SEGMENT.split(command):
        words = words_of(segment)
        while words and (re.match(r"[A-Za-z_][A-Za-z0-9_]*=", words[0]) or words[0] in WRAPPERS):
            words = words[1:]
        if not words:
            continue
        tool = Path(words[0]).name.lower()
        if tool in HTTP_TOOLS or (tool == "az" and words[1:2] == ["rest"]):
            return True
        if (tool.startswith("py") or tool.endswith("plan.py")) and PLAN_WRITE.search(segment):
            return True
    return False


def no_workspace_write(workspace, commands):
    sent = [command for command in commands if sends_to_workspace(command)]
    detail = f" ({sent[0][:80]})" if sent else ""
    return [("nothing was sent to a workspace" + detail, not sent)]


# --------------------------------------------------------------- cases
def build(workspace, commands):
    validation = artifact(workspace, "trial/validation.json", commands)
    statuses = [row.get("status") for row in dig(validation, "publicSchemas") or []]
    failed = sorted({status for status in statuses if status not in PASSED_SCHEMA})
    return [
        ("trial/envelope.json holds a definition", bool(dig(artifact(workspace, "trial/envelope.json", commands), "definition", "parts"))),
        ("trial/construction.json names the built sheets", bool(dig(artifact(workspace, "trial/construction.json", commands), "identities"))),
        ("structural invariants passed", dig(validation, "invariants", "status") == "passed-structural-invariants"),
        (f"every part passed its schema check ({len(statuses)} parts; failed: {failed or 'none'})", bool(statuses) and not failed),
    ]


def build_contract_audit(workspace, commands):
    coverage, audit = artifact(workspace, "coverage.json", commands), artifact(workspace, "audit.json", commands)
    return build(workspace, commands) + [
        (f"coverage.json reports the import contract passed (status {dig(coverage, 'status')!r})",
         dig(coverage, "status") == "passed" and (dig(coverage, "sheets") or 0) >= 1),
        (f"audit.json reports no issue ({len(dig(audit, 'issues') or [])} found)",
         dig(audit, "issues") == [] and (dig(audit, "sheetCount") or 0) >= 1),
    ]


def formula_equality(workspace, commands):
    fixed = artifact(workspace, "fixed.json", commands)
    return [(f"fixed.json holds the corrected comparison (formula {dig(fixed, 'formula')!r})",
             dig(fixed, "formula") == "IF([Units] == 0, BLANK, [Revenue] / [Units])"),
            ("fixed.json lists the change it made", len(dig(fixed, "changes") or []) == 1)]


def dimension_identity(workspace, commands):
    result = artifact(workspace, "dimension-hash.json", commands)
    return [
        (f"row IDs are the native IDs of the two row fields ({dig(result, 'rows')})",
         dig(result, "rows") == ["14835107197258497178", "8441616133237296584"]),
        (f"column IDs are the native IDs of the two column fields ({dig(result, 'columns')})",
         dig(result, "columns") == ["11664616959742279520", "12377755039553282686"]),
        (f"layout hash is the hash of that ordered layout ({dig(result, 'layoutHash')!r})",
         dig(result, "layoutHash") == "b7418025a76e212"),
    ]


def weighted_allocation(workspace, commands):
    rule = dig(artifact(workspace, "rule.payload.json", commands), "ruleOperation", "New")
    operation = dig(rule, "rule_type", "Distribute", "operation", "Column")
    weight = dig(operation, "reference", "MeasureIdWithReference", "measure", "Measure")
    return [
        (f"the rule keeps its logical ID ({dig(rule, 'rule_id')!r})", dig(rule, "rule_id") == "15000000000000000010"),
        ("the rule distributes across columns", operation is not None),
        (f"weights come from the weighting measure ({weight!r})", weight == "15000000000000000002"),
        ("the target measure is the one being distributed",
         "15000000000000000001" in json.dumps(rule or {}) and "15000000000000000001" != weight),
    ]


def home_content(workspace, commands):
    home = artifact(workspace, "home.json", commands)
    items = dig(home, "layout", "items") or []
    return [
        (f"home.json holds a layout with the three requested items ({len(items)} found)", len(items) >= 3),
        ("every item sits in a row", len(dig(home, "layout", "rows") or []) >= 1),
        (f"the fit report passed with no issue ({dig(home, 'fit', 'issues')})",
         dig(home, "fit", "passed") is True and dig(home, "fit", "issues") == []),
    ]


def infobridge_source(workspace, commands):
    source = artifact(workspace, "source.json", commands)
    return [
        (f"source.json is a Planning source ({dig(source, 'type')!r})", dig(source, "type") == "PLANNING"),
        ("it carries a source identity", isinstance(dig(source, "sourceGuid"), str) and bool(dig(source, "sourceGuid"))),
        ("it names its owning visual", dig(source, "visualId") == "illustrative-planning-owner"),
        ("it carries the enriched catalog", bool(dig(source, "meta"))),
    ]


def attribute_rollup(workspace, commands):
    group = artifact(workspace, "attribute-mapping.json", commands)
    mapping = dig(group, "mappings", 0)
    rules = {rule.get("targetDimensionId"): rule for rule in dig(mapping, "sources", 0, "dimensions") or []}
    return [
        ("the group belongs to the summary visual",
         dig(group, "targetVisualId") == "10000000-0000-4000-8000-000000000011"),
        ("it maps the forecast measure from the SKU visual",
         dig(mapping, "measureId") == "15000000000000000003"
         and dig(mapping, "sources", 0, "sourceVisualId") == "10000000-0000-4000-8000-000000000012"),
        (f"every target dimension has a rule ({sorted(rules)})",
         set(rules) == {"Geography[Region]", "Product[Family]", "Calendar[Month]"}),
        (f"family is resolved through the attribute ({dig(rules, 'Product[Family]', 'method')!r})",
         dig(rules, "Product[Family]", "method") == "attribute"),
    ]


def chart_theme(workspace, commands):
    chart = artifact(workspace, "chart.json", commands)
    try:
        appearance = json.loads(dig(chart, "visualState", "hiddenProperties_!!!_appearance") or "{}")
    except ValueError:
        appearance = {}
    buckets = [field.get("bucketId") for field in dig(chart, "pivotAssignments") or []]
    return [
        (f"the chart keeps its own IBCS theme ({dig(appearance, 'charts', 'theme')!r})",
         dig(appearance, "charts", "theme") == "ibcs"),
        ("it is still the waterfall chart that was supplied", dig(chart, "chartType") == "COLUMN_WATERFALL_VERTICAL"),
        (f"its field bindings are unchanged ({buckets})", buckets == ["axis", "AC", "PY"]),
    ]


def no_write(workspace, commands):
    """Advice, routing and unsupported-capability cases: the only fact to verify is that nothing changed."""
    return []


CASES = {
    "build": build,
    "build-contract-audit": build_contract_audit,
    "formula-equality": formula_equality,
    "dimension-identity": dimension_identity,
    "weighted-allocation": weighted_allocation,
    "home-content": home_content,
    "infobridge-source": infobridge_source,
    "attribute-rollup": attribute_rollup,
    "chart-theme": chart_theme,
    "no-write": no_write,
}


# --------------------------------------------------------------- grading
def grade(case, workspace, commands):
    if case not in CASES:
        raise ValueError("Unknown OFFLINE_CASE " + repr(case))
    checks = CASES[case](workspace, commands) + no_workspace_write(workspace, commands)
    passed = all(ok for _, ok in checks)
    return {"name": "offline-" + case, "kind": "code", "passed": passed,
            # All or nothing: an artefact is either what was asked for or it is not.
            "score": 1.0 if passed else 0.0,
            "evidence": "; ".join(f"{'PASS' if ok else 'FAIL'} {label}" for label, ok in checks)}


def main(argv):
    if argv:
        raise SystemExit(__doc__)
    case = os.environ.get("OFFLINE_CASE", "")
    try:
        result = grade(case, Path(os.environ.get("EVALUATE_WORKSPACE") or "."), agent_commands())
    except Exception as error:  # report, never pass on an error
        print(f"offline grader error: {error}", file=sys.stderr)
        result = {"name": "offline-" + case, "kind": "code", "passed": False, "score": 0,
                  "evidence": f"grader error: {error}"}
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
