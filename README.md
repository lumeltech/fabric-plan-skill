# Fabric Planning Skills

> [Canonical repository](https://github.com/lumeltech/fabric-plan-skill) · [Fabric Plan documentation](https://docs.fabricplan.com/)

An agent skill for building and maintaining **Microsoft Fabric Plan** applications
from business requirements and a Power BI semantic model. An AI coding agent
(GitHub Copilot, Claude Code, Codex or any client that supports skills) reads
`SKILL.md`, routes the request to the right guide, and uses the bundled Python
runtime to construct, validate and deploy Plan content.

> This is a Lumel-maintained community project, not an official Microsoft
> product. The repository uses only public Fabric APIs for the Plan lifecycle. New
> reports set sheet visibility in the initial public create request.
> Role-specific Home cards, layout and priority can be prepared locally by this
> skill but are not published: the public create request publishes the Home
> layout visible to everyone.

The public Create Plan request places each embedded Planning matrix on its dashboard. The original Planning sheet is hidden in Explorer when a visible dashboard embeds it. Its GUID identifies the portable grid; the bundled client resolves From Sheets source GUIDs to native numeric visual IDs only for a new create, including chart filter cards. Updates retain existing identities. For wide dashboards, the default layout puts navigation and slicers on the left, the matrix above the charts, and aligns the bottom edges. Supply the inner Reading viewport dimensions to size the layout for a particular display.

## Release layout

The skill is four entries of this repository: `SKILL.md`, `references/`, `scripts/` and
`assets/`. `python tests/stage_skill.py --out <dir>` copies those into
`<dir>/skills/fabric-plan-skill/` and checks the result. It leaves out the examples and fixtures
that no command reads and no guide names, which `package-manifest.json` lists as
`repository-only-assets`. Add `--with-evals` to place the eval specs and graders under
`<dir>/tests/evals/`, where a skills repository keeps them. The README, the `LICENSE` file,
manifests, unit tests and CI stay here; [assets/CONTRIBUTION.md](assets/CONTRIBUTION.md) carries
the licence, the authorship and this boundary into the skill folder. Follow the
[packaging and publication boundary](SKILL.md#packaging-and-publication-boundary): use reviewed,
tracked files only, and exclude private working material, native exports, caches and
task-specific outputs.

Publishing a Fabric Plan is separate: send only its validated definition and
required report assets through the documented workflow, never the repository
folder or `_build/`.

### Contribute it to a skills repository

`tests/stage_skill.py` writes the skill into a checkout of a skills repository such as
[microsoft/skills-for-fabric](https://github.com/microsoft/skills-for-fabric) and leaves the rest
of that checkout alone. The other steps change that repository's own files, so do them there, on
the pull request's branch. Its contribution guide is the authority for each one.

1. **Stage.** `python tests/stage_skill.py --out <checkout> --with-evals` writes
   `skills/fabric-plan-skill/` and this skill's folders under `tests/evals/`. It does not touch
   the checkout's `common/`, its manifests or any other skill, and it fails when the staged
   folder holds a literal that repository forbids in public content.
2. **Add the skill to its bundle.** Add `./skills/fabric-plan-skill` to the `skills` list in
   `plugins/fabric-skills/.github/plugin/plugin.json`.
3. **Generate the skill manifest.** Run that repository's generator,
   `python build/gen_apm_manifests.py --bump-changed --base-ref origin/main`, and commit the
   `apm.yml` it writes into the skill folder. The `apm.yml` at the root of this repository is
   not staged. The generator writes `author: Microsoft Fabric` and `license: MIT` into every
   skill's manifest; this skill's authorship and licence notice stay in `assets/CONTRIBUTION.md`.
4. **Record the owner.** Add the skill to `.github/skill-ownership.yml`. A team that owns no
   skill there yet also needs a contact entry. Agree the entry with the owners of plan-cli first,
   because both skills work on the Plan item.
5. **Rename the release notes.** Copy the two fragments from `.changeset/` into the checkout's
   `.changeset/`, replacing `PR-DRAFT` in each file name with `PR` and the pull request number.
6. **Re-measure the startup budget.** Run `python .github/workflows/quality_checker.py` and read
   `startup_metadata` in the `quality-report.json` it writes: the figure for the `fabric-skills`
   bundle must not pass the ceiling beside it. This skill's 288-character description brought
   that bundle exactly to its 16,000-character ceiling when it was last measured, so any growth
   in another bundled skill puts it over. If it is over, shorten the description in the
   `SKILL.md` front matter by the overrun and lower the figure in
   `tests/test_enterprise_metadata.py` to match.
7. **Run its checks.** Run that repository's eval-structure, ownership, coverage and changeset
   checks, then its pre-PR agent evals, which need access to its test tenant.

## What it does

| Area | Coverage |
|---|---|
| Plan definition | Discover workspaces and models, export, create with a complete definition, update and read back a Plan definition, and validate a local candidate. List Plans and read their metadata; creating an empty Plan, renaming and deleting belong to plan-cli |
| Planning sheets | Input measures (number, text, checkbox, person, select, date), formulas and formula equality, forecasts and time intelligence, roll-forward balances, totals, measure hierarchies, anchors for business-grain assumptions, measure-weighted allocation rules, numeric input constraints |
| Intelligence dashboards | Page Navigators, integrated variance charts, chart visual filters, Matrix formatting, conditional formatting, typography and layout defaults, embedded Planning and PowerTable visuals |
| Home | Home content and business navigation within the public Plan definition |
| PowerTable | Existing or SQL-prepared tables with product column defaults, lookups, Row access, Forms and Automations; approver-user assignment has no public route |
| Connected planning | InfoBridge sources, queries and mappings, Planning-source identity, From Sheets bindings |
| Data sources | Semantic-model bindings, Fabric SQL and OneLake (From Sheets and From Queries) |
| Dimensions | Dimension ID mapping, leaf keys, native dimension IDs and layout hashes |
| Checks and repair | Definition validation, import-contract checks, layout and presentation audits, formatting and property repair that preserves IDs and stored values |
| Business recipes | Five local construction examples (below); building a recipe does not verify live behavior |

`build` and `provision` write what the spec declares. A spec that carries
`"profile": "application-baseline"` also gets this package's own house baseline: Arial on
authored text, a visible Home page, an Intelligence dashboard per Planning sheet and a Page
Navigator per dashboard. Fabric does not require those. With the profile, a Plan that skips
part of the baseline fails `check-application-defaults` rather than passing with a note. The
five business recipes below carry the profile; the bundled finance spec does not.

### Business use cases

| Case | Request | Result |
|---|---|---|
| `01-sales-targets` | Monthly regional sales targets from prior-year sales, flag shortfalls | 1 Planning sheet, 1 dashboard |
| `02-workforce-merit` | Employee merit from 0% to 15% with salary cost impact | 1 Planning sheet, 1 dashboard |
| `03-expense-budget` | Expense budget with inflation, adjustments and monthly explanations | 1 Planning sheet, 1 dashboard |
| `04-rolling-review` | Monthly sales forecast rolled into a quarterly review with commentary | 2 Planning sheets, 2 dashboards |
| `05-currency-risk` | Local estimates, risk and FX adjustments, quarterly executive outlook | 3 Planning sheets, 3 dashboards |

## Requirements

- Python 3.11 or later. The runtime uses only the standard library. Use `python3`
  when `python` is not installed as a command.
- Node.js 24 or later, for the bundled compressed-payload and HTTPS adapters. Set
  `FABRIC_PLAN_NODE` (and on managed Windows, `FABRIC_PLAN_HTTP_NODE`) to your Node
  executable when it is not on `PATH`.
- A Fabric workspace on a capacity that supports Plan, a Power BI semantic model,
  and permission to create or edit Plan items.
- For live operations, an access token in the `FABRIC_TOKEN` environment variable, issued for
  `https://api.fabric.microsoft.com`. Signing in and getting a token, for a user or a service
  principal, follow the shared Fabric
  [authentication recipes](common/COMMON-CLI.md#authentication-recipes);
  token expiry is covered in
  [Fabric Plan REST operations](references/plan-rest-api.md#getting-a-token).
  Local and offline commands need no token. Never write tokens into files.

## Install

The skill folder is the repository root (`SKILL.md` is at the top), and the skill
is named `fabric-plan-skill`, the same as the repository. Clone it into your
agent's skills directory; the default clone folder already has the right name.

| Client | Skills directory |
|---|---|
| GitHub Copilot | `~/.copilot/skills/` |
| Claude Code | `~/.claude/skills/` (or `.claude/skills/` in a project) |
| Other clients | Follow the client's skill-installation instructions |

Clone whichever repository you install from into that directory, keeping the
skill name as the folder name:

```text
git clone <repository-url> ~/.claude/skills/fabric-plan-skill
```

Start a new agent session, then ask, for example:

> Use fabric-plan-skill to build a 2026 regional sales target Plan from my Sales model.

## Use the runtime directly

Run from the skill folder:

```text
python3 scripts/plan.py --help
python3 scripts/plan.py discover "workforce merit salary cost"
python3 scripts/plan.py usecase list
python3 scripts/plan.py validate --help
```

`discover` is read-only. Local builds write files, not workspace items. Commands that write to a
workspace need an explicit destination file (see
`assets/examples/five-usecases/`) and `FABRIC_TOKEN`.

## Repository layout

| Path | Contents |
|---|---|
| `SKILL.md` | Agent instructions and routing |
| `scripts/plan.py` | Command-line entry point |
| `scripts/runtime/` | Constructors, codecs, validators and the public Fabric API client |
| `assets/catalog/` | Machine-readable discovery routing and the ledger of capabilities with no public route |
| `references/` | Feature guides and contracts, loaded on demand |
| `assets/schemas/` | Plan definition part schemas |
| `assets/examples/` | Request and destination examples, including the five use cases |
| `assets/fixtures/` | Test and reference fixtures |
| `scripts/tools/` | Node helpers (payload codec, HTTP, visual placement) |
| `scripts/vendor/lzutf8/` | Third-party LZ-UTF8 library (MIT) |
| `assets/preservation-manifest.json` | Content-complete guide splits recorded with their combined hash |
| `common/` | Copy of Microsoft's shared Fabric guidance, staged beside the skill only for a standalone package |
| `tests/` | Offline unit tests (`tests/evals/` holds the Vally smoke and full evals) |

For dashboards embedded in a Plan, use the direct [planning references](SKILL.md#planning-references).
The standalone Intelligence reporting library is not distributed with this skill.

## Tests

The tests are offline and need no credentials:

```text
python -m pip install -r tests/requirements.txt
python scripts/plan.py test
```

### Before you open a PR

CI runs only the offline checks. Run the agent evals on your machine with your
own Copilot model (macOS or Linux; needs Python 3.11+, Node.js 24+, `gh`, and
`az` for connected runs):

1. Copy `tests/evals/local.config.example.json` to `tests/evals/local.config.json`
   (git-ignored). Set `githubAccount` to a `gh` login whose Copilot plan lists
   the `model` and `judgeModel`.
2. Run `tests/run-evals.sh --dry-run` to check the setup, then
   `tests/run-evals.sh --full`. Add `--connected` (with `allowWrites: true` and
   `az login`) to run against your test workspace.
3. Paste the summary line it prints into the pull request.

Results are written to `vally-results/` (git-ignored).

How each tier, eval case and grader works, and how the evals stay safe in a
shared workspace: [the evals guide in tests/evals/](tests/evals/).

## Safety

- Workspace writes need an explicit destination file that names the workspace,
  the allowed public hosts and `authorizedMutation`; local commands never write.
- Operations without a supported public route are out of scope. Each is recorded
  with what to use instead in
  [`assets/catalog/api-contract-gaps.json`](assets/catalog/api-contract-gaps.json); report them as
  unavailable rather than routing around them.
- Creating an empty Plan, renaming a Plan and deleting a Plan are not part of this skill; plan-cli
  owns them.
- Public Fabric requests include
  `x-ms-fabric-skill: fabric-plan-skill` for skill-level telemetry.
- Credentials come only from environment variables; none are stored.
- Do not commit exported Plan definitions that contain customer data.
- Do not add task briefs, native exports, handoff notes or third-party material
  without verified redistribution rights. Removing a tracked file does not
  remove it from earlier Git history.

## License

MIT, Copyright (c) 2026 Lumel Technologies Inc.; see [LICENSE](LICENSE). The skill folder carries
the same notice in [assets/CONTRIBUTION.md](assets/CONTRIBUTION.md), which also says what a skills
repository receives and what stays here. Third-party code and data keep their own licences, listed in
[THIRD-PARTY-NOTICES](assets/THIRD-PARTY-NOTICES.md): the vendored lzutf8 library (MIT, in
`scripts/vendor/lzutf8/LICENSE.txt`), the xxHash translation (BSD 2-Clause), the Fabric Plan
definition schemas and the Arial glyph widths.

`common/` is a copy of the shared guidance in
[microsoft/skills-for-fabric](https://github.com/microsoft/skills-for-fabric), Copyright (c) 2026
Microsoft Corporation, under the MIT licence in `common/LICENSE`. It is not part of the skill folder.

### IBCS

The chart conventions in [references/ibcs-charts.md](references/ibcs-charts.md) follow the
International Business Communication Standards (IBCS). [The publisher's terms](https://www.ibcs.com/terms-of-use/)
state that the IBCS® Standards are published under the
[Creative Commons Attribution Share-Alike 4.0 International licence](https://creativecommons.org/licenses/by-sa/4.0/)
and may be used without a licence fee when that licence's conditions are met. The same terms restrict
other material on the site to personal use only unless the copyright owner permits otherwise.

This package copies neither Standards text, figures or tables nor other ibcs.com material. The guides
summarize concepts in their own words and name sections only as pointers; the colors, patterns and
fills that `scripts/runtime/ibcs_charts.py` and `scripts/runtime/ibcs_report.py` save are values from
the product's own IBCS chart theme.

**Product certification.** Microsoft Fabric Planning is IBCS-certified for Charts+Tables (May 2026),
against ISO 24896, Notation for business reporting; see its
[IBCS certification listing](https://www.ibcs.com/software/microsoft-fabric-planning/). The certified
product includes the C01–C13 chart and T01–T05 table templates with strict and flexible themes. The
IBCS charts this skill builds are those certified product templates and theme values, written through
the public Fabric Plan definition API. MIT applies to this package's original code and guide text. Do
not add IBCS documents, manuals, figures, tables or posters here.

Microsoft and Microsoft Fabric are trademarks of the Microsoft group of companies. IBCS® is a
registered trademark of the IBCS Institute, which owns and oversees the mark. Mention of either
mark does not imply endorsement, certification or sponsorship.
