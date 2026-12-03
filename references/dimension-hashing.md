# Native dimension IDs and anchor layout hashes

Use for anchors, first-anchor creation, `dimension_hash`, current Pivot order,
dimension identity and portability. Discover **ANCHOR-MEASURES**.

## Exact contract

One command derives both values. Do not work out a native ID or a layout hash by
hand, and do not copy either from another Plan.

```sh
python scripts/plan.py construct-native dimension-hash --input dimension-hash.request.json --out dimension-hash.json
```

The request lists the exact original field IDs in current Pivot order:
`{"row_field_ids": ["DimProduct[Manufacturer]"], "column_field_ids": ["Date[Year]"]}`.
The result holds each field's native ID under `rows` and `columns`, and the `layoutHash`.

1. Give each field's exact original source metadata ID (`externalKey`), including
   hierarchy prefixes, punctuation and case. One changed character gives another ID.
2. List **all** dimensions in current Pivot row order and column order, even
   dimensions not selected by this particular anchor.
3. Pass original field IDs only, never a native ID. An existing owner already
   carries its dimensions' native IDs: keep them, and let `construct-native anchor`
   work out the layout hash from that owner's current properties.
4. Keep each native ID as the decimal string the command returns, and the layout
   hash as the lowercase hex string it returns. The hash has no `0x` prefix and no
   leading zeroes, so it can be shorter than 16 characters. Do not pad it.

An empty axis is `[]`, but an enabled anchor still needs at least one selected
dimension. The command does not override that business/configuration constraint.
IDs must be strings from `"0"` through `"18446744073709551615"`, no signs or
leading zeroes. Never pass them through a JavaScript Number: these values
commonly exceed 2^53.

| Exact source ID | Expected native ID |
| --- | --- |
| `DimProduct[Manufacturer]` | `14835107197258497178` |
| `DimProduct[ColorName]` | `8441616133237296584` |
| `Date[Year]` | `11664616959742279520` |
| `Date[Quarter Name]` | `12377755039553282686` |

Changing order or moving a dimension to the other axis changes the hash. Adding
or removing even an **unselected** dimension changes it. Different anchor grains
on one effective pivot share one layout hash; the selected `row_dimensions` and
`col_dimensions` arrays remain specific to each measure.

## Effective pivot and preservation

The builder resolves the established `visualState.pivot.configs` plus `active_id`
contract. A null axis selector inherits the base axis; an explicit ID list uses
that order (including an empty list). Cross-axis dimensions are resolved from
the current native dimension catalog. Unknown IDs, duplicate placement, conflicting
active state and hidden/missing active pivots stop authoring. For other saved/UI
pivot shapes, resolve the effective ordered axes first; do not guess from labels
or assume a UI empty selector has the same meaning as the compiled native list.

Existing anchors are checked against the current computed hash. A stale hash or
unavailable selected dimension is a scoped error, not permission to clear the
anchor or overwrite values. Mere collapse/hide does not change dimension identity.
Changing Pivot views is not authorization to migrate other anchors. General
disable/reset serialization and partial-pivot input enforcement remain separate
contracts. The local SHA-256 context signature only detects concurrent/context
changes; it is never used as the native `dimension_hash`.

## Implementation and evidence

- The command runs on the bundled Python runtime. No JavaScript runtime, npm
  install or saved donor hash is needed, and the reference JavaScript
  implementation and tests that accompanied the original notes are not
  distributed with this package.
- Local replay of an earlier exported report matched six source-field IDs,
  every anchor layout hash, and all 21 anchor configurations. No target IDs,
  tokens, report access or earlier chat are required by the portable builder.
- New-report and scoped-update examples plus regression tests cover first-anchor
  creation, selection versus full-layout hashing, pivot order, precision, stale
  state and input/formula preservation. This is offline evidence, not native
  rendering, edit enforcement, allocation or formula execution validation.

Read the anchor measures guide for symbolic builder options and the anchor
business cases guide for business-grain decisions.
