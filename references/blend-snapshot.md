# Edit, copy and verify a Blend snapshot

For ordinary Planning rollups, continue to bind each source by its visual UUID and select measures from that visual. Use the following options when requested. All examples describe the public Plan definition.

## Updating one mapping in an existing Plan

Export the current definition first. A supplied `connectedPlanning/blend.json` describes the entire desired configuration. Import removes omitted definitions, mappings and entire target groups. A missing part preserves the destination Blend configuration. A versioned part with both arrays empty clears it. Reusable definitions can exist without targets, and standalone Planning mappings can exist without reusable definitions. InfoBridge is independent.

For a scoped update, merge the edits into the exported snapshot, then put the merged part back into the exported envelope:

```sh
python scripts/plan.py construct-native blend-snapshot-merge --input merge.request.json --out blend.json
python scripts/plan.py construct-native definition-patch --input patch.request.json --out candidate.json
```

The merge request is `{"existing": <the exported connectedPlanning/blend.json>, "edits": {"schemaVersion": 1, "blendMeasures": [...], "dimensionMappings": [...]}}`. The edits contain complete replacement records for the affected definitions or mappings; first copy and edit the specific record from the current snapshot. The merge retains every unrelated record. The patch request is `{"envelope": <the exported envelope>, "changes": {"connectedPlanning/blend.json": <the merged part>}, "expected_hashes": {"connectedPlanning/blend.json": "<its hash in hashes.json from plan.py decode>"}}`. It replaces only that complete part and refuses a stale baseline. Reconcile concurrent edits against a fresh baseline. Pass an intentionally empty snapshot only for an authorized clear. Never convert a failed or unavailable export into an empty part.

## Filters, signs and deliberately unmapped dimensions

In a `construct-native blend-from-visuals` request, each source can carry its exported `filters` group and a `measureOptions` dictionary. For example, `{"measures":["returns"],"measureOptions":{"returns":{"flipSign":true}}}` reverses returns on that source. Keys can be source measure aliases or their resolved portable IDs. Attach filters beside `rules` on the source. Preserve nested grouping, condition order and literal values. An omitted filter and omitted options preserve the existing Planning defaults. Use the exported null-method representation for an intentionally unmapped dimension; keep the destination dimension in the rules. Confirm subtotal behavior in the target model.

## Mapping tables

The original Planning-sheet lookup (`construct-native mapping-table`) remains the default for a sheet crosswalk. Use `construct-native lookup-mapping` when the returned column differs from the destination dimension, or the lookup comes from another supported source. It returns the rule for that destination dimension; put it under the dimension in the source's `rules`.

```json
{"sheetType": "semanticModel", "tableId": "Employee Mapping",
 "source_match": [{"mappingColumn": "Employee Key", "sourceDimensionIds": ["<employee dimension ID>"]}],
 "target_column": "<country dimension ID>", "member_column": "Country/Region", "separator": "|"}
```

```sh
python scripts/plan.py construct-native lookup-mapping --input lookup.request.json --out country-rule.json
```

For semantic-model tables use the exact connected model table name. Omit sheet, visual and PowerTable source IDs. The destination needs a semantic-model connection; import restores configuration and fill resolves the actual tuples. For PowerTable use the portable lookup identities from the resolved sheet, visual and PowerTable source. Put those identity fields in the same request, beside `source_match`, `target_column` and `member_column`. Retain the exported discriminator, separator and ordered composite keys. Check source ownership against the lookup artifact. Remap cross-artifact dependencies using the supported dependency map.

## Cube sources

For a cube contribution, include its real `cube/cube.json` in the authored definition. Build `cube_catalog` from the exported partition membership as `{partition_guid: {measure_alias: measure_guid}}`. Pass it as `cube_catalog` in the `construct-native blend-from-visuals` request. Key this source by its partition GUID and specify `sourceType="cube"` with its measures and rules. Planning and cube sources can contribute to the same reusable blend. Select stable GUIDs from the owning partition. Use the destination Planning visual UUID for the target. Older schema-version-1 snapshots may encode Planning and cube as numeric 10 and 20. Keep source identity conversions, measure-option keys and By Measure keys consistent.

## Legacy references

Freshly authored Attribute rules use the qualified physical source column or an explicitly typed catalog hierarchy level. During a copy, retain the saved table, column and optional `columnType` exactly, including its absence. During repairs, compare with the exported baseline and apply fresh-authoring checks only to new or edited selectors. Preserve the semantic members-request conversion, including local date hierarchy handling, for the service. The owning source visual supplies the measure ID for a standalone Planning mapping. `construct-native blend-snapshot-check` with `{"part": <the candidate blend part>, "baseline": <the exported part>}` runs the snapshot preflight and these selector checks; leave out `baseline` for a fresh build.

## Recognizing a complete transfer

Preflight the complete schema-version-1 snapshot before writing, with `construct-native blend-snapshot-check`. Check unique definition IDs and names, unique target and mapping keys, source ownership, and required dependencies. Keep unused definitions, absent optional mapping versions, and the source order of rules, measures and filter conditions. Saved-invalid or stale records with unresolved dependencies may be excluded by the service; preserve a resolvable saved-invalid record as invalid. Exclude source-local storage keys, migration flags, audits, leases and ETags from the portable file.

Blend ALM must be enabled on both the source and the destination deployment; enabling dimension mapping alone is not enough. A skipped source or target excludes whole dependent records. An unresolved required reference, read failure or upload failure can leave the part missing while other stages complete. `construct-native blend-stage-check` with `{"result": <the result.json that api create or update saved>, "plan": "<Plan ID>"}` refuses a result that exposes `blendExportFailed` or `blendImportFailed`; then compare the public readback with the submitted snapshot. Keep the saved item ID on partial completion. Report counts and failure codes without printing customer filters or configuration.

`construct-native blend-snapshot-verify` with `{"expected": {"connectedPlanning/blend.json": <the submitted part>}, "actual": {"connectedPlanning/blend.json": <the part from a fresh export>}}` makes that comparison. It checks stable definition IDs, selected measures, grouped filters and options, target/mapping identities, ordered rules, saved validity and optional versions. Outer record ordering may change. A monotonic destination version offset can legitimately rebase a reusable definition and its mappings together, preserving stale/current relationships. Saved-invalid mappings stay invalid. Verify portable IDs rather than destination-local keys. SQL uses positive local IDs; OneLake may retain a migrated SQL measure key or use the measure GUID when that key is absent. The service restores dependencies first, then definitions and mappings. SQL can roll back the Blend transaction; OneLake may require an idempotent retry after a partial write. Re-export the same item to reconcile first. Successful configuration readback verifies persistence; fill values and UI behavior require a separate runtime check.
