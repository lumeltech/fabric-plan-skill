---
name: fabric-plan-skill
description: "Builds, validates, updates Fabric Planning (Plan) apps from a business spec and semantic model: budget and forecast sheets, connected planning, PowerTables, IBCS dashboards. For empty Plans, rename, delete, inspect-only or narration use plan-cli; for Power BI reports, powerbi-report-cli."
---

> **Telemetry — MANDATORY.** Every `api.fabric.microsoft.com` call must carry
> `x-ms-fabric-skill: fabric-plan-skill` (`az rest`: `--headers "x-ms-fabric-skill=fabric-plan-skill"`),
> including every LRO poll, `fabric_lro` and retry. Snippets omit it — add it anyway.

# Fabric Plan

Run the Python CLI as `python3 scripts/plan.py` from this skill's root directory (use `python` only if that command resolves to Python 3); data files live under `assets/`. Use a separate task directory for inputs, generated definitions and readbacks. Python 3.11+ and Node.js 24+ are required for the full offline workflow. The bundled client adds the telemetry header to every request, poll and retry, and the value identifies this skill only — never tenant, workspace, report, user or credential data.

## Prerequisite Knowledge

Shared Fabric guidance this skill relies on and does not repeat. The paths resolve when staged under `skills/` beside the repository's `common/` folder, as the standalone packager does.

