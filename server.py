"""Meerkat CRM MCP server.

Thin wrapper over Meerkat's REST API (/api/v1) exposed as MCP tools over
streamable HTTP. Responses are returned as Meerkat sends them.

Auth (Claude -> this server): static bearer `MCP_TOKEN`. /healthz is open.

Auth (this server -> Meerkat): `Authorization: Bearer meerkat_<token>`, an API
token created in Meerkat under Settings -> API Tokens (`MEERKAT_API_TOKEN`).

Dates: `birthday`/`anniversary` are `YYYY-MM-DD` or `--MM-DD` (year unknown);
`date`/`remind_at` are RFC 3339 timestamps, e.g. `2026-09-20T18:00:00Z`.
"""

import os
from typing import Any

import httpx
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.routing import Route

BASE_URL = os.environ.get("MEERKAT_BASE_URL", "http://meerkat.meerkat.svc.cluster.local:80")
MEERKAT_API_TOKEN = os.environ.get("MEERKAT_API_TOKEN", "")
MCP_TOKEN = os.environ.get("MCP_TOKEN", "")
PORT = int(os.environ.get("PORT", "8080"))

# Fields accepted by PUT /contacts/:id (models.ContactInput). Everything else
# on a GET response (id, photo, timestamps, nested notes...) must be stripped
# before a round-trip update.
CONTACT_INPUT_FIELDS = (
    "firstname", "lastname", "nickname", "gender", "email", "phone", "birthday",
    "address", "how_we_met", "food_preference", "work_information",
    "contact_information", "circles", "custom_fields", "emails", "phones",
    "addresses", "urls", "impps", "prefix", "middle_name", "suffix",
    "organization", "department", "job_title", "role", "anniversary",
)

mcp = FastMCP(
    "meerkat",
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)

_client = httpx.AsyncClient(
    base_url=f"{BASE_URL}/api/v1",
    headers={"Authorization": f"Bearer {MEERKAT_API_TOKEN}"},
    timeout=30.0,
)


async def _call(method: str, path: str, **kwargs: Any) -> Any:
    r = await _client.request(method, path, **kwargs)
    if r.status_code >= 400:
        try:
            body = r.json()
        except ValueError:
            body = r.text
        raise RuntimeError(f"Meerkat {method} {path} -> {r.status_code}: {body}")
    if not r.content:
        return {"ok": True}
    return r.json()


def _params(**kwargs: Any) -> dict[str, Any]:
    return {k: v for k, v in kwargs.items() if v is not None and v != ""}


# ---------------------------------------------------------------------------
# Contacts
# ---------------------------------------------------------------------------

@mcp.tool()
async def list_contacts(
    search: str = "",
    circle: str = "",
    page: int = 1,
    limit: int = 25,
    include_archived: bool = False,
    sort: str = "lastname",
    order: str = "asc",
) -> Any:
    """List contacts. `search` matches names/email/etc; `circle` filters by
    circle name. Returns {contacts, total, page, limit}. Contact rows include
    id, names, email/phone, birthday, circles and the free-text fields."""
    return await _call("GET", "/contacts", params=_params(
        search=search, circle=circle, page=page, limit=limit, sort=sort, order=order,
        include_archived="true" if include_archived else None,
    ))


@mcp.tool()
async def get_contact(contact_id: int, includes: str = "notes,activities,relationships,reminders") -> Any:
    """Get one contact with its timeline. `includes` is a comma list of
    notes, activities, relationships, reminders."""
    return await _call("GET", f"/contacts/{contact_id}", params=_params(includes=includes))


@mcp.tool()
async def create_contact(
    firstname: str,
    lastname: str = "",
    nickname: str = "",
    email: str = "",
    phone: str = "",
    birthday: str = "",
    circles: list[str] | None = None,
    organization: str = "",
    job_title: str = "",
    how_we_met: str = "",
    food_preference: str = "",
    work_information: str = "",
    address: str = "",
    extra: dict[str, Any] | None = None,
) -> Any:
    """Create a contact. `birthday` is YYYY-MM-DD or --MM-DD. `extra` may carry
    any other ContactInput field (gender, custom_fields, emails, phones,
    addresses, urls, impps, prefix, middle_name, suffix, department, role,
    anniversary, contact_information)."""
    body = _params(
        firstname=firstname, lastname=lastname, nickname=nickname, email=email, phone=phone,
        birthday=birthday, circles=circles, organization=organization, job_title=job_title,
        how_we_met=how_we_met, food_preference=food_preference,
        work_information=work_information, address=address,
    )
    body.update(extra or {})
    return await _call("POST", "/contacts", json=body)


