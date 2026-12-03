# Native Home: readable content and layout sizing

Use this when preparing Home content for a new or existing Plan. Native Home rows are separate from Intelligence dashboard rectangles, visual grid coordinates and HTML/CSS. Preserve existing rich-text, role and asset content. Everyone Home content travels in the definition the public create publishes, and the create flow reads the saved definition back to see whether it survived; role-specific content has no public publication route in this package: prepare and check it locally, publish only Home visibility, and report the role content as not published.

## Authoring defaults

- Make Home a short, readable introduction and navigation surface: one clear title, a concise purpose statement, brief business assumptions if useful, then the available-sheet cards. Keep technical validation status in the delivery notes unless it helps a reader make a business decision.
- **Numeric `rows[].widths` values are pixel sizes, not percentages or grid spans.** `[60,40]` creates tiny fixed blocks; it does not make a 60/40 composition. Use `[null]` for a full-width block and `[null,null]` for two flexible blocks with verified available space. Do not invent CSS strings, a percentage mode, `fontSize`, `minWidth` or other unsupported native properties.
- Default prose, title/banner text and sheet-card rows to `height:null`, `defaultHeightRatio:null`, without `isHeightManual:true`. Fixed text heights can clip wrapped text and large fixed heights create blank space. Do not use one sample's 120/160/260 heights as defaults. Image-only sizing can be deliberate and separate.
- When the available Home content width is unknown, put prose blocks in separate full-width rows. A large monitor does not establish the content width: account for the explorer, editor/side panels, padding and zoom. Side-by-side text is appropriate only when each block has enough space; fall back to stacking rather than shrinking the font or breaking words.
- Align left edges and headings, use consistent gutters and paragraph spacing, keep titles short, and allow descriptions to wrap at normal word boundaries. Check the longest title, formula and description. Avoid manually inserted line breaks solely to fit one viewport.

## Bundled construction and checks

`construct-native home-layout` is the preferred constructor for **new** native Home content; it runs `runtime.home_fit.readable_home_layout`. It keeps text and cards flexible and content-sized, stacks text when width is unknown or narrow, and permits two text columns when the supplied content width provides room for 320px per block plus a 24px gutter. These are conservative authoring heuristics, not platform constraints or measured font metrics. `content_width_px` is helper input only, not a property to write into native Home JSON. `workflow.compile_home` uses this constructor automatically; its optional spec input is `contentWidthPx`.

```json
{"items": [
  {"kind": "text", "title": "Sales forecast", "description": "Review sales by region and product, then update the monthly forecast."},
  {"kind": "text", "title": "Forecast assumptions", "description": "Closed periods use actual sales. Open months start from the previous month multiplied by 1.1."},
  {"kind": "preview-cards", "columns": 3}]}
```

```sh
python scripts/plan.py construct-native home-layout --input home.request.json --out home.json
```

`home.json` holds the `layout` and its `fit` report. Continue only when `fit.passed` is true and `fit.issues` is empty. The request also accepts `rows` and `content_width_px`.

The low-level `surfaces.home_layout` rejects explicit text widths below the 240px authoring floor. It also rejects nonfinite or invalid dimension values. `audit_home_fit` reports fixed-text-height and unknown-width risks, and can detect row overflow or a narrow flexible remainder when given an available content width. Passing these static checks is **not rendered acceptance**. An intentionally fixed-height existing design needs actual wrapping/fit evidence; do not silently rewrite it just to silence a warning.

## Everyone Home in the public definition

`build_application` writes the authored layout into `planProperties.json` as
`properties.almHomeLayout.roles[]`, whose single entry carries `roleId: "__everyone__"`,
`homeLayoutEnabled: true` and a `layoutData` document holding the items and rows. The document is
opaque: rich text stays in its serialized Lexical form and no geometry is recomputed here. A
foreign entry already in `almHomeLayout.roles` is refused rather than overwritten.

`homeLayout.show` and `almHomeLayout` are separate: the first is the visibility switch, the second
is the transferred content. A legacy visibility flag alone is not evidence that a layout survived.
`runtime.home_fit.published_home` reads the enabled Everyone layout from a decoded definition or
export and returns nothing when it is absent, disabled or belongs to another role.
`runtime.home_fit.require_published_home` compares a saved read with the layout you authored.
`provision` calls it on the created Plan once through the public `getDefinition` route and records
the result as `home.persistence` in `acceptance.json`: `present-in-saved-read` when the target kept
the layout, `not-in-saved-read` when the read carries a different layout or none, and `read-failed`
when the definition could not be read at all. Either of the last two becomes a `home-readback` phase
error, `failed` for an observed difference and `unverified` for a read that could not be made, and the
run keeps its Plan ID and directory so the same command re-reads without creating another Plan.
`read-failed` says the run could not observe the saved definition, which is not
evidence the target rejected the layout.
`audit-definition --home home.json` makes the same comparison for any export you review yourself. The
transfer covers Everyone at priority 1; it neither adds a custom role nor changes role priority.
Placement in the create request is not evidence the service accepted it: target ALM Home support and
the existing Everyone role decide, so a saved read carrying no enabled Everyone layout means the
content is unpublished rather than a licence to rewrite it into another role.

## Existing Home content

Role-specific Home content and its metadata have no public read or write route in
this package; only the Everyone layout above is transferred. A Plan export with empty
`homeLayout.roles` does not establish that
the Home page is empty; never guess a service host.

1. Work from Home content the user supplies. Keep a lossless snapshot. Inspect row widths, height, `defaultHeightRatio` and `isHeightManual` alongside decoded text length. Preserve item/instance identities, rich text, image references, role priorities, sheet-card exclusions and unrelated configuration.
2. Correct only the affected geometry. For a narrow-text failure, use flexible widths and content-sized height; stack the two prose items if the target content width is unknown. Preserve the first row identity and allocate a new row identity only if splitting a row. Do not rebuild unrelated report content or change financial measures.
3. Run `audit_home_fit` on the candidate and return it as a prepared change with its checks. Do not report it as saved: publishing role content has no public route here. Home visibility is checked separately in an export.
4. Once the content is published outside this package, inspect it in ordinary reading mode and the Home editor when that validation is available and authorized. Require no character-by-character wrapping, clipping, overlap, excessive empty row space or unreadable text at the target viewport. If working API-only, report saved/static checks separately and leave rendered acceptance explicitly unverified. Do not claim the JSON alone guarantees appearance in every viewport.

## Evidence boundary

Synthetic layout fixtures cover prose wrapping, `widths:[60,40]`,
`height:160`, manual row heights and the related clipping risk. The regression
suite carries no customer IDs, tokens or report content.
