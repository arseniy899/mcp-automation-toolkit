import { execFile } from "node:child_process";
import { promisify } from "node:util";

const execFileAsync = promisify(execFile);

export const ADB = process.env.ADB_PATH ?? "adb";

/** Run adb with an argument array (never through a shell, so no injection). */
export async function adb(args: string[], opts: { serial?: string; timeoutMs?: number; maxBuffer?: number } = {}) {
  const full = opts.serial ? ["-s", opts.serial, ...args] : args;
  const { stdout, stderr } = await execFileAsync(ADB, full, {
    timeout: opts.timeoutMs ?? 30_000,
    maxBuffer: opts.maxBuffer ?? 10 * 1024 * 1024,
    encoding: "utf8",
  });
  return { stdout, stderr };
}

export interface Device {
  serial: string;
  state: string;
  details: Record<string, string>;
}

/** Parse the output of `adb devices -l`. */
export function parseDevices(output: string): Device[] {
  return output
    .split("\n")
    .slice(1)
    .map((l) => l.trim())
    .filter(Boolean)
    .map((line) => {
      const [serial, state, ...rest] = line.split(/\s+/);
      const details: Record<string, string> = {};
      for (const part of rest) {
        const i = part.indexOf(":");
        if (i > 0) details[part.slice(0, i)] = part.slice(i + 1);
      }
      return { serial, state, details };
    });
}

/** Parse `pm list packages` output into package names. */
export function parsePackages(output: string): string[] {
  return output
    .split("\n")
    .map((l) => l.trim().replace(/^package:/, ""))
    .filter(Boolean)
    .sort();
}

const PACKAGE_RE = /^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+$/;
export function assertPackageName(name: string): string {
  if (!PACKAGE_RE.test(name)) throw new Error(`Invalid package name: ${name}`);
  return name;
}

const SERIAL_RE = /^[A-Za-z0-9._:\-]+$/;
export function assertSerial(serial: string | undefined): string | undefined {
  if (serial !== undefined && !SERIAL_RE.test(serial)) throw new Error(`Invalid device serial: ${serial}`);
  return serial;
}

const PERMISSION_RE = /^[A-Za-z][A-Za-z0-9_.]*$/;
export function assertPermission(p: string): string {
  if (!PERMISSION_RE.test(p)) throw new Error(`Invalid permission: ${p}`);
  return p;
}
