"""Ticket classification, customer-effort scoring and priority rules. No I/O here."""

import re
from datetime import datetime
from typing import Any, Literal

from ..storage import utc_now

Status = Literal["open", "pending", "solved"]
Priority = Literal["low", "normal", "high", "urgent"]
Ticket = dict[str, Any]

CATEGORY_WORDS: dict[str, list[str]] = {
    "billing": ["invoice", "refund", "charge", "charged", "payment", "billing", "subscription", "price"],
    "bug": ["error", "crash", "bug", "broken", "not working", "doesn't work", "fails", "failed", "freezes"],
    "how_to": ["how do i", "how can i", "how to", "where can i", "is it possible", "tutorial"],
    "account": ["password", "login", "log in", "account", "sign in", "locked", "2fa", "email address"],
    "hardware": ["device", "terminal", "printer", "battery", "scanner", "cable", "screen", "reader"],
}
FRUSTRATION = [
    "again", "still", "third time", "second time", "frustrated", "unacceptable", "ridiculous",
    "waiting", "no answer", "no reply", "cancel", "refund", "disappointed", "worst",
]  # fmt: skip


def customer_text(ticket: Ticket) -> str:
    return " ".join(m["text"] for m in ticket["messages"] if m["from"] == "customer")


def classify(ticket: Ticket) -> str:
    """The category with the most keyword hits, or "other"."""
    text = f"{ticket['subject']} {customer_text(ticket)}".lower()
    hits = {category: sum(word in text for word in words) for category, words in CATEGORY_WORDS.items()}
    best = max(hits, key=lambda category: hits[category])
    return best if hits[best] else "other"


def score_effort(ticket: Ticket, now: datetime | None = None) -> dict[str, Any]:
    """Customer effort from 0 to 100. Every point comes with a reason, so a human can check it."""
    now = now or utc_now()
    score = 0
    reasons: list[str] = []

    def add(points: int, why: str) -> None:
        nonlocal score
        score += points
        reasons.append(f"{why} (+{points})")

    text = customer_text(ticket)
    count = sum(m["from"] == "customer" for m in ticket["messages"])
    if count > 1:
        add(min(30, (count - 1) * 10), f"{count} customer messages")

    words = [word for word in FRUSTRATION if word in text.lower()]
    if words:
        add(min(30, len(words) * 10), f"frustration words: {', '.join(words)}")

    letters = re.sub(r"[^A-Za-z]", "", text)
    if len(letters) >= 20 and sum(c.isupper() for c in letters) / len(letters) > 0.5:
        add(10, "mostly capital letters")
    if text.count("!") >= 3:
        add(5, f"{text.count('!')} exclamation marks")

    if ticket["status"] != "solved":
        hours = (now - datetime.fromisoformat(ticket["createdAt"])).total_seconds() / 3600
        if hours > 24:
            add(min(25, int(hours // 24) * 10), f"open for {int(hours)}h")
        if hours > 4 and not any(m["from"] == "agent" for m in ticket["messages"]):
            add(10, "no agent reply yet")

    score = min(100, score)
    level = "high" if score >= 60 else "medium" if score >= 30 else "low"
    return {"score": score, "level": level, "reasons": reasons}


def suggest_priority(category: str, level: str) -> Priority:
    if level == "high":
        return "urgent"
    if level == "medium":
        return "high"
    return "low" if category == "how_to" else "normal"


def sanitize_note(text: str) -> str:
    return re.sub(r"[\x00-\x1f\x7f]+", " ", text).strip()[:1000]


def slack_escape(text: str) -> str:
    """Slack's own escaping. Without it a ticket could contain <!channel> and ping everyone."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def slack_payload(ticket: Ticket, reason: str, effort: dict[str, Any]) -> dict[str, Any]:
    summary = f"Ticket {ticket['id']} escalated ({effort['level']} effort, score {effort['score']})"
    details = (
        f"*{slack_escape(ticket['subject'][:150])}*\n"
        f"Requester: {slack_escape(ticket['requester'])}\n"
        f"Reason: {slack_escape(sanitize_note(reason)[:300])}"
    )
    signals = slack_escape(" · ".join(effort["reasons"][:4])) or "no effort signals"
    return {
        "text": f":rotating_light: {slack_escape(summary)}",
        "blocks": [
            {"type": "section", "text": {"type": "mrkdwn", "text": details}},
            {"type": "context", "elements": [{"type": "mrkdwn", "text": signals}]},
        ],
    }
