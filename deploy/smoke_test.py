"""Test a running deployment from outside, the way an MCP client uses it.

For every server: discover the authorization server, register a client, sign in with PKCE, give
consent, list the tools and call a read-only one. Then check that a token for one server is refused
by the others, and that tokens can be refreshed. Nothing is changed on the servers.

    uv sync
    SMOKE_PASSWORD=... SSL_CERT_FILE=deploy/certs/fullchain.pem \
        uv run --no-sync deploy/smoke_test.py https://localhost <username> [server ...]
"""

import asyncio
import os
import sys
from html.parser import HTMLParser
from urllib.parse import parse_qs, urljoin, urlsplit

import httpx2
from fastmcp import Client
from fastmcp.client.auth import OAuth
from mcp.client.auth import AuthorizationCodeResult

READ_ONLY_CALL = {
    "crm": ("count_contacts", {}),
    "desk": ("search_faq", {"query": "invoice copy"}),
    "triage": ("list_tickets", {}),
    "outbox": ("list_drafts", {}),
    "android": ("list_devices", {}),
}


class Form(HTMLParser):
    """The first form on a Keycloak page: where it posts to, and its hidden fields."""

    def __init__(self, page: str) -> None:
        super().__init__()
        self.action = ""
        self.fields: dict[str, str] = {}
        self.feed(page)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "form" and not self.action:
            self.action = values.get("action") or ""
        elif tag == "input" and values.get("type") == "hidden" and values.get("name"):
            self.fields[str(values["name"])] = values.get("value") or ""


class ScriptedSignIn(OAuth):
    """The normal MCP client sign-in, except that this script fills in the pages, not a person."""

    def __init__(self, username: str, password: str) -> None:
        super().__init__(client_name="Smoke test")
        self.credentials = {"username": username, "password": password}
        self.answer = ""

    async def redirect_handler(self, authorization_url: str) -> None:
        async with httpx2.AsyncClient(timeout=30) as browser:
            response = await browser.get(authorization_url)
            for _ in range(6):
                if response.is_redirect:
                    target = urljoin(str(response.url), response.headers["location"])
                    if urlsplit(target).path == "/callback":
                        self.answer = target
                        return
                    response = await browser.get(target)
                    continue
                form = Form(response.text)
                if not form.action:
                    break
                consent = "oauth-grant" in response.text or "/consent" in form.action
                extra = {"accept": "Yes"} if consent else self.credentials
                response = await browser.post(
                    urljoin(str(response.url), form.action), data=form.fields | extra
                )
        sys.exit(
            f"Sign-in failed (last page: HTTP {response.status_code}). Check the user name and password."
        )

    async def callback_handler(self) -> AuthorizationCodeResult:
        query = {key: values[0] for key, values in parse_qs(urlsplit(self.answer).query).items()}
        if "code" not in query:
            sys.exit(f"Sign-in was refused: {query}")
        return AuthorizationCodeResult(code=query["code"], state=query.get("state"), iss=query.get("iss"))


async def main() -> None:
    if len(sys.argv) < 3 or "SMOKE_PASSWORD" not in os.environ:
        sys.exit(__doc__)
    base, username = sys.argv[1].rstrip("/"), sys.argv[2]
    servers = sys.argv[3:] or ["crm", "desk", "triage", "outbox"]
    tokens: dict[str, str] = {}

    for server in servers:
        auth = ScriptedSignIn(username, os.environ["SMOKE_PASSWORD"])
        async with Client(f"{base}/{server}/mcp", auth=auth) as client:
            tools = [tool.name for tool in await client.list_tools()]
            name, arguments = READ_ONLY_CALL[server]
            await client.call_tool(name, arguments)
            first = auth.context.current_tokens
            assert first and first.refresh_token, "no refresh token"
            print(f"ok   {server}: signed in, {name} works, tools: {', '.join(tools)}")

            auth.context.token_expiry_time = 1  # pretend it expired; the next call must refresh it
            await client.call_tool(name, arguments)
            second = auth.context.current_tokens
            assert second and second.access_token != first.access_token, "token was not refreshed"
            print(f"ok   {server}: token refreshed")
            tokens[server] = second.access_token

    async with httpx2.AsyncClient(timeout=30) as http:
        for owner, token in tokens.items():
            for server in servers:
                response = await http.post(
                    f"{base}/{server}/mcp",
                    headers={
                        "authorization": f"Bearer {token}",
                        "accept": "application/json, text/event-stream",
                    },
                    json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
                )
                expected = 200 if server == owner else 401
                assert response.status_code == expected, f"{owner} token on {server}: {response.status_code}"
    print("ok   every token works on its own server only")


if __name__ == "__main__":
    asyncio.run(main())
