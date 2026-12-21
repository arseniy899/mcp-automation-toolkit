#!/usr/bin/env node
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { z } from "zod";
import { readFile, writeFile, appendFile } from "node:fs/promises";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { PRIORITIES, Ticket, classify, scoreEffort, suggestPriority, sanitizeNote, slackPayload } from "./triage.js";

const here = fileURLToPath(new URL("..", import.meta.url));
const dataDir = process.env.TRIAGE_DATA_DIR ?? join(here, "data");
const ticketsPath = join(dataDir, "tickets.json");
const escalationsPath = process.env.TRIAGE_ESCALATIONS_FILE ?? join(dataDir, "escalations.jsonl");
const slackUrl = process.env.SLACK_WEBHOOK_URL;

const load = async () => JSON.parse(await readFile(ticketsPath, "utf8")) as Ticket[];
const save = (t: Ticket[]) => writeFile(ticketsPath, JSON.stringify(t, null, 2));
const find = (ts: Ticket[], id: string) => ts.find((t) => t.id.toLowerCase() === id.toLowerCase());

const text = (t: string) => ({ content: [{ type: "text" as const, text: t }] });
const json = (v: unknown) => text(JSON.stringify(v, null, 2));
const fail = (e: unknown) => ({ isError: true, content: [{ type: "text" as const, text: e instanceof Error ? e.message : String(e) }] });
const summary = (t: Ticket) => ({ id: t.id, subject: t.subject, status: t.status, priority: t.priority, requester: t.requester, tags: t.tags, messages: t.messages.length, createdAt: t.createdAt });

const server = new McpServer({ name: "ticket-triage-mcp", version: "0.1.0" });

server.tool("list_tickets", "List tickets, newest first, optionally filtered by status.",
  { status: z.enum(["open", "pending", "solved"]).optional(), limit: z.number().int().min(1).max(100).default(20) },
  async ({ status, limit }) => {
    try {
      const ts = (await load()).filter((t) => !status || t.status === status).sort((a, b) => b.createdAt.localeCompare(a.createdAt));
      return json(ts.slice(0, limit).map(summary));
    } catch (e) { return fail(e); }
  });

server.tool("get_ticket", "Full ticket with messages and internal notes.", { id: z.string().max(40) }, async ({ id }) => {
  try { const t = find(await load(), id); return t ? json(t) : fail(new Error("Ticket not found.")); } catch (e) { return fail(e); }
});

server.tool("analyze_ticket",
  "Classify a ticket, score customer effort (0-100, with the reasons) and suggest a priority. Read-only.",
  { id: z.string().max(40) },
  async ({ id }) => {
    try {
      const t = find(await load(), id);
      if (!t) return fail(new Error("Ticket not found."));
      const { category } = classify(t);
      const effort = scoreEffort(t);
      return json({ id: t.id, category, effort, suggestedPriority: suggestPriority(category, effort), currentPriority: t.priority });
    } catch (e) { return fail(e); }
  });

server.tool("set_priority", "Change a ticket's priority.", { id: z.string().max(40), priority: z.enum(PRIORITIES as [string, ...string[]]) },
  async ({ id, priority }) => {
    try {
      const ts = await load(); const t = find(ts, id);
      if (!t) return fail(new Error("Ticket not found."));
      t.priority = priority as Ticket["priority"]; await save(ts);
      return text(`${t.id} priority set to ${priority}`);
    } catch (e) { return fail(e); }
  });

server.tool("add_tags", "Add tags (category names are allowed, e.g. billing).", { id: z.string().max(40), tags: z.array(z.string().regex(/^[a-z0-9_-]{1,30}$/)).min(1).max(10) },
  async ({ id, tags }) => {
    try {
      const ts = await load(); const t = find(ts, id);
      if (!t) return fail(new Error("Ticket not found."));
      t.tags = [...new Set([...t.tags, ...tags])]; await save(ts);
      return text(`${t.id} tags: ${t.tags.join(", ")}`);
    } catch (e) { return fail(e); }
  });

server.tool("add_internal_note", "Add a note visible to staff only. This server cannot message the customer.", { id: z.string().max(40), note: z.string().min(1).max(1000) },
  async ({ id, note }) => {
    try {
      const ts = await load(); const t = find(ts, id);
      if (!t) return fail(new Error("Ticket not found."));
      t.internalNotes.push(`${new Date().toISOString()} ${sanitizeNote(note)}`); await save(ts);
      return text("note added");
    } catch (e) { return fail(e); }
  });

server.tool("escalate", "Escalate a ticket: sets it to urgent, logs the escalation and posts to Slack when SLACK_WEBHOOK_URL is set.",
  { id: z.string().max(40), reason: z.string().min(3).max(300) },
  async ({ id, reason }) => {
    try {
      const ts = await load(); const t = find(ts, id);
      if (!t) return fail(new Error("Ticket not found."));
      const effort = scoreEffort(t);
      t.priority = "urgent"; await save(ts);
      await appendFile(escalationsPath, JSON.stringify({ id: t.id, reason: sanitizeNote(reason), effort, at: new Date().toISOString() }) + "\n");
      let slack = "Slack not configured (logged only).";
      if (slackUrl) {
        const res = await fetch(slackUrl, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(slackPayload(t, reason, effort)) });
        slack = res.ok ? "Posted to Slack." : `Slack post failed (${res.status}); escalation is logged.`;
      }
      return text(`${t.id} escalated to urgent. ${slack}`);
    } catch (e) { return fail(e); }
  });

await server.connect(new StdioServerTransport());
