import logging
import os
from pathlib import Path
from typing import Annotated, Any

from fastmcp import FastMCP
from fastmcp.server.auth import AuthProvider
from fastmcp.server.dependencies import get_access_token
from pydantic import Field

from ..runtime import ServerSpec, new_server, scope_check
from ..storage import append_line, data_dir
from .core import Outbox, Status

READ, WRITE, SEND = "outbox:read", "outbox:write", "outbox:send"

DraftId = Annotated[str, Field(max_length=40)]
log = logging.getLogger("mcp_toolkit.outbox")


def show_code(draft_id: str, code: str) -> None:
    """Goes to the server log, for the human. It is never part of a tool result."""
    log.warning("[email-outbox] approval code for %s: %s", draft_id, code)
    if path := os.environ.get("OUTBOX_CODES_FILE"):
        append_line(Path(path), f"{draft_id}\t{code}")


def make_outbox() -> Outbox:
    return Outbox(
        folder=data_dir("OUTBOX_DIR", "email_outbox", []),
        allowed_domains=os.environ.get("EMAIL_ALLOWED_DOMAINS", "").split(","),
        sender=os.environ.get("EMAIL_FROM") or "Outbox <onboarding@resend.dev>",
        on_approval_code=show_code,
        max_per_hour=int(os.environ.get("EMAIL_MAX_PER_HOUR") or 10),
        live=os.environ.get("EMAIL_SEND_LIVE") == "1",
        api_key=os.environ.get("RESEND_API_KEY"),
    )


def build(auth: AuthProvider | None = None, outbox: Outbox | None = None) -> FastMCP:
    box = outbox or make_outbox()
    server = new_server("email-outbox", "Draft emails. A human releases each one with a one-time code.", auth)
    needs = scope_check(auth)

    @server.tool(annotations={"destructiveHint": False}, auth=needs(WRITE))
    async def create_draft(
        to: Annotated[list[str], Field(min_length=1, max_length=5)],
        subject: Annotated[str, Field(max_length=200)],
        body: Annotated[str, Field(max_length=20_000)],
    ) -> str:
        """Write an email draft. Nothing is sent until a human reviews it and gives you the approval code."""
        token = get_access_token()
        draft = await box.create(to, subject, body, token.claims.get("sub", "unknown") if token else "local")
        return (
            f"Draft {draft['id']} saved. Ask the human to review it and to give you the approval code "
            "from the server log."
        )

    @server.tool(annotations={"readOnlyHint": True}, auth=needs(READ))
    async def list_drafts(status: Status | None = None) -> list[dict[str, Any]]:
        """List drafts, without their text, optionally by status."""
        return [{k: d[k] for k in ("id", "status", "to", "subject")} for d in await box.list_drafts(status)]

    @server.tool(annotations={"readOnlyHint": True}, auth=needs(READ))
    async def get_draft(draft_id: DraftId) -> dict[str, Any]:
        """Show one draft in full so the human can review it."""
        return await box.get(draft_id)

    mode = "The email is really sent." if box.live else "Dry-run mode: nothing leaves the machine."

    @server.tool(
        description=f"Send an approved draft, with the approval code the human gave you. {mode}",
        annotations={"destructiveHint": True, "openWorldHint": True},
        auth=needs(SEND),
    )
    async def send_draft(draft_id: DraftId, approval_code: Annotated[str, Field(max_length=20)]) -> str:
        draft = await box.send(draft_id, approval_code)
        if draft["dryRun"]:
            return f"Dry run: {draft['id']} marked as sent, no email left the machine."
        return f"Sent {draft['id']}."

    @server.tool(annotations={"destructiveHint": True}, auth=needs(WRITE))
    async def reject_draft(draft_id: DraftId) -> str:
        """Discard a draft the human does not want to send."""
        await box.reject(draft_id)
        return f"Draft {draft_id} rejected."

    return server


SPEC = ServerSpec(slug="outbox", title="Email outbox", scopes=[READ, WRITE, SEND], build=build)
