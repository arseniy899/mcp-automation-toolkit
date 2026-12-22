import os
from pathlib import Path
from typing import Annotated, Any

from fastmcp import FastMCP
from fastmcp.server.auth import AuthProvider
from pydantic import Field

from ..runtime import ServerSpec, new_server, scope_check
from ..storage import data_dir, read_json
from . import core

READ, WRITE = "desk:read", "desk:write"

CaseId = Annotated[str, Field(max_length=50)]
Email = Annotated[str, Field(max_length=200, pattern=r"^[^\s@]+@[^\s@]+$")]


def build(auth: AuthProvider | None = None) -> FastMCP:
    folder = data_dir("DESK_DATA_DIR", "support_desk", ["faq.json", "cases.json"])
    tickets = Path(os.environ.get("DESK_TICKETS_FILE") or folder / "tickets.jsonl")
    server = new_server("support-desk", "First-line support. Hand over to a human rather than guess.", auth)
    needs = scope_check(auth)

    def find_case(case_id: str, email: str) -> dict[str, Any] | None:
        return core.lookup_case(read_json(folder / "cases.json"), case_id, email)

    @server.tool(annotations={"readOnlyHint": True}, auth=needs(READ))
    async def search_faq(query: Annotated[str, Field(min_length=2, max_length=300)]) -> str:
        """Find answers to common questions. Use this first. If nothing fits, offer a human handoff."""
        hits = core.search_faq(read_json(folder / "faq.json"), query)
        if not hits:
            return "No FAQ entry matches. Offer a human handoff."
        return "\n\n".join(f"Q: {hit['question']}\nA: {hit['answer']}" for hit in hits)

    @server.tool(annotations={"readOnlyHint": True}, auth=needs(READ))
    async def get_case_status(case_id: CaseId, email: Email) -> dict[str, Any]:
        """Look up a customer's case. The customer must give both the case ID and the email on the case."""
        case = find_case(case_id, email)
        if case is None:
            return {"found": False, "message": core.NOT_FOUND}
        return {
            "found": True,
            **{key: case.get(key) for key in ("id", "title", "status", "updatedAt", "note")},
        }

    @server.tool(annotations={"destructiveHint": False}, auth=needs(WRITE))
    async def request_document(case_id: CaseId, email: Email, document_type: core.DocumentType) -> str:
        """Create a document request for staff to fulfil. Requires the case ID and matching email."""
        case = find_case(case_id, email)
        if case is None:
            return core.NOT_FOUND
        ticket_id = core.append_ticket(tickets, "document_request", case["id"], document_type)
        return (
            f"Request {ticket_id} created for {document_type.replace('_', ' ')} on case {case['id']}. "
            "Staff will send it to the email on file."
        )

    @server.tool(annotations={"destructiveHint": False}, auth=needs(WRITE))
    async def handoff_to_human(
        reason: Annotated[str, Field(min_length=3, max_length=500)], case_id: CaseId = "none"
    ) -> str:
        """Escalate to a human when the customer asks, is upset, or the FAQ and case data do not cover it."""
        ticket_id = core.append_ticket(tickets, "handoff", case_id, reason)
        return f"Handoff {ticket_id} created. A human agent will follow up."

    return server


SPEC = ServerSpec(slug="desk", title="Support desk", scopes=[READ, WRITE], build=build)
