# Forecast boundaries and calendar calculations

Resolve the authoritative actuals measure, last closed period, first open
period, horizon, timezone and planner edit policy before building a forecast.
A `Forecast` measure names its actuals by key and uses explicit `start` and
`end` dates. Do not infer a growth assumption from the word “forecast”.
For example, with an existing `actual` key in the same sheet:

```json
{"key":"outlook","kind":"Forecast","label":"Outlook","actuals":"actual",
 "start":"2026-01-01","end":"2026-12-31"}
```

For editable open-period defaults, supply `openDefault` as `{"Formula":"..."}`,
`{"Measure":"existing-key"}` or `{"StaticValue":0.125}`. The native method remains
`DataInput` with that tagged default, not a read-only `Formula` or `LinkToMeasure`
method. Public-schema checking validates the native configuration first, then
normalizes only its checking copy for the older pinned string-only contract.
`passed-native-extension` does not replace or strip the emitted default. Invalid
tags, nonnumeric constants and unresolved measure IDs still fail validation.

Use ordered calendar fields, not alphabetical month captions. The default axis is
Year then Quarter then Month in Columns with the business dimensions on Rows. If fields such
as `Calendar[FY]` and `Calendar[FQ]` are not self-describing, set sheet
`columnTimeLevels` to map those exact IDs to `Year` and `Quarter`. Verify the
requested grain and fiscal/weekly parentage; don't introduce a month axis
where weeks cross calendar months.

`forecast_period` resolves the zone from the report/authoring context, never a
machine or regional default: `timezone` must be an IANA name, and the stored
bounds are epoch seconds for local midnight through the last second of the final
local day, so a DST transition really is a 23- or 25-hour interval and a
date-bounded local-day selection stays inclusive. Reuse captured bounds only with
explicit `periodUtc` (`start_utc`/`end_utc` integer epoch seconds) for the identical
horizon and zone; the helper rejects millisecond values and bounds unrelated to the
nominal dates. Where tzdata is missing the resolution needs `FABRIC_PLAN_NODE` or
explicit `periodUtc` rather than a silent guess.

For quarter-to-date review, combine closed-period actuals and the open-period
plan at monthly grain **before** aggregating to quarter. Forecast-only drivers
may be blank in history. A missing required actual is not a zero variance.
Keep the as-of cutoff distinct from quarter-end. Preserve the historical
periods needed by prior-year or prior-cohort formulas. A one-time as-of control
is not a new time dimension or a repeated input for every month.

Local construction can establish axis order, references and forecast settings.
It does not evaluate formulas, fill stored inputs or establish that subsequent
edits, closure or changes in the as-of date recalculate correctly.
