import json
from pathlib import Path

from fastmcp import Client

from mcp_toolkit.support_desk.core import NOT_FOUND, append_ticket, lookup_case, search_faq, tokenize
from mcp_toolkit.support_desk.server import build


def faq(faq_id, question, answer, *tags):
    return {"id": faq_id, "question": question, "answer": answer, "tags": list(tags)}


FAQS = [
    faq("f1", "How do I reset my password?", "Use the reset link on the login page.", "account", "login"),
    faq("f2", "How long does a report take?", "Reports take 3 to 5 business days.", "report", "timing"),
    faq("f3", "Can I get an invoice copy?", "Request it with the document tool.", "invoice", "billing"),
]
CASES = [
    {"id": "C-1001", "customerEmail": "kim@example.com", "title": "Property report", "status": "in_review"}
]


def test_tokenize_drops_stop_words():
    assert tokenize("How do I reset my password?") == ["reset", "password"]


def test_search_ranks_the_best_match_first():
    assert search_faq(FAQS, "how long until my report is ready")[0]["id"] == "f2"
    assert search_faq(FAQS, "forgot password")[0]["id"] == "f1"
    assert search_faq(FAQS, "xyzzy") == []
    assert search_faq(FAQS, "the of") == []


def test_case_needs_the_matching_email():
    assert lookup_case(CASES, "c-1001", "KIM@example.com")["id"] == "C-1001"
    assert lookup_case(CASES, "C-1001", "other@example.com") is None
    assert lookup_case(CASES, "C-9999", "kim@example.com") is None


def test_tickets_are_json_lines_with_unique_ids(tmp_path):
    path = tmp_path / "t.jsonl"
    first = append_ticket(path, "handoff", "C-1001", "angry\nvery")
    second = append_ticket(path, "document_request", "C-1001", "invoice")
    lines = [json.loads(line) for line in path.read_text().splitlines()]
    assert first != second
    assert [line["type"] for line in lines] == ["handoff", "document_request"]


async def test_server_gives_the_same_answer_for_wrong_email_and_unknown_case():
    async with Client(build()) as client:

        async def status(case_id, email):
            result = await client.call_tool("get_case_status", {"case_id": case_id, "email": email})
            return result.structured_content

        assert (await status("C-1001", "kim@example.com"))["status"] == "in_review"
        wrong, unknown = await status("C-1001", "x@example.com"), await status("C-9", "kim@example.com")
        assert wrong == unknown == {"found": False, "message": NOT_FOUND}

        arguments = {"case_id": "C-1001", "email": "kim@example.com", "document_type": "invoice"}
        assert "created" in (await client.call_tool("request_document", arguments)).data
        assert "Handoff" in (await client.call_tool("handoff_to_human", {"reason": "wants a person"})).data
    assert len(Path("data/support_desk/tickets.jsonl").read_text().splitlines()) == 2
