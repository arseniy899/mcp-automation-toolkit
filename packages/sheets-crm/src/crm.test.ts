import test from "node:test";
import assert from "node:assert/strict";
import { mkdtemp, readFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { CsvStore, SheetsStore, addContact, searchContacts, sanitizeCell, parseCsv, rowsToContacts, Store, Contact } from "./crm.js";

class MemStore implements Store {
  rows: Contact[] = [];
  async all() { return this.rows; }
  async append(c: Contact) { this.rows.push(c); }
}

test("csv parser handles quotes, commas and newlines", () => {
  const rows = parseCsv('name,notes\n"Doe, Jane","said ""hi""\nthen left"\nBob,ok\n');
  assert.deepEqual(rows, [["name", "notes"], ["Doe, Jane", 'said "hi"\nthen left'], ["Bob", "ok"]]);
});

test("addContact stores a contact and rejects duplicates and bad input", async () => {
  const s = new MemStore();
  const ok = await addContact(s, { name: "Ada Lovelace", email: "ada@example.com", company: "Analytical" });
  assert.equal(ok.ok, true);
  const dup = await addContact(s, { name: "Ada 2", email: "ADA@example.com" });
  assert.equal(dup.ok, false);
  const bad = await addContact(s, { name: "X", email: "nope" });
  assert.equal(bad.ok, false);
  assert.equal(s.rows.length, 1);
});

test("formula injection is neutralised", async () => {
  assert.equal(sanitizeCell("=HYPERLINK(\"http://evil\")"), "'=HYPERLINK(\"http://evil\")");
  assert.equal(sanitizeCell("+1 555"), "'+1 555");
  assert.equal(sanitizeCell("normal"), "normal");
});

test("search matches all terms across fields, exact email first", () => {
  const cs = rowsToContacts(parseCsv("name,email,phone,company,notes,added_at\nAda Lovelace,ada@example.com,,Analytical,pilot,\nAlan Turing,alan@example.com,,Bletchley,,\n"));
  assert.equal(searchContacts(cs, "ada analytical").length, 1);
  assert.equal(searchContacts(cs, "example.com").length, 2);
  assert.equal(searchContacts(cs, "nobody").length, 0);
  assert.equal(searchContacts(cs, "   ").length, 0);
});

test("CsvStore round-trips through a real file", async () => {
  const dir = await mkdtemp(join(tmpdir(), "crm-"));
  const path = join(dir, "c.csv");
  const store = new CsvStore(path);
  assert.deepEqual(await store.all(), []);
  await addContact(store, { name: 'Jo "J" Smith', email: "jo@example.com", notes: "a, b" });
  const all = await store.all();
  assert.equal(all.length, 1);
  assert.equal(all[0].name, 'Jo "J" Smith');
  assert.equal(all[0].notes, "a, b");
  assert.match(await readFile(path, "utf8"), /^name,email,phone,company,notes,added_at\n/);
});

test("SheetsStore talks to the Sheets REST API (mocked fetch)", async () => {
  const { generateKeyPairSync } = await import("node:crypto");
  const { privateKey } = generateKeyPairSync("rsa", { modulusLength: 2048, privateKeyEncoding: { type: "pkcs8", format: "pem" }, publicKeyEncoding: { type: "spki", format: "pem" } });
  const calls: { url: string; init?: RequestInit }[] = [];
  const fakeFetch = (async (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    if (url.startsWith("https://oauth2.googleapis.com/token")) return new Response(JSON.stringify({ access_token: "tok", expires_in: 3600 }));
    if (url.includes(":append")) return new Response("{}");
    return new Response(JSON.stringify({ values: [["name", "email", "phone", "company", "notes", "added_at"], ["Ada", "ada@example.com", "", "", "", ""]] }));
  }) as unknown as typeof fetch;
  const store = new SheetsStore("SHEET123", { client_email: "bot@x.iam.gserviceaccount.com", private_key: privateKey }, "Contacts!A:F", fakeFetch);
  const r = await addContact(store, { name: "Grace Hopper", email: "grace@example.com" });
  assert.equal(r.ok, true);
  const append = calls.find((c) => c.url.includes(":append"))!;
  assert.match(append.url, /SHEET123/);
  assert.equal((append.init!.headers as any).authorization, "Bearer tok");
  assert.equal(calls.filter((c) => c.url.includes("oauth2")).length, 1, "token is cached");
});
