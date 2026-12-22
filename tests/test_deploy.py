"""The deployment files must know every server and scope. This catches a forgotten one."""

import json
from pathlib import Path

import pytest

from mcp_toolkit.registry import SERVERS

ROOT = Path(__file__).parent.parent
REALM = json.loads((ROOT / "deploy/keycloak/realm.json").read_text())


@pytest.mark.parametrize("slug", sorted(SERVERS))
def test_keycloak_ties_each_scope_to_its_server_and_role(slug):
    client_scopes = {scope["name"]: scope for scope in REALM["clientScopes"]}
    needed_roles = {entry["clientScope"]: entry["roles"] for entry in REALM["scopeMappings"]}
    roles = {role["name"]: role for role in REALM["roles"]["realm"]}
    for scope in SERVERS[slug].scopes:
        audiences = [
            mapper["config"].get("included.custom.audience")
            for mapper in client_scopes[scope]["protocolMappers"]
        ]
        role = scope.replace(":", "-")
        assert audiences == ["${PUBLIC_BASE_URL}" + SERVERS[slug].mcp_path]
        assert needed_roles[scope] == [role]
        assert role in roles["toolkit-admin"]["composites"]["realm"]
        assert scope in REALM["defaultOptionalClientScopes"]


@pytest.mark.parametrize("slug", sorted(SERVERS))
def test_nginx_and_compose_include_each_server(slug):
    locations = [
        line for line in (ROOT / "deploy/nginx/nginx.conf").read_text().splitlines() if "<mcp_server>" in line
    ]
    assert len(locations) == 2
    assert all(slug in line for line in locations)
    assert f"command: [{slug}, --transport, http" in (ROOT / "compose.yaml").read_text()


def test_backup_and_restore_cover_every_server_with_stored_data():
    stored = [slug for slug in SERVERS if slug != "android"]  # android keeps nothing
    for script in ("backup.sh", "restore.sh"):
        text = (ROOT / "deploy" / script).read_text()
        assert f"for server in {' '.join(stored)}; do" in text
