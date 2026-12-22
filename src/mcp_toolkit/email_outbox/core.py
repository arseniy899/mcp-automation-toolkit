"""Email drafts that only a human can release, with a one-time code."""

import asyncio
import hashlib
import hmac
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import httpx2
from fastmcp.exceptions import ToolError

from ..storage import append_line, iso, read_json, utc_now, write_json_atomic

RESEND_URL = "https://api.resend.com/emails"
MAX_WRONG_CODES = 5
Status = Literal["draft", "sent", "rejected"]
Draft = dict[str, Any]

EMAIL_RE = re.compile(r"[^\s@<>\",;]+@([A-Za-z0-9-]+\.)+[A-Za-z]{2,}")


def has_line_break(text: str) -> bool:
    return re.search(r"[\r\n\u2028\u2029]", text) is not None


def validate_recipients(to: list[str], allowed_domains: list[str]) -> list[str]:
    if not 1 <= len(to) <= 5:
        raise ToolError("Provide 1 to 5 recipients.")
    allowed = {domain.strip().lower() for domain in allowed_domains if domain.strip()}
    if not allowed:
        raise ToolError(
            "EMAIL_ALLOWED_DOMAINS is empty: sending is disabled until you list allowed recipient domains."
        )
    result = []
    for raw in to:
        address = raw.strip()
        if not EMAIL_RE.fullmatch(address):
            raise ToolError(f"Invalid recipient: {raw!r}")
        domain = address.rsplit("@", 1)[1].lower()
        if domain not in allowed:
            raise ToolError(f"Recipient domain not allowed: {domain}")
        result.append(address)
    return result


def validate_content(subject: str, body: str) -> None:
    if has_line_break(subject):
        raise ToolError("Subject must be a single line.")
    if not subject.strip() or len(subject) > 200:
        raise ToolError("Subject must be 1 to 200 characters.")
    if not body.strip() or len(body) > 20_000:
        raise ToolError("Body must be 1 to 20000 characters.")


def hash_code(code: str) -> str:
    return hashlib.sha256(code.strip().upper().encode()).hexdigest()


def public_view(draft: Draft) -> Draft:
    """What the assistant may see: never the code hash, which is short enough to brute-force."""
    return {key: value for key, value in draft.items() if key not in ("codeHash", "wrongCodes")}


@dataclass
class Outbox:
    folder: Path
    allowed_domains: list[str]
    sender: str
    on_approval_code: Callable[[str, str], None]
    max_per_hour: int = 10
    live: bool = False  # False = dry run, nothing leaves the machine
    api_key: str | None = None
    transport: httpx2.AsyncBaseTransport | None = None
    now: Callable[[], datetime] = utc_now
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)

    @property
    def _file(self) -> Path:
        return self.folder / "drafts.json"

    def _load(self) -> list[Draft]:
        try:
            return read_json(self._file)
        except FileNotFoundError:
            return []

    @staticmethod
    def _open_draft(drafts: list[Draft], draft_id: str) -> Draft:
        draft = next((d for d in drafts if d["id"] == draft_id), None)
        if draft is None:
            raise ToolError("Draft not found.")
        if draft["status"] != "draft":
            raise ToolError(f"Draft is already {draft['status']}.")
        return draft

    async def create(self, to: list[str], subject: str, body: str, created_by: str = "local") -> Draft:
        recipients = validate_recipients(to, self.allowed_domains)
        validate_content(subject, body)
        code = secrets.token_hex(4).upper()
        draft = {
            "id": f"DRAFT-{secrets.token_hex(4).upper()}",
            "to": recipients,
            "subject": subject.strip(),
            "body": body,
            "status": "draft",
            "createdAt": iso(self.now()),
            "createdBy": created_by,
            "codeHash": hash_code(code),
            "wrongCodes": 0,
        }
        async with self._lock:
            write_json_atomic(self._file, [*self._load(), draft])
        self.on_approval_code(draft["id"], code)  # to the human, never back to the assistant
        return public_view(draft)

    async def list_drafts(self, status: Status | None = None) -> list[Draft]:
        return [public_view(d) for d in self._load() if status is None or d["status"] == status]

    async def get(self, draft_id: str) -> Draft:
        for draft in self._load():
            if draft["id"] == draft_id:
                return public_view(draft)
        raise ToolError("Draft not found.")

    async def reject(self, draft_id: str) -> None:
        async with self._lock:
            drafts = self._load()
            self._open_draft(drafts, draft_id)["status"] = "rejected"
            write_json_atomic(self._file, drafts)

    async def send(self, draft_id: str, code: str) -> Draft:
        async with self._lock:  # one send at a time, so a draft cannot go out twice
            drafts = self._load()
            draft = self._open_draft(drafts, draft_id)
            if not hmac.compare_digest(hash_code(code), draft["codeHash"]):
                draft["wrongCodes"] += 1
                if draft["wrongCodes"] >= MAX_WRONG_CODES:
                    draft["status"] = "rejected"
                write_json_atomic(self._file, drafts)
                if draft["status"] == "rejected":
                    raise ToolError("Too many wrong approval codes. The draft was rejected.")
                raise ToolError(
                    "Approval code does not match. Ask the human for the code shown in the server log."
                )

            hour_ago = self.now() - timedelta(hours=1)
            recent = sum(
                d["status"] == "sent" and datetime.fromisoformat(d["sentAt"]) > hour_ago for d in drafts
            )
            if recent >= self.max_per_hour:
                raise ToolError(f"Hourly send limit reached ({self.max_per_hour}).")
            # Check again: the allowlist may have changed since the draft was written.
            validate_recipients(draft["to"], self.allowed_domains)

            if self.live:
                draft["providerId"] = await self._deliver(draft)
            draft.update(status="sent", dryRun=not self.live, sentAt=iso(self.now()))
            write_json_atomic(self._file, drafts)
            mode = "sent" if self.live else "dry-run"
            append_line(
                self.folder / "sent.log", f"{draft['sentAt']}\t{draft['id']}\t{','.join(draft['to'])}\t{mode}"
            )
            return public_view(draft)

    async def _deliver(self, draft: Draft) -> str | None:
        if not self.api_key:
            raise ToolError("RESEND_API_KEY is not set.")
        message = {k: draft[k] for k in ("to", "subject")} | {"from": self.sender, "text": draft["body"]}
        # The idempotency key makes a retry after a lost response safe.
        headers = {"Authorization": f"Bearer {self.api_key}", "Idempotency-Key": draft["id"]}
        try:
            async with httpx2.AsyncClient(transport=self.transport, timeout=20) as client:
                response = await client.post(RESEND_URL, headers=headers, json=message)
        except httpx2.HTTPError as error:
            raise ToolError("The email provider could not be reached. The draft is still open.") from error
        if not response.is_success:
            raise ToolError(f"Email provider error {response.status_code}. The draft is still open.")
        return response.json().get("id")
