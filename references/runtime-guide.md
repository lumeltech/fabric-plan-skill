# Build and inspect a Planning definition

## Contents

- [Construction](#construction)
- [Saved-definition verification](#saved-definition-verification)
- [Saved dashboard geometry](#saved-dashboard-geometry)
- [Public Fabric operations](#public-fabric-operations)

## Construction

Start with the business grain, not a template. For each sheet record who enters
which value, at what entity and period, in which units, and how a reviewer
should total it. Keep approval, access policy and scenario lifecycle as explicit
unresolved requirements unless the destination supplies those controls. A
filter, input field or color does not implement them.

The local builder takes a model catalog (`reference` and `fields`) and a spec
(`name` and `sheets`). Rows and columns use exact table-qualified model field
IDs. Use unique measure keys within each sheet. For example, a sheet may bind
a `Native` measure with `{"key":"base","kind":"Native","label":"Base pay",
"source":"Metrics[BasePay]"}`. The caption is not a substitute for the source.

```sh
python scripts/plan.py build --model current-model.json --spec application.json --out draft
python scripts/plan.py check-import-contract --spec application.json --construction draft/construction.json --out coverage.json
```

`validation.json` can report `passed-native-extension` for the reviewed native
dashboard visual types, object-form `homeLayout` and `almHomeLayout`, and target-input values that
the pinned historical public schemas do not describe. These rows are
normalized only for schema checking; the authored native payload is unchanged.
Treat `schema-conflict` or `schema-gap` as a deployment blocker. A passing
schema report is still static evidence, not backend or UI acceptance.

`runtime.authoring_flow` holds the base input contract, so a typed field the
destination cannot represent is not silently written as a Number input: a changed
input kind fails `check-import-contract` before the candidate is published. Create a
Plan once; reconcile an uncertain write from a fresh export rather than resubmitting
it, which is how a duplicate application is avoided. If a sandbox blocks the system
temp directory, point `TEMP`/`TMP` at the task directory.

Keep the original request with the candidate. Check that requested measures,
inputs, formulas and conditional rules survived construction together. When
editing a definition, start from a fresh complete export, keep unknown parts
and existing identities, and inspect the scoped diff. Do not silently rebuild
a smaller report when a requirement cannot be represented.

Before any workspace write, confirm each item against the request rather than
against the builder's exit status: every required input registration exists on
its owning sheet, each formula reference resolves to a measure that sheet
declares, every sheet binding points at the intended visual identity, each
dashboard carries the geometry its visuals need, and the import-contract
coverage report leaves no part unresolved.

## Saved-definition verification

Compare the export with the
intended change, not with the draft directory. Keep native numeric identities
as decimal strings; a re-encoded JSON number reads as a different ID. A field's
placement says where a grid appears, while its source owner and measure say
what formulas and bindings consume it, so check both and never infer either
from sheet order. Neither check shows that stored values survived.

`runtime.authoring_flow.verify_authored` automates that comparison over a decoded
export, and `check-import-contract --readback` runs it on the export passed to
`--candidate`. Every authored field must be present and equal while entries the
service added are allowed, sheets resolve by record and visuals by identity rather
than position, and numbers compare as decimals so a re-encoded value still matches.
`runtime.authoring_flow.contains` applies the same rule to one part. Lists stay
positional, so an appended entry is reported for the auditor that owns that list. An
empty reactive sheet list is a builder placeholder for the dashboard phase, while an
authored embed placement there is content that must survive the write. Passing means
authored fields survived, not that formulas evaluate, stored values persist or
geometry is correct.

For a new application, `publish_application` and `provision` reuse the single fresh
Home export as `saved-definition.json`. `saved-verification.json` checks authored
fields, authored-part schemas and the reviewed dashboard geometry; `savedDefinition`
in the delivery evidence names both files. Do not fetch a second export for these
same checks. A failed read or comparison remains a finding; resuming re-reads the
same Plan without another create.

The reusable `runtime.authoring_flow.verify_saved_definition` reports schemas of
service-added parts separately under `serviceAddedParts`. Empty service-added
InfoBridge/writeback companions and an unbundled platform schema remain visible
conflicts or gaps, not malformed authored content. The success status is only
`passed-authored-definition`; review those additional rows separately. Authored
schema conflicts still block publication and readback acceptance.

Only when comparing a new create, pass `create_sources=True` to either readback
helper to reconcile native numeric From Sheets IDs with exported portable GUIDs.
The same explicit create-only normalization applies to embedded placement keys
for geometry comparison; rectangles, source-sheet origins and other fields
still have to match. Never use create-time ordinals to reinterpret an existing
Plan update.

## Saved dashboard geometry

`runtime.public_alignment.capture_geometry`
records, per page, the matrix each embed resolves to, each placement entry and tile rectangle and the
canvas, keyed by identity. `provision` writes it as `dashboard-intent.json`; `audit-definition` captures it
with `--capture-intent` to a path you name and compares a later export with `--intent` through
`runtime.public_alignment.audit_geometry`, reporting moved, added, removed, reparented, collapsed or
off-canvas visuals, an ambiguous owner and canvas drift. Capture and compare must be separate reads.

## Public Fabric operations

`api export` calls `getDefinition` for the
selected workspace and Plan. `api create` takes a new name and complete
definition; `api update` targets an existing Plan with `updateDefinition`.
`api list` and `api get` read Plan metadata. Creating an empty Plan, renaming a Plan
and deleting a Plan belong to plan-cli.
Use an authorized identity and explicit destination config. For example:

```sh
python scripts/plan.py api export --config destination.json --run run --label baseline
```

Export, list and get are reads; create and update are writes. For asynchronous operations,
retain the operation receipt and resume with the same journal rather than
submitting a second create. A completed operation establishes API acceptance,
not formula evaluation, persisted cell values or permission to edit a cell.

For a repair, use a new run or export label to obtain a fresh baseline rather
than replaying a receipt. Patch the `body` of `result.json`; copy its top-level
`baselineSha256` into the update config. Review the changed parts and authorize
the update for that same Plan. A new update re-exports and compares the baseline;
if it differs, reconcile and review a new candidate. This is not a server-side
lock. Coordinate an exclusive edit window when loss of concurrent edits is
unacceptable. Afterward, use a new export label for readback.

Only `https://api.fabric.microsoft.com/v1` is a supported base. The transport's
64 MiB response limit is local, not a Fabric capacity guarantee. Check available
disk space and applicable destination limits before publishing large definitions.
Report unknown limits or rejected payloads; do not silently drop parts.
