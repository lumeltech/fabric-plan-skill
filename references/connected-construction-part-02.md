# Connected construction: PowerTable columns, auditing and delivery

Continues the connected application construction guide: PowerTable lookup and column
construction, Intelligence state hygiene and reference auditing, and how to verify and deliver
a connected build.

## Contents

- [PowerTable lookup and column construction](#powertable-lookup-and-column-construction)
- [Intelligence state hygiene and reference auditing](#intelligence-state-hygiene-and-reference-auditing)
- [Verification and delivery](#verification-and-delivery)
- [Source cache readiness](#source-cache-readiness)

## PowerTable lookup and column construction

`runtime.table_columns.column_config` / `construct-native table-column` supports observed integer/bit, decimal, date, database-lookup and distinct-text-option records from actual SQL metadata. It generates fresh configuration `recordGuid` values. `columnGuid` and `columnName` remain the physical SQL column name. Database-generated identity keys are hidden, read-only and not mandatory input fields. Types, nullability, primary/unique/composite constraints and lengths come from the database; do not invent these from semantic labels.

For a foreign key, the physical key remains the value while `displayName` can show the remote label. The constructor checks the actual lookup table, key/label existence, key type compatibility and single-column uniqueness. A composite relationship needs its own complete contract. Its native shape is:

```json
{
  "columnGuid":"ProductKey", "columnName":"ProductKey",
  "columnType":2, "visualColumnType":3, "displayName":"Title",
  "columnMeta":{
    "selectionMethod":"LOAD_FROM_DATABASE", "options":[],
    "optionLinking":{"lookupConfig":[{
      "id":"ProductKey", "label":"Title", "linkingColumn":"Key",
      "schema":"ops", "table":"Products", "order":0
    }]}
  }
}
```

This abbreviated example omits the generated record GUID, physical `dbMeta` and default/editability fields; use the constructor for the complete record. A distinct text column uses `selectionMethod:"DISTINCT_VALUES"` and an empty `optionLinking`; it is not a foreign-key lookup. Date formatting uses `DEFAULT_LOCALE`; decimal presentation has `noOfDecimals` independently of SQL precision/scale.

Wrap complete records in `PowerTable/ColumnConfigs/1.0.0/schema.json` as `columnConfigs:[...]`. Reconcile with existing records using the bundled preservation-aware helper; omission does not mean delete. Keep these separate from row-save metadata. The portable PowerTable properties part has an additional nested `properties` envelope. The source owns its `recordGuid`; `sourceSettings[*].sourceId` refers to that source record, not the visual. A reference's `creationMode:3` is import-file provenance, not an existing-table requirement. Use native `creationMode:2` when initializing an existing SQL table; do not change modes to conceal a credential failure.

Select authorized SQL base tables with verified keys/lineage, and build configured tables with `powertable-table` from that metadata. `construct-native powertable-source` and `powertable-rows` only assemble local payloads: PowerTable source initialization, schema readback and row writes have no public route in this package, so report them as unavailable. Preserve actual saved IDs and settings. Do not copy broad `all_users` row-access filters or enable row deletion just because a sample contains them. Rendering a lookup and saving its underlying SQL key require separate acceptance evidence.

## Intelligence state hygiene and reference auditing

`ANALYTICS_PLUS` and `SUPER_FILTER` state in the export shows chart/card and semantic slicer assignments. Several `hiddenProperties_!!!_*` values are JSON **strings**; others are objects. Preserve the declared type for each property. `plan-readable.json` expands serialized JSON for inspection; it is not a round-trip deployment source. The original decoded parts preserve string encodings.

The reference also contained stale chart-formatting/pivot fields from another configuration, extra test queries, saved member filters and runtime caches. Never copy whole visual-state objects as a universal initializer. Construct selected fields/properties with current identities, validate nested references, and use supported base presentation where full chart styling is unavailable. The observed P&L flat measure list does not prove a complete expandable measure-hierarchy contract.

Run `python scripts/plan.py audit-definition decoded.json --out audit.json`. The auditor checks owner/embedded relationships, descriptor completeness, lookup configurations, append schema differences and unresolved query consumers. GUID path matching is case-insensitive and case-colliding paths are rejected. Unknown/incomplete type metadata stays unknown; a matching label does not establish type compatibility. The saved reference passed ownership/mapping-reference checks, but its append schemas were not exactly identical. This audit does not contact the service or mutate anything.

## Verification and delivery

Run `python scripts/plan.py test` after extraction. Synthetic tests cover lookup-key/label separation, generated keys, descriptor-only context, missing mapping pairs, duplicate IDs, Decimal filters, append grain/types, scenario loss, Year drift, consumer companions and embedded ownership. Independently test scope fallback with mixed supported/unsupported modules. Preserve the original feature/business/property documents and report their hashes during packaging.

Return the actual saved artifact and the coverage ledger. Clearly separate construction, definition persistence, runtime registration, data operations and visual verification. A narrower deliverable is acceptable only when that is the requested scope; claiming omitted or unverified functionality as complete is not.

## Source cache readiness

From Sheets grids and charts read materialized Planning source data, not just the saved
measure definitions. A Planning grid can display linked values while its
dependent charts fail with **"Source data is not ready for the requested
reports."** The backend identifies this as `SourceDataNotReady` and instructs the
user to open and save each missing source report to generate its cache.

Generic processing errors or activity IDs alone do not identify
`SourceDataNotReady`. Read native Show Details before attributing a new failure
to caches; unresolved errors require product diagnostics, not speculative
source-ID, mapping or filter rewrites.

`audit-definition`, saved-definition verification and the publication readback
summary expose `sourceCacheReadiness`. Its `sourceReports` are deduplicated and
ordered upstream-first, include hidden Planning owners, and identify consumers.
Ordinary `Visual` links and consumed reusable `BlendMeasure` definitions both
contribute source dependencies; a native-only report does not.
This is an initialization checklist, **not** evidence that caches exist.
Create-time ordinal aliases are resolved only when explicitly checking a new
create; existing exports must use their current identities.

Open and save the named sources through the native app in dependency order,
then refresh and inspect every consuming grid and chart. A hidden owner still needs
initialization; use native authoring access rather than assuming that viewing an
embedded grid saved its source. Use Show Details to identify the missing reports.
Current backend cache lookup can also depend on user, requested grain and
filters, so another user's successful load is not proof of readiness here.

This package has no documented public Fabric operation for initializing these
source caches. Publication writes `source-cache-readiness.json` before the write and refreshes it
from the saved export when available. It preserves the checklist even when Home
readback fails. Both provisioning and recipe delivery return an unverified
`source-cache-readiness` phase, keep `originalScopeComplete` false, and report
`runtimeValidation: requires-native-verification` while these dependencies are
unverified. A passing static readback never clears that phase.

Report native initialization and chart verification as pending until observed.
Do not retry create/updateDefinition, rebuild the Plan, invent
BlendMeasure mappings for ordinary Visual links, or use private workload routes
or UI automation to conceal this dependency.
