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

## Safety

Authoring commands acquire their own token and perform Fabric REST API writes.
Review the generated definition and target workspace before running an
authoring operation. Every Fabric API request includes the required
`x-ms-fabric-skill: plan-cli` attribution header.

## License

MIT. See [`LICENSE`](LICENSE).
