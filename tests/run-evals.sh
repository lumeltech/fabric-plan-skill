#!/usr/bin/env bash
# Run the fabric-plan-skill checks and Vally evals locally before opening a PR.
#
#   tests/run-evals.sh                     T0 static checks + T1 smoke eval
#   tests/run-evals.sh --full              ... + T2 full eval
#   tests/run-evals.sh --connected         ... + T3 connected eval (your workspace)
#   tests/run-evals.sh --sweep             delete leftover fps-eval-* Plans from runs over 6 hours old
#   tests/run-evals.sh --static            T0 only (no model, no Copilot)
#   tests/run-evals.sh --runs 3            trials per stimulus
#   tests/run-evals.sh --dry-run           check setup only; run no eval
#
# Settings come from tests/evals/local.config.json (git-ignored; copy
# tests/evals/local.config.example.json). Copilot access uses COPILOT_GITHUB_TOKEN
# when set (recommended: a fine-grained token limited to Copilot), otherwise the
# configured `gh` login. Fabric access uses your `az login`, and only the
# connected tier receives a Fabric token. See tests/evals/README.md.
set -euo pipefail

VALLY_VERSION="0.20.0"
COPILOT_SDK_VERSION="1.0.34"   # imported directly by the model check below
SKILL_NAME="fabric-plan-skill"
# Shipped files only (package-manifest.json runtime-required + examples).
SHIPPED="SKILL.md README.md LICENSE apm.yml references scripts assets"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONFIG="$ROOT/tests/evals/local.config.json"
GRADER="$ROOT/tests/evals/_graders/connected_grader.py"
VALLY_HOME="${FABRIC_PLAN_VALLY_HOME:-$HOME/.cache/$SKILL_NAME/vally-$VALLY_VERSION}"

step() { printf '\n\033[1m== %s\033[0m\n' "$*"; }
fail() { printf '\033[31mERROR:\033[0m %s\n' "$*" >&2; exit 1; }
cfg() { python3 -c 'import json,sys;print(json.load(open(sys.argv[1])).get(sys.argv[2],""))' "$CONFIG" "$1"; }

