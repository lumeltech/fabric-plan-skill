audience: internal

### Added

- **`fabric-plan-skill` runtime and CLI.** `scripts/plan.py` exposes 48 subcommands over
  `scripts/runtime/` (76 modules, Python standard library only). `scripts/tools/` holds the Node
  helpers for LZ-UTF8 payloads, HTTPS on managed Windows and visual placement, and
  `scripts/vendor/lzutf8/` the pinned library. `RUNTIME_CEILINGS` in `tests/test_package_policy.py`
  fails any growth in modules, lines or subcommands that a pull request does not justify.
- **Public-route transport.** `runtime.transport` sends only requests that match
  `scripts/runtime/public_routes.json`, adds `x-ms-fabric-skill` to every request, poll and retry,
  journals each write, and polls long-running operations on the public operation address, including
  in tenants that return a regional host. The skill name it sends is read from the `SKILL.md` front
  matter.
- **Saved-definition readback.** `check-import-contract --readback`, `audit-definition` with
  `--intent`, `--capture-intent` or `--home`, and the create flow in `provision` compare a saved
  export with what was authored: fields, dashboard geometry and the Everyone Home layout. Sheets
  resolve by record and visuals by identity, and numbers compare as decimals. A pass means the
  definition kept the authored content, never that formulas evaluate, values persist or pages render.
- **Everyone Home content.** `build_application` places the authored layout in
  `planProperties.json` under `almHomeLayout.roles` for the `__everyone__` role. Role-specific
  cards, order and priority stay local and are reported as not published.
- **Blends and date-aware formulas.** `runtime.blend`, `runtime.attribute_formulas` and
  `runtime.formula_intent`; `construct-native` builds `attribute-mapping`, `constant-mapping`,
  `repeat-mapping` and `mapping-table`; `discover` reports a matched formula pattern.
- **IBCS charts and pages.** Recipe codes C01–C13 and native chart templates, checked against each
  template's buckets. The IBCS chart theme is opt-in per chart (`"theme": "ibcs"`); a chart that
  names no theme follows the Plan theme.
- **Connected recipes in one pass.** `usecase complete` composes links, formulas, commentary,
  comparison charts and presentation locally. `usecase deliver` continues through an authorized
  create, a saved export and authored-definition verification.
- **Source-cache prerequisites.** Definition audits, saved verification and publication summaries
  report From Sheets source-cache prerequisites upstream first, including hidden owners and
  consumed reusable blend sources. No cache-initialization route was added.
- **Packaging boundary.** `tests/stage_skill.py` stages the skill folder (`SKILL.md`,
  `references/`, `scripts/`, `assets/`) and, with `--with-evals`, the eval specs and graders under
  `tests/evals/`. Examples and fixtures that no command reads and no guide names stay in the source
  repository. Staging into a skills repository writes nothing outside the skill folder and its
  evals, so the shared `common/` documents are never replaced. The eval runner and the manual eval
  workflow stage through it.
- **Scheduled schema check.** `.github/workflows/schema-drift.yml` compares the 21 pinned Plan
  schemas with the publisher each week and fails on drift.
- `assets/THIRD-PARTY-NOTICES.md` lists the vendored lzutf8 library, the xxHash translation, the
  pinned schemas and the Arial glyph widths.
- `assets/CONTRIBUTION.md` records that Lumel Technologies wrote the skill, what a skills
  repository receives and what stays in Lumel's development repository, and carries the MIT
  licence that covers the skill's original code and guide text. The generated `apm.yml` names
  Microsoft Fabric as author for every skill; this file keeps the skill's own authorship with it.

### Changed

- **Token set-up links the shared guidance.** `SKILL.md` has a Prerequisite Knowledge section with
  the two `common/` authentication links, and `SKILL.md` and the REST guide keep only the
  `FABRIC_TOKEN` contract. This reverses the earlier self-contained wording, which the quality
  checker blocks.
- **`SKILL.md` structure.** Mode selection and Terminal write tables are present. The description
  is 288 characters with no `Triggers:` list, which is what the `fabric-skills` bundle had room for
  when measured on 2 Dec 2026. The 11,000-byte cap on `SKILL.md` is replaced by the checker's own
  8,000-token warning line.
- **Routing.** Catalog modules have descriptive ids instead of feature codes, and equal scores
  resolve in the catalog's `tieOrder`, so the rename changed no ranking. `discover` returns the top
  3 matches unless `--limit N` or `--all` asks for more. A test keeps the `SKILL.md` guide menu,
  the catalog and `references/` in step.
- **Guides run commands, not Python.** `construct-native` gains twenty-four kinds
  (`blend-from-visuals`, `attribute-refs`, `dimension-hash`, `home-layout`, `query-fields`,
  `visual-type`, `chart-theme`, `plan-theme`, `chart-style`, `chart-filter-audit`, `consumer-audit`,
  `import-bindings`, `arial-fonts`, `sql-table`, `blend-snapshot-merge`, `definition-patch`,
  `lookup-mapping`, `blend-snapshot-check`, `blend-snapshot-verify`, `blend-stage-check`,
  `chart-describe`, `chart-recipes`, `native-capture-audit` and `registered-measure`), and an
  `--authored` option that passes the build's `construction.json` to a kind that reads it.
  `blend-from-visuals` also takes a `cube_catalog`, and `reference --rows <text>` prints only the
  matching rows of a long worked-case table. No guide shows Python to write any more, a test
  refuses a call into the runtime in a code block of any language, and every catalog action names a
  command. The dimension hashing guide gives the `dimension-hash` request and its input rules, not
  the derivation.
