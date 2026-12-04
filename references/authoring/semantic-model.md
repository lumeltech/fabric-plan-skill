<!-- Mode reference for the `plan-cli` skill. Loaded on demand from `SKILL.md` when the request connects a semantic model to a Plan item. -->

> **PRE-MUTATION REQUIREMENTS GATE (mandatory)**
> Before any create-with-model or update, confirm the request identifies the
> target workspace, the Plan (an existing Plan, or the exact name of a new one)
> **and** the semantic model (name and workspace). If any of these is missing or
> ambiguous, such as "connect a model to my plan" or a partial name with more than
> one match, ask one clarifying question and stop before any write. A request that
> names the Plan, the model and an explicit "connect" or "bind" IS the
> confirmation: echo the resolved Plan `displayName` + `id` and the model
> `displayName` + `id`, then proceed with the single write.

# plan-cli semantic-model binding -- connect a semantic model to a Plan

> **Scope**: connects one semantic model to a Plan that has none. It works for a
> **new** Plan (the model is sent with Create) or an **existing** Plan that has no
> model yet (Update Definition). It writes only the `semanticModelReference` of
> `definition.json`. It never edits sheets, visuals, other definition parts,
> narratives or editor state, and never replaces or changes a model that is already
> bound.
>
> **Permissions**: Create needs a workspace **Contributor** role (or higher) and
> `Item.ReadWrite.All`. Update Definition needs read and write permission on the
> Plan and `Item.ReadWrite.All`. The caller also needs read access to the semantic
> model's workspace. Every
> operation supports user, service-principal and managed-identity callers.

## Contents

