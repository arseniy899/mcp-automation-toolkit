"""What all servers have in common: definition, audit log and HTTP app."""

import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from fastmcp import FastMCP
from fastmcp.server.auth import AuthProvider, require_scopes
from fastmcp.server.dependencies import get_access_token
from fastmcp.server.middleware import Middleware, MiddlewareContext
from starlette.requests import Request
from starlette.responses import JSONResponse

from .auth import OAuthSettings, build_auth

audit = logging.getLogger("mcp_toolkit.audit")


@dataclass(frozen=True)
class ServerSpec:
    slug: str  # URL segment: https://host/<slug>/mcp
    title: str
    scopes: list[str]
    build: Callable[[AuthProvider | None], FastMCP]

    @property
    def mcp_path(self) -> str:
        return f"/{self.slug}/mcp"


class AuditMiddleware(Middleware):
    """One JSON log line per tool call: who, which tool, outcome. Arguments are never logged."""

    async def on_call_tool(self, context: MiddlewareContext[Any], call_next: Any) -> Any:
        start = time.monotonic()
        outcome = "error"
        try:
            result = await call_next(context)
            outcome = "ok"
            return result
        finally:
            token = get_access_token()
            audit.info(
                json.dumps(
                    {
                        "event": "tool_call",
                        "server": context.fastmcp_context.fastmcp.name if context.fastmcp_context else None,
                        "tool": context.message.name,
                        "user": token.claims.get("sub") if token else "local",
                        "client": token.client_id if token else "stdio",
                        "outcome": outcome,
                        "ms": round((time.monotonic() - start) * 1000),
                    }
                )
            )


def scope_check(auth: AuthProvider | None) -> Callable[[str], Any]:
    """Per-tool scope checks. Local stdio use has no tokens, so there is nothing to check there."""
    return require_scopes if auth else lambda _scope: None


def new_server(name: str, instructions: str, auth: AuthProvider | None) -> FastMCP:
    server = FastMCP(
        name,
        instructions=instructions,
        auth=auth,
        middleware=[AuditMiddleware()],
        # Expected problems are raised as ToolError and shown. Anything else stays in the log.
        mask_error_details=True,
    )

    @server.custom_route("/health", methods=["GET"])
    async def health(_: Request) -> JSONResponse:
        return JSONResponse({"status": "ok", "server": name})

    return server


def build_http_app(spec: ServerSpec, settings: OAuthSettings) -> Any:
    """ASGI app with OAuth. There is deliberately no way to build it without OAuth."""
    auth = build_auth(settings, mcp_path=spec.mcp_path, scopes=spec.scopes, name=spec.title)
    return spec.build(auth).http_app(
        path=spec.mcp_path,
        stateless_http=True,  # no session affinity: restarts and replicas are safe
        host_origin_protection=True,
        allowed_hosts=[settings.host],
        max_request_body_size=1024 * 1024,
    )
