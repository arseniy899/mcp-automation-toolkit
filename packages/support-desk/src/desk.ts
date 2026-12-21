import { readFile, appendFile } from "node:fs/promises";

export interface Faq { id: string; question: string; answer: string; tags: string[] }
export interface Case {
  id: string; customerEmail: string; title: string;
  status: "received" | "in_review" | "waiting_for_customer" | "completed";
  updatedAt: string; note?: string;
}
export interface Ticket { id: string; type: "document_request" | "handoff"; caseId: string; detail: string; createdAt: string }

export const DOCUMENT_TYPES = ["report_copy", "invoice", "confirmation_letter", "receipt"] as const;
export type DocumentType = (typeof DOCUMENT_TYPES)[number];

const STOP = new Set(["the", "a", "an", "is", "are", "my", "to", "of", "and", "or", "how", "do", "i", "can", "what", "for", "in", "on", "it"]);
export const tokenize = (s: string) => s.toLowerCase().split(/[^a-z0-9]+/).filter((w) => w && !STOP.has(w));

/** Rank FAQ entries by keyword overlap (question weighted 3x, tags 2x, answer 1x). */
export function searchFaq(faqs: Faq[], query: string, limit = 3): Faq[] {
  const q = new Set(tokenize(query));
  if (q.size === 0) return [];
  return faqs
    .map((f) => {
      const qs = new Set(tokenize(f.question)), as = new Set(tokenize(f.answer)), ts = new Set(f.tags.flatMap(tokenize));
      let score = 0;
      for (const w of q) score += (qs.has(w) ? 3 : 0) + (ts.has(w) ? 2 : 0) + (as.has(w) ? 1 : 0);
      return { f, score };
    })
    .filter((x) => x.score > 0)
    .sort((a, b) => b.score - a.score)
    .slice(0, limit)
    .map((x) => x.f);
}

/** A case is only revealed when the email matches. Same message for "not found" and "wrong email" to avoid leaking which case ids exist. */
export function lookupCase(cases: Case[], caseId: string, email: string): Case | undefined {
  const c = cases.find((x) => x.id.toLowerCase() === caseId.trim().toLowerCase());
  if (!c || c.customerEmail.toLowerCase() !== email.trim().toLowerCase()) return undefined;
  return c;
}

export const NOT_FOUND = "No case found for that case ID and email. Please check both, or ask for a human agent.";

export async function loadJson<T>(path: string): Promise<T> {
  return JSON.parse(await readFile(path, "utf8")) as T;
}

let counter = 0;
export function newTicketId(now = new Date()) {
  counter = (counter + 1) % 1000;
  return `T-${now.toISOString().slice(0, 10).replace(/-/g, "")}-${String(counter).padStart(3, "0")}-${Math.random().toString(36).slice(2, 6)}`;
}

export async function appendTicket(path: string, t: Ticket) {
  await appendFile(path, JSON.stringify(t) + "\n");
}