full=0; connected=0; sweep=0; static_only=0; dry_run=0; runs=1
while [ $# -gt 0 ]; do
  case "$1" in
    --full) full=1 ;;
    --connected) connected=1 ;;
    --sweep) sweep=1 ;;
    --static) static_only=1 ;;
    --dry-run) dry_run=1 ;;
    --runs)
      { [ $# -ge 2 ] && [[ "$2" =~ ^[1-9][0-9]*$ ]]; } || fail "--runs needs a positive number"
      runs="$2"; shift ;;
    -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
    *) fail "Unknown option: $1 (see --help)" ;;
  esac
  shift
done

cd "$ROOT"
summary=()
# Never hand an inherited credential to an agent that is not meant to have it.
unset FABRIC_TOKEN GH_TOKEN GITHUB_TOKEN

# Fabric: a current token from az (never exported) and the test workspace ID.
fabric_token() {
  az account get-access-token --resource https://api.fabric.microsoft.com --query accessToken -o tsv 2>/dev/null
}
resolve_workspace() {
  command -v az >/dev/null || fail "Azure CLI (az) is required"
  [ -f "$CONFIG" ] || fail "Create $CONFIG from tests/evals/local.config.example.json"
  fabric_token >/dev/null || fail "No Fabric token from az (run: az login)"
  ws_id="$(cfg workspaceId)"
  if [ -z "$ws_id" ]; then
    ws_id="$(python3 "$GRADER" --resolve-workspace "$(cfg workspaceName)")" || fail "Set workspaceId in $CONFIG"
  fi
}

# ---------------------------------------------------------------- sweep only
if [ "$sweep" = 1 ]; then
  step "Sweep leftover eval Plans"
  resolve_workspace
  # Workspace-wide: removes any developer's eval Plans from runs started over 6 hours
  # ago (well past the 45-minute token window), never undated or recent ones.
  python3 "$GRADER" --sweep "$ws_id" "fps-eval-" 6 || fail "some Plans could not be deleted"
  exit 0
fi

# ---------------------------------------------------------------- T0 static
step "T0 static checks"
command -v python3 >/dev/null || fail "python3 is required"
command -v node >/dev/null || fail "Node.js is required"
if python3 -c 'import pytest' 2>/dev/null; then
  python3 -m pytest -q tests || fail "unit tests failed"
else
  python3 scripts/plan.py test >/dev/null || fail "unit tests failed (run python3 scripts/plan.py test)"
fi
for f in scripts/tools/*.cjs; do node --check "$f" || fail "syntax error in $f"; done
python3 scripts/plan.py --help >/dev/null || fail "plan.py does not start"
summary+=("T0 pass")

if [ "$static_only" = 1 ]; then
  step "Summary"; echo "${summary[*]}"; exit 0
fi

# ---------------------------------------------------------------- setup
step "Setup"
[ -f "$CONFIG" ] || fail "Create $CONFIG from tests/evals/local.config.example.json"
gh_account="$(cfg githubAccount)"
model="$(cfg model)"; judge="$(cfg judgeModel)"
[ -n "$model" ] && [ -n "$judge" ] || fail "Set model and judgeModel in $CONFIG"

if [ ! -x "$VALLY_HOME/node_modules/.bin/vally" ] || [ ! -d "$VALLY_HOME/node_modules/@github/copilot-sdk" ]; then
  echo "Installing @microsoft/vally-cli@$VALLY_VERSION into $VALLY_HOME"
  mkdir -p "$VALLY_HOME"
  (cd "$VALLY_HOME" && npm install --silent --no-fund --no-audit \
    "@microsoft/vally-cli@$VALLY_VERSION" "@github/copilot-sdk@$COPILOT_SDK_VERSION")
fi
VALLY="$VALLY_HOME/node_modules/.bin/vally"

for spec in tests/evals/*/eval.yaml; do
  "$VALLY" lint --eval-spec "$spec" --strict >/dev/null || { "$VALLY" lint --eval-spec "$spec" --strict; fail "lint failed: $spec"; }
done
echo "Eval specs lint clean"

# Copilot credential. The agent's shell can read it, so prefer a fine-grained
# token limited to Copilot over a gh login with repo and workflow scopes.
if [ -n "${COPILOT_GITHUB_TOKEN:-}" ]; then
  copilot_source="COPILOT_GITHUB_TOKEN"
else
  command -v gh >/dev/null || fail "Set COPILOT_GITHUB_TOKEN or install the GitHub CLI (gh)"
  if [ -n "$gh_account" ]; then
    COPILOT_GITHUB_TOKEN="$(gh auth token -u "$gh_account" 2>/dev/null)" || fail "gh has no login for $gh_account (run: gh auth login)"
  else
    COPILOT_GITHUB_TOKEN="$(gh auth token 2>/dev/null)" || fail "gh is not signed in (run: gh auth login)"
  fi
  copilot_source="gh login ${gh_account:-(active)}"
  echo "Note: the agent can read this gh token. A fine-grained token limited to Copilot in COPILOT_GITHUB_TOKEN is safer."
fi
# COPILOT_GITHUB_TOKEN for the agent runtime, GITHUB_COPILOT_API_TOKEN for the LLM judge.
export COPILOT_GITHUB_TOKEN GITHUB_COPILOT_API_TOKEN="$COPILOT_GITHUB_TOKEN"

# Vally refuses a model the Copilot runtime does not list; check both up front.
cat > "$VALLY_HOME/list-models.mjs" <<'EOF'
import { CopilotClient } from "@github/copilot-sdk";
const c = new CopilotClient({ gitHubToken: process.env.COPILOT_GITHUB_TOKEN });
try { await c.start(); console.log((await c.listModels()).map((m) => m.id).join("\n")); }
catch (e) { console.error(String(e.message || e).split("\n")[0]); process.exitCode = 1; }
finally { await c.stop().catch(() => {}); }
EOF
models="$(cd "$VALLY_HOME" && node list-models.mjs 2>&1)" || fail "Copilot model lookup failed for $copilot_source: $models"
for m in "$model" "$judge"; do
  [ "$m" = auto ] && [ "$m" = "$model" ] && continue
  printf '%s\n' "$models" | grep -qx "$m" || fail "Model '$m' is not available to $copilot_source. Available: $(printf '%s ' $models)"
done
echo "Copilot ($copilot_source) offers $model (agent) and $judge (judge)"

if [ "$connected" = 1 ]; then
  [ "$(cfg allowWrites)" = "True" ] || fail "--connected creates and deletes Plans; set allowWrites to true in $CONFIG"
  resolve_workspace
  # The agent keeps one token for the whole connected run (up to ~45 minutes), and
  # az hands out its cached token until a few minutes before it expires.
  left="$(fabric_token | python3 -c 'import base64,json,sys,time;p=sys.stdin.read().strip().split(".")[1];print(int((json.loads(base64.urlsafe_b64decode(p+"==="))["exp"]-time.time())//60))')"
  [ "$left" -ge 45 ] || fail "Your az Fabric token expires in $left minutes; the connected run needs 45. Run 'az logout && az login' for a fresh token, or rerun after it expires."
  echo "Fabric workspace $ws_id; token valid for $left more minutes (given to the connected tier only)"
fi

# The skill folder Vally loads must be a real copy named after the skill, and
# hold only what ships (package-manifest.json). Never stage tests/: the eval
# rubrics, grader patterns and connected grader must stay out of the agent's reach.
stage="$(mktemp -d "${TMPDIR:-/tmp}/$SKILL_NAME-evals.XXXXXX")"
trap 'rm -rf "$stage"' EXIT
mkdir -p "$stage/skills/$SKILL_NAME"
(cd "$ROOT" && rsync -aR --exclude __pycache__ --exclude '*.pyc' $SHIPPED "$stage/skills/$SKILL_NAME/")
[ ! -e "$stage/skills/$SKILL_NAME/tests" ] || fail "tests/ must not be staged into the skill"

[ "$dry_run" = 1 ] && { step "Summary"; echo "${summary[*]} · setup ok (dry run)"; exit 0; }

# ---------------------------------------------------------------- evals
out="$ROOT/vally-results/$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$out"
status=0

run_eval() { # name spec [extra vally args...]; WITH_FABRIC=1 gives this tier a Fabric token
  local name="$1" spec="$2"; shift 2
  step "$name"
  local log="$out/$name.log"
  set +e
  # The token is exported inside a subshell only, never passed as a command-line
  # argument (where ps could show it) and never left in the runner's environment.
  ( if [ "${WITH_FABRIC:-0}" = 1 ]; then FABRIC_TOKEN="$(fabric_token)"; export FABRIC_TOKEN; fi
    exec "$VALLY" eval -e "$spec" --skill-dir "$stage/skills" --model "$model" --judge-model "$judge" \
      --runs "$runs" --workers 1 --max-retries 0 --output-dir "$out/$name" "$@" ) 2>&1 | tee "$log" \
    | perl -pe 's/\e\[[0-9;]*m//g' | sed -n '/^Summary/,/^Saved/p'
  local rc=${PIPESTATUS[0]}
  set -e
  local line; line="$(perl -pe 's/\e\[[0-9;]*m//g' "$log" | grep -Eo '[0-9]+/[0-9]+ \(score [0-9.]+%' | head -1)"
  summary+=("$name ${line:-error}${line:+)}")
  [ "$rc" = 0 ] || status=1
}

run_eval smoke "tests/evals/$SKILL_NAME/eval.yaml"
[ "$full" = 1 ] && run_eval full "tests/evals/$SKILL_NAME-fulleval/eval.yaml"
if [ "$connected" = 1 ]; then
  run_id="$(date -u +%Y%m%d%H%M%S)$(printf '%05d' "$RANDOM")"
  echo "Connected run ID $run_id: Plans are named fps-eval-$run_id-*"
  WITH_FABRIC=1 run_eval connected "tests/evals/$SKILL_NAME-connected/eval.yaml" \
    --param "WORKSPACE_ID=$ws_id" --param "RUN_ID=$run_id"
  python3 "$GRADER" --sweep "$ws_id" "fps-eval-$run_id-" 0 || status=1
fi

step "Summary (paste into the PR)"
echo "${summary[*]} · model $model · judge $judge · vally $VALLY_VERSION"
echo "Results: $out"
exit $status
