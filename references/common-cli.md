# Microsoft Fabric CLI patterns for Plan CLI

This standalone reference supplies the authentication, discovery, and HTTP
patterns needed by `plan-cli`.

## Contents

- [Tool selection](#tool-selection)
- [Skill attribution](#skill-attribution)
- [Acquire a Fabric token](#acquire-a-fabric-token)
- [Discover a workspace](#discover-a-workspace)
- [Discover a Plan](#discover-a-plan)
- [Read a Plan definition](#read-a-plan-definition)
- [Authoring flow](#authoring-flow)
- [Long-running operations](#long-running-operations)
- [HTTP JSON handling](#http-json-handling)

## Tool selection

The Plan helpers use Python's standard library for REST calls and definition
processing. Use Azure CLI to obtain authentication:

```bash
az login --allow-no-subscriptions
```

## Skill attribution

Every request to `api.fabric.microsoft.com` must carry:

```text
x-ms-fabric-skill: plan-cli
```

This header is required for the initiating request and every long-running
operation poll. It is telemetry metadata, not user data.

## Acquire a Fabric token

```bash
FABRIC_TOKEN="$(
  az account get-access-token \
    --resource https://api.fabric.microsoft.com \
    --query accessToken \
    --output tsv
)"
```

Treat `FABRIC_TOKEN` as a secret. Do not echo it, persist it in a definition,
or include it in a shared command history.

## Discover a workspace

When a workspace ID is available, use it directly. Otherwise list workspaces
and use exact JMESPath filtering on `displayName`:

```bash
WS_NAME="Planning"

az rest \
  --method get \
  --resource https://api.fabric.microsoft.com \
  --url https://api.fabric.microsoft.com/v1/workspaces \
  --headers "x-ms-fabric-skill=plan-cli" \
  --query "value[?displayName=='$WS_NAME'] | [0].id" \
  --output tsv
```

The first page is insufficient for a tenant with many workspaces. Use a
continuation-aware client when no match is present; do not conclude that a
workspace does not exist after checking only one page.

## Discover a Plan

Resolve a Plan after its workspace ID is known:

```bash
WS_ID="<workspace-guid>"
PLAN_NAME="Annual Plan"

az rest \
  --method get \
  --resource https://api.fabric.microsoft.com \
  --url "https://api.fabric.microsoft.com/v1/workspaces/$WS_ID/items?type=Plan" \
  --headers "x-ms-fabric-skill=plan-cli" \
  --query "value[?displayName=='$PLAN_NAME'] | [0].id" \
  --output tsv
```

Follow continuation tokens and disambiguate duplicate names rather than
guessing.

## Read a Plan definition

Get Definition is a `POST` with an empty JSON object:

```text
POST /v1/workspaces/{workspaceId}/plans/{planId}/getDefinition
{}
```

Use `scripts/plan_chart.py getdef` for authoring workflows because it preserves
the response envelope expected by the other helpers. It also avoids losing a
`202 Accepted` operation identifier.

Validate a local export without authenticating:

```bash
python3 <skill>/scripts/plan_definition.py path/to/export.json
```

See the HTTP JSON handling and Entities references linked from the skill entry
point for the accepted envelope, compression, Base64, duplicate-path, and
part-format rules.

## Authoring flow

1. Resolve the exact workspace and Plan.
2. Get and validate the current definition once.
3. Generate a single changed definition with the matching helper.
4. Review the proposed target and body.
5. Run the helper's documented terminal operation.
6. Require a successful operation result and readback.

Never send multiple concurrent Get Definition requests for the same Plan. A
new authoring operation must wait for or resume the existing operation.

## Long-running operations

The bundled helpers:

- retain the initial operation ID and Location;
- honor `Retry-After`;
- reject unexpected hosts and redirects;
- poll using the skill-attribution header;
- retrieve and validate the operation result;
- perform the required readback.

If a helper prints an operation ID, resume only with that helper's documented
`--operation <id>` flow. Do not start another request for the same change.

## HTTP JSON handling

For API responses:

1. Accept and decode the declared compression once.
2. Decode the body as strict UTF-8 JSON.
3. Reject malformed JSON and unexpected content types.
4. Validate all InlineBase64 parts and their paths.
5. Reject duplicate or unsupported parts instead of merging them.
6. Preserve the complete original definition for updates.

Do not attempt to repair a failed remote parse by replaying the request.
