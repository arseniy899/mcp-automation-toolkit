export type Status = "open" | "pending" | "solved";
export type Priority = "low" | "normal" | "high" | "urgent";
export const PRIORITIES: Priority[] = ["low", "normal", "high", "urgent"];
export const CATEGORIES = ["billing", "bug", "how_to", "account", "hardware", "other"] as const;
export type Category = (typeof CATEGORIES)[number];

export interface Message { from: "customer" | "agent"; text: string; at: string }
export interface Ticket {
  id: string; subject: string; requester: string; channel: "email" | "chat" | "phone";
  status: Status; priority: Priority; createdAt: string; messages: Message[];
  tags: string[]; internalNotes: string[];
}

const CATEGORY_WORDS: Record<Exclude<Category, "other">, string[]> = {
  billing: ["invoice", "refund", "charge", "charged", "payment", "billing", "subscription", "price"],
  bug: ["error", "crash", "bug", "broken", "not working", "doesn't work", "fails", "failed", "freezes"],
  how_to: ["how do i", "how can i", "how to", "where can i", "is it possible", "tutorial"],
  account: ["password", "login", "log in", "account", "sign in", "locked", "2fa", "email address"],
  hardware: ["device", "terminal", "printer", "battery", "scanner", "cable", "screen", "reader"],
};

/** Keyword classifier. Returns the category with most hits, or "other". */
export function classify(t: Pick<Ticket, "subject" | "messages">): { category: Category; hits: number } {
  const text = (t.subject + " " + t.messages.filter((m) => m.from === "customer").map((m) => m.text).join(" ")).toLowerCase();
  let best: Category = "other", bestHits = 0;
  for (const [cat, words] of Object.entries(CATEGORY_WORDS)) {
    const hits = words.filter((w) => text.includes(w)).length;
    if (hits > bestHits) { best = cat as Category; bestHits = hits; }
  }
  return { category: best, hits: bestHits };
}

const FRUSTRATION = ["again", "still", "third time", "second time", "frustrated", "unacceptable", "ridiculous", "waiting", "no answer", "no reply", "cancel", "refund", "disappointed", "worst"];

export interface EffortScore { score: number; level: "low" | "medium" | "high"; reasons: string[] }

/** Customer-effort score 0-100 from transparent signals. Each reason is returned so a human can check it. */
export function scoreEffort(t: Ticket, now = new Date()): EffortScore {
  const reasons: string[] = [];
  let score = 0;
  const cust = t.messages.filter((m) => m.from === "customer");
  const text = cust.map((m) => m.text).join(" ");
  const lower = text.toLowerCase();

  const repeats = Math.max(0, cust.length - 1);
  if (repeats > 0) { const p = Math.min(30, repeats * 10); score += p; reasons.push(`${cust.length} customer messages (+${p})`); }

  const frHits = FRUSTRATION.filter((w) => lower.includes(w));
  if (frHits.length) { const p = Math.min(30, frHits.length * 10); score += p; reasons.push(`frustration words: ${frHits.join(", ")} (+${p})`); }

  const letters = text.replace(/[^A-Za-z]/g, "");
  const upper = letters.replace(/[^A-Z]/g, "");
  if (letters.length >= 20 && upper.length / letters.length > 0.5) { score += 10; reasons.push("mostly capital letters (+10)"); }
  const bangs = (text.match(/!/g) ?? []).length;
  if (bangs >= 3) { score += 5; reasons.push(`${bangs} exclamation marks (+5)`); }

  const ageH = (now.getTime() - new Date(t.createdAt).getTime()) / 3_600_000;
  if (t.status !== "solved" && ageH > 24) { const p = Math.min(25, Math.floor(ageH / 24) * 10); score += p; reasons.push(`open for ${Math.floor(ageH)}h (+${p})`); }

  const lastAgent = [...t.messages].reverse().find((m) => m.from === "agent");
  if (!lastAgent && t.status !== "solved" && ageH > 4) { score += 10; reasons.push("no agent reply yet (+10)"); }

  score = Math.min(100, score);
  return { score, level: score >= 60 ? "high" : score >= 30 ? "medium" : "low", reasons };
}

/** Suggested priority; a human or the assistant can still override with set_priority. */
export function suggestPriority(category: Category, effort: EffortScore): Priority {
  if (effort.level === "high") return "urgent";
  if (category === "billing" && effort.level === "medium") return "high";
  if (category === "bug" && effort.level !== "low") return "high";
  if (effort.level === "medium") return "high";
  return category === "how_to" ? "low" : "normal";
}

export function sanitizeNote(s: string): string {
  return s.replace(/[\u0000-\u001f\u007f]+/g, " ").trim().slice(0, 1000);
}

export function slackPayload(t: Ticket, reason: string, effort: EffortScore) {
  return {
    text: `:rotating_light: Ticket ${t.id} escalated (${effort.level} effort, score ${effort.score})`,
    blocks: [
      { type: "section", text: { type: "mrkdwn", text: `*${t.subject.slice(0, 150)}*\nRequester: ${t.requester}\nReason: ${sanitizeNote(reason).slice(0, 300)}` } },
      { type: "context", elements: [{ type: "mrkdwn", text: effort.reasons.slice(0, 4).join(" · ") || "no effort signals" }] },
    ],
  };
}