- **SQL schema discovery is a command.** `api sql-definition` reads a Fabric SQL database's project
  through the public `getDefinition` route with the destination's token, and with `--schema` and
  `--table` saves that table's parsed physical columns instead. It is read only. The capability gaps ledger
  no longer lists SQL schema discovery.
- **Every runtime function is reached from a command.** The blend snapshot preflight, readback and
  stage checks, the chart description and recipe catalog, the native capture audit and the
  registered-measure resolver, which only tests reached before, now have the kinds above.
  `powertable_factory.existing_source`, an alias of the `powertable-source` kind, is removed. A test
  refuses a runtime name in the routing catalog or the gaps ledger that no longer exists.
- **A saved export is re-sent unchanged only by its hash.** `api create` and `api update` skip the
  public-schema check only when the destination's `reviewedSavedExport` is the `baselineSha256`
  that `api export` recorded for the exact payload; any other value is refused, and without it the
  check runs. The policy test also refuses the product's internal feature-switch names.
- **Evals carry three layers.** Every stimulus in the smoke, full and connected specs has the Layer
  0 graders, a `tool-calls` grader and a `program` verifier. The full eval has 14 stimuli, one per
  capability group, including a three-turn build and a two-turn formula repair. Fifteen of the
  nineteen prompts do not name the skill, so their `skill-invocation` graders measure routing.
  `offline_grader.py` checks the artefact each offline case asked for and that nothing was sent to a
  workspace. The three specs pass `vally lint --strict` at the pinned version. They have not been
  run against a model, and their budgets are unmeasured.
- **Guides are named by topic.** The former `-part-02` and `-part-03` files are
  `roll-forward-worked-cases`, `planning-date-period-lookups`, `planning-date-moving-windows`,
  `planning-date-period-keys`, `intelligence-workspace-acceptance` and
  `connected-powertable-auditing-delivery`. Their content is unchanged, so the preservation hashes
  still match. The blend mapping guide is split by topic: `blend-definition-construction` holds the
  worked P&L example, the definition steps and the ALM fixtures, moved unchanged.
- **Capability gaps ledger.** Each entry of `assets/catalog/api-contract-gaps.json` says what is
  unavailable and what to use instead. The lists of unbundled documents and unrouted modules are
  gone.
- **Aggregation names.** Aliases fold toward the live product names: `avg` to `average`, `min` to
  `minimum` and `max` to `maximum`. `public_schema_view` maps them back only for the pinned
  `Planning/Properties` schema, which still enumerates `min` and `max`.
- **Schema checks recognise reviewed native extensions.** Object-form `homeLayout` and
  `almHomeLayout`, measure-backed numeric bounds and the reviewed dashboard visual types report
  `passed-native-extension` instead of a blocking conflict. The authored payload is unchanged.
- Plain dashboard column charts save the `COLUMN_VERTICAL` template Fabric already loads them with.
  Chart styles write data labels without a feature switch; chart background, global font and
  variance labels are not written.
- **The house baseline is opt-in.** A spec that carries `"profile": "application-baseline"` gets
  Arial on authored text, a visible Home, an Intelligence dashboard per Planning sheet and a Page
  Navigator per dashboard, held by `check-application-defaults` and the delivery gate as before.
  Without the profile, `build` and `provision` write only what the spec declares: no dashboard,
  Home, navigator or font is added, Home visibility is left to the product, and `provision`
  records `mandatoryDefaults: not-requested`. The five recipes and the full-application examples
  carry the profile, and their builds are unchanged. The bundled finance spec does not, so its
  offline build, and the evals that use it, produce four visible Planning sheets with no dashboard
  or Home.

### Removed

- Blank create, rename and delete of a Plan item. `plan-cli` owns them, and this skill hands those
  requests over. For the same reason the copy-an-existing-Plan route was not ported: it starts with
  a blank create, a rename and a delete.
- `runtime.export_lineage`, `runtime.readback` and helper functions that no command reached.
- The deferred-connection PowerTable flow: `prepare-maintenance`, `runtime.maintenance_shells` and its
  guide. `validate_plan` refuses a PowerTable sheet with no configured source visual, so a sheet-only
  placeholder can no longer be published; an unbindable PowerTable is reported as blocked.

### Fixed

- `provision` refuses a destination file with no Plan `name`, or a blank one, before any request
  is sent.
- Ordinary Plans no longer include an unrequested empty InfoBridge graph.
- Attribute registrations survive resumable provisioning, and publishing rejects a changed resume
  target and requires write approval.
- `validate_plan` refuses an `aggregationType` outside the live product set on every
  `PivotAssignment`, including the copies a filter card nests in `superFilterAssignments`.
- `repair-planning-properties` folds brownfield `min`, `max` and `avg` aliases to the live names
  and keeps existing `measureGuid` and formula references.
- The native stacked area chart accepts only an actual and a forecast, as its template does.
