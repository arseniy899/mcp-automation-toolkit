import test from "node:test";
import assert from "node:assert/strict";
import { mkdtemp, readFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { searchFaq, lookupCase, tokenize, appendTicket, newTicketId, Faq, Case } from "./desk.js";

const faqs: Faq[] = [
  { id: "f1", question: "How do I reset my password?", answer: "Use the reset link on the login page.", tags: ["account", "login"] },
  { id: "f2", question: "How long does a report take?", answer: "Reports take 3 to 5 business days.", tags: ["report", "timing"] },
  { id: "f3", question: "Can I get an invoice copy?", answer: "Request it with the document tool.", tags: ["invoice", "billing"] },
];
const cases: Case[] = [
  { id: "C-1001", customerEmail: "kim@example.com", title: "Property report", status: "in_review", updatedAt: "2026-12-01T10:00:00Z" },
];

test("tokenize drops stop words", () => assert.deepEqual(tokenize("How do I reset my password?"), ["reset", "password"]));

test("searchFaq ranks the best match first", () => {
  assert.equal(searchFaq(faqs, "how long until my report is ready")[0].id, "f2");
  assert.equal(searchFaq(faqs, "forgot password")[0]?.id, "f1");
  assert.equal(searchFaq(faqs, "xyzzy").length, 0);
  assert.equal(searchFaq(faqs, "the of").length, 0);
});

test("lookupCase requires matching email, case-insensitively", () => {
  assert.equal(lookupCase(cases, "c-1001", "KIM@example.com")?.id, "C-1001");
  assert.equal(lookupCase(cases, "C-1001", "other@example.com"), undefined);
  assert.equal(lookupCase(cases, "C-9999", "kim@example.com"), undefined);
});

test("tickets are appended as JSON lines with unique ids", async () => {
  const dir = await mkdtemp(join(tmpdir(), "desk-"));
  const p = join(dir, "t.jsonl");
  const a = newTicketId(), b = newTicketId();
  assert.notEqual(a, b);
  await appendTicket(p, { id: a, type: "handoff", caseId: "C-1001", detail: "angry", createdAt: "x" });
  await appendTicket(p, { id: b, type: "document_request", caseId: "C-1001", detail: "invoice", createdAt: "y" });
  const lines = (await readFile(p, "utf8")).trim().split("\n").map((l) => JSON.parse(l));
  assert.equal(lines.length, 2);
  assert.equal(lines[1].type, "document_request");
});
