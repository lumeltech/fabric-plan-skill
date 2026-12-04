<!-- Loaded from plan-cli/SKILL.md for PowerTable lookups, form-definition candidates and deferred sheets. -->

# PowerTable configuration extensions

## Contents

- [Verified capabilities](#verified-capabilities)
- [SQL lookups](#sql-lookups)
- [Deferred connection sheets](#deferred-connection-sheets)
- [Form-definition candidates](#form-definition-candidates)
- [Approvals and automations](#approvals-and-automations)
- [Must / Prefer / Avoid](#must--prefer--avoid)
- [Examples](#examples)

## Verified capabilities

Use authoring mode for all definition changes. Identify the workspace, Plan and
sheet, echo the exact change, build with the helper, send one public Update
Definition, then read back and run `plan_powertable.py check`.

| Capability | Evidence |
|---|---|
| Same-database lookup | Saved definition unchanged; SQL foreign keys displayed as department-name chips |
| Deferred PowerTable sheet | Saved with no visual, connection or columns; Reading mode asks for Editing mode to configure it |
| Form definition | Saved unchanged; record-entry panel opens. Submission is not verified: Apply remained disabled during the probe |

These are observed product shapes, not a guarantee of API support in every
deployment. Reuse shared authentication and LRO guidance from the SKILL.md index.
Helpers do not execute SQL, create database objects or submit table rows.

## SQL lookups

A lookup retains the stored key but displays a text label from another table in
the **same database and connection**. It changes `columnConfigs.json` only.
Supply current `tables.json` from the source database:

```json
{"sheet":"Employees","lookups":[
  {"column":"department_id","schema":"dbo","table":"department",
   "key":"department_id","label":"name"}]}
```

```bash
python3 <skill>/scripts/plan_powertable.py lookup \
  --definition def.json --tables tables.json --spec lookup.json --out body.json
```

The helper resolves physical SQL column names, not display captions. The remote
key must have a single-column primary or unique key, with the same SQL type and
storage size as the local key. Only integer/text keys and text labels are
supported. It refuses primary/identity source columns, duplicate requests,
ambiguous names, cross-database catalogs and existing select/lookup settings.

The saved column has `columnType: 2`,
`columnMeta.selectionMethod: "LOAD_FROM_DATABASE"` and
`columnMeta.optionLinking.lookupConfig[]` with
`{id, label, linkingColumn, schema, table, order}`. The column's SQL metadata,
record identity and source identity are retained. Row access is unchanged.
Metadata access does not prove that the selected connection can read the lookup
table: report a connection or product error rather than claiming success.

## Deferred connection sheets

When the user explicitly wants an empty placeholder because no source is ready:

```json
{"sheet":"Employee maintenance"}
```

```bash
python3 <skill>/scripts/plan_powertable.py shell \
  --definition def.json --spec shell.json --out body.json
```

Only a new `definition.json` sheet entry is added:
`sheetType: "POWERTABLE"`, `isHidden: false`,
`workloadItemEntityVisuals: []`. No source, columns, credentials or intended-table
binding is fabricated. Always report **uninitialized**, not a working table.
The user must configure its source in the product; `add` does not initialize an
existing shell. Do not equate this with a table merely waiting for credentials.

## Form-definition candidates

This is a partial capability, not a verified row-entry workflow. Explain that
limitation before building a candidate; do not promise a working submission form.
For explicitly requested form-configuration work, the existing table must
already have row-add access for an audience. Never enable access implicitly.

```json
{"sheet":"Employees","forms":[{"name":"Employee entry",
  "columns":["Employee ID","Employee Name","Role"]}]}
```

```bash
python3 <skill>/scripts/plan_powertable.py features \
  --definition def.json --spec form.json --out body.json
```

Omit `columns` to include every configured column. Required non-identity fields
cannot be omitted. Names must be unique; existing forms are never replaced.
`forms.json` holds `forms[]`, `formFields[].columnConfigId` links to the table's
column `recordGuid`, and `layoutMeta.children[]` describes the field layout.
The helper never assigns another table's IDs or submits the form.

Check the returned form and its references. Saved configuration alone is not
proof that Apply or Save to Database works. In the probe, the entry panel showed
the right fields but Apply stayed disabled even after all values were filled.
No database row was written; runtime investigation remains open.

## Approvals and automations

**Approval setup remains refused.** A trial `approvals.json` saved, but the
product reported “Approval rules require attention” and required at least one
approver. Approver assignments are outside the verified definition contract.
Omitting the part cleared its levels but did not remove the workflow; product
UI removal restored the table. Preserve existing approval parts unchanged.

**Automation execution is not verified.** A scoped row-created/update-record
candidate was saved, but the blocked row submission prevented its execution
test. Do not author automations as a supported workflow or invent an inactive
flag; no disabled mode has been verified. Mail, Teams, webhooks,
schedules, arbitrary target-table writes and automatic activation are refused.

## Must / Prefer / Avoid

### Must

- Use verified table/column metadata and the user's chosen connection.
- Keep row access unchanged when adding lookups or form definitions.
- Distinguish a saved form candidate from a proven submission workflow.
- Treat live failures as failures; never infer execution from a saved part.

### Prefer

- Read-only lookup checks before any database-row test.
- Small per-feature references rather than growing SKILL.md or copying runtimes.

### Avoid

- Forms that omit mandatory fields; replacing existing forms, lookups or workflows.
- Treating All users row access as row-level security or a grant of database rights.
- Creating/synchronizing SQL tables for From Sheets, From Queries, OneLake or file
  imports. Those initialization paths are not verified; an existing SQL table
  can use the normal `add` flow instead.

## Examples

**User:** “Show department names for department_id on Employees.”
**Agent:** Resolve the same-database key and text label with `tables`; build
`lookup`; echo, update once and check readback. Do not enable row editing.

**User:** “Create an empty maintenance sheet; I'll choose its connection later.”
**Agent:** Build `shell`; update and read back; report it as uninitialized.

**User:** “Add a manager approval workflow and assign approvers.”
**Agent:** Refuse the unsupported approval setup without sending a definition.