- [What is connected](#what-is-connected)
- [Resolve the inputs](#resolve-the-inputs)
- [The binding block](#the-binding-block)
- [Bind on create (new Plan)](#bind-on-create-new-plan)
- [Bind an existing Plan](#bind-an-existing-plan)
- [Verify with a readback](#verify-with-a-readback)
- [Errors and troubleshooting](#errors-and-troubleshooting)
- [Must / Prefer / Avoid](#must--prefer--avoid)
- [Examples](#examples)

---

## What is connected

A Plan reads its data from one semantic model, recorded in the
`semanticModelReference` property of its `definition.json` part. The binding needs
no connection: the service accepts and keeps it without a `connectionId`, and the
Plan then opens with the model's tables and fields.

A Plan with no model has **no `semanticModelReference` property at all** in the
`definition.json` returned by Get Definition (an empty Plan returns only
`definition.json` and `.platform`). That absence is the only "no model" signal this
skill relies on. If the property is present, the Plan already has a model.

## Resolve the inputs

Use Finding Workspaces and Items in Fabric, the Fabric Control-Plane API via
`az rest` and the Long-Running Operations pattern in COMMON-CLI.md (linked from
SKILL.md). Always pass `--resource https://api.fabric.microsoft.com` and the
`x-ms-fabric-skill: plan-cli` header on every call, including LRO polls.

1. **Workspace and Plan.** List and filter for an exact name; follow every page.
   Zero matches means not found; more than one means ask which. For a new Plan,
   list the workspace's Plans first and stop if the exact name exists (see
   authoring mode for conflicts); never auto-rename or reuse it.
2. **Semantic model.** `GET /v1/workspaces/{workspaceId}/semanticModels`, filter on
   the exact `displayName`. Zero or several matches: ask. The model's workspace may
   differ from the Plan's workspace; resolve each by its own id and name.

## The binding block

Send this exact **legacy** shape, **without** a `connectionId`, as the
`semanticModelReference` property. The published schema still lists `connectionId`
as required, but the service keeps the binding without it, so the skill never
looks up or sends a connection.

> **Observed, not documented (November 2026).** Two parts of this shape differ
> from the published Plan definition schema and come from live trials and from
> definitions the Plan editor saved: leaving out `connectionId`, and sending
> `url`, which the schema does not list. `directLakeMode` and `directQueryMode`
> are sent as `false`, as the editor saved them for the Direct Lake model used in
> testing. If the service starts rejecting the binding (for example asking for a
> `connectionId`), stop and report the error; do not look up or create a
> connection.

| Property | Value | Where it comes from |
|---|---|---|
| `semanticModelId` | Model GUID | The semantic model listing |
| `semanticModelName` | Model `displayName` | The semantic model listing |
| `semanticModelWorkspaceId` | Workspace GUID of the **model** | Workspace resolution |
| `semanticModelWorkspaceName` | Workspace `displayName` of the **model** | Workspace resolution |
| `directLakeMode` | `false` | Always sent as `false` by this skill |
| `directQueryMode` | `false` | Always sent as `false` by this skill |
| `sourceType` | `"WORKLOAD"` | Constant |
| `url` | `https://app.powerbi.com/groups/<model workspace GUID>/datasets/<model GUID>` | Built from the two GUIDs above; the host is always `app.powerbi.com` |

Use only this shape. The portable shape (`semanticModel`, with or without
`connection`) is documented, but in live trials the service accepted it and then
did **not** keep it: the saved definition came back with no `semanticModelReference`. Do not send
`artifactId`, `datasetRelations` or `recordGuid`; the service fills them in. Always send
`url`: the service does **not** fill it in, and without it Table and Matrix visuals
fail with "Initialization Failed" (the table engine reports `missing field url`)
while charts still render. The Plan editor writes the same `url` when a user
connects a model.

`definition.json` is sent as an `InlineBase64` part (UTF-8 JSON, base64-encoded).
For a new Plan it holds exactly:

```json
{
  "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/plan/definition/Definition/1.0.0/schema.json",
  "workloadItemName": "<same as displayName>",
  "sheets": [],
  "semanticModelReference": { "semanticModelId": "<guid>",
    "semanticModelName": "<name>", "semanticModelWorkspaceId": "<guid>",
    "semanticModelWorkspaceName": "<name>", "directLakeMode": false,
    "directQueryMode": false, "sourceType": "WORKLOAD",
    "url": "https://app.powerbi.com/groups/<model workspace guid>/datasets/<model guid>" }
}
```

## Bind on create (new Plan)

Use the [Create Plan](https://learn.microsoft.com/en-us/rest/api/fabric/plan/items/create-plan)
operation with the optional `definition`, through the script. Save the JSON above
(the whole `definition.json`, binding included) as `definition.json`, then run the
command below. `create` sends only `definition.json`, so add a requested Intelligence
sheet entry here, but never a Planning sheet: it needs its visual's `properties.json`
and `writeback.json`. Add Planning sheets after the create, with the sheets flow
(or `plan_planning.py add-grid` with `newSheet` for a filled grid).

```bash
python3 <skill>/scripts/plan_chart.py create --workspace "$WORKSPACE_ID" --name "Budget 2027" \
  --definition definition.json --out plan.json
```

It sends one create with the telemetry header, prints the operation id, waits
(honouring `Retry-After`) and prints the new Plan id. On exit `3`, or if it was
stopped, rerun it with `--operation <id>`; never send a second create. If it says
the Plan may have been created, list the workspace's Plans and filter on the
exact name first. Then [verify](#verify-with-a-readback).

## Bind an existing Plan

1. **Get the current definition, once.** Run `python3 <skill>/scripts/plan_chart.py getdef
   --workspace <workspaceId> --plan <planId> --out getdef.json`. It sends Get
   Definition once with the telemetry header, prints the operation id, waits
   (honouring `Retry-After`) and saves the result, and it reports whether a model
   is bound and which sheets exist. Do not send Get Definition yourself; if it
   exits `3` or is stopped, rerun it with `--operation <id>`, never a new request:
   overlapping Get Definitions stay `Running` for many minutes.
2. **Check the guard.** Decode `definition.json`.
   - `semanticModelReference` **present**: **refuse.** Report the model it already
     names (`semanticModelName`, `semanticModelId`) and send nothing. This skill
     does not rebind, replace or remove a model.
   - **Absent**: continue.
3. **Build the update body.** Send back **every part Get Definition returned**,
   byte-for-byte, except `definition.json`, which gets the binding block added and
   nothing else changed. Do not add, drop or edit any other part.
4. **Send Update Definition**, the
   [Update Plan Definition](https://learn.microsoft.com/en-us/rest/api/fabric/plan/items/update-plan-definition)
   operation, exactly once: write `{"definition":{"parts":[ ... ]}, "source": <the "source" of getdef.json>}` to
   `body.json` and run `python3 <skill>/scripts/plan_chart.py update --workspace <workspaceId>
   --plan <planId> --body body.json`. It sends one request with no query string,
   waits for the operation and never fetches a `/result` (an update has none).
5. **If it does not finish.** On exit `3`, or if it was stopped, rerun `update`
   with `--operation <id>`; never send the update again. If it says the update
   may have been applied, read the Plan back first.

## Verify with a readback

Run `getdef` again (once, to `readback.json`), decode `definition.json`, and confirm:

- `semanticModelReference` is present and names the intended model and workspace;
- its `url` is `https://app.powerbi.com/groups/<model workspace GUID>/datasets/<model GUID>`;
- every other part is unchanged from before the update (a new Plan has none to
  compare).

Report the Plan `displayName` + `id` and the model `displayName` + `id`. The service adds `artifactId: null`,
`datasetRelations: []` and `recordGuid` to the saved block; that is expected. Do not
verify with `GET .../items/{id}/connections`: it does not show the saved definition.

## Errors and troubleshooting

| Condition | Action |
|---|---|
| Plan already has a model | Refuse; name the current model; send nothing. No override |
| Plan's binding has no `url` (bound before this fix); tables or matrices show "Initialization Failed" | Say so. An update cannot add `url` to an existing binding (the service keeps the saved binding unchanged); the user can create a new Plan bound with this skill, which sends `url`. Send nothing |
| `401` | Wrong token audience; re-authenticate against `https://api.fabric.microsoft.com` |
| Model not found or not readable | Report it; do not guess a similar model |
| `404` on Plan | Re-resolve the workspace and Plan |
| `409 ItemDisplayNameAlreadyInUse` (create) | Stop and report; no auto-rename |
| `409 ItemDisplayNameNotAvailableYet` (create) | The name is held for a few minutes after a delete; say so, do not spin-retry |
| `CorruptedPayload` | The body is malformed; check the base64 and JSON, fix, and send once more only after confirming no change was applied |
| Readback has no `semanticModelReference` | The write did not persist; report it. Do not claim success |
| `429` | Wait for `Retry-After`, then retry the **same** request once |
| Operation stays `Running` | Report it with the operation id; do not send a second Get Definition or update |
| Plan has an encrypted sensitivity label | Report that reading its definition needs usage rights; do not work around the label |

## Must / Prefer / Avoid

### Must

- **Refuse when a model is already bound.** Never rebind, replace or remove it.
- **Send only the binding.** Change `semanticModelReference` and nothing else.
- **Send the legacy shape** with its eight properties (including `url`) and **no `connectionId`**.
- **Use the `x-ms-fabric-skill: plan-cli` header and `--resource`** on every call.
- **Resolve every id by listing and filtering;** never hardcode or guess a GUID.
- **Read the Plan back after the write** before saying the model is connected.

### Prefer

- Resolving each id once and reusing it through the write and readback.
- Reporting the resolved names and ids in the same message as the result.

### Avoid

- Do NOT send a `connectionId`, create, edit or delete a connection, or ask for or
  handle credentials, tokens or secrets.
- Do NOT send sheets, visuals, `planProperties.json` changes or any part other than
  the unchanged ones returned by Get Definition.
- Do NOT append `?updateMetadata=true` or any other undocumented query parameter.
- Do NOT send the portable shape, or invent `directLakeMode` / `directQueryMode`
  values.
- Do NOT send a second Get Definition or update while one is running.

---

## Examples

### Example 1 -- Bind on create

**Prompt:** "Create a Plan called `Budget 2027` in `Finance` connected to the
`Sales Model` semantic model."

**Flow:** resolve the workspace, preflight the name, resolve `Sales Model`,
`POST .../plans` with the single `definition.json`
part, poll if `202`, read back, report the Plan and the bound model.

### Example 2 -- Bind an existing Plan with no model

**Prompt:** "Connect `Sales Model` to the `Budget 2027` Plan in `Finance`."

**Flow:** resolve the Plan and model; Get Definition once; the
`semanticModelReference` is absent; send every returned part with the binding added
to `definition.json`; poll the update; read back and confirm only `definition.json`
changed.

### Example 3 -- Plan already has a model

**Prompt:** "Connect `Sales Model` to the `Budget 2026` Plan."

**Flow:** Get Definition shows `semanticModelReference` naming `Old Model`. Report
that `Budget 2026` is already connected to `Old Model`, that this skill does not
change a bound model, and stop. No update call.

### Example 4 -- Ambiguous request

**Prompt:** "Connect a semantic model to my plan."

**Flow:** no Plan and no model named. Ask one question, for example: "Which Plan and
which semantic model (and workspace) should I connect? I won't change anything until
you name them." Make no write.

---

## Microsoft Learn

- [Plan definition](https://learn.microsoft.com/en-us/rest/api/fabric/articles/item-management/definitions/plan-definition)
- [Create Plan](https://learn.microsoft.com/en-us/rest/api/fabric/plan/items/create-plan)
- [Update Plan Definition](https://learn.microsoft.com/en-us/rest/api/fabric/plan/items/update-plan-definition)
- [Get Plan Definition](https://learn.microsoft.com/en-us/rest/api/fabric/plan/items/get-plan-definition)
