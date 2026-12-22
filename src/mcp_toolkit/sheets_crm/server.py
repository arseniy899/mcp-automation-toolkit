import os
from pathlib import Path
from typing import Annotated

from fastmcp import FastMCP
from fastmcp.server.auth import AuthProvider
from pydantic import Field

from ..auth import ConfigError
from ..runtime import ServerSpec, new_server, scope_check
from ..storage import data_dir, read_json
from .core import Contact, Crm, CsvStore, SheetsStore, Store, search_contacts

READ, WRITE = "crm:read", "crm:write"


def make_store() -> Store:
    sheet_id = os.environ.get("SHEETS_SPREADSHEET_ID")
    if sheet_id:
        key_file = os.environ.get("GOOGLE_SERVICE_ACCOUNT_FILE")
        if not key_file:
            raise ConfigError("Set GOOGLE_SERVICE_ACCOUNT_FILE to the service account JSON path.")
        try:
            account = read_json(Path(key_file))
        except OSError as error:
            raise ConfigError(f"Cannot read GOOGLE_SERVICE_ACCOUNT_FILE: {error.strerror}.") from error
        return SheetsStore(sheet_id, account, os.environ.get("SHEETS_RANGE") or "Contacts!A:F")
    path = os.environ.get("CRM_CSV_PATH")
    return CsvStore(
        Path(path) if path else data_dir("CRM_DATA_DIR", "sheets_crm", ["contacts.csv"]) / "contacts.csv"
    )


def build(auth: AuthProvider | None = None, store: Store | None = None) -> FastMCP:
    crm = Crm(store or make_store())
    server = new_server(
        "sheets-crm", "Search and add contacts in a simple CRM. Rows cannot be edited or deleted.", auth
    )
    needs = scope_check(auth)

    @server.tool(name="search_contacts", annotations={"readOnlyHint": True}, auth=needs(READ))
    async def search(
        query: Annotated[str, Field(min_length=1, max_length=200)],
        limit: Annotated[int, Field(ge=1, le=50)] = 10,
    ) -> list[Contact]:
        """Search the CRM. Every word must match somewhere in the row (name, email, phone, company, notes)."""
        return search_contacts(await crm.store.all(), query, limit)

    @server.tool(annotations={"readOnlyHint": True}, auth=needs(READ))
    async def count_contacts() -> int:
        """Return how many contacts are in the CRM."""
        return len(await crm.store.all())

    if os.environ.get("READ_ONLY") != "1":

        @server.tool(annotations={"destructiveHint": False}, auth=needs(WRITE))
        async def add_contact(
            name: Annotated[str, Field(min_length=1, max_length=200)],
            email: Annotated[str, Field(max_length=200)],
            phone: Annotated[str, Field(max_length=50)] = "",
            company: Annotated[str, Field(max_length=200)] = "",
            notes: Annotated[str, Field(max_length=500)] = "",
        ) -> Contact:
            """Add one new contact. Fails if the email already exists."""
            return await crm.add(name, email, phone, company, notes)

    return server


SPEC = ServerSpec(slug="crm", title="Sheets CRM", scopes=[READ, WRITE], build=build)
