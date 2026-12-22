import json
import os
from pathlib import Path
from typing import Annotated, Any

import httpx2
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.auth import AuthProvider
from pydantic import Field

from ..runtime import ServerSpec, new_server, scope_check
from ..storage import append_line, data_dir, iso, read_json, utc_now, write_json_atomic
from . import core

READ, WRITE = "triage:read", "triage:write"

TicketId = Annotated[str, Field(max_length=40)]
Tag = Annotated[str, Field(pattern=r"^[a-z0-9_-]{1,30}$")]


class TicketStore:
    """Tickets in one JSON file. Load, change and save happen without an await in between, so
    concurrent calls cannot overwrite each other. Run one replica per data folder."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> list[core.Ticket]:
        return read_json(self.path)

    def save(self, tickets: list[core.Ticket]) -> None:
        write_json_atomic(self.path, tickets)

    @staticmethod
    def find(tickets: list[core.Ticket], ticket_id: str) -> core.Ticket:
        for ticket in tickets:
            if ticket["id"].lower() == ticket_id.strip().lower():
                return ticket
        raise ToolError("Ticket not found.")


def build(auth: AuthProvider | None = None, transport: httpx2.AsyncBaseTransport | None = None) -> FastMCP:
    folder = data_dir("TRIAGE_DATA_DIR", "ticket_triage", ["tickets.json"])
    store = TicketStore(folder / "tickets.json")
    escalations = Path(os.environ.get("TRIAGE_ESCALATIONS_FILE") or folder / "escalations.jsonl")
    server = new_server(
        "ticket-triage", "Triage a helpdesk queue. This server cannot message customers.", auth
    )
    needs = scope_check(auth)

    @server.tool(annotations={"readOnlyHint": True}, auth=needs(READ))
    async def list_tickets(
        status: core.Status | None = None, limit: Annotated[int, Field(ge=1, le=100)] = 20
    ) -> list[dict[str, Any]]:
        """List tickets, newest first, optionally filtered by status."""
        tickets = [t for t in store.load() if status is None or t["status"] == status]
        tickets.sort(key=lambda t: t["createdAt"], reverse=True)
        keys = ("id", "subject", "status", "priority", "requester", "tags", "createdAt")
        return [{**{k: t[k] for k in keys}, "messages": len(t["messages"])} for t in tickets[:limit]]

    @server.tool(annotations={"readOnlyHint": True}, auth=needs(READ))
    async def get_ticket(ticket_id: TicketId) -> dict[str, Any]:
        """Full ticket with messages and internal notes."""
        return store.find(store.load(), ticket_id)

    @server.tool(annotations={"readOnlyHint": True}, auth=needs(READ))
    async def analyze_ticket(ticket_id: TicketId) -> dict[str, Any]:
        """Classify a ticket, score customer effort (0-100, with reasons) and suggest a priority."""
        ticket = store.find(store.load(), ticket_id)
        category, effort = core.classify(ticket), core.score_effort(ticket)
        return {
            "id": ticket["id"],
            "category": category,
            "effort": effort,
            "suggestedPriority": core.suggest_priority(category, effort["level"]),
            "currentPriority": ticket["priority"],
        }

    @server.tool(annotations={"destructiveHint": False, "idempotentHint": True}, auth=needs(WRITE))
    async def set_priority(ticket_id: TicketId, priority: core.Priority) -> str:
        """Change a ticket's priority."""
        tickets = store.load()
        ticket = store.find(tickets, ticket_id)
        ticket["priority"] = priority
        store.save(tickets)
        return f"{ticket['id']} priority set to {priority}"

    @server.tool(annotations={"destructiveHint": False, "idempotentHint": True}, auth=needs(WRITE))
    async def add_tags(
        ticket_id: TicketId, tags: Annotated[list[Tag], Field(min_length=1, max_length=10)]
    ) -> str:
        """Add tags, for example a category name such as billing."""
        tickets = store.load()
        ticket = store.find(tickets, ticket_id)
        ticket["tags"] = list(dict.fromkeys([*ticket["tags"], *tags]))
        store.save(tickets)
        return f"{ticket['id']} tags: {', '.join(ticket['tags'])}"

    @server.tool(annotations={"destructiveHint": False}, auth=needs(WRITE))
    async def add_internal_note(
        ticket_id: TicketId, note: Annotated[str, Field(min_length=1, max_length=1000)]
    ) -> str:
        """Add a note visible to staff only."""
        tickets = store.load()
        ticket = store.find(tickets, ticket_id)
        ticket["internalNotes"].append(f"{iso(utc_now())} {core.sanitize_note(note)}")
        store.save(tickets)
        return "Note added."

    @server.tool(annotations={"destructiveHint": False, "openWorldHint": True}, auth=needs(WRITE))
    async def escalate(
        ticket_id: TicketId, reason: Annotated[str, Field(min_length=3, max_length=300)]
    ) -> str:
        """Set a ticket to urgent, log the escalation, and post to Slack if a webhook is configured."""
        tickets = store.load()
        ticket = store.find(tickets, ticket_id)
        effort = core.score_effort(ticket)
        ticket["priority"] = "urgent"
        store.save(tickets)
        entry = {
            "id": ticket["id"],
            "reason": core.sanitize_note(reason),
            "effort": effort,
            "at": iso(utc_now()),
        }
        append_line(escalations, json.dumps(entry, ensure_ascii=False))

        slack = "Slack is not configured (logged only)."
        if webhook := os.environ.get("SLACK_WEBHOOK_URL"):
            try:
                async with httpx2.AsyncClient(transport=transport, timeout=10) as client:
                    response = await client.post(webhook, json=core.slack_payload(ticket, reason, effort))
                ok, why = response.is_success, str(response.status_code)
            except httpx2.HTTPError as error:
                ok, why = False, type(error).__name__
            slack = "Posted to Slack." if ok else f"The Slack post failed ({why}); the escalation is logged."
        return f"{ticket['id']} escalated to urgent. {slack}"

    return server


SPEC = ServerSpec(slug="triage", title="Ticket triage", scopes=[READ, WRITE], build=build)
