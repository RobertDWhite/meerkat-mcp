# meerkat-mcp

Remote MCP server exposing a [Meerkat CRM](https://github.com/fbuchner/meerkat-crm)
instance to Claude over streamable HTTP. Thin wrapper over Meerkat's `/api/v1`.

## Tools

Contacts: `list_contacts`, `get_contact`, `create_contact`, `update_contact`,
`archive_contact`, `delete_contact`, `list_circles`, `upcoming_birthdays`
Notes: `list_notes`, `add_note`, `update_note`, `delete_note`
Activities: `list_activities`, `add_activity`, `update_activity`, `delete_activity`
Reminders: `list_reminders`, `add_reminder`, `complete_reminder`, `delete_reminder`
Relationships: `list_relationships`, `add_relationship`, `delete_relationship`
Diagnostics: `whoami`

## Environment

| Var | Purpose |
|---|---|
| `MEERKAT_BASE_URL` | Meerkat origin, default `http://meerkat.meerkat.svc.cluster.local:80` |
| `MEERKAT_API_TOKEN` | `meerkat_…` token from Meerkat → Settings → API Tokens |
| `MCP_TOKEN` | Bearer token clients must present; empty disables auth |
| `PORT` | Listen port, default 8080 |

Endpoints: `/mcp` (streamable HTTP), `/healthz` (open).

## Run locally

```sh
pip install -r requirements.txt
MEERKAT_BASE_URL=https://meerkat.example MEERKAT_API_TOKEN=meerkat_… MCP_TOKEN=dev python server.py
```

## Image

Built by GitHub Actions on push to `main` and on `v*` tags:
`ghcr.io/robertdwhite/meerkat-mcp:<tag>` (amd64 + arm64).
