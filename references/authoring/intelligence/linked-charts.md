# Chart Planning inputs, formulas and Blends

New `COLUMN_VERTICAL` charts can bind a numeric Planning DataInput or Formula,
or an existing single-source numeric Planning Blend, in `AC`. This is not an
embedded grid and does not require InfoBridge. The model still supplies grouping
fields. Their ordered identities must equal the source grid's rows then columns;
other chart types, roles, Forecast/Native sources and grain conversion are refused.
For a chart by Year when the source sheet has other fields, or of a Forecast, use
an ordinary model chart instead.

Resolve the source sheet/column or Blend by exact name/ID from the fresh definition.
An imported Native companion is not a new local DataInput: select its real origin.
Confirm the destination Intelligence sheet/new name, chart layout and fields.
Use normal `plan_chart.py getdef`, bound-model `fields`, `add --fields`, one
`update` and readback. The standard chart layout/overlap guards still apply.

```json
{
  "newSheet": "Management summary",
  "charts": [
    {
      "type": "COLUMN_VERTICAL",
      "title": "Planned target",
      "region": [1, 1, 6, 12],
      "fields": [
        {"table": "Product", "column": "Category", "bucket": "axis"},
        {"table": "Calendar", "column": "Year", "bucket": "axis"},
        {"sheet": "Drivers", "column": "Target", "bucket": "AC"}
      ]
    },
    {
      "type": "COLUMN_VERTICAL",
      "title": "Blended projection",
      "region": [7, 1, 12, 12],
      "fields": [
        {"table": "Product", "column": "Category", "bucket": "axis"},
        {"table": "Calendar", "column": "Year", "bucket": "axis"},
        {"blend": "Linked Projection", "bucket": "AC"}
      ]
    }
  ]
}
```

The helper keeps distinct source namespaces:

- Direct sheet values use `sourceType: "Visual"` with the actual saved source
  visual UUID and source column ID; Sum's internal measure ID hashes that key.
- A reusable Blend uses its `bm_...` identity and adds a match mapping for the
  **chart's own visual UUID**, not just the Planning consumer's UUID.
- Every assigned grouping/measure gets a matching ordinary visual filter.
  Measure registrations include their grouping grain and exact source identity.
  `AC` is a chart role, not the source's semantic identity.

**Observed, not documented (December 2026):** public definition updates retained
both source forms and rendered the charts. A controlled source change 15 -> 17
updated the direct chart to 17/10 and the Blend formula chart to 34/20.

**Must:** preserve source IDs, per-chart mappings and matching filter registrations.
**Prefer:** an explicit same-grain chart before more complex designs.
**Avoid:** substituting a model measure, passing a Native companion as a new input,
or reporting a link that the readback does not show.
