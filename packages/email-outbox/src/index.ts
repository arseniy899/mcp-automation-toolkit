#!/usr/bin/env node
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { z } from "zod";
import { appendFile, mkdir } from "node:fs/promises";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { Outbox } from "./outbox.js";

const here = fileURLToPath(new URL("..", import.meta.url));
const dir = process.env.OUTBOX_DIR ?? join(here, "data");
const outbox = new Outbox({
  dir,
  allowedDomains: (process.env.EMAIL_ALLOWED_DOMAINS ?? "").split(","),
  maxPerHour: Number(process.env.EMAIL_MAX_PER_HOUR ?? 10),
  from: process.env.EMAIL_FROM ?? "Outbox <onboarding@resend.dev>",
  apiKey: process.env.RESEND_API_KEY,
  live: process.env.EMAIL_SEND_LIVE === "1",
  onApprovalCode: (id, code) => {
    // Shown on the server console (stderr) for the human. Never returned to the assistant.
    console.error(`[email-outbox] approval code for ${id}: ${code}`);
    void mkdir(dir, { recursive: true }).then(() => appendFile(join(dir, "approval-codes.txt"), `${id}\t${code}\n`));
  },
});

const server = new McpServer({ name: "email-outbox-mcp", version: "0.1.0" });
const text = (t: string) => ({ content: [{ type: "text" as const, text: t }] });
const fail = (e: unknown) => ({ isError: true, content: [{ type: "text" as const, text: e instanceof Error ? e.message : String(e) }] });
const view = (d: { id: string; to: string[]; subject: string; body?: string; status: string; dryRun?: boolean }) => JSON.stringify(d, null, 2);

server.tool(
  "create_draft",
  "Write an email draft. Nothing is sent. A human must read it and give you the approval code before send_draft works.",
  { to: z.array(z.string()).min(1).max(5), subject: z.string().max(200), body: z.string().max(20000) },
  async (a) => {
    try {
      const d = await outbox.createDraft(a);
      return text(`Draft ${d.id} saved. Ask the human to review it and give you the approval code from the server console.`);
    } catch (e) { return fail(e); }
  }
);

server.tool(
  "list_drafts",
  "List drafts by status (draft, sent, rejected).",
  { status: z.enum(["draft", "sent", "rejected"]).optional() },
  async ({ status }) => {
    try {
      const l = await outbox.list(status);
      return text(l.length ? l.map((d) => `${d.id}  ${d.status}  to ${d.to.join(", ")}  "${d.subject}"`).join("\n") : "No drafts.");
    } catch (e) { return fail(e); }
  }
);

server.tool(
  "get_draft",
  "Show one draft in full so the human can review it.",
  { id: z.string().max(40) },
  async ({ id }) => {
    try {
      const d = await outbox.get(id);
      return d ? text(view(d)) : fail(new Error("Draft not found."));
    } catch (e) { return fail(e); }
  }
);

server.tool(
  "send_draft",
  `Send an approved draft. Requires the approval code the human got from the console. ${process.env.EMAIL_SEND_LIVE === "1" ? "Live mode: the email is really sent." : "Dry-run mode: nothing leaves the machine."}`,
  { id: z.string().max(40), approvalCode: z.string().max(20) },
  async ({ id, approvalCode }) => {
    try {
      const d = await outbox.send(id, approvalCode);
      return text(d.dryRun ? `Dry run: ${d.id} marked as sent, no email left the machine.` : `Sent ${d.id}.`);
    } catch (e) { return fail(e); }
  }
);

server.tool(
  "reject_draft",
  "Discard a draft the human does not want to send.",
  { id: z.string().max(40) },
  async ({ id }) => {
    try { await outbox.reject(id); return text(`Draft ${id} rejected.`); } catch (e) { return fail(e); }
  }
);

await server.connect(new StdioServerTransport());
