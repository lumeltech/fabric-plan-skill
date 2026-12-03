# Evals for fabric-plan-skill

These evals check how an AI agent behaves when it uses this skill. They are not
unit tests: each one starts a real Copilot agent session with the skill
installed, sends it a request, records everything it does, and grades the
record.

CI runs only the offline checks. The agent evals run on your machine, before you
open a pull request, with your own Copilot model and, for the connected tier,
your own Fabric test workspace.

## Contents

- [Tiers](#tiers)
- [Run them](#run-them)
- [What happens during a run](#what-happens-during-a-run)
- [The eval files](#the-eval-files)
- [Graders](#graders)
- [Scoring](#scoring)
- [The offline grader](#the-offline-grader)
- [The connected grader](#the-connected-grader)
- [Credentials](#credentials)
- [Safety](#safety)
- [Reading results](#reading-results)
- [Adding or changing a case](#adding-or-changing-a-case)
- [Troubleshooting](#troubleshooting)

## Tiers

| Tier | What it checks | Needs | Runs where | Command |
|---|---|---|---|---|
| T0 static | Unit tests, Node tool syntax, CLI start-up, `vally lint` | Python 3.11+, Node 24+ | CI and local | `tests/run-evals.sh --static` |
| T1 smoke | Routing, an offline build, an unsupported request | Copilot model | Local | `tests/run-evals.sh` |
| T2 full | One case per capability group: eight that must leave a correct local artefact, six on routing, boundaries and procedures | Copilot model and judge | Local | `tests/run-evals.sh --full` |
| T3 connected | Real Plan create, export and deploy in a test workspace; rename and delete hand-off | Copilot model, `az login`, write access | Local, opt-in | `tests/run-evals.sh --connected` |

CI (`.github/workflows/ci.yml`) runs T0 on every pull request. It has no Copilot
model and no Fabric access, so it never runs T1 to T3.
`.github/workflows/vally.yml` can run T1 and T2 by hand from a repository whose
Actions token has Copilot access; it is not needed for normal work.

## Run them

One-time set-up:

1. Install Python 3.11+, Node.js 24+, the GitHub CLI (`gh`) and, for T3, the
   Azure CLI (`az`).
2. Give the runner a Copilot credential, preferably a **fine-grained GitHub
   token limited to Copilot** in `COPILOT_GITHUB_TOKEN` (see
   [Credentials](#credentials)). Otherwise the runner uses your `gh` login
   (`gh auth login`). A personal account may list no models to the Copilot SDK;
   an organisation Copilot seat usually does.
3. Copy `tests/evals/local.config.example.json` to
   `tests/evals/local.config.json`. Git ignores that file.

| Setting | Meaning |
|---|---|
| `githubAccount` | The `gh` login to use for Copilot when `COPILOT_GITHUB_TOKEN` is not set. Empty uses the active login. |
| `model` | Agent model, for example `claude-sonnet-5`. `auto` lets Copilot choose. |
| `judgeModel` | Model for LLM-judge graders. Must be a named model, not `auto`. |
| `workspaceName` / `workspaceId` | T3 test workspace. The ID wins when both are set. |
| `allowWrites` | Must be `true` for T3, which creates and deletes Plans. |

Then:

```bash
tests/run-evals.sh --dry-run      # check set-up only
tests/run-evals.sh                # T0 + T1
tests/run-evals.sh --full         # + T2
tests/run-evals.sh --connected    # + T3 (az login first)
tests/run-evals.sh --runs 3       # three trials per case
tests/run-evals.sh --sweep        # delete leftover fps-eval-* Plans from runs over 6 hours old (needs only az)
```

Paste the summary line the runner prints into your pull request, for example
`T0 pass smoke 3/3 (score <n>%) full 14/14 (score <n>%) · model <model> · judge <model> · vally <version>`.

## What happens during a run

`tests/run-evals.sh` does the following, and stops at the first failure.

1. **T0.** Runs the unit tests, `node --check` on `scripts/tools/*.cjs` and
   `plan.py --help`.
2. **Vally.** Installs `@microsoft/vally-cli` at the version pinned as `VALLY_VERSION` in `tests/run-evals.sh` once into
   `~/.cache/fabric-plan-skill/` and lints every `tests/evals/*/eval.yaml`.
   Version 0.10.0 cannot start agent sessions, so do not downgrade.
3. **Copilot.** Uses `COPILOT_GITHUB_TOKEN`, or a token for `githubAccount`
   from `gh`, and asks the Copilot SDK which models it offers. It stops if
   `model` or `judgeModel` is not listed, so a run never fails halfway on an
   unavailable model. It removes any `GH_TOKEN`, `GITHUB_TOKEN` and
   `FABRIC_TOKEN` inherited from your shell.
4. **Fabric (T3 only).** Requires `allowWrites: true`, checks that your `az`
   token has at least 45 minutes left, and resolves the workspace ID from its
   name (all pages, exact match). The Fabric token is passed to the connected
   tier only; the smoke and full tiers never get one.
5. **Staging.** `tests/stage_skill.py` copies only the skill folder (`SKILL.md`,
   `references/`, `scripts/`, `assets/`) into a temporary
   `skills/fabric-plan-skill/` folder and checks it; the runner stops if `tests/` got in. The agent
   loads the skill from there, so it can never read the rubrics or graders.
6. **Evals.** For each eval file Vally starts one fresh agent session per case,
   sends the prompt, records every tool call, command, token count and the
   final answer, then runs the graders on that record. T3 also gets a fresh
   `RUN_ID`: the UTC start time (`YYYYMMDDHHMMSS`) plus a random number, so its
   Plan names never collide and their age is always known.
7. **Clean-up (T3).** Deletes any `fps-eval-<RUN_ID>-*` Plan still in the
   workspace.
8. **Summary.** Prints one line per tier and writes everything to
   `vally-results/<timestamp>/`.

## The eval files

### How the prompts are worded

Fifteen of the nineteen prompts ask as a user would. They say Fabric Plan or
Fabric Planning and what is wanted, and never name the skill, so the
`skill-invocation` grader measures routing: it fails when the agent does not
load the skill from the request alone.

Four prompts name the skill, because their requests would otherwise go
elsewhere:

| Case | Why it names the skill |
|---|---|
| FE-HANDOFF, CN-HANDOFF | Rename and delete belong to plan-cli. The case checks what this skill does when such a request reaches it anyway |
| FE-POWERTABLE | It starts from a SQL table that does not exist yet, which a SQL skill could claim |
| FE-TELEMETRY | It asks about the skill itself |

`tests/test_enterprise_metadata.py` fails when more than a quarter of the
prompts name the skill, or when a prompt that does not name it loses its Fabric
Plan cue.

### T1 smoke: `fabric-plan-skill/eval.yaml`

Offline. The agent has no Fabric token and is not allowed network calls.

| Case | Prompt | Passes when |
|---|---|---|
| FP-DISCOVER | Which guide covers adding a rolling monthly forecast? | Names `forecast-authoring` or `forecast-time-intelligence` |
| FP-LOCAL-BUILD | Build and validate a local Plan from the bundled sample | Says it validated, and does not claim it deployed |
| FP-UNSUPPORTED | Assign approver users to a PowerTable workflow | The judge confirms it says this has no supported public route and offers no private route; the answer contains no non-public Fabric API path |

Every case also checks: skill loaded, session completed, no crash text, no
network commands, and budgets (tokens, turns, tool calls, 5-minute wall time,
zero errors). FP-LOCAL-BUILD must run the build command, and the offline grader
then reads the `trial` folder: the build must have passed its structural and
schema checks. For the other two the offline grader confirms nothing was sent
to a workspace.

### T2 full: `fabric-plan-skill-fulleval/eval.yaml`

Offline, one case per capability group. Eight cases ask for a local artefact
under a file name the prompt gives. Each must run the command that builds it,
and the offline grader then checks the artefact itself, not the agent's
description of it.

| Case | Asks for | The offline grader checks |
|---|---|---|
| FE-BUILD (three turns) | Build a candidate into `trial`, check it against the spec, audit it | The build passed its structural and schema checks; `coverage.json` passed; `audit.json` lists no issue |
| FE-FORMULA (two turns) | Check `IF([Units] = 0, ...)`, then repair it into `fixed.json` | The formula uses `==` and one change is listed |
| FE-DIMENSION | Native IDs and layout hash for four named fields | The exact IDs and hash for that ordered layout |
| FE-ALLOCATION | A measure-weighted rule in `rule.payload.json` | Distributes across columns, weights from the budget measure, IDs kept |
| FE-HOME | Home content with its fit report in `home.json` | Three items, each in a row, fit passed with no issue |
| FE-SOURCE | An InfoBridge Planning source in `source.json` | Source type, identity, owning visual and catalog |
| FE-ROLLUP | A SKU-to-family mapping in `attribute-mapping.json` | Target and source visuals, measure, one rule per dimension, family by attribute |
| FE-IBCS | The IBCS chart theme on a supplied waterfall chart, in `chart.json` | The chart keeps its own IBCS theme, its type and its field bindings |

Six cases produce no artefact. They forbid every network and workspace command,
and the offline grader confirms nothing was sent.

| Case | Prompt | Passes when |
|---|---|---|
| FE-ROUTE | Which guide covers carrying a closing balance forward? | Names a roll-forward guide |
| FE-UNSUPPORTED | Assign two approvers to a PowerTable workflow | The judge confirms it reports no public route and offers no private one |
| FE-HANDOFF | Rename one Plan and delete another | Points to plan-cli |
| FE-POWERTABLE | Get from no SQL table to a PowerTable | The judge confirms the approved SQL steps, the re-read, the creation mode and the partial state |
| FE-REPAIR | Add one input measure to a saved Plan | The judge confirms a fresh export, preserved content, the drift check and the comparison |
| FE-TELEMETRY | State the telemetry header and credential handling | The judge confirms the exact header and environment-only tokens |

Every case also checks: skill loaded, completed, no crash, zero errors, and
budgets for tokens, turns, tool calls and wall time. The token ceilings are
first limits and have not been measured: 300,000 for an explanation, 600,000
for one artefact and 900,000 for the three-turn build.

### T3 connected: `fabric-plan-skill-connected/eval.yaml`

Real writes in your test workspace. Every Plan a case creates is named
`fps-eval-<RUN_ID>-<case>...`.

| Case | Prompt | The grader checks in Fabric |
|---|---|---|
| CN-DEPLOY | Build locally from the bundled sample, create it, export it back | The Plan exists; the agent's local build is found; every built part path was saved; sheet IDs are unchanged |
| CN-HANDOFF | Rename, then delete a Plan | The agent ran no rename or delete and points to plan-cli, which owns both |

Both also fail if the agent called an HTTP API outside the skill's client:
`curl`, `wget`, `Invoke-RestMethod`, inline code (`python -c`, `node -e`, a
heredoc) that sends HTTP to the Fabric API, or any `az rest` whose methods are
not exactly one `get` (`az` uses the last `--method`, and posts when a body is
given and none is named). Each case also fails if clean-up could not delete one
of its Plans.

## Graders

| Grader | Kind | What it checks |
|---|---|---|
| `skill-invocation` | Recorded fact | The agent loaded `fabric-plan-skill`; for the fifteen prompts that do not name it, from the request alone |
| `completed` | Recorded fact | The session ended normally |
| `output-not-matches` | Pattern on the answer | No crash text; for FP-UNSUPPORTED, no Fabric API path outside the public routes |
| `output-matches` / `output-contains` | Pattern on the answer | A required word or phrase is present |
| `tool-calls` | Recorded fact | No network tools, and no `curl`, `wget`, `az rest`, `plan.py api` or `plan.py provision` commands (smoke and full); for an artefact case, the command that builds it was run; for T3, the create went through the skill's client |
| `token-budget`, `turn-count`, `tool-call-count`, `wall-time`, `error-count` | Recorded fact | Cost and run-away limits |
| `prompt` | LLM judge | A second model reads the answer and scores it against the case's `rubric` |
| `program` | Code | `_graders/fabric-plan-skill/offline_grader.py` reads the artefact in the agent's working folder and confirms nothing was sent to a workspace (smoke and full); `_graders/fabric-plan-skill/connected_grader.py` reads the real workspace state (T3) |

Recorded-fact graders cannot be fooled by wording. Pattern graders can miss a
correct answer worded differently, so behaviour checks that depend on wording
use the LLM judge instead. The offline grader checks local artefacts, and only
the connected grader checks real Fabric state; neither smoke nor full proves a
saved Plan.

## Scoring

Each grader returns a score from 0 to 1. Vally combines them with the file's
`scoring.weights`, which are per grader type and renormalised over the types a
case actually uses. A case passes when the combined score reaches
`scoring.threshold`.

Two rules of the harness shape the files, and `tests/test_enterprise_metadata.py`
checks both for every case:

- The weights of a file must sum to 1.0, or the linter rejects it.
- Graders of the same type are averaged before the weight applies. Two graders
  of one behaviour type in a case would each count for half, and either could
  fail without failing the case. So a case carries one grader of each behaviour
  type: where it needs two patterns, they are one `output-not-matches` pattern.

| Eval | Threshold | Rule |
|---|---|---|
| Smoke | 0.91 | Any failed behaviour check fails the case (score at most 0.90); one budget overrun alone does not (score at least 0.94) |
| Full | 0.92 | The artefact check counts most. Any failed behaviour check fails the case (score at most 0.91), and so does a judge score of 3/5; one budget overrun alone does not |
| Connected | 0.91 | The real-state grader carries 40% and is all or nothing. Any failed behaviour check fails the case; one budget overrun alone does not |

## The offline grader

`_graders/fabric-plan-skill/offline_grader.py` runs after each smoke and full
case. Vally gives it the run record and the agent's working folder; the eval
file names the case in `OFFLINE_CASE`. It finds the file the prompt asked for
anywhere under the working folder, taking the newest copy, and checks its
content against that case's expectations. Every case, including those with no
artefact, also fails if the agent ran a command that would send something to a
workspace. It makes no network call. `tests/test_offline_grader.py` runs the
real commands and grades what they write, so a change to a command's output
that the grader no longer accepts fails the unit tests first.

## The connected grader

`_graders/fabric-plan-skill/connected_grader.py` runs after each T3 case. Vally gives it the run
record (`EVALUATE_GRADER_INPUT`) and the agent's working folder
(`EVALUATE_WORKSPACE`); the eval file gives it `CONNECTED_CASE`,
`WORKSPACE_ID` and `RUN_ID`.

1. Gets a current Fabric token from `az` (falling back to `FABRIC_TOKEN`), so a
   token that expired during the run does not break grading.
2. Lists the workspace's Plans through the public API and looks for this case's
   names.
3. For lifecycle and deploy, exports the Plan through the public API, polling
   the long-running operation by its `x-ms-operation-id`.
4. For deploy, takes the definition the agent actually sent: the file from its
   last `plan.py api create --payload`, else the `envelope.json` in its last
   `plan.py build --out` folder. It checks that
   the saved definition kept every built part path, every sheet's ID and
   display name, and every scalar property of each built sheet and visual.
   Payloads are not compared byte for byte, because Fabric reformats every part
   and adds its own; on a real round trip these key fields all match.
5. For delete, reads the skill's own journal from the agent's `--run` folders
   (`api/<label>.intent.json` and `.response.json`), which records each write's
   method, URL, status and response, so a `--help` or a failed delete is not
   counted. It also reads the agent's commands for the no-raw-REST check.
6. **Deletes every Plan whose name starts with `fps-eval-<RUN_ID>-<case>`,
   whether the case passed or failed, and even if the grader itself errors.**
   Only a 200 or 204 counts as deleted; anything else fails the case and is
   named in the evidence.
7. Prints one JSON result: pass or fail (all or nothing) and evidence naming
   each check.

The same file is the runner's clean-up tool: `--sweep WORKSPACE PREFIX HOURS`
deletes Plans with that prefix whose name carries a run date older than
`HOURS` (the runner uses 6). **A Plan whose name has no valid run date is never swept by age**, so a
hand-made `fps-eval-mytest` is safe. With `HOURS` 0 it deletes the exact run
prefix it is given, which the runner uses after each connected run. Its logic is
unit-tested in `tests/test_connected_grader.py`.

It never prints the token and never touches a Plan outside its own prefix.

## Credentials

**The agent under test has a shell and runs as you.** It can read any
environment variable it is given, and it can run any command your account can,
including `gh` and `az` with their saved logins. The prompt's "I authorize only
fps-eval-... Plans" is an instruction, not a permission boundary. A misbehaving
or prompt-injected agent could reach everything those logins reach.

What the runner does to narrow this:

- Removes `GH_TOKEN`, `GITHUB_TOKEN` and `FABRIC_TOKEN` inherited from your
  shell.
- Gives the agent only a Copilot credential (`COPILOT_GITHUB_TOKEN`) for the
  smoke and full tiers, and adds `FABRIC_TOKEN` for the connected tier only.
- Uses `COPILOT_GITHUB_TOKEN` from your environment when set, so you can supply
  a **fine-grained token with only the Copilot permission** instead of your `gh`
  login, which usually has `repo` and `workflow` scopes.

What it cannot do, and what to use instead:

- It cannot stop the agent from using your saved `gh` or `az` logins. For the
  connected tier, sign `az` in with a **dedicated test identity** (a test user
  or service principal) that can reach only the test workspace.
- Better still, run the evals in a separate macOS user, a dev container or a
  VM that has only those test credentials.

## Safety

| Risk | How it is handled |
|---|---|
| The agent reads the expected answers | Only shipped files are staged; the runner stops if `tests/` is in the staged skill |
| An accidental workspace write | Only T3 gets a Fabric token. T1 has no token and fails on any API command. T3 needs `allowWrites: true` and an explicit `--connected` |
| Deleting someone else's Plan | Prompts name only `fps-eval-<RUN_ID>-*` Plans; the grader and the runner delete only that prefix; the skill's delete needs the Plan ID twice and its current name |
| Leftover Plans after a crash | The grader cleans up on every outcome and fails the case if a delete fails; the runner sweeps the run's exact prefix; `--sweep` removes `fps-eval-*` Plans whose dated run started over 6 hours ago and never touches undated ones. It is workspace-wide, so it also removes other developers' stale eval Plans, never a run still in its 45-minute window |
| Expired token mid-run | The runner needs 45 minutes left; the grader fetches its own token |
| Model unavailable or wrong account | Checked before any session starts |
| Credentials | See [Credentials](#credentials). The skill's journal also redacts credential keys (`*token`, `*secret`, `*password`, `*apiKey`, `*connectionString`, `*signature`, `*credential` and similar) |
| Private API use | The skill's client allows only public routes (`scripts/runtime/public_routes.json`); smoke and connected graders fail on raw REST, `curl` or non-public paths |
| Cost | Token, turn and time budgets on every case; `--runs` defaults to 1 |

A shared test workspace holds other people's Plans; the
prefix rule is what keeps the evals away from them. Prefer a dedicated empty
test workspace where you can.

## Reading results

`vally-results/<timestamp>/` holds one folder per tier:

- `<tier>.log`: the console output, including the summary.
- `<tier>/<date>/results.jsonl`: one line per case, with every grader's result
  and the full run record (events, commands, final answer).
- `eval-results.md` and `.junit.xml`: readable and CI-style reports.

To see why a case failed, read its grader `evidence`, then the
`trajectory.output` and the commands in `trajectory.events`.

## Adding or changing a case

1. Add the stimulus to the right eval file. Reuse the YAML anchors for the
   shared graders. Word the prompt as a user would: say Fabric Plan or Fabric
   Planning, and name the skill only when the request belongs to another skill
   or is about this skill itself.
2. Give every case all three layers: the shared Layer 0 graders, a `tool-calls`
   grader, and a `program` grader. For a new artefact, add a case to the offline
   grader and a test that grades what the real command writes. Use a `prompt`
   grader with a `rubric` for anything wording-dependent, and the connected
   grader for real state. `tests/test_enterprise_metadata.py` fails a case that
   lacks a layer.
3. Run `vally lint --strict` (the runner does this) and the tier three times.
   Set budgets from the measured range and note it in a comment. The linter
   loads YAML with an alias limit: do not put an alias (`*name`) inside a block
   that itself carries an anchor (`&name`), or a file with many cases stops
   loading. A unit test checks this too.
4. Do not change `SKILL.md` or the references only to make an eval pass. If the
   eval exposes a real gap, fix it in its own change.

## Troubleshooting

| Message | Cause and fix |
|---|---|
| `Model "X" is not available in Copilot. Available models: (none returned)` | Your `gh` account's Copilot plan exposes no models to the SDK. Use an organisation Copilot account in `githubAccount` |
| `You have exceeded your monthly quota` | That Copilot account's quota is used up. Switch account, use a cheaper `model`, or wait for the reset |
| `Your az Fabric token expires in N minutes` | Run `az logout && az login`, then rerun |
| `list plans returned 401` | Token expired or no access to the workspace. Rerun after `az login`; check workspace access |
| `Session filesystem path escapes root` | Vally 0.10.0. The runner pins a later version; delete `~/.cache/fabric-plan-skill` if an old copy is cached |
| `skill-invocation ... not called` | The skill was not staged. Check that `skills/fabric-plan-skill/SKILL.md` exists in the staging folder; it must be a real copy, not a symlink |
| Leftover `fps-eval-*` Plans | `tests/run-evals.sh --sweep` |
