# Microsoft Fabric Plan CLI skill

A standalone Copilot skill for creating, editing, validating, and narrating
Microsoft Fabric Plan items.

## Contents

- `SKILL.md` is the skill entry point.
- `references/` contains on-demand authoring and consumption guidance.
- `scripts/` contains the standard-library-only Plan helpers.
- `assets/` contains Plan definition templates used by those helpers.

The repository has no dependency on the source skill collection. Authentication,
Fabric discovery, and long-running-operation guidance needed by `plan-cli` is
included in [`references/common-cli.md`](references/common-cli.md) and
[`references/common-core.md`](references/common-core.md).

## Capabilities

- Create and manage Plan items, sheets, semantic-model bindings and the native
  Home landing page.
- Author Intelligence charts, text boxes, Super Filters, page navigation and
  embedded Planning grids; inspect or repair chart filter cards.
- Build Planning grids with inputs, formulas, Forecasts, From Sheets columns
  and Blends; edit saved formulas, conditional formatting and saved views.
- Configure Planning layout, display and row templates; list or remove
  supported inserted rows and read InfoBridge configuration.
- Add PowerTables backed by existing SQL tables and repair lookups or source
  labels.
- Validate exported or saved definitions and narrate supplied visual evidence
  without writing narratives back.

See [the skill entry point](SKILL.md) for supported operations and explicit
limitations; some editor-only operations are intentionally declined.

## Install

Clone this repository as `plan-cli` inside the skill directory used by your
Copilot-compatible client:

```bash
git clone <repository-url> .github/skills/plan-cli
```

For another client, use its documented skills directory while preserving the
repository contents and the `SKILL.md` filename.

## Requirements

- Python 3.10 or later for local definition and authoring helpers
- Azure CLI for interactive Microsoft Entra authentication
- Access to the target Fabric workspace and the permissions required by the
  requested operation

The scripts use only the Python standard library.

## Validate an exported definition

```bash
python3 .github/skills/plan-cli/scripts/plan_definition.py path/to/export.json
```

Run the scripts with `--help` to inspect each available operation.

## Local tests

The offline tests exercise the standalone skill and helpers without a Fabric
workspace or Azure sign-in:

```bash
python3 -m unittest discover -s tests
```

## Safety

Authoring commands acquire their own token and perform Fabric REST API writes.
Review the generated definition and target workspace before running an
authoring operation. Every Fabric API request includes the required
`x-ms-fabric-skill: plan-cli` attribution header.

## License

MIT. See [`LICENSE`](LICENSE).
