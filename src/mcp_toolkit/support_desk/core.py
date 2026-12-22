"""FAQ search, guarded case lookup and the ticket log."""

import json
import re
import secrets
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from ..storage import append_line, iso, utc_now

DocumentType = Literal["report_copy", "invoice", "confirmation_letter", "receipt"]
STOP_WORDS = set("the a an is are my to of and or how do i can what for in on it".split())
NOT_FOUND = "No case found for that case ID and email. Please check both, or ask for a human agent."


def tokenize(text: str) -> list[str]:
    return [word for word in re.split(r"[^a-z0-9]+", text.lower()) if word and word not in STOP_WORDS]


def search_faq(faqs: list[dict[str, Any]], query: str, limit: int = 3) -> list[dict[str, Any]]:
    """Rank entries by shared words: question counts 3, tags 2, answer 1."""
    words = set(tokenize(query))
    scored = []
    for faq in faqs:
        score = (
            3 * len(words & set(tokenize(faq["question"])))
            + 2 * len(words & set(tokenize(" ".join(faq["tags"]))))
            + len(words & set(tokenize(faq["answer"])))
        )
        if score:
            scored.append((score, faq))
    scored.sort(key=lambda pair: -pair[0])
    return [faq for _, faq in scored[:limit]]


def lookup_case(cases: list[dict[str, Any]], case_id: str, email: str) -> dict[str, Any] | None:
    """A case is only revealed when the email matches.

    Callers answer NOT_FOUND for a wrong email and for an unknown ID, so nobody can probe for IDs.
    """
    for case in cases:
        if case["id"].lower() == case_id.strip().lower():
            return case if case["customerEmail"].lower() == email.strip().lower() else None
    return None


def new_ticket_id(now: datetime | None = None) -> str:
    return f"T-{(now or utc_now()):%Y%m%d}-{secrets.token_hex(4)}"


def append_ticket(path: Path, kind: str, case_id: str, detail: str) -> str:
    ticket_id = new_ticket_id()
    ticket = {"id": ticket_id, "type": kind, "caseId": case_id, "detail": detail, "createdAt": iso(utc_now())}
    append_line(path, json.dumps(ticket, ensure_ascii=False))
    return ticket_id
