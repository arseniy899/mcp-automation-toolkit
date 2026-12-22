import asyncio
import json
from pathlib import Path

import httpx2
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastmcp import Client
from fastmcp.exceptions import ToolError

from mcp_toolkit.auth import ConfigError
from mcp_toolkit.sheets_crm.core import (
    Crm,
    CsvStore,
    SheetsStore,
    rows_to_contacts,
    sanitize_cell,
    search_contacts,
)
from mcp_toolkit.sheets_crm.server import build

ROWS = [
    ["Name", "Email", "Phone", "Company", "Notes", "Added_at"],
    ["Ada Lovelace", "ada@example.com", "", "Analytical", "pilot"],
    ["Alan Turing", "alan@example.com", "", "Bletchley"],
]


class MemoryStore:
    def __init__(self):
        self.rows = []

    async def all(self):
        await asyncio.sleep(0)
        return list(self.rows)

    async def append(self, contact):
        await asyncio.sleep(0)
        self.rows.append(contact)


async def test_add_rejects_duplicates_and_bad_input():
    crm = Crm(MemoryStore())
    await crm.add("Ada Lovelace", "ada@example.com", company="Analytical")
    with pytest.raises(ToolError, match="already exists"):
        await crm.add("Ada 2", "ADA@example.com")
    for bad in ("nope", "=cmd@example.com", "a@example.com\nx", "+1@example.com"):
        with pytest.raises(ToolError, match="Invalid email"):
            await crm.add("X", bad)
    with pytest.raises(ToolError, match="Name"):
        await crm.add("  ", "x@example.com")
    assert len(crm.store.rows) == 1


async def test_simultaneous_adds_cannot_create_a_duplicate():
    crm = Crm(MemoryStore())
    results = await asyncio.gather(
        *(crm.add("Ada", "ada@example.com") for _ in range(5)), return_exceptions=True
    )
    assert sum(isinstance(r, ToolError) for r in results) == 4
    assert len(crm.store.rows) == 1


def test_formula_injection_is_neutralised():
    assert sanitize_cell('=HYPERLINK("http://evil")') == '\'=HYPERLINK("http://evil")'
    assert sanitize_cell("+1 555") == "'+1 555"
    assert sanitize_cell("normal") == "normal"


def test_search_needs_all_terms_and_puts_exact_email_first():
    contacts = rows_to_contacts(ROWS)
    assert len(search_contacts(contacts, "ada analytical")) == 1
    assert len(search_contacts(contacts, "example.com")) == 2
    assert search_contacts(contacts, "nobody") == []
    assert search_contacts(contacts, "   ") == []
    contacts[0]["notes"] = "met via alan@example.com"
    assert search_contacts(contacts, "alan@example.com")[0]["name"] == "Alan Turing"


async def test_csv_store_round_trips(tmp_path):
    store = CsvStore(tmp_path / "c.csv")
    assert await store.all() == []
    await Crm(store).add('Jo "J" Smith', "jo@example.com", notes="a, b\nsecond line")
    (contact,) = await store.all()
    assert contact["name"] == 'Jo "J" Smith'
    assert contact["notes"] == "a, b\nsecond line"
    assert store.path.read_text().startswith("name,email,phone,company,notes,added_at\n")


async def test_sheets_store_uses_the_rest_api_and_caches_its_token():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    calls = []

    def google(request: httpx2.Request) -> httpx2.Response:
        calls.append(request)
        if request.url.host == "oauth2.googleapis.com":
            return httpx2.Response(200, json={"access_token": "tok", "expires_in": 3600})
        return httpx2.Response(200, json={} if request.method == "POST" else {"values": ROWS})

    account = {"client_email": "bot@x.iam.gserviceaccount.com", "private_key": key.decode()}
    store = SheetsStore("SHEET123", account, transport=httpx2.MockTransport(google))
    await Crm(store).add("Grace Hopper", "grace@example.com")

    append = calls[-1]
    assert "SHEET123" in str(append.url) and ":append" in str(append.url)
    assert append.url.params["valueInputOption"] == "RAW"
    assert append.headers["authorization"] == "Bearer tok"
    assert json.loads(append.content)["values"][0][:2] == ["Grace Hopper", "grace@example.com"]
    assert sum(call.url.host == "oauth2.googleapis.com" for call in calls) == 1


async def test_server_tools_and_read_only_mode(monkeypatch):
    async with Client(build()) as client:
        assert (await client.call_tool("count_contacts")).data == 2
        await client.call_tool("add_contact", {"name": "Grace", "email": "grace@example.com"})
        hits = (await client.call_tool("search_contacts", {"query": "grace"})).structured_content["result"]
        assert hits[0]["email"] == "grace@example.com"
    assert Path("data/sheets_crm/contacts.csv").exists()

    monkeypatch.setenv("READ_ONLY", "1")
    async with Client(build()) as client:
        assert {tool.name for tool in await client.list_tools()} == {"search_contacts", "count_contacts"}


def test_sheet_without_a_key_is_a_clear_error(monkeypatch):
    monkeypatch.setenv("SHEETS_SPREADSHEET_ID", "x")
    with pytest.raises(ConfigError, match="GOOGLE_SERVICE_ACCOUNT_FILE"):
        build()
