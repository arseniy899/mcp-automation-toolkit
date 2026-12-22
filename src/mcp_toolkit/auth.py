"""OAuth for the HTTP transport.

Every server is an OAuth 2.1 resource server. It never sees a password and never issues a token:
an authorization server (Keycloak in the Docker setup, or any OIDC provider) does that. A server

- publishes protected resource metadata (RFC 9728), so MCP clients find the authorization server;
- accepts only signed, unexpired JWTs from the configured issuer;
- accepts only tokens whose audience is this server's own URL, so a token for one server
  cannot be replayed against another;
- checks a read, write or similar scope on each tool.
"""

import os
from dataclasses import dataclass
from urllib.parse import urlsplit

from fastmcp.server.auth import RemoteAuthProvider
from fastmcp.server.auth.providers.jwt import JWTVerifier
from pydantic import AnyHttpUrl


class ConfigError(RuntimeError):
    """The environment is missing something the server needs to start safely."""


@dataclass(frozen=True)
class OAuthSettings:
    public_base_url: str
    issuer: str
    jwks_uri: str
    audience: str | None = None  # default: the server's own public URL
    algorithm: str = "RS256"

    @classmethod
    def from_env(cls) -> "OAuthSettings":
        def need(name: str) -> str:
            value = os.environ.get(name, "").strip()
            if not value:
                raise ConfigError(f"{name} is not set. The HTTP transport needs it for OAuth.")
            return value

        settings = cls(
            public_base_url=need("PUBLIC_BASE_URL").rstrip("/"),
            issuer=need("OAUTH_ISSUER"),
            jwks_uri=need("OAUTH_JWKS_URI"),
            audience=os.environ.get("OAUTH_AUDIENCE") or None,
            algorithm=os.environ.get("OAUTH_ALGORITHM") or "RS256",
        )
        for name, url in (("PUBLIC_BASE_URL", settings.public_base_url), ("OAUTH_ISSUER", settings.issuer)):
            parts = urlsplit(url)
            if parts.scheme != "https" and parts.hostname not in ("localhost", "127.0.0.1"):
                raise ConfigError(f"{name} must use https.")
        return settings

    @property
    def host(self) -> str:
        return urlsplit(self.public_base_url).netloc

    def resource_url(self, mcp_path: str) -> str:
        return f"{self.public_base_url}{mcp_path}"


def build_auth(settings: OAuthSettings, *, mcp_path: str, scopes: list[str], name: str) -> RemoteAuthProvider:
    """Auth provider for one server. The first scope is the minimum needed to connect at all."""
    return RemoteAuthProvider(
        token_verifier=JWTVerifier(
            jwks_uri=settings.jwks_uri,
            issuer=settings.issuer,
            audience=settings.audience or settings.resource_url(mcp_path),
            algorithm=settings.algorithm,
        ),
        # On the provider, not the verifier: a valid token without it gets 403 insufficient_scope.
        required_scopes=scopes[:1],
        authorization_servers=[AnyHttpUrl(settings.issuer)],
        base_url=settings.public_base_url,
        scopes_supported=scopes,
        # Ask for every scope at sign-in. The authorization server grants only those the user's
        # roles allow, so people without a write role simply do not get the write tools.
        challenge_scopes=scopes,
        resource_name=name,
    )