@mcp.tool()
async def update_contact(contact_id: int, changes: dict[str, Any]) -> Any:
    """Update a contact. `changes` is a partial map of ContactInput fields
    (e.g. {"phone": "...", "circles": ["Friends"]}); unspecified fields are
    preserved. Meerkat's PUT is a full replace, so the current record is
    fetched and merged first."""
    current = await _call("GET", f"/contacts/{contact_id}")
    body = {k: v for k, v in current.items() if k in CONTACT_INPUT_FIELDS and v is not None}
    body.update(changes)
    return await _call("PUT", f"/contacts/{contact_id}", json=body)


@mcp.tool()
async def archive_contact(contact_id: int, unarchive: bool = False) -> Any:
    """Archive a contact (hides it and deletes its active reminders; notes,
    activities and relationships are kept). `unarchive=True` reverses it."""
    action = "unarchive" if unarchive else "archive"
    return await _call("POST", f"/contacts/{contact_id}/{action}")


@mcp.tool()
async def delete_contact(contact_id: int) -> Any:
    """Permanently delete a contact and everything attached to it. Prefer
    archive_contact unless deletion is explicitly wanted."""
    return await _call("DELETE", f"/contacts/{contact_id}")


@mcp.tool()
async def list_circles() -> Any:
    """List the circle names currently in use (e.g. Family, Friends, Work)."""
    return await _call("GET", "/contacts/circles")


@mcp.tool()
async def upcoming_birthdays() -> Any:
    """Upcoming birthdays across contacts and their relationships."""
    return await _call("GET", "/contacts/birthdays")


# ---------------------------------------------------------------------------
# Notes
# ---------------------------------------------------------------------------

@mcp.tool()
async def list_notes(
    contact_id: int | None = None,
    search: str = "",
    from_date: str = "",
    to_date: str = "",
    page: int = 1,
    limit: int = 25,
) -> Any:
    """List notes for a contact, or unassigned (journal) notes when
    `contact_id` is omitted. Dates are YYYY-MM-DD."""
    path = f"/contacts/{contact_id}/notes" if contact_id else "/notes"
    return await _call("GET", path, params=_params(
        search=search, fromDate=from_date, toDate=to_date, page=page, limit=limit,
    ))


@mcp.tool()
async def add_note(content: str, date: str, contact_id: int | None = None) -> Any:
    """Add a note. `date` is RFC 3339 (e.g. 2026-09-20T12:00:00Z). Omit
    `contact_id` for an unassigned journal note."""
    if contact_id:
        return await _call("POST", f"/contacts/{contact_id}/notes",
                           json={"content": content, "date": date, "contact_id": contact_id})
    return await _call("POST", "/notes", json={"content": content, "date": date})


@mcp.tool()
async def update_note(note_id: int, content: str, date: str, contact_id: int | None = None) -> Any:
    """Replace a note's content/date (and optionally reassign its contact)."""
    return await _call("PUT", f"/notes/{note_id}",
                       json=_params(content=content, date=date, contact_id=contact_id))


@mcp.tool()
async def delete_note(note_id: int) -> Any:
    """Delete a note."""
    return await _call("DELETE", f"/notes/{note_id}")


# ---------------------------------------------------------------------------
# Activities
# ---------------------------------------------------------------------------

@mcp.tool()
async def list_activities(
    contact_id: int | None = None,
    search: str = "",
    from_date: str = "",
    to_date: str = "",
    page: int = 1,
    limit: int = 25,
) -> Any:
    """List activities (dinners, calls, meetings) for a contact or across all
    contacts. Dates are YYYY-MM-DD."""
    path = f"/contacts/{contact_id}/activities" if contact_id else "/activities"
    return await _call("GET", path, params=_params(
        search=search, fromDate=from_date, toDate=to_date, page=page, limit=limit,
        include="contacts",
    ))


@mcp.tool()
async def add_activity(
    title: str,
    date: str,
    contact_ids: list[int],
    description: str = "",
    location: str = "",
) -> Any:
    """Log an activity involving one or more contacts. `date` is RFC 3339."""
    return await _call("POST", "/activities", json=_params(
        title=title, date=date, contact_ids=contact_ids, description=description, location=location,
    ))


