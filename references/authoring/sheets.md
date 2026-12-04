<!-- Mode reference for the `plan-cli` skill. Loaded on demand from `SKILL.md` when the request adds, renames or deletes an Intelligence or Planning sheet of a Plan item. -->

> **PRE-MUTATION REQUIREMENTS GATE (mandatory)**
> Before any update, confirm the request identifies the target workspace, an
> existing Plan **and** the change: the sheet type to add (Intelligence or
> Planning), or the exact existing sheet to rename (with its new name) or delete. If
> any of these is missing or ambiguous, such as "add a sheet to my plan", "delete a
> sheet" or a partial name with more than one match, ask one clarifying question and
> stop before any write. A request that names the Plan, the sheet and the action IS
> the confirmation: echo the resolved Plan `displayName` + `id` and the sheet name,
> type and `id`, then proceed with the single write. Deleting a sheet that holds
> content needs its own explicit yes (see [Delete a sheet](#delete-a-sheet)).

# plan-cli sheets -- add, rename or delete a sheet

> **Scope**: with Update Definition it adds one or more **empty** sheets to an
> existing Plan item, renames a sheet, or deletes a sheet when the Plan has more than
> one. It edits only the `sheets` array of `definition.json` and the parts under a
> sheet being added or deleted. Reordering and hiding sheets use
> Brownfield advanced in the SKILL.md index; this lifecycle flow never edits a
> sheet's or visual's content, never changes the semantic model binding, and never
> adds visuals, field or pivot assignments, measures, inputs, writeback
> destinations, canvas or comment settings here. Charts are added by
> `references/authoring/intelligence/charts.md`, which can add a new Intelligence sheet in the same update;
> rows, columns and values of a Planning grid by `references/authoring/planning/grid.md`,
> which can add a new Planning sheet in the same update. Existing saved sheet
> properties follow `references/sheet-properties.md` (SKILL.md index), not this
> sheet-creation flow; other requests are unsupported.
>
> **Permissions**: Update Definition needs read and write permission on the Plan and
> `Item.ReadWrite.All`. Get Definition needs the same. Every operation supports
> user, service-principal and managed-identity callers.

## Contents

- [What a sheet is](#what-a-sheet-is)
- [Resolve the inputs](#resolve-the-inputs)
- [Sheet shapes](#sheet-shapes)
- [Add the sheets](#add-the-sheets)
- [Rename a sheet](#rename-a-sheet)
- [Delete a sheet](#delete-a-sheet)
- [Verify with a readback](#verify-with-a-readback)
- [Errors and troubleshooting](#errors-and-troubleshooting)
- [Must / Prefer / Avoid](#must--prefer--avoid)
- [Examples](#examples)

---

## What a sheet is

A Plan holds its sheets in the `sheets` array of its `definition.json` part. Each
entry has a `recordGuid` (the sheet id), a `displayName`, a `sheetType`
(`REPORTING` for an Intelligence sheet, `PLANNING` for a Planning sheet), an
`isHidden` flag and a `workloadItemEntityVisuals` list of the visuals on it.

- An **Intelligence** sheet is only its entry, with an empty visuals list. It needs
  no other part.
- A **Planning** sheet is its entry plus one registered Planning visual, which has
  two parts: `properties.json` and `writeback.json` under
  `sheets/<sheetId>/visuals/<visualId>/`.

An empty Plan returns only `definition.json` (with `"sheets": []`) and `.platform`.
A Plan does **not** need a semantic model for a sheet to be added, but the sheet has
no data source until one is bound (see [Add the sheets](#add-the-sheets)).

The public API accepts `sheets/<sheetId>/sheet.json`, `commentSettings.json` and
`dataInput.json` but does not keep them for an empty sheet (nor `sheet.json` and
`commentSettings.json` for a filled grid), so this flow never sends them. The
editor supplies the defaults. The service does keep the `sheet.json` that
`plan_chart.py add` writes for an Intelligence sheet that embeds a Planning grid
(observed December 2026).

## Resolve the inputs

Use Finding Workspaces and Items in Fabric, the Fabric Control-Plane API via
`az rest` and the Long-Running Operations pattern in COMMON-CLI.md (linked from
SKILL.md). Always pass `--resource https://api.fabric.microsoft.com` and the
`x-ms-fabric-skill: plan-cli` header on every call, including LRO polls.

1. **Workspace and Plan.** List and filter for an exact name; follow every page.
   Zero matches means not found; more than one means ask which.
2. **Sheet type and count (add).** Intelligence, Planning, or both; one sheet of each
   type unless the user gives a number. A PowerTable sheet that shows an existing SQL
   table follows the PowerTable reference in the SKILL.md index. An explicitly
   empty PowerTable uses `plan_powertable.py shell` (PowerTable extensions in
   that index) and remains uninitialized. Anything else
   (InfoBridge, Super Filter, BI sheets) is unsupported: say so
   and stop.
3. **Sheet names (add).** Use the user's names. Without one, use `Intelligence N` or
   `Planning N`, where N is the lowest number not already used by an existing sheet
   of that type (a dashboard sheet instead takes its title, as
   `references/authoring/intelligence/design.md` says). The sheet type is not a name:
   "add an Intelligence sheet" gives `Intelligence 1`, never `Intelligence`. Never
   reuse an existing sheet's name.
4. **Existing sheet (rename or delete).** Match the user's name exactly against the
   `displayName` of every sheet in the Plan's `definition.json`, hidden ones
   included, after Get Definition. Zero matches: report the sheet names the Plan has
   and stop. Several matches: ask which, naming each type and `id`.

## Sheet shapes

Generate a fresh random UUID (v4) for every sheet id and visual id. Send no `order`
property. The id of a sheet is also its folder name in part paths.

**Intelligence entry**, appended to `sheets`:

```json
{ "recordGuid": "<new-uuid>", "displayName": "Intelligence 1",
  "sheetType": "REPORTING", "isHidden": false, "workloadItemEntityVisuals": [] }
```

**Planning entry**, appended to `sheets`:

```json
{ "recordGuid": "<sheetId>", "displayName": "Planning 1",
  "sheetType": "PLANNING", "isHidden": false,
  "workloadItemEntityVisuals": [
    { "visualType": "PLANNING", "visualId": "<visualId>", "isEmbedded": false } ] }
```

A Planning sheet also adds these two parts, each `InlineBase64` (UTF-8 JSON,
base64-encoded):

`sheets/<sheetId>/visuals/<visualId>/writeback.json`

```json
{ "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/plan/definition/Planning/Writeback/1.0.0/schema.json",
  "destinations": [] }
```

`sheets/<sheetId>/visuals/<visualId>/properties.json`

```json
{ "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/plan/definition/Planning/Properties/1.0.0/schema.json",
  "eventTriggers": [],
  "properties": {
    "advanceLookup": [],
    "dimension": { "height": 0.49, "width": 0.99 },
    "layerProperties": { "layerProperties": { "groupIds": [], "isHidden": false, "name": "Planning" }, "order": 0 },
    "pivotAssignments": [],
    "position": { "x": 0.005, "y": 0.005 },
    "splitByCategory": { "pivotValueAssignments": [], "splitByCategoryAssignments": [], "splitByCategoryItems": [], "splitByDelimiter": "-" },
    "superFilterAssignments": [],
    "visualState": {},
    "visualStyles": {
      "background": { "backgroundColor": "#FFFFFF", "isEnabled": false },
      "border": { "color": "#DDDDDD", "isEnabled": false, "side": "all", "width": 1 },
      "cornerRadius": { "isCustomCornerRadius": false, "isEnabled": true, "radiusBottomLeft": 0, "radiusBottomRight": 0, "radiusTopLeft": 0, "radiusTopRight": 0 },
      "isTooltipEnabled": true,
      "padding": { "bottomPadding": 5, "isCustomPaddingSize": false, "isEnabled": true, "leftPadding": 5, "rightPadding": 5, "topPadding": 5 },
      "rotation": { "isEnabled": false, "transform": 0 },
      "shadow": { "angle": 135, "blur": 12, "color": "#000000", "distance": 10, "isEnabled": false, "opacity": 16, "placement": "outer", "side": "bottom", "width": 3 },
      "tooltipPageId": "auto",
      "tooltipStyle": { "backgroundColor": "#FFFFFF", "bold": false, "fontFamily": "Segoe UI", "fontSize": 12, "italic": false, "labelColor": "#252423", "underline": false, "valueColor": "#252423" },
      "tooltipType": "default"
    },
    "visualType": 80
  } }
```

`pivotAssignments` stays empty here: grid fields are added by
`references/authoring/planning/grid.md`.

## Add the sheets

1. **Get the current definition, once.** Run `python3 <skill>/scripts/plan_chart.py getdef
   --workspace <workspaceId> --plan <planId> --out getdef.json`. It sends Get
   Definition once with the telemetry header, prints the operation id, waits
   (honouring `Retry-After`) and saves the result, and it reports whether a model
   is bound and which sheets exist. Do not send Get Definition yourself; if it
   exits `3` or is stopped, rerun it with `--operation <id>`, never a new request:
   overlapping Get Definitions stay `Running` for many minutes.
2. **Decode `definition.json`** and read its `sheets` array and whether it has a
   `semanticModelReference`.
3. **Build the update body.** Send back **every part Get Definition returned**,
   byte-for-byte, except `definition.json`, where only the new entries are appended
   to `sheets`; keep every existing entry, id and property as it was. Add the new
   Planning visual parts. Do not add, drop or edit any other part.
4. **Send Update Definition**, the
   [Update Plan Definition](https://learn.microsoft.com/en-us/rest/api/fabric/plan/items/update-plan-definition)
   operation, exactly once, with every new sheet in the same request: write `{"definition":{"parts":[ ... ]}, "source": <the "source" of getdef.json>}` to
   `body.json` and run `python3 <skill>/scripts/plan_chart.py update --workspace <workspaceId>
   --plan <planId> --body body.json`. It sends one request with no query string,
   waits for the operation and never fetches a `/result` (an update has none).
5. **If it does not finish.** On exit `3`, or if it was stopped, rerun `update`
   with `--operation <id>`; never send the update again. If it says the update
   may have been applied, read the Plan back first.
6. **No model bound.** If `semanticModelReference` was absent, still add the sheet,
   then tell the user the new sheet has no data source until a model is connected,
   and that connecting one is a separate request.

## Rename a sheet

A rename changes one property: the `displayName` of the matching entry in `sheets`.

1. Resolve the sheet (see [Resolve the inputs](#resolve-the-inputs)). Use Get Definition
   **once**, as in [Add the sheets](#add-the-sheets).
2. The new name must not be empty and must not equal another sheet's `displayName`
   (ignore case). If it equals the sheet's current name, say nothing changed and send
   no write.
3. Send back every returned part byte-for-byte except `definition.json`, where only
   that entry's `displayName` changes. Keep its `recordGuid`, `sheetType`,
   `isHidden`, visuals and every other entry and part exactly as returned.
4. Send Update Definition exactly once and wait as in step 5 of
   [Add the sheets](#add-the-sheets), then [verify](#verify-with-a-readback).

## Delete a sheet

Deleting removes the sheet entry and every part under its folder.

1. Resolve the sheet. Use Get Definition **once** per turn.
2. **Keep at least one sheet.** If the Plan has only one sheet, refuse: say a Plan
   needs one sheet, name it, and send nothing. Never delete the last sheet.
3. **Check for content.** An empty sheet is one of the shapes in
   [Sheet shapes](#sheet-shapes): an Intelligence entry with no visuals, or a
   Planning entry whose only parts are the empty `properties.json` and
   `writeback.json`. If the sheet holds anything more (an Intelligence visual, a
   Planning field assignment or any other part under `sheets/<sheetId>/`), say what
   will be lost and wait for an explicit yes in a later reply, even when the request
   named the sheet. Deletion cannot be undone from here. After the yes, run Get
   Definition again and repeat steps 2-4 on that fresh copy; if the content
   changed, say what the sheet holds now and ask again.
4. **Check references.** Search the decoded text of every part outside that sheet's
   folder for the sheet's `recordGuid` and its visual ids, searching `definition.json`
   with this sheet's own entry removed (that entry always holds them). If any is
   found, report where and stop: another sheet depends on it. Also stop if the
   sheet comes before a Planning sheet whose grid is embedded elsewhere: the
   embed names that sheet by its position.
5. **Build the update body.** Send back every returned part byte-for-byte except:
   `definition.json` loses the sheet's entry and nothing else, and every part whose
   path starts with `sheets/<sheetId>/` is left out. Leave the other parts as
   returned; the service removes `cube/cube.json` and `connectedPlanning/infobridge.json`
   by itself once no Planning sheet needs them.
6. Send Update Definition exactly once and wait as in step 5 of
   [Add the sheets](#add-the-sheets), then [verify](#verify-with-a-readback).

## Verify with a readback

Run `getdef` again (once, to `readback.json`), decode `definition.json`, and confirm:

- **Add:** each new sheet's `recordGuid`, `displayName` and `sheetType` are present in
  `sheets`; for a Planning sheet, its visual is registered with `visualType`
  `PLANNING` and the visual's `properties.json` and `writeback.json` came back.
- **Rename:** the entry with the same `recordGuid` now has the new `displayName`.
- **Delete:** no entry has the deleted `recordGuid` and no part path starts with
  `sheets/<sheetId>/`.
- Every other sheet entry and every other pre-existing part is unchanged.

The service adds `cube/cube.json` and `connectedPlanning/infobridge.json` after a
Planning sheet is saved; that is expected. Report the Plan `displayName` + `id` and
the sheet names with their types. Do not claim a `sheet.json`, comment settings or
any visual content exists.

## Errors and troubleshooting

| Condition | Action |
|---|---|
| Unsupported sheet type or a request for visuals or data | Say it is unsupported in this skill; send nothing |
| A request for Planning grid fields (rows, columns, values) | Use `references/authoring/planning/grid.md` instead |
| Delete when the Plan has one sheet | Refuse; name the sheet; send nothing |
| Delete of a sheet with content, or one that other parts reference | Say what is affected and wait for an explicit yes, or stop on a reference; send nothing until then |
| Rename to an empty or already used name | Ask for another name; send nothing |
| Sheet name not found, or several sheets share it | List the Plan's sheets and ask; send nothing |
| `401` | Wrong token audience; re-authenticate against `https://api.fabric.microsoft.com` |
| `404` on Plan | Re-resolve the workspace and Plan |
| Requested sheet name already used | Pick the next free default, or ask when the user chose the name |
| `CorruptedPayload` | The body is malformed; check the base64 and JSON, fix, and send once more only after confirming no change was applied |
| Readback lacks a new sheet | The write did not persist; report it. Do not claim success |
| `429` | Wait for `Retry-After`, then retry the **same** request once |
| Operation stays `Running` | Report it with the operation id; do not send a second Get Definition or update |
| Plan has an encrypted sensitivity label | Report that reading its definition needs usage rights; do not work around the label |

## Must / Prefer / Avoid

### Must

- **Change only sheet entries.** Add empty sheets, change one `displayName`, or
  remove one entry with its folder; nothing else.
- **Send back every returned part unchanged** except the entry or sheet folder being changed.
- **Use the exact entry and part shapes above,** with new UUIDs.
- **Name an unnamed sheet `Intelligence N` or `Planning N`** (lowest unused N), not
  the bare type word.
- **Use the `x-ms-fabric-skill: plan-cli` header and `--resource`** on every call.
- **Resolve every id by listing and filtering;** never hardcode or guess a GUID.
- **Read the Plan back after the write** before saying a sheet was added.

### Prefer

- Adding all requested sheets in one Update Definition call.
- Reporting the resolved names, types and ids in the same message as the result.

### Avoid

- Do NOT send `sheet.json`, `commentSettings.json`, `dataInput.json`, visuals other
  than the empty Planning visual, or any field assignment.
- Do NOT reorder or hide a sheet, edit a sheet's content, or delete the last sheet.
- Do NOT touch `semanticModelReference`.
- Do NOT append `?updateMetadata=true` or any other undocumented query parameter.
- Do NOT send a second Get Definition or update while one is running.

---

## Examples

### Example 1 -- Add an Intelligence sheet

**Prompt:** "Add an Intelligence sheet to the `Budget 2027` Plan in `Finance`."

**Flow:** resolve the Plan; Get Definition once; append one `REPORTING` entry named
`Intelligence 1`; send every returned part with the new entry in `definition.json`;
poll the update; read back and confirm the sheet and that nothing else changed.

### Example 2 -- Add a Planning sheet

**Prompt:** "Create a Planning sheet called `Forecast` in `Budget 2027`."

**Flow:** as above, with a `PLANNING` entry that registers a Planning visual, plus
the visual's `properties.json` and `writeback.json`; read back and confirm the entry,
the registered visual and both parts.

### Example 3 -- Both types on a Plan with no model

**Prompt:** "Give `Budget 2027` an Intelligence sheet and a Planning sheet."

**Flow:** one update with both entries, named `Intelligence 1` and `Planning 1`
(the user gave types, not names), and the Planning parts. The Plan has no
`semanticModelReference`: add the sheets anyway, then say they have no data source
until a model is connected.

### Example 4 -- Ambiguous request

**Prompt:** "Add a sheet to my plan."

**Flow:** no Plan and no type named. Ask one question, for example: "Which Plan, and
should the sheet be Intelligence or Planning? I won't change anything until you
say." Make no write.

### Example 5 -- Rename a sheet

**Prompt:** "Rename the `Intelligence 1` sheet in `Budget 2027` to `Revenue Overview`."

**Flow:** resolve the Plan and the sheet; Get Definition once; change that entry's
`displayName` only; send every returned part; read back and confirm the same
`recordGuid` has the new name.

### Example 6 -- Delete a sheet

**Prompt:** "Delete the `Planning 1` sheet from `Budget 2027`."

**Flow:** the Plan has two sheets; `Planning 1` is empty and nothing references it.
Echo its name, type and id; drop its entry and its `sheets/<id>/` parts; send the
rest unchanged; read back and confirm it is gone.

### Example 7 -- Delete the only sheet

**Prompt:** "Delete the `Intelligence 1` sheet from `Budget 2027`."

**Flow:** it is the Plan's only sheet. Refuse, say a Plan keeps at least one sheet, and
make no write.

### Example 8 -- Delete a sheet that has content

**Prompt:** "Delete the `Overview` sheet from `Budget 2027`." (the sheet holds charts)

**Flow:** the sheet's Intelligence entry lists visuals. Say they will be lost, and wait
for an explicit yes in a later reply before any write.

### Example 9 -- Asking for content

**Prompt:** "Add a Matrix of revenue by region to the Intelligence sheet."

**Flow:** a Matrix is unsupported in this skill. Say so and make no write; offer a
`TABLE` with the region in `rows`, or a chart (`references/authoring/intelligence/charts.md`).

---

## Microsoft Learn

- [Plan definition](https://learn.microsoft.com/en-us/rest/api/fabric/articles/item-management/definitions/plan-definition)
- [Update Plan Definition](https://learn.microsoft.com/en-us/rest/api/fabric/plan/items/update-plan-definition)
- [Get Plan Definition](https://learn.microsoft.com/en-us/rest/api/fabric/plan/items/get-plan-definition)