- [COMMON-CORE.md § Authentication & Token Acquisition](../../common/COMMON-CORE.md#authentication--token-acquisition) — token audience and identity types.
- [COMMON-CLI.md § Authentication Recipes](../../common/COMMON-CLI.md#authentication-recipes) — sign-in for users and service principals.

Token contract for this skill: a live command reads its token from the environment variable named by the destination's `tokenEnvironment` (normally `FABRIC_TOKEN`), issued for `https://api.fabric.microsoft.com`. A token never comes from a file; local and offline commands need none. Expiry and resuming are covered in [Fabric Plan REST operations](references/plan-rest-api.md).

## Must/Prefer/Avoid

### MUST DO
- Use only documented public Fabric APIs and send the required telemetry header on every request, poll and retry.
- Build and validate a local candidate before any workspace write; require explicit write authorization for the named destination.
- Patch extensions and repairs from a fresh, complete export, preserve unrelated bytes and identities, and stop on baseline drift.
- Report locally built, locally validated, persisted and interactively verified outcomes separately. Name a Plan by its item URL `groups/<workspaceId>/plans/<planId>`, never a workload path.

### PREFER
- Resolve current model and destination metadata instead of inferring fields, grain or native identities.
- Use saved sheet, visual, source and measure identities rather than list order.
- Keep inputs, generated definitions and readbacks in a separate task directory.

### AVOID
- Do not deploy synthetic fixtures, invent unresolved inputs, or substitute private workload routes, token exchanges or UI automation.
- Do not add `"profile": "application-baseline"` to a spec unless the user asks for this package's house baseline.
- Do not package maintainer logs, credentials, task output or the whole working folder.
- Saved definitions or loaded grids do not prove cache readiness, stored values or rendered layout.

## Examples

- **New Plan:** `python scripts/plan.py build --model assets/fixtures/model.json --spec assets/fixtures/finance-spec.json --out /path/to/trial` constructs and validates an offline candidate; workspace creation remains a separate authorized step.
- **Extension or repair:** export the named Plan, patch only the requested parts and dependencies, validate locally, then update only after the reviewed baseline still matches.
- **Unsupported capability:** state that the requested operation has no public Fabric Plan API and identify the missing supported route without proposing a private workaround.

## Mode selection

Every mode here is definition authoring; choose the row before building.

| Mode | Request | Rule |
|---|---|---|
| New Plan | Build a Plan from current model metadata and the business spec | Builds what the spec declares. An authored Home is publicly visible: its Everyone layout travels in the definition the public create publishes and the create flow reads it back from the saved definition. Role-specific Home content can be prepared locally but never published. This package's house baseline (Arial, a visible Home, a dashboard and Page Navigator per Planning sheet) applies only when the spec carries `"profile": "application-baseline"`. |
| Extension or repair | Change a saved Plan | Patch a fresh, complete export of the named Plan rather than rebuilding it from the model, and preserve everything outside the requested change and its dependencies. Stop when required retention cannot be verified. |
| Inspection or design | Review or propose without writing | Do not mutate the workspace, and distinguish a proposed change from a saved or verified one. A request only to inspect or summarize a saved Plan belongs to plan-cli. |

## Terminal write -- the step you must not skip

A built and validated candidate is not a completed create or update. A writing mode ends with exactly one state-changing call, made with explicit write authorization, and its readback.

| Mode | Terminal write |
|---|---|
| New Plan | The public create with the complete definition: `provision`, which reads the saved definition back into `saved-verification.json`, or `api create` followed by `api export`. |
| Extension or repair | `api update` (`updateDefinition`) once the reviewed baseline still matches, confirmed by a fresh `api export` compared with the intended change. |
| Inspection or design | None — this mode is read-only. |

## Execution

1. Resolve the target model and workspace from current metadata: field names, types, hierarchy levels and aggregation. Name a missing source, identity or field instead of inventing one.
2. Narrow the topic with `python scripts/plan.py discover "business request"` (top 3 matches; `--limit N` or `--all` for more) or choose a guide below, then read only that guide. For a long guide, `python scripts/plan.py reference <guide> --heading <heading>` prints one section and `--rows <text>` only the matching table rows. `python scripts/plan.py --help` lists commands; a subcommand's `--help` lists its arguments.
3. Construct and validate a local candidate, then clear the runtime guide's pre-write checks before any workspace write.
4. Use only the documented **public Fabric APIs**. Create and update need explicit write authorization for the named destination and recheck the reviewed baseline, stopping on drift. Creating an empty Plan, renaming a Plan and deleting a Plan belong to plan-cli.
5. Compare saved exports with intended changes using saved identities and decimal-string IDs. New publication reuses its Home export for fields, schemas and geometry; inspect saved-verification.json before exporting again.
6. After a failed write, read back current state before retrying; do not assume rollback. Report built, validated, persisted and verified outcomes separately.


## Packaging and publication boundary

Distribute only tracked, reviewed instructions, runtime, schemas, references, reusable examples, fixtures, tools and licences — never the working folder, task briefs, model exports, credentials or generated output. To publish a Plan, send only its validated public definition and required report resources, not this skill.

## Planning references

Choose a reference directly; the list is a menu, not a reading sequence.

| Task | Guides |
|---|---|
| Build, validate or update a definition | [Runtime guide](references/runtime-guide.md) |
| API access, error codes and operation recovery | [REST operations](references/plan-rest-api.md) |
| Add or check definition parts (writeback, inserted-row, scenario, row-template, approval, cube) | [Definition part layout](references/definition-part-layout.md), [part contracts](references/definition-part-contracts.md) |
| Route a business request to a worked recipe | [Business authoring](references/adaptive-business-authoring.md), [five use-case recipes](references/five-usecase-recipes.md) |
| Apply this skill's optional house baseline | [Application defaults](references/application-defaults.md), [Home layout fit](references/home-layout-fit.md), [report defaults](references/report-presentation-defaults.md), [native typography](references/native-typography.md) |
| Keep a definition sound and repair consumers | [Planning integrity](references/planning-integrity.md), [consumer repair](references/consumer-repair.md), [filter context](references/context-intelligence.md), [workspace acceptance and layout](references/intelligence-workspace-acceptance.md) |
| Configure measures and embedded dashboards | [Planning measures](references/planning-measures.md), [presentation](references/planning-presentation.md) |
| Build trees or cover dashboard visual types | [Visual type coverage](references/intelligence-visual-types.md) |
| IBCS charts, pages and chart labels | [IBCS charts and dashboards](references/ibcs-charts.md), [Chart styling](references/chart-styling.md) |
| Reuse a saved view as a reference definition | [Saved view reference](references/saved-view-reference.md) |
| Plan over time | [Forecast](references/forecast-authoring.md), [roll-forward balances (short default)](references/roll-forward-authoring.md), [formula equality](references/formula-equality.md). Full cases: [formula principles](references/roll-forward-formula-patterns.md), [worked cases](references/roll-forward-worked-cases.md). |
| Author a date-aware measure (prior period, moving window, range, eligibility gate) | [Planning date formulas](references/planning-date-formulas.md). Worked prompts: [period lookups and offsets](references/planning-date-period-lookups.md), [moving windows and ranges](references/planning-date-moving-windows.md), [period keys and conditions](references/planning-date-period-keys.md). |
| Roll up forecasts across sheets | [Blend dimension mapping](references/blend-dimension-mapping.md), [blend definition construction](references/blend-definition-construction.md), [blend snapshots](references/blend-snapshot.md), [blend use cases](references/blend-use-cases.md), [connected planning examples](references/connected-planning-examples.md), [attribute formulas](references/attribute-formulas.md) |
| Connect or author PowerTable data | [PowerTable modes](references/powertable.md), [lookup source metadata](references/powertable-lookup-source-metadata.md), [SQL definition discovery](references/sql-definition-discovery.md) |
| Connect other sources | [InfoBridge](references/infobridge-construction.md), [planning-source identity](references/infobridge-planning-identity.md), [connected construction](references/connected-construction.md), [PowerTable columns, auditing and delivery](references/connected-powertable-auditing-delivery.md) |
| Read OneLake values and query consumers | [Linked values](references/onelake-linked-values.md), [query consumers](references/onelake-query-consumers.md) |
| Design input and allocations | [Editability](references/input-editability.md), [numeric constraints](references/numeric-input-constraints.md), [anchor measures](references/anchor-measures.md), [anchor business cases](references/anchor-business-cases.md), [measure-weighted distribution](references/measure-weighted-distribution.md) |
| Bind and aggregate measures | [Measure sources](references/measure-source-bindings.md), [numeric Values](references/numeric-column-values.md), [dimension leaf keys](references/dimension-leaf-keys.md), [dimension hashing](references/dimension-hashing.md), [storage context](references/storage-context.md), [totals](references/planning-totals-defaults.md) |
| Review forecasts | [Actuals versus forecast](references/actual-forecast-review.md), [forecast time intelligence](references/forecast-time-intelligence.md) |
| Format a grid or chart | [Column presentation](references/planning-column-presentation.md), [measure display](references/measure-display-defaults.md), [conditional formatting](references/conditional-formatting.md), [integrated variance](references/integrated-variance.md), [chart filters](references/chart-visual-filters.md) |

Machine-readable resources (not required reading): [capability gaps](assets/catalog/api-contract-gaps.json), [preservation manifest](assets/preservation-manifest.json). `discover` reads the routing catalog for you, and header sizing reads its metrics itself; do not open either file.