@mcp.tool()
async def update_activity(
    activity_id: int,
    title: str,
    date: str,
    contact_ids: list[int],
    description: str = "",
    location: str = "",
) -> Any:
    """Replace an activity (full update)."""
    return await _call("PUT", f"/activities/{activity_id}", json=_params(
        title=title, date=date, contact_ids=contact_ids, description=description, location=location,
    ))


@mcp.tool()
async def delete_activity(activity_id: int) -> Any:
    """Delete an activity."""
    return await _call("DELETE", f"/activities/{activity_id}")


# ---------------------------------------------------------------------------
# Reminders
# ---------------------------------------------------------------------------

@mcp.tool()
async def list_reminders(contact_id: int | None = None, upcoming_only: bool = False) -> Any:
    """List reminders for a contact, all reminders, or (upcoming_only) the
    dashboard's due/upcoming set."""
    if contact_id:
        return await _call("GET", f"/contacts/{contact_id}/reminders")
    return await _call("GET", "/reminders/upcoming" if upcoming_only else "/reminders")


@mcp.tool()
async def add_reminder(
    contact_id: int,
    message: str,
    remind_at: str,
    recurrence: str = "once",
    by_mail: bool = False,
    reoccur_from_completion: bool = True,
) -> Any:
    """Create a reminder for a contact. `remind_at` is RFC 3339. `recurrence`
    is one of once, weekly, monthly, quarterly, six-months, yearly.
    `reoccur_from_completion=False` reschedules from the original date
    (anniversary-style) instead of from when you complete it."""
    return await _call("POST", f"/contacts/{contact_id}/reminders", json={
        "contact_id": contact_id, "message": message, "remind_at": remind_at,
        "recurrence": recurrence, "by_mail": by_mail,
        "reoccur_from_completion": reoccur_from_completion,
    })


@mcp.tool()
async def complete_reminder(reminder_id: int, skip: bool = False) -> Any:
    """Complete a due reminder (adds a timeline entry and schedules the next
    occurrence). `skip=True` schedules the next one without a timeline entry."""
    return await _call("POST", f"/reminders/{reminder_id}/complete",
                       params=_params(skip="true" if skip else None))


@mcp.tool()
async def delete_reminder(reminder_id: int) -> Any:
    """Delete a reminder."""
    return await _call("DELETE", f"/reminders/{reminder_id}")


# ---------------------------------------------------------------------------
# Relationships
# ---------------------------------------------------------------------------

@mcp.tool()
async def list_relationships(contact_id: int) -> Any:
    """Outgoing and incoming relationships for a contact."""
    outgoing = await _call("GET", f"/contacts/{contact_id}/relationships")
    incoming = await _call("GET", f"/contacts/{contact_id}/incoming-relationships")
    return {"outgoing": outgoing, "incoming": incoming}


@mcp.tool()
async def add_relationship(
    contact_id: int,
    name: str,
    type: str,
    related_contact_id: int | None = None,
    gender: str = "",
    birthday: str = "",
) -> Any:
    """Add a relationship on `contact_id` (e.g. type "Sister", name "Eva").
    Pass `related_contact_id` to link an existing contact; otherwise the
    person is stored inline."""
    return await _call("POST", f"/contacts/{contact_id}/relationships", json=_params(
        name=name, type=type, related_contact_id=related_contact_id, gender=gender, birthday=birthday,
    ))


@mcp.tool()
async def delete_relationship(contact_id: int, relationship_id: int) -> Any:
    """Delete a relationship."""
    return await _call("DELETE", f"/contacts/{contact_id}/relationships/{relationship_id}")


# ---------------------------------------------------------------------------
# Diagnostics
# ---------------------------------------------------------------------------

@mcp.tool()
async def whoami() -> Any:
    """Return the Meerkat user the API token belongs to. Confirms auth."""
    return await _call("GET", "/users/me")


# ---------------------------------------------------------------------------
# HTTP app: bearer auth + health probe wrapped around the MCP endpoint (/mcp)
# ---------------------------------------------------------------------------

class BearerAuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.url.path == "/healthz":
            return await call_next(request)
        if MCP_TOKEN:
            if request.headers.get("authorization", "") != f"Bearer {MCP_TOKEN}":
                return JSONResponse({"error": "unauthorized"}, status_code=401)
        return await call_next(request)


async def _healthz(_request: Request) -> PlainTextResponse:
    return PlainTextResponse("ok")


app = mcp.streamable_http_app()
app.add_middleware(BearerAuthMiddleware)
app.router.routes.append(Route("/healthz", _healthz, methods=["GET"]))


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=PORT)
