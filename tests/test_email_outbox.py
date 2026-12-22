import asyncio
import json

import httpx2
import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from mcp_toolkit.email_outbox.core import Outbox, validate_content, validate_recipients
from mcp_toolkit.email_outbox.server import build

TO = ["a@example.com"]


@pytest.fixture
def make(tmp_path):
    def _make(**over):
        codes = {}
        options = {"allowed_domains": ["example.com"], "sender": "Desk <desk@example.com>", "max_per_hour": 2}
        box = Outbox(folder=tmp_path, on_approval_code=codes.__setitem__, **(options | over))
        return box, codes

    return _make


def provider(status=200, calls=None):
    def handle(request):
        if calls is not None:
            calls.append(request)
        return httpx2.Response(status, json={"id": "re_123"})

    return httpx2.MockTransport(handle)


def test_recipients_allowlist_and_format():
    assert validate_recipients(TO, ["example.com"]) == TO
    for to, allowed, message in [
        (["a@evil.com"], ["example.com"], "not allowed"),
        (TO, [""], "disabled"),
        (["a@example.com\nBcc: x@evil.com"], ["example.com"], "Invalid"),
        ([], ["example.com"], "1 to 5"),
    ]:
        with pytest.raises(ToolError, match=message):
            validate_recipients(to, allowed)


def test_header_injection_in_the_subject_is_rejected():
    with pytest.raises(ToolError, match="single line"):
        validate_content("Hi\r\nBcc: x@evil.com", "body")
    with pytest.raises(ToolError, match="Subject"):
        validate_content("", "body")


async def test_send_needs_the_right_code(make):
    box, codes = make()
    draft = await box.create(TO, "Hello", "Hi there")
    with pytest.raises(ToolError, match="does not match"):
        await box.send(draft["id"], "WRONG")
    sent = await box.send(draft["id"], codes[draft["id"]].lower())
    assert sent["status"] == "sent" and sent["dryRun"] is True
    with pytest.raises(ToolError, match="already sent"):
        await box.send(draft["id"], codes[draft["id"]])


async def test_guessing_codes_rejects_the_draft(make):
    box, codes = make()
    draft = await box.create(TO, "Hello", "Body")
    for _ in range(5):
        with pytest.raises(ToolError):
            await box.send(draft["id"], "WRONG")
    with pytest.raises(ToolError, match="already rejected"):
        await box.send(draft["id"], codes[draft["id"]])


async def test_hourly_limit(make):
    box, codes = make(max_per_hour=1)
    first, second = await box.create(TO, "1", "x"), await box.create(TO, "2", "x")
    await box.send(first["id"], codes[first["id"]])
    with pytest.raises(ToolError, match="limit"):
        await box.send(second["id"], codes[second["id"]])


async def test_live_mode_sends_exactly_once_even_when_called_twice(make):
    calls = []
    box, codes = make(live=True, api_key="k", transport=provider(calls=calls))
    draft = await box.create(TO, "Hello", "Body")
    code = codes[draft["id"]]
    results = await asyncio.gather(
        box.send(draft["id"], code), box.send(draft["id"], code), return_exceptions=True
    )
    assert len(calls) == 1
    assert sorted(type(r).__name__ for r in results) == ["ToolError", "dict"]
    assert str(calls[0].url) == "https://api.resend.com/emails"
    assert calls[0].headers["authorization"] == "Bearer k"
    assert json.loads(calls[0].content) == {
        "to": TO, "subject": "Hello", "from": "Desk <desk@example.com>", "text": "Body",
    }  # fmt: skip
    assert (await box.get(draft["id"]))["providerId"] == "re_123"


async def test_provider_failure_leaves_the_draft_open(make):
    box, codes = make(live=True, api_key="k", transport=provider(500))
    draft = await box.create(TO, "Hello", "Body")
    with pytest.raises(ToolError, match="provider error 500"):
        await box.send(draft["id"], codes[draft["id"]])
    assert (await box.get(draft["id"]))["status"] == "draft"


async def test_reject_blocks_sending(make):
    box, codes = make()
    draft = await box.create(TO, "Hello", "Body")
    await box.reject(draft["id"])
    with pytest.raises(ToolError, match="already rejected"):
        await box.send(draft["id"], codes[draft["id"]])


async def test_the_assistant_never_sees_the_code_or_its_hash(make):
    box, codes = make()
    async with Client(build(outbox=box)) as client:
        created = (await client.call_tool("create_draft", {"to": TO, "subject": "Hi", "body": "Text"})).data
        ((draft_id, code),) = codes.items()
        shown = (await client.call_tool("get_draft", {"draft_id": draft_id})).structured_content
        listed = (await client.call_tool("list_drafts")).structured_content
        everything = json.dumps([created, shown, listed])
        assert draft_id in created
        assert code not in everything and "codeHash" not in everything
        sent = await client.call_tool("send_draft", {"draft_id": draft_id, "approval_code": code})
        assert "Dry run" in sent.data
