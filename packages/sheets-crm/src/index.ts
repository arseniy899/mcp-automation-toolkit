#!/usr/bin/env node
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { readFileSync } from "node:fs";
import { z } from "zod";
import { CsvStore, SheetsStore, Store, addContact, searchContacts } from "./crm.js";

function makeStore(): Store {
  const sheetId = process.env.SHEETS_SPREADSHEET_ID;
  if (sheetId) {
    const keyPath = process.env.GOOGLE_SERVICE_ACCOUNT_FILE;
    if (!keyPath) throw new Error("Set GOOGLE_SERVICE_ACCOUNT_FILE to the service account JSON path.");
    const sa = JSON.parse(readFileSync(keyPath, "utf8"));
    return new SheetsStore(sheetId, sa, process.env.SHEETS_RANGE ?? "Contacts!A:F");
  }
  return new CsvStore(process.env.CRM_CSV_PATH ?? "./contacts.csv");
}

const store = makeStore();
const readOnly = process.env.READ_ONLY === "1";
const server = new McpServer({ name: "sheets-crm-mcp", version: "0.1.0" });
const text = (t: string) => ({ content: [{ type: "text" as const, text: t }] });
const fail = (e: unknown) => ({ isError: true, content: [{ type: "text" as const, text: e instanceof Error ? e.message : String(e) }] });

server.tool(
  "search_contacts",
  "Search the CRM sheet. All words must match somewhere in the row (name, email, phone, company, notes).",
  { query: z.string().min(1).max(200), limit: z.number().int().min(1).max(50).default(10) },
  async ({ query, limit }) => {
    try {
      const hits = searchContacts(await store.all(), query, limit);
      return text(hits.length ? JSON.stringify(hits, null, 2) : "No matching contacts.");
    } catch (e) { return fail(e); }
  }
);

server.tool(
  "count_contacts",
  "Return how many contacts are in the CRM sheet.",
  {},
  async () => { try { return text(String((await store.all()).length)); } catch (e) { return fail(e); } }
);

if (!readOnly) {
  server.tool(
    "add_contact",
    "Add one new contact. Fails if the email already exists. This server cannot edit or delete rows.",
    {
      name: z.string().min(1).max(200),
      email: z.string().max(200),
      phone: z.string().max(50).optional(),
      company: z.string().max(200).optional(),
      notes: z.string().max(500).optional(),
    },
    async (input) => {
      try {
        const r = await addContact(store, input);
        return r.ok ? text(`Added ${r.contact.name} <${r.contact.email}>`) : fail(new Error(r.reason));
      } catch (e) { return fail(e); }
    }
  );
}

await server.connect(new StdioServerTransport());
