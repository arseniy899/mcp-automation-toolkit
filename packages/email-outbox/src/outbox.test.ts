import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtemp } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Outbox, OutboxConfig, validateRecipients, validateContent } from "./outbox.js";

async function make(over: Partial<OutboxConfig> = {}) {
  const dir = await mkdtemp(join(tmpdir(), "outbox-"));
  const codes: Record<string, string> = {};
  const box = new Outbox({
    dir, allowedDomains: ["example.com"], maxPerHour: 2, from: "Desk <desk@example.com>", live: false,
    onApprovalCode: (id, c) => { codes[id] = c; }, ...over,
  });
  return { box, codes };
}

test("recipients: allowlist and format", () => {
  assert.deepEqual(validateRecipients(["a@example.com"], ["example.com"]), ["a@example.com"]);
  assert.throws(() => validateRecipients(["a@evil.com"], ["example.com"]), /not allowed/);
  assert.throws(() => validateRecipients(["a@example.com"], []), /disabled/);
  assert.throws(() => validateRecipients(["a@example.com\nBcc: x@evil.com"], ["example.com"]), /Invalid/);
  assert.throws(() => validateRecipients([], ["example.com"]), /1 to 5/);
});

test("content: header injection in subject is rejected", () => {
  assert.throws(() => validateContent("Hi\r\nBcc: x@evil.com", "body"), /single line/);
  assert.throws(() => validateContent("", "body"), /Subject/);
});

test("send needs the right code, and the code is never in the draft", async () => {
  const { box, codes } = await make();
  const d = await box.createDraft({ to: ["a@example.com"], subject: "Hello", body: "Hi there" });
  assert.ok(!JSON.stringify(d).includes(codes[d.id]));
  await assert.rejects(box.send(d.id, "WRONG"), /does not match/);
  const sent = await box.send(d.id, codes[d.id].toLowerCase());
  assert.equal(sent.status, "sent");
  assert.equal(sent.dryRun, true);
  await assert.rejects(box.send(d.id, codes[d.id]), /already sent/);
});

test("hourly rate limit", async () => {
  const { box, codes } = await make({ maxPerHour: 1 });
  const a = await box.createDraft({ to: ["a@example.com"], subject: "1", body: "x" });
  const b = await box.createDraft({ to: ["a@example.com"], subject: "2", body: "x" });
  await box.send(a.id, codes[a.id]);
  await assert.rejects(box.send(b.id, codes[b.id]), /limit/);
});

test("live mode calls the provider once with the right payload", async () => {
  const calls: any[] = [];
  const fetchImpl = (async (url: string, init: any) => {
    calls.push({ url, init });
    return new Response(JSON.stringify({ id: "re_123" }), { status: 200 });
  }) as unknown as typeof fetch;
  const { box, codes } = await make({ live: true, apiKey: "k", fetchImpl });
  const d = await box.createDraft({ to: ["a@example.com"], subject: "Hello", body: "Body" });
  const sent = await box.send(d.id, codes[d.id]);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, "https://api.resend.com/emails");
  assert.equal(JSON.parse(calls[0].init.body).subject, "Hello");
  assert.equal(sent.providerId, "re_123");
  assert.equal(sent.dryRun, false);
});

test("provider failure leaves the draft unsent", async () => {
  const fetchImpl = (async () => new Response("no", { status: 500 })) as unknown as typeof fetch;
  const { box, codes } = await make({ live: true, apiKey: "k", fetchImpl });
  const d = await box.createDraft({ to: ["a@example.com"], subject: "Hello", body: "Body" });
  await assert.rejects(box.send(d.id, codes[d.id]), /provider error 500/);
  assert.equal((await box.get(d.id))?.status, "draft");
});

test("reject marks a draft and blocks sending", async () => {
  const { box, codes } = await make();
  const d = await box.createDraft({ to: ["a@example.com"], subject: "Hello", body: "Body" });
  await box.reject(d.id);
  await assert.rejects(box.send(d.id, codes[d.id]), /already rejected/);
});
