"""The HTTP transport, end to end in one process: discovery, token checks and scopes."""

import contextlib
import json
import logging

import httpx2
import pytest
from fastmcp.server.auth.providers.jwt import JWTVerifier, RSAKeyPair

from mcp_toolkit import runtime
from mcp_toolkit.auth import ConfigError, OAuthSettings, build_auth
from mcp_toolkit.cli import main
from mcp_toolkit.registry import SERVERS

BASE = "https://mcp.example.com"
ISSUER = f"{BASE}/auth/realms/mcp"
KEYS = RSAKeyPair.generate()
SETTINGS = OAuthSettings(public_base_url=BASE, issuer=ISSUER, jwks_uri="http://keycloak:8080/certs")


def token(audience=f"{BASE}/crm/mcp", scopes=("crm:read", "crm:write"), issuer=ISSUER, keys=KEYS, **kwargs):
    return keys.create_token(
        subject="user-1", issuer=issuer, audience=audience, scopes=list(scopes), **kwargs
    )


@pytest.fixture(autouse=True)
def local_key(monkeypatch):
    async def key(self, _token):
        return KEYS.public_key

    monkeypatch.setattr(JWTVerifier, "_get_verification_key", key)


@contextlib.asynccontextmanager
async def running(slug="crm"):
    app = runtime.build_http_app(SERVERS[slug], SETTINGS)
    async with app.router.lifespan_context(app):
        async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url=BASE) as http:
            yield http


async def rpc(http, method, params=None, bearer=None, path="/crm/mcp", **headers):
    headers |= {"accept": "application/json, text/event-stream"}
    if bearer:
        headers["authorization"] = f"Bearer {bearer}"
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    return await http.post(path, json=body, headers=headers)


def result(response):
    assert response.status_code == 200, response.text
    text = response.text
    if response.headers["content-type"].startswith("text/event-stream"):
        text = next(line[6:] for line in text.splitlines() if line.startswith("data: {"))
    return json.loads(text)


async def tool_names(http, bearer):
    return {tool["name"] for tool in result(await rpc(http, "tools/list", bearer=bearer))["result"]["tools"]}


@pytest.mark.parametrize("slug", sorted(SERVERS))
async def test_every_server_challenges_and_publishes_its_metadata(slug):
    spec = SERVERS[slug]
    async with running(slug) as http:
        response = await rpc(http, "tools/list", path=f"/{slug}/mcp")
        assert response.status_code == 401
        challenge = response.headers["www-authenticate"]
        metadata_url = f"{BASE}/.well-known/oauth-protected-resource/{slug}/mcp"
        assert f'resource_metadata="{metadata_url}"' in challenge
        assert " ".join(spec.scopes) in challenge

        metadata = (await http.get(metadata_url)).json()
        assert metadata["resource"] == f"{BASE}/{slug}/mcp"
        assert metadata["authorization_servers"] == [ISSUER]
        assert metadata["scopes_supported"] == spec.scopes
        assert (await http.get("/health")).json()["status"] == "ok"


async def test_every_tool_of_every_server_needs_a_scope_of_that_server():
    for slug, spec in SERVERS.items():
        auth = build_auth(SETTINGS, mcp_path=spec.mcp_path, scopes=spec.scopes, name=spec.title)
        tools = [*spec.build(auth).local_provider._components.values()]
        assert tools
        for tool in tools:
            checks = tool.auth if isinstance(tool.auth, list) else [tool.auth]
            assert checks != [None], f"{slug}.{tool.name} has no scope"
            assert set().union(*(check.required_scopes for check in checks)) <= set(spec.scopes)


@pytest.mark.parametrize(
    "bad",
    [
        pytest.param("not-a-token", id="garbage"),
        pytest.param(token(audience=f"{BASE}/desk/mcp"), id="token for another server"),
        pytest.param(token(audience=None), id="no audience"),
        pytest.param(token(issuer="https://evil.example.com"), id="wrong issuer"),
        pytest.param(token(expires_in_seconds=-10), id="expired"),
        pytest.param(token(keys=RSAKeyPair.generate()), id="wrong signature"),
    ],
)
async def test_bad_tokens_are_refused(bad):
    async with running() as http:
        assert (await rpc(http, "tools/list", bearer=bad)).status_code == 401


async def test_token_without_the_basic_scope_is_forbidden():
    async with running() as http:
        response = await rpc(http, "tools/list", bearer=token(scopes=["openid"]))
        assert response.status_code == 403
        assert "insufficient_scope" in response.headers["www-authenticate"]


async def test_read_token_neither_sees_nor_calls_write_tools():
    add = {"name": "add_contact", "arguments": {"name": "Eve", "email": "eve@example.com"}}
    async with running() as http:
        reader, writer = token(scopes=["crm:read"]), token()
        assert await tool_names(http, reader) == {"search_contacts", "count_contacts"}
        assert "add_contact" in await tool_names(http, writer)

        refused = await rpc(http, "tools/call", add, bearer=reader)
        assert (
            refused.status_code == 403 or "error" in result(refused) or result(refused)["result"]["isError"]
        )
        count = await rpc(http, "tools/call", {"name": "count_contacts", "arguments": {}}, bearer=reader)
        assert result(count)["result"]["content"][0]["text"] == "2"

        added = result(await rpc(http, "tools/call", add, bearer=writer))
        assert not added["result"].get("isError")


async def test_audit_log_names_the_user_but_not_the_arguments(caplog):
    caplog.set_level(logging.INFO, "mcp_toolkit.audit")
    async with running() as http:
        call = {"name": "search_contacts", "arguments": {"query": "secret-query"}}
        result(await rpc(http, "tools/call", call, bearer=token()))
    entry = json.loads(caplog.records[-1].message)
    assert (entry["user"], entry["tool"], entry["outcome"]) == ("user-1", "search_contacts", "ok")
    assert "secret-query" not in caplog.text


async def test_unknown_host_and_foreign_origin_are_refused():
    async with running() as http:
        assert (await rpc(http, "tools/list", bearer=token(), host="evil.example.com")).status_code == 421
        foreign = await rpc(http, "tools/list", bearer=token(), origin="https://evil.example.com")
        assert foreign.status_code == 403


def test_http_does_not_start_without_oauth_settings(monkeypatch):
    with pytest.raises(SystemExit, match="PUBLIC_BASE_URL is not set"):
        main(["crm", "--transport", "http"])
    monkeypatch.setenv("PUBLIC_BASE_URL", "http://mcp.example.com")
    monkeypatch.setenv("OAUTH_ISSUER", ISSUER)
    monkeypatch.setenv("OAUTH_JWKS_URI", "http://keycloak:8080/certs")
    with pytest.raises(ConfigError, match="must use https"):
        OAuthSettings.from_env()
