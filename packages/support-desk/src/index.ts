#!/usr/bin/env node
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { z } from "zod";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { DOCUMENT_TYPES, NOT_FOUND, appendTicket, loadJson, lookupCase, newTicketId, searchFaq, Case, Faq } from "./desk.js";

const here = fileURLToPath(new URL("..", import.meta.url));
const dataDir = process.env.DESK_DATA_DIR ?? join(here, "data");
const ticketsPath = process.env.DESK_TICKETS_FILE ?? join(dataDir, "tickets.jsonl");

const server = new McpServer({ name: "support-desk-mcp", version: "0.1.0" });
const text = (t: string) => ({ content: [{ type: "text" as const, text: t }] });
const fail = (e: unknown) => ({ isError: true, content: [{ type: "text" as const, text: e instanceof Error ? e.message : String(e) }] });

server.tool(
  "search_faq",
  "Find answers to common questions. Use this first. If nothing fits, offer a human handoff instead of guessing.",
  { query: z.string().min(2).max(300) },
  async ({ query }) => {
    try {
      const hits = searchFaq(await loadJson<Faq[]>(join(dataDir, "faq.json")), query);
      return text(hits.length ? hits.map((f) => `Q: ${f.question}\nA: ${f.answer}`).join("\n\n") : "No FAQ entry matches. Offer a human handoff.");
    } catch (e) { return fail(e); }
  }
);

server.tool(
  "get_case_status",
  "Look up the status of a customer's case. The customer must give both the case ID and the email on the case.",
  { caseId: z.string().max(50), email: z.string().email() },
  async ({ caseId, email }) => {
    try {
      const c = lookupCase(await loadJson<Case[]>(join(dataDir, "cases.json")), caseId, email);
      if (!c) return text(NOT_FOUND);
      return text(JSON.stringify({ id: c.id, title: c.title, status: c.status, updatedAt: c.updatedAt, note: c.note ?? null }, null, 2));
    } catch (e) { return fail(e); }
  }
);

server.tool(
  "request_document",
  `Create a document request ticket for staff to fulfil. Allowed types: ${DOCUMENT_TYPES.join(", ")}. Requires case ID and matching email.`,
  { caseId: z.string().max(50), email: z.string().email(), documentType: z.enum(DOCUMENT_TYPES) },
  async ({ caseId, email, documentType }) => {
    try {
      const c = lookupCase(await loadJson<Case[]>(join(dataDir, "cases.json")), caseId, email);
      if (!c) return text(NOT_FOUND);
      const id = newTicketId();
      await appendTicket(ticketsPath, { id, type: "document_request", caseId: c.id, detail: documentType, createdAt: new Date().toISOString() });
      return text(`Request ${id} created for ${documentType.replace(/_/g, " ")} on case ${c.id}. Staff will send it to the email on file.`);
    } catch (e) { return fail(e); }
  }
);

server.tool(
  "handoff_to_human",
  "Escalate to a human agent when the customer asks for one, is upset, or the question is outside the FAQ and case data.",
  { caseId: z.string().max(50).default("none"), reason: z.string().min(3).max(500) },
  async ({ caseId, reason }) => {
    try {
      const id = newTicketId();
      await appendTicket(ticketsPath, { id, type: "handoff", caseId, detail: reason, createdAt: new Date().toISOString() });
      return text(`Handoff ${id} created. A human agent will follow up.`);
    } catch (e) { return fail(e); }
  }
);

await server.connect(new StdioServerTransport());
