import { readFile, appendFile, writeFile } from "node:fs/promises";
import { createSign } from "node:crypto";

export const COLUMNS = ["name", "email", "phone", "company", "notes", "added_at"] as const;
export type Contact = Record<(typeof COLUMNS)[number], string>;

/** Storage backend. Deliberately has no delete or update: the server can only read and append. */
export interface Store {
  all(): Promise<Contact[]>;
  append(c: Contact): Promise<void>;
}

// ---------- CSV helpers ----------
export function csvEscape(v: string): string {
  return /[",\n\r]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v;
}

export function parseCsv(text: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [], cell = "", q = false;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (q) {
      if (ch === '"' && text[i + 1] === '"') { cell += '"'; i++; }
      else if (ch === '"') q = false;
      else cell += ch;
    } else if (ch === '"') q = true;
    else if (ch === ",") { row.push(cell); cell = ""; }
    else if (ch === "\n" || ch === "\r") {
      if (ch === "\r" && text[i + 1] === "\n") i++;
      row.push(cell); cell = "";
      if (row.some((c) => c !== "")) rows.push(row);
      row = [];
    } else cell += ch;
  }
  row.push(cell);
  if (row.some((c) => c !== "")) rows.push(row);
  return rows;
}

export function rowsToContacts(rows: string[][]): Contact[] {
  if (rows.length === 0) return [];
  const header = rows[0].map((h) => h.trim().toLowerCase());
  return rows.slice(1).map((r) => {
    const c = {} as Contact;
    for (const col of COLUMNS) c[col] = (r[header.indexOf(col)] ?? "").trim();
    return c;
  });
}

export class CsvStore implements Store {
  constructor(private path: string) {}
  async all() {
    try { return rowsToContacts(parseCsv(await readFile(this.path, "utf8"))); }
    catch (e: any) { if (e.code === "ENOENT") return []; throw e; }
  }
  async append(c: Contact) {
    let exists = true;
    try { await readFile(this.path, "utf8"); } catch { exists = false; }
    if (!exists) await writeFile(this.path, COLUMNS.join(",") + "\n");
    await appendFile(this.path, COLUMNS.map((k) => csvEscape(c[k])).join(",") + "\n");
  }
}

// ---------- Google Sheets backend (service account, no extra dependencies) ----------
const b64url = (b: Buffer | string) => Buffer.from(b).toString("base64url");

export class SheetsStore implements Store {
  private token?: { value: string; exp: number };
  constructor(
    private spreadsheetId: string,
    private sa: { client_email: string; private_key: string },
    private range = "Contacts!A:F",
    private fetchFn: typeof fetch = fetch
  ) {}

  private async accessToken(): Promise<string> {
    const now = Math.floor(Date.now() / 1000);
    if (this.token && this.token.exp - 60 > now) return this.token.value;
    const header = b64url(JSON.stringify({ alg: "RS256", typ: "JWT" }));
    const claim = b64url(JSON.stringify({
      iss: this.sa.client_email,
      scope: "https://www.googleapis.com/auth/spreadsheets",
      aud: "https://oauth2.googleapis.com/token",
      iat: now, exp: now + 3600,
    }));
    const sig = createSign("RSA-SHA256").update(`${header}.${claim}`).sign(this.sa.private_key).toString("base64url");
    const res = await this.fetchFn("https://oauth2.googleapis.com/token", {
      method: "POST",
      headers: { "content-type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({
        grant_type: "urn:ietf:params:oauth:grant-type:jwt-bearer",
        assertion: `${header}.${claim}.${sig}`,
      }),
    });
    if (!res.ok) throw new Error(`Google auth failed: ${res.status}`);
    const j = (await res.json()) as { access_token: string; expires_in: number };
    this.token = { value: j.access_token, exp: now + j.expires_in };
    return j.access_token;
  }

  private url(suffix = "") {
    return `https://sheets.googleapis.com/v4/spreadsheets/${this.spreadsheetId}/values/${encodeURIComponent(this.range)}${suffix}`;
  }

  async all() {
    const res = await this.fetchFn(this.url(), { headers: { authorization: `Bearer ${await this.accessToken()}` } });
    if (!res.ok) throw new Error(`Sheets read failed: ${res.status}`);
    const j = (await res.json()) as { values?: string[][] };
    return rowsToContacts(j.values ?? []);
  }

  async append(c: Contact) {
    const res = await this.fetchFn(this.url(":append?valueInputOption=RAW&insertDataOption=INSERT_ROWS"), {
      method: "POST",
      headers: { authorization: `Bearer ${await this.accessToken()}`, "content-type": "application/json" },
      body: JSON.stringify({ values: [COLUMNS.map((k) => c[k])] }),
    });
    if (!res.ok) throw new Error(`Sheets append failed: ${res.status}`);
  }
}

// ---------- Business logic ----------
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/** Neutralise spreadsheet formula injection: values that start with = + - @ are prefixed with an apostrophe. */
export function sanitizeCell(v: string): string {
  const t = v.trim().slice(0, 500);
  return /^[=+\-@]/.test(t) ? `'${t}` : t;
}

export function searchContacts(contacts: Contact[], query: string, limit = 10): Contact[] {
  const terms = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (terms.length === 0) return [];
  return contacts
    .map((c) => {
      const hay = COLUMNS.map((k) => c[k]).join(" ").toLowerCase();
      return { c, score: terms.every((t) => hay.includes(t)) ? terms.length + (c.email.toLowerCase() === query.toLowerCase() ? 5 : 0) : 0 };
    })
    .filter((x) => x.score > 0)
    .sort((a, b) => b.score - a.score)
    .slice(0, limit)
    .map((x) => x.c);
}

export type AddResult = { ok: true; contact: Contact } | { ok: false; reason: string };

export async function addContact(
  store: Store,
  input: { name: string; email: string; phone?: string; company?: string; notes?: string },
  now = new Date()
): Promise<AddResult> {
  if (!input.name.trim()) return { ok: false, reason: "Name is required." };
  if (!EMAIL_RE.test(input.email)) return { ok: false, reason: "Invalid email address." };
  const existing = await store.all();
  if (existing.some((c) => c.email.toLowerCase() === input.email.toLowerCase()))
    return { ok: false, reason: `A contact with email ${input.email} already exists.` };
  const contact: Contact = {
    name: sanitizeCell(input.name),
    email: input.email.trim(),
    phone: sanitizeCell(input.phone ?? ""),
    company: sanitizeCell(input.company ?? ""),
    notes: sanitizeCell(input.notes ?? ""),
    added_at: now.toISOString(),
  };
  await store.append(contact);
  return { ok: true, contact };
}
