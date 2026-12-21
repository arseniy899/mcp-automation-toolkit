import { createHash, randomBytes, timingSafeEqual } from "node:crypto";
import { mkdir, readFile, writeFile, appendFile } from "node:fs/promises";
import { join } from "node:path";

export interface Draft {
  id: string;
  to: string[];
  subject: string;
  body: string;
  status: "draft" | "sent" | "rejected";
  createdAt: string;
  codeHash: string;
  sentAt?: string;
  providerId?: string;
  dryRun?: boolean;
}

export interface OutboxConfig {
  dir: string;
  allowedDomains: string[]; // empty = nobody can be emailed
  maxPerHour: number;
  from: string;
  apiKey?: string;
  live: boolean; // false = dry run, nothing leaves the machine
  fetchImpl?: typeof fetch;
  onApprovalCode?: (id: string, code: string) => void;
  now?: () => Date;
}

const EMAIL_RE = /^[^\s@<>",;]+@([A-Za-z0-9-]+\.)+[A-Za-z]{2,}$/;

export function hasLineBreak(s: string): boolean {
  return /[\r\n\u2028\u2029]/.test(s);
}

export function validateRecipients(to: string[], allowedDomains: string[]): string[] {
  if (to.length === 0 || to.length > 5) throw new Error("Provide 1 to 5 recipients.");
  const allow = allowedDomains.map((d) => d.toLowerCase().trim()).filter(Boolean);
  if (allow.length === 0) throw new Error("EMAIL_ALLOWED_DOMAINS is empty: sending is disabled until you list allowed recipient domains.");
  return to.map((raw) => {
    const addr = raw.trim();
    if (hasLineBreak(addr) || !EMAIL_RE.test(addr)) throw new Error(`Invalid recipient: ${JSON.stringify(raw)}`);
    const domain = addr.split("@")[1].toLowerCase();
    if (!allow.includes(domain)) throw new Error(`Recipient domain not allowed: ${domain}`);
    return addr;
  });
}

export function validateContent(subject: string, body: string): void {
  if (hasLineBreak(subject)) throw new Error("Subject must be a single line.");
  if (subject.trim().length < 1 || subject.length > 200) throw new Error("Subject must be 1 to 200 characters.");
  if (body.trim().length < 1 || body.length > 20000) throw new Error("Body must be 1 to 20000 characters.");
}

export const hashCode = (code: string) => createHash("sha256").update(code).digest("hex");

export function codesMatch(code: string, hash: string): boolean {
  const a = Buffer.from(hashCode(code.trim().toUpperCase()), "hex");
  const b = Buffer.from(hash, "hex");
  return a.length === b.length && timingSafeEqual(a, b);
}

export class Outbox {
  constructor(private cfg: OutboxConfig) {}
  private get file() { return join(this.cfg.dir, "drafts.json"); }
  private now() { return (this.cfg.now ?? (() => new Date()))(); }

  private async load(): Promise<Draft[]> {
    try { return JSON.parse(await readFile(this.file, "utf8")) as Draft[]; }
    catch (e: any) { if (e.code === "ENOENT") return []; throw e; }
  }
  private async save(d: Draft[]) {
    await mkdir(this.cfg.dir, { recursive: true });
    await writeFile(this.file, JSON.stringify(d, null, 2));
  }

  async createDraft(input: { to: string[]; subject: string; body: string }): Promise<Draft> {
    const to = validateRecipients(input.to, this.cfg.allowedDomains);
    validateContent(input.subject, input.body);
    const code = randomBytes(4).toString("hex").toUpperCase();
    const draft: Draft = {
      id: "DRAFT-" + randomBytes(3).toString("hex").toUpperCase(),
      to, subject: input.subject.trim(), body: input.body,
      status: "draft", createdAt: this.now().toISOString(), codeHash: hashCode(code),
    };
    const all = await this.load();
    all.push(draft);
    await this.save(all);
    // The code goes to the human, never back to the assistant.
    this.cfg.onApprovalCode?.(draft.id, code);
    return draft;
  }

  async list(status?: Draft["status"]): Promise<Draft[]> {
    return (await this.load()).filter((d) => !status || d.status === status);
  }

  async get(id: string): Promise<Draft | undefined> {
    return (await this.load()).find((d) => d.id === id);
  }

  async reject(id: string): Promise<void> {
    const all = await this.load();
    const d = all.find((x) => x.id === id);
    if (!d) throw new Error("Draft not found.");
    if (d.status !== "draft") throw new Error(`Draft is already ${d.status}.`);
    d.status = "rejected";
    await this.save(all);
  }

  async send(id: string, code: string): Promise<Draft> {
    const all = await this.load();
    const d = all.find((x) => x.id === id);
    if (!d) throw new Error("Draft not found.");
    if (d.status !== "draft") throw new Error(`Draft is already ${d.status}.`);
    if (!codesMatch(code, d.codeHash)) throw new Error("Approval code does not match. Ask the human for the code shown on the server console.");

    const hourAgo = this.now().getTime() - 3600_000;
    const recent = all.filter((x) => x.status === "sent" && x.sentAt && new Date(x.sentAt).getTime() > hourAgo).length;
    if (recent >= this.cfg.maxPerHour) throw new Error(`Hourly send limit reached (${this.cfg.maxPerHour}).`);

    // Re-validate at send time in case the allowlist changed since drafting.
    validateRecipients(d.to, this.cfg.allowedDomains);

    if (this.cfg.live) {
      if (!this.cfg.apiKey) throw new Error("RESEND_API_KEY is not set.");
      const f = this.cfg.fetchImpl ?? fetch;
      const res = await f("https://api.resend.com/emails", {
        method: "POST",
        headers: { Authorization: `Bearer ${this.cfg.apiKey}`, "Content-Type": "application/json" },
        body: JSON.stringify({ from: this.cfg.from, to: d.to, subject: d.subject, text: d.body }),
      });
      if (!res.ok) throw new Error(`Email provider error ${res.status}`);
      const json = (await res.json().catch(() => ({}))) as { id?: string };
      d.providerId = json.id;
      d.dryRun = false;
    } else {
      d.dryRun = true;
    }
    d.status = "sent";
    d.sentAt = this.now().toISOString();
    await this.save(all);
    await appendFile(join(this.cfg.dir, "sent.log"), `${d.sentAt}\t${d.id}\t${d.to.join(",")}\t${d.dryRun ? "dry-run" : "sent"}\n`);
    return d;
  }
}
