<!-- Mode reference for the `plan-cli` skill. Loaded on demand from `SKILL.md` when the request adds, replaces, shows or hides a Plan's native Home page (its landing page). -->

> **PRE-MUTATION REQUIREMENTS GATE (mandatory)**
> Before any write, identify the workspace and Plan. To add or replace content,
> require a title and a short purpose or text to use. To change only visibility,
> require the desired on/off state, not new text. If needed details are missing,
> ask one question and stop before any write. Echo the Plan `displayName` + `id`,
> the visibility, and any blocks you will write. Get separate agreement before
> replacing a Home or hiding a sheet.

# Plan Native Home

The native Home is a Plan-level landing page: one or more text blocks (a title
and a description each) and a grid of cards that open each visible sheet,
whether Planning, Intelligence or PowerTable. It is **not a sheet**. It is saved in `planProperties.json`, not in the sheet list,
so never add a sheet named "Home" for this request and never put Home content
on an Intelligence sheet. Build it with `scripts/plan_home.py`; send it with
`scripts/plan_chart.py update`.

## Contents

- [Scope](#scope)
- [Observed, not documented (December 2026)](#observed-not-documented-december-2026)
- [Flow](#flow)
- [Spec](#spec)
- [Leaving a sheet off the cards](#leaving-a-sheet-off-the-cards)
- [An existing Home](#an-existing-home)
- [Readback](#readback)
- [Errors](#errors)
- [Must / Prefer / Avoid](#must--prefer--avoid)
- [Examples](#examples)

## Scope

| Request | Supported |
|---|---|
| Add a Home with a title, a purpose, instructions and sheet cards (3 or 4 columns), seen by everyone | Yes: `plan_home.py set` |
| Turn Home off, or on again, keeping its content | Yes: `plan_home.py show --visible false` or `true` |
| Replace an existing Home with new content | Yes, after the user says yes to replacing it: `"replace": true` |
| Show what the Home holds now | Yes: `plan_home.py read` (read-only) |
| Leave a visible sheet off the cards | Not through the API. Offer to hide that sheet instead (below) |
| A different Home for a role, group or audience; role priority | No: no public route. Plan-cli writes one Home that everyone sees |
| Images, logos or header images | No: they need an uploaded asset and there is no public upload route. Offer text and cards |
| Links, fonts, font sizes, colours, bold, row widths or heights | No. Text uses the product's default font; rows are flexible and sized to their content |
| Edit one block of an existing Home in place | No. Read it, then replace the whole Home with the user's changes after a yes |
| Remove a Home completely | No: an empty role list does not clear it. Turn it off with `show --visible false` |

## Observed, not documented (December 2026)

Public Update Definition probes found:

- An Everyone Home (`almHomeLayout.roles[]` entry with `roleId: "__everyone__"`,
  `homeLayoutEnabled: true` and `layoutData`) and `homeLayout.show` were saved
  and read back with the same values; the Home displayed with no editor save.
- An ordinary update that sends the Get Definition body back keeps the Home.
- Sending `"roles": []` does **not** clear a Home; `show: false` hides it and
  keeps its content; a new layout replaces the old one.
- Hidden sheets are left off the cards automatically.
- The service can drop a Home it does not accept without an error. Only the
  readback proves it was saved; a 200 or a finished operation does not.

How the Home looks is not checked by any script: say "display not checked".

## Flow

All commands run in the request's own temporary folder (SKILL.md, Must).

1. `python3 <skill>/scripts/plan_chart.py getdef --workspace <workspaceId> --plan <planId> --out getdef.json`
   (once).
2. `python3 <skill>/scripts/plan_home.py read --definition getdef.json`: shows
   any existing Home, its visibility and the visible and hidden sheets.
3. Write `home.json` (see [Spec](#spec)) from the user's words.
4. `python3 <skill>/scripts/plan_home.py set --definition getdef.json --spec home.json --out body.json`.
   Every part except `planProperties.json` is sent back unchanged. If it
   prints `"out": null`, nothing changed: send nothing.
5. `python3 <skill>/scripts/plan_chart.py update --workspace <workspaceId> --plan <planId> --body body.json`
   (once; resume with `--operation <id>`).
6. `python3 <skill>/scripts/plan_chart.py getdef --workspace <workspaceId> --plan <planId> --out readback.json`,
   then `python3 <skill>/scripts/plan_home.py check --body body.json --definition readback.json`.

To turn Home off or on, replace steps 3-4 with
`python3 <skill>/scripts/plan_home.py show --definition getdef.json --visible false --out body.json`.

## Spec

```json
{"show": true,
 "items": [
   {"kind": "text", "title": "Sales forecast 2026", "description": "Review sales by region, then update the monthly forecast."},
   {"kind": "text", "title": "How to start", "description": "Open Sales Plan and enter targets.\nThen check Review."},
   {"kind": "cards", "columns": 3}],
 "replace": false}
```

| Key | Values |
|---|---|
| `show` | `true` (default) or `false` |
| `items` | 1 to 6 blocks, shown top to bottom, one per row |
| `{"kind": "text"}` | `title` (one line, up to 150 characters) and `description` (up to 1,500; each line is a paragraph). Both required |
| `{"kind": "cards"}` | `columns`: 3 (default) or 4. At most one cards block; it lists the visible sheets |
| `replace` | `true` only after the user agreed to replace an existing Home |

Use the user's words. Do not invent figures, owners or deadlines for the text.
Any other key is refused with its reason: `exclude`, `roles`, `audience`,
`image`, `logo`, `link`, `font`, `widths`, `height` and the like.

## Leaving a sheet off the cards

The cards list every visible sheet. A visible sheet cannot be left off through
the API, and `set` refuses `exclude`. When the user asks for cards "except" a
sheet:

1. Before writing anything, explain that the cards include every visible
   sheet. Ask whether to include the sheet or hide it from both the cards and
   the sheet list. It can be shown again only in the Plan editor.
2. If the user agrees to include it, use the normal flow. If they agree to
   hide it, get a fresh definition and apply the hide locally with
   `python3 <skill>/scripts/plan_editor.py --definition getdef.json --spec hide.json --out hidden.json`,
   where `hide.json` is `{"sheets": [{"id": "<sheet name>", "isHidden": true}]}`.
3. Use `hidden.json` as the input to `plan_home.py set` so the same update
   saves the Home and hides the sheet. Use `plan_home.py check` on the readback
   to verify both. If the Home is already as requested and only the sheet's
   visibility changed, send `hidden.json` and use `plan_sheet.py check`.
   Without agreement, send nothing.

## An existing Home

- `set` refuses a Plan that already has a Home. Show it with `read`, ask whether
  to replace it, and only after a yes rerun `set` with `"replace": true`.
- `set` refuses a Plan whose Home has entries for other roles; those come from
  the Plan editor and are kept.
- Every other plan-cli write sends the Home back unchanged; nothing else is
  needed to keep it.

## Readback

`check` passes only when the readback holds the Everyone Home that was sent
(same values, enabled), `homeLayout.show` as sent, and every other part
unchanged. Report what it prints: the blocks, the card columns, visibility and
"display not checked". If `check` says the readback has no Home, the service did
not save it: report that, and do not resend.

## Errors

| Message | Meaning and next step |
|---|---|
| `this Plan already has a Home` | Show it (`read`), ask before replacing; rerun with `"replace": true` after a yes |
| `Home entries for other roles` | Role content made in the editor; plan-cli does not change this Home |
| `'exclude' is not supported` | Offer to hide the sheet (above) |
| `'<key>' is not supported` / `a '<kind>' block is not supported` | Out of scope; give the reason it prints and offer text and cards |
| `no Home content to show` | `show --visible true` needs a Home; add one with `set` |
| `planProperties.json is missing` | The read was incomplete; run `getdef` again once |
| `the readback has no Home` | Not saved by the service; report it, do not retry |
| `the saved Home differs` / `visibility is ...` | Do not claim it was saved; report the difference |

## Must / Prefer / Avoid

- **Must** build every Home body with `plan_home.py` and send it with one
  `plan_chart.py update`; confirm with `check` on a readback.
- **Must** ask before replacing an existing Home, and before hiding a sheet.
- **Must** say "display not checked" when reporting the Home.
- **Prefer** one title-and-purpose block, one instructions block and one cards
  block, unless the user asks for something else.
- **Avoid** writing `planProperties.json` by hand, adding Home keys through
  `plan_editor.py`, or adding a sheet named Home.
- **Avoid** retries when the readback has no Home.

## Examples

1. "Add a Home page to the Sales 2026 Plan titled Sales forecast 2026 that
   explains it is for regional forecasts, with cards for the sheets." One text
   block and a cards block; `set`, one update, readback, `check`.
2. "Add a Home with cards for every sheet except Old overview." Explain that
   excluding it also hides it from the sheet list. Ask before writing the Home
   or hiding the sheet; after a yes, save both in one update.
3. "Turn off the Home page but keep it." `show --visible false`, one update,
   readback, `check`.
4. "Show a different Home to the Finance group." Refuse: one Home for everyone
   only; offer an Everyone Home. Send nothing.
5. "Put our logo at the top of Home." Refuse the image (no public upload
   route); offer a title block and cards. Send nothing.
