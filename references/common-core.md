# Microsoft Fabric core concepts for Plan CLI

This standalone reference supplies the Fabric concepts used by `plan-cli`.

## Contents

- [Fabric hierarchy](#fabric-hierarchy)
- [Public Fabric endpoints](#public-fabric-endpoints)
- [Authentication](#authentication)
- [Resolve workspaces and items](#resolve-workspaces-and-items)
- [Core Plan API behavior](#core-plan-api-behavior)
- [Pagination](#pagination)
- [Long-running operations](#long-running-operations)
- [Rate limiting and failures](#rate-limiting-and-failures)

## Fabric hierarchy

| Concept | Meaning |
|---|---|
| Tenant | A Fabric environment associated with a Microsoft Entra tenant |
| Capacity | The F-SKU or P-SKU compute assigned to a workspace |
| Workspace | The security and collaboration boundary containing Fabric items |
| Item | A uniquely identified Fabric artifact, such as a Plan or semantic model |
| Semantic model | The existing Power BI model bound to a Plan |
| Plan definition | The persisted item definition containing sheets, visuals, sources, and properties |

## Public Fabric endpoints

| Access target | Endpoint |
|---|---|
| Fabric REST API | `https://api.fabric.microsoft.com/v1` |
| Microsoft Entra token endpoint | `https://login.microsoftonline.com/<tenantId>/oauth2/v2.0/token` |
| Power BI API | `https://api.powerbi.com/v1.0/myorg/` |

Use the production public endpoints above. Never replace a production target or
weaken host validation to route a request to an undocumented environment.

## Authentication

Fabric REST APIs require a Microsoft Entra OAuth 2.0 bearer token. The token
audience for Fabric is `https://api.fabric.microsoft.com`. The required scopes
depend on the operation; Plan definition access can require
`Item.ReadWrite.All`, including read workflows.

Interactive use normally authenticates with:

```bash
az login --allow-no-subscriptions
```

Acquire a Fabric token with:

```bash
az account get-access-token \
  --resource https://api.fabric.microsoft.com \
  --query accessToken \
  --output tsv
```

Do not log or publish access tokens, client secrets, or authorization headers.

## Resolve workspaces and items

Prefer a supplied or previously resolved GUID.

To resolve a workspace by name:

1. Call `GET /v1/workspaces`.
2. Follow continuation tokens until exhausted.
3. Match the exact `displayName`.
4. If several entries match, ask the user to select one.

To resolve a Plan in a known workspace:

1. Call `GET /v1/workspaces/{workspaceId}/items?type=Plan`.
2. Follow continuation tokens until exhausted.
3. Match the exact `displayName`.
4. If several entries match, ask the user to select one.

Do not query the workspace object's `name`; Fabric workspaces expose
`displayName`.

## Core Plan API behavior

Every `api.fabric.microsoft.com` request must include both authentication and
the attribution header:

```text
Authorization: Bearer <token>
x-ms-fabric-skill: plan-cli
```

Plan definition operations use InlineBase64 parts. A definition envelope has a
format plus an ordered `parts` array:

```json
{
  "definition": {
    "format": "Plan",
    "parts": [
      {
        "path": "definition.json",
        "payload": "<base64>",
        "payloadType": "InlineBase64"
      }
    ]
  }
}
```

The exact Plan part shapes and supported mutations are documented in this
skill's `SKILL.md` and reference files. Do not merge, replay, or repair a
malformed definition by inventing missing parts.

## Pagination

Fabric list APIs use continuation tokens:

1. Make the first request.
2. When the response has `continuationToken`, repeat the request with that
   opaque value.
3. Stop when the token is null or empty.

Prefer a returned continuation URI when one is available. Do not alter tokens.

## Long-running operations

Create and definition operations can return `202 Accepted`. Capture:

- `Location`
- `x-ms-operation-id`
- `Retry-After`

Poll `GET /v1/operations/{operationId}` until the status is `Succeeded` or
`Failed`, honoring `Retry-After`. After success, call
`GET /v1/operations/{operationId}/result` to obtain the resulting payload when
required. A 202 acknowledgement alone is not completion.

For Plan authoring, use the bundled Python helper instead of recreating this
flow; the helper validates identities, hosts, responses, and readback.

## Rate limiting and failures

When Fabric returns `429 Too Many Requests`, honor `Retry-After`. Report
authentication, authorization, malformed response, operation failure, and
timeout conditions explicitly. Do not turn a failed or partial read into an
apparently successful result.
