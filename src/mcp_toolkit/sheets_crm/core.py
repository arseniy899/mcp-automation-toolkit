"""Contact storage (CSV file or Google Sheet) and the search and add rules."""

import asyncio
import csv
import io
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import quote

import httpx2
import jwt
from fastmcp.exceptions import ToolError

from ..storage import iso, utc_now

COLUMNS = ("name", "email", "phone", "company", "notes", "added_at")
Contact = dict[str, str]

GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105 (a URL, not a secret)
SHEETS_SCOPE = "https://www.googleapis.com/auth/spreadsheets"

# The first character may not be one that spreadsheets read as the start of a formula.
EMAIL_RE = re.compile(r"[^\s@=+\-][^\s@]*@[^\s@]+\.[^\s@]+")


class Store(Protocol):
    """Storage backend. Deliberately has no delete or update: the server can only read and append."""

    async def all(self) -> list[Contact]: ...

    async def append(self, contact: Contact) -> None: ...


def rows_to_contacts(rows: list[list[str]]) -> list[Contact]:
    if not rows:
        return []
    header = [str(cell).strip().lower() for cell in rows[0]]
    position = {column: header.index(column) for column in COLUMNS if column in header}
    contacts = []
    for row in rows[1:]:
        contact = dict.fromkeys(COLUMNS, "")
        for column, index in position.items():
            if index < len(row):
                contact[column] = str(row[index]).strip()
        if any(contact.values()):
            contacts.append(contact)
    return contacts


class CsvStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    async def all(self) -> list[Contact]:
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return []
        return rows_to_contacts(list(csv.reader(io.StringIO(text, newline=""))))

    async def append(self, contact: Contact) -> None:
        is_new = not self.path.exists()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            if is_new:
                writer.writerow(COLUMNS)
            writer.writerow([contact[column] for column in COLUMNS])


class SheetsStore:
    """Google Sheets over its REST API, signed in with a service account."""

    def __init__(
        self,
        spreadsheet_id: str,
        service_account: dict[str, Any],
        cell_range: str = "Contacts!A:F",
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self._account = service_account
        self._transport = transport
        self._token: tuple[str, float] | None = None
        self._url = (
            f"https://sheets.googleapis.com/v4/spreadsheets/{quote(spreadsheet_id, safe='')}"
            f"/values/{quote(cell_range, safe='')}"
        )

    def _client(self) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(transport=self._transport, timeout=20)

    async def _headers(self, client: httpx2.AsyncClient) -> dict[str, str]:
        now = time.time()
        if self._token is None or self._token[1] - 60 <= now:
            claims = {
                "iss": self._account["client_email"],
                "scope": SHEETS_SCOPE,
                "aud": GOOGLE_TOKEN_URL,
                "iat": int(now),
                "exp": int(now) + 3600,
            }
            assertion = jwt.encode(claims, self._account["private_key"], algorithm="RS256")
            response = await client.post(
                GOOGLE_TOKEN_URL,
                data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": assertion},
            )
            if not response.is_success:
                raise ToolError(f"Google sign-in failed ({response.status_code}).")
            body = response.json()
            self._token = (body["access_token"], now + body["expires_in"])
        return {"authorization": f"Bearer {self._token[0]}"}

    async def all(self) -> list[Contact]:
        async with self._client() as client:
            response = await client.get(self._url, headers=await self._headers(client))
        if not response.is_success:
            raise ToolError(f"Reading the sheet failed ({response.status_code}).")
        return rows_to_contacts(response.json().get("values", []))

    async def append(self, contact: Contact) -> None:
        async with self._client() as client:
            response = await client.post(
                f"{self._url}:append",
                params={"valueInputOption": "RAW", "insertDataOption": "INSERT_ROWS"},
                headers=await self._headers(client),
                json={"values": [[contact[column] for column in COLUMNS]]},
            )
        if not response.is_success:
            raise ToolError(f"Adding to the sheet failed ({response.status_code}).")


def sanitize_cell(value: str) -> str:
    """Neutralise formula injection: a leading = + - @ gets an apostrophe in front."""
    text = value.strip()[:500]
    return f"'{text}" if text.startswith(("=", "+", "-", "@")) else text


def search_contacts(contacts: list[Contact], query: str, limit: int = 10) -> list[Contact]:
    """Every word must match somewhere in the row. An exact email match comes first."""
    wanted = query.strip().lower()
    terms = wanted.split()
    if not terms:
        return []
    hits = [c for c in contacts if all(t in " ".join(c.values()).lower() for t in terms)]
    hits.sort(key=lambda c: c["email"].lower() != wanted)
    return hits[:limit]


class Crm:
    def __init__(self, store: Store) -> None:
        self.store = store
        self._lock = asyncio.Lock()  # keeps "check for a duplicate, then add" in one piece

    async def add(
        self,
        name: str,
        email: str,
        phone: str = "",
        company: str = "",
        notes: str = "",
        now: datetime | None = None,
    ) -> Contact:
        email = email.strip()
        if not name.strip():
            raise ToolError("Name is required.")
        if not EMAIL_RE.fullmatch(email):
            raise ToolError("Invalid email address.")
        contact = {
            "name": sanitize_cell(name),
            "email": email,
            "phone": sanitize_cell(phone),
            "company": sanitize_cell(company),
            "notes": sanitize_cell(notes),
            "added_at": iso(now or utc_now()),
        }
        async with self._lock:
            if any(c["email"].lower() == email.lower() for c in await self.store.all()):
                raise ToolError(f"A contact with email {email} already exists.")
            await self.store.append(contact)
        return contact
