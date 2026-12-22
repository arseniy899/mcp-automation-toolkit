import json
from datetime import UTC, datetime
from pathlib import Path

import httpx2
import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from mcp_toolkit.ticket_triage.core import (
    classify,
    sanitize_note,
    score_effort,
    slack_payload,
    suggest_priority,
)
from mcp_toolkit.ticket_triage.server import build

NOW = datetime(2026, 12, 21, 12, tzinfo=UTC)


def customer(text):
    return {"from": "customer", "text": text, "at": ""}


def ticket(**over):
    base = {
        "id": "T1", "subject": "Question", "requester": "a@example.com", "status": "open",
        "priority": "normal", "createdAt": "2026-12-21T10:00:00Z",
        "messages": [customer("Hello")], "tags": [], "internalNotes": [],
    }  # fmt: skip
    return base | over


def test_classify_picks_the_category_with_most_hits():
    assert classify(ticket(subject="Refund for double charge on my invoice")) == "billing"
    assert classify(ticket(subject="App crash with error on login")) == "bug"
    assert classify(ticket(subject="Hi", messages=[customer("How do I export a report?")])) == "how_to"
    assert classify(ticket(subject="Hello there")) == "other"


def test_calm_fresh_ticket_has_low_effort():
    assert score_effort(ticket(), NOW) == {"score": 0, "level": "low", "reasons": []}


def test_effort_rises_and_explains_why():
    angry = ticket(
        createdAt="2026-12-18T12:00:00Z",
        messages=[
            customer("My terminal is broken"),
            customer("STILL NOT WORKING AND NO ANSWER!!! THIS IS UNACCEPTABLE"),
            customer("third time I write, I want a refund"),
        ],
    )
    effort = score_effort(angry, NOW)
    assert effort["level"] == "high" and effort["score"] <= 100
    for signal in ("frustration", "capital", "open for 72h", "no agent reply"):
        assert any(signal in reason for reason in effort["reasons"])


def test_solved_tickets_gain_no_age_points():
    effort = score_effort(ticket(status="solved", createdAt="2026-12-01T00:00:00Z"), NOW)
    assert effort["score"] == 0


def test_priority_suggestion():
    assert suggest_priority("how_to", "low") == "low"
    assert suggest_priority("bug", "low") == "normal"
    assert suggest_priority("billing", "medium") == "high"
    assert suggest_priority("other", "high") == "urgent"


def test_notes_lose_control_characters_and_are_cut():
    assert sanitize_note("a\nb\x00c") == "a b c"
    assert len(sanitize_note("x" * 2000)) == 1000


def test_slack_payload_carries_details_and_cannot_ping_everyone():
    effort = {"score": 70, "level": "high", "reasons": ["r1", "r2"]}
    payload = slack_payload(ticket(id="T9", subject="<!channel> hi"), "angry", effort)
    assert "T9" in payload["text"]
    text = json.dumps(payload, ensure_ascii=False)
    assert "r1 · r2" in text
    assert "<!channel>" not in text


async def test_server_changes_are_saved():
    async with Client(build()) as client:
        await client.call_tool("set_priority", {"ticket_id": "t-2002", "priority": "high"})
        await client.call_tool("add_tags", {"ticket_id": "T-2002", "tags": ["billing", "billing"]})
        await client.call_tool("add_internal_note", {"ticket_id": "T-2002", "note": "called"})
        saved = (await client.call_tool("get_ticket", {"ticket_id": "T-2002"})).structured_content
        assert saved["priority"] == "high" and saved["tags"] == ["billing"]
        assert saved["internalNotes"][0].endswith("called")
        listed = (await client.call_tool("list_tickets", {"status": "open"})).structured_content["result"]
        assert [t["id"] for t in listed] == ["T-2002", "T-2001"]
        with pytest.raises(ToolError, match="not found"):
            await client.call_tool("get_ticket", {"ticket_id": "nope"})


@pytest.mark.parametrize(("status", "message"), [(200, "Posted to Slack"), (500, "failed (500)")])
async def test_escalation_is_logged_even_if_slack_fails(monkeypatch, status, message):
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.slack.example/x")
    slack = httpx2.MockTransport(lambda request: httpx2.Response(status))
    async with Client(build(transport=slack)) as client:
        result = await client.call_tool("escalate", {"ticket_id": "T-2001", "reason": "losing customers"})
    assert message in result.data
    entry = json.loads(Path("data/ticket_triage/escalations.jsonl").read_text())
    assert entry["id"] == "T-2001"
