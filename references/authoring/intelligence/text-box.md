<!-- Mode reference for the `plan-cli` skill. Loaded on demand from `SKILL.md` when the request adds a title, note, footer or other text to a Plan's Intelligence sheet. -->

> **PRE-MUTATION REQUIREMENTS GATE (mandatory)**
> Before the write, the request must identify the workspace, the Plan, the
> Intelligence sheet and the words to show. If any is missing or ambiguous, ask
> one clarifying question and stop before any write. A request that names them
> IS the confirmation: echo the Plan `displayName` + `id`, the sheet and the text,
> then make the single write.

# Plan Text Boxes

Add a text box (a title, a note, a footer, any text) to an Intelligence sheet. A
text box goes in the same `charts` list as charts and tables and is built by
`scripts/plan_chart.py add`, which uses `scripts/plan_text.py`. Read
`references/authoring/intelligence/charts.md` for the shared flow (`getdef`, `add`, one `update`,
readback). A spec that holds only text boxes needs no `--fields` and works on a
Plan with no semantic model; as soon as it also holds a chart or table, run
`fields` and pass `--fields` as usual.

## Contents

- [What a text box is](#what-a-text-box-is)
- [Spec](#spec)
- [Styles](#styles)
- [Placement](#placement)
- [Readback](#readback)
- [Errors](#errors)
- [Must / Prefer / Avoid](#must--prefer--avoid)
- [Examples](#examples)

## What a text box is

A text box is a visual with no model fields. It is registered in the sheet's
`workloadItemEntityVisuals` as `{"visualType": "BI_TEXT", ...}`, and its
`properties.json` holds `visualType: 202`, the position and size, the editor's
default `visualStyles` (white background, no border, no padding) and
`visualState.text`: the words as a serialized rich-text editor state. The script
writes exactly the form the Plan editor saves (observed from the editor in
November 2026; the published schema does not document `BI_TEXT` or visual type
202). Never write the editor state by
hand, and never use an `aiState` key: a text box saved that way stops the whole
Plan from loading.

An existing text box can be restyled to Arial through `plan_chart.py edit`
with `font`. Changing its text or deleting it is unsupported, as are text
bound to a measure (dynamic text), links, lists, italic and other inline formatting.

## Spec

```json
{"sheet": "Sales overview", "charts": [
  {"type": "TEXT", "style": "title", "region": [1, 1, 12, 1],
   "text": "Sales overview\nRetail orders, 2024 vs 2025"},
  {"type": "TEXT", "style": "footer", "region": [1, 12, 12, 12],
   "text": "Source: DEMO Dataset, Retail - Orders"}
]}
```

| Key | Required | Notes |
|---|---|---|
| `type` | yes | `"TEXT"` |
| `text` | yes | Plain text as the user gave it; each line becomes a paragraph. 400 characters or fewer |
| `style` | no | `title` (default), `callout` or `footer` |
| `region` | yes, or `position` + `size` | Text boxes are never placed automatically |
| `color` | no | Hex colour for the first line only, for example `#1F2937` |
| `font` | no | `"Arial"` only: in a new app by default (Connected delivery reference, Application defaults), otherwise when the user asks; else the editor's font. An existing text box: `plan_chart.py edit` op `font` |
| `title` | no | Layer name in the editor; defaults to `Text (<style>)` |

Any other key (for example `fields`) is an error: text boxes have no data.

## Styles

| Style | Lines | Look |
|---|---|---|
| `title` | 1-2 | Line 1 bold 24px `#252423`; line 2 14px grey `#605E5C` (subtitle) |
| `callout` | 1-4 | 14px `#252423` |
| `footer` | 1-2 | 11px grey `#605E5C` |

When the user does not name a style: a heading is `title`, a note or paragraph
is `callout`, a source or footnote line is `footer`. The canvas scales with the
window, so text looks smaller in a narrow editor pane.

## Placement

Use a `region` on the 12x12 grid (see the Layout section of
`references/authoring/intelligence/charts.md`), or `position` and `size` when the user gives canvas
fractions. Text boxes take part in the overlap check like any other visual.

| Element | Typical region |
|---|---|
| Heading across the sheet | `[1,1,12,1]` |
| Footer | `[1,12,12,12]` |
| Note beside a chart | At least 3 columns wide, next to the chart |

If the user names no place and the sheet already has visuals, ask where the text
box goes; every free region must be clear of them.

## Readback

Run `plan_chart.py getdef` again (once, to `readback.json`) and confirm, for every text box `add` reported:

- the sheet's `workloadItemEntityVisuals` lists its `visualId` as `BI_TEXT`;
- its `properties.json` has `visualType: 202`, `pivotAssignments: []` and a
  `visualState.text` whose words match the `text` that `add` reported.

## Errors

| Message | Fix |
|---|---|
| `a text box needs a 'region'` | Add a `region` (or `position` and `size`) |
| `needs non-empty 'text'` / `400 or fewer` | Give the text, or shorten it |
| `takes at most N lines` | Use another style, split into two text boxes, or shorten |
| `text style ... is not one of` | Use `title`, `callout` or `footer` |
| `takes no [...] (text boxes have no model fields)` | Remove the extra key |
| `... overlaps ...` | Choose a free region |

## Must / Prefer / Avoid

### Must

- Build text boxes with `scripts/plan_chart.py add`; add them in the same
  update as any charts for the sheet.
- Give every text box a `region` (or `position` and `size`).
- Use the user's words as given.

### Prefer

- One text box per heading, note or footer.

### Avoid

- Do NOT write `visualState` or an `aiState` key by hand.

## Examples

### Example 1 -- Heading on a sheet

**Prompt:** "Add the heading 'Regional sales 2025' to the Sales overview sheet."

**Flow:** `getdef` once; if row 1 is free, add a `title` text box at
`[1,1,12,1]` with that text; otherwise ask where it goes. One update, readback.

### Example 2 -- Note beside a chart

**Prompt:** "Put a note to the right of the region chart: 'South needs a plan'."

**Flow:** find the chart's box in the definition, choose a free region beside it,
add a `callout` text box with the note. One update, readback.
