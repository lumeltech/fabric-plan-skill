# Authoring examples

Worked request-to-path examples for `authoring` mode. Each one follows the
matching reference in the SKILL.md mode table; run scripts as
`python3 <skill>/scripts/...`, where `<skill>` is the plan-cli folder.

| Request | Path |
|---|---|
| "Create a Plan named Budget 2027 in the Finance workspace." | Apply `authoring` mode: resolve the workspace, preflight the name, create, handle LRO if 202, readback. |
| "Connect the Sales Model semantic model to the Budget 2027 Plan in Finance." | Apply `authoring` mode with the semantic-model reference: resolve the Plan and model, check the Plan has no model, bind, readback. Refuse if one is already bound. |
| "Add an Intelligence sheet and a Planning sheet to the Budget 2027 Plan in Finance." | Apply `authoring` mode with the sheets reference: resolve the Plan, Get Definition once, append both empty entries (and the Planning visual parts), send every returned part back, readback. Grid fields are a separate step (Planning grid reference). |
| "Rename the Intelligence 1 sheet in Budget 2027 to Revenue Overview." / "Delete the Planning 1 sheet from Budget 2027." | Apply `authoring` mode with the sheets reference: Get Definition once, change one `displayName`, or drop the entry and its folder parts, send everything else back, readback. Refuse to delete the only sheet. |
| "Set the Overview sheet's canvas background to #F4F6F8 in Budget 2027, Finance workspace." | Apply `authoring` mode with Sheet properties: require its existing saved part, build with `plan_sheet.py edit`, send once and check the readback; never synthesize missing canvas settings. |
| "Add a column chart of Revenue by product category to the Overview sheet of Budget 2027." | Apply `authoring` mode with the charts reference: resolve the Plan, Get Definition once with `plan_chart.py getdef`, list the model's fields with `plan_chart.py fields`, run `plan_chart.py add --fields`, send its body in one update, readback. |
| "Add a Region dropdown Super Filter above the charts on the Overview sheet of Budget 2027." | Apply `authoring` mode with the Super Filters reference: Get Definition once, `plan_chart.py fields --search region`, `add --fields` with a `SLICER` entry in rows 1-2, one update, readback. Other modes, fields and saved selections follow the Super Filter capability matrix. |
| "Move the Revenue chart to the top right of Overview and make it a line chart." | Apply `authoring` mode with the brownfield reference: Get Definition once, `plan_chart.py visuals` to find the chart, `edit` with `place` and `type`, echo before and after, one update, readback. |
| "Put Category in rows, Year in columns and Total Sales as a value on Planning 1 of Budget 2027." | Apply `authoring` mode with the Planning grid reference: Get Definition once, list the model's fields, run `plan_planning.py add-grid` on the empty grid, send its body in one update, readback and `check`. Writeback is unsupported. |
| "Add an editable Target column from 0 to 1,000,000 and Variance = Actuals minus Target to Planning 1." | Apply `authoring` mode with the Planning columns reference: Get Definition once, `plan_planning.py add-column` with an `input` and a `formula` (`[Actuals] - [Target]`), echo both, one update, readback and `check`. |
| "Show row totals at the bottom and colour Actuals red when it's below 0 on Planning 1." | Apply the Planning format reference: Get Definition once, `plan_planning.py format` with `totals` and one rule, echo, one update, readback and `check`. |
| "Show dbo.employee from the HR database on a new sheet of Budget 2027." | Apply the PowerTable reference: `plan_powertable.py tables` and `connections` (ask which connection), `getdef`, `add` (rows read-only unless asked), one update, readback and `check`. Creating a table is out of scope. |
| "Delete the Budget 2026 Plan." | Apply `authoring` mode: resolve the exact item, echo `displayName` + `id` (the request already confirms), delete, readback. |
