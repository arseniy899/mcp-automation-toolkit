import test from "node:test";
import assert from "node:assert/strict";
import { classify, scoreEffort, suggestPriority, sanitizeNote, slackPayload, Ticket } from "./triage.js";

const now = new Date("2026-12-21T12:00:00Z");
const base = (over: Partial<Ticket> = {}): Ticket => ({
  id: "T1", subject: "Question", requester: "a@example.com", channel: "email", status: "open", priority: "normal",
  createdAt: "2026-12-21T10:00:00Z", messages: [{ from: "customer", text: "Hello", at: "2026-12-21T10:00:00Z" }], tags: [], internalNotes: [], ...over,
});

test("classify picks the category with most keyword hits", () => {
  assert.equal(classify(base({ subject: "Refund for double charge on my invoice" })).category, "billing");
  assert.equal(classify(base({ subject: "App crash with error on login" })).category, "bug");
  assert.equal(classify(base({ subject: "Hi", messages: [{ from: "customer", text: "How do I export a report?", at: "" }] })).category, "how_to");
  assert.equal(classify(base({ subject: "Hello there" })).category, "other");
});

test("calm fresh ticket has low effort", () => {
  const e = scoreEffort(base(), now);
  assert.equal(e.level, "low");
  assert.ok(e.score < 30);
});

test("repeat contact, frustration, caps and age raise effort and explain why", () => {
  const t = base({
    createdAt: "2026-12-18T12:00:00Z",
    messages: [
      { from: "customer", text: "My terminal is broken", at: "" },
      { from: "customer", text: "STILL NOT WORKING AND NO ANSWER!!! THIS IS UNACCEPTABLE", at: "" },
      { from: "customer", text: "third time I write, I want a refund", at: "" },
    ],
  });
  const e = scoreEffort(t, now);
  assert.equal(e.level, "high");
  assert.ok(e.reasons.some((r) => r.includes("frustration")));
  assert.ok(e.reasons.some((r) => r.includes("capital")));
  assert.ok(e.reasons.some((r) => r.includes("open for")));
  assert.ok(e.score <= 100);
});

test("solved tickets do not accumulate age points", () => {
  const e = scoreEffort(base({ status: "solved", createdAt: "2026-12-01T00:00:00Z" }), now);
  assert.ok(!e.reasons.some((r) => r.includes("open for")));
});

test("priority suggestion", () => {
  assert.equal(suggestPriority("how_to", { score: 0, level: "low", reasons: [] }), "low");
  assert.equal(suggestPriority("billing", { score: 40, level: "medium", reasons: [] }), "high");
  assert.equal(suggestPriority("other", { score: 80, level: "high", reasons: [] }), "urgent");
});

test("notes are stripped of control characters and truncated", () => {
  assert.equal(sanitizeNote("a\nb\u0000c"), "a b c");
  assert.equal(sanitizeNote("x".repeat(2000)).length, 1000);
});

test("slack payload carries ticket id, level and reasons", () => {
  const p = slackPayload(base({ id: "T9", subject: "Broken" }), "angry", { score: 70, level: "high", reasons: ["r1", "r2"] });
  assert.match(p.text, /T9/);
  assert.match(JSON.stringify(p), /r1 · r2/);
});
