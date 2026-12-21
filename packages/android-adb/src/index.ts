#!/usr/bin/env node
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { z } from "zod";
import { adb, parseDevices, parsePackages, assertPackageName, assertSerial, assertPermission } from "./adb.js";

const server = new McpServer({ name: "android-adb-mcp", version: "0.1.0" });

const serialArg = z
  .string()
  .optional()
  .describe("Device serial from list_devices. Optional when exactly one device is connected.");

const text = (t: string) => ({ content: [{ type: "text" as const, text: t }] });
const fail = (e: unknown) => ({
  isError: true,
  content: [{ type: "text" as const, text: e instanceof Error ? e.message : String(e) }],
});

server.tool(
  "list_devices",
  "List connected Android devices and emulators with state and model.",
  {},
  async () => {
    try {
      const { stdout } = await adb(["devices", "-l"]);
      return text(JSON.stringify(parseDevices(stdout), null, 2));
    } catch (e) {
      return fail(e);
    }
  }
);

server.tool(
  "get_device_info",
  "Model, Android version, SDK level, ABI and battery level of a device.",
  { serial: serialArg },
  async ({ serial }) => {
    try {
      const s = assertSerial(serial);
      const prop = async (k: string) => (await adb(["shell", "getprop", k], { serial: s })).stdout.trim();
      const battery = (await adb(["shell", "dumpsys", "battery"], { serial: s })).stdout;
      const level = /level:\s*(\d+)/.exec(battery)?.[1];
      return text(
        JSON.stringify(
          {
            model: await prop("ro.product.model"),
            manufacturer: await prop("ro.product.manufacturer"),
            androidVersion: await prop("ro.build.version.release"),
            sdk: await prop("ro.build.version.sdk"),
            abi: await prop("ro.product.cpu.abi"),
            batteryPercent: level ? Number(level) : null,
          },
          null,
          2
        )
      );
    } catch (e) {
      return fail(e);
    }
  }
);

server.tool(
  "list_packages",
  "List installed packages, optionally only third-party apps and/or filtered by substring.",
  { serial: serialArg, thirdPartyOnly: z.boolean().default(true), filter: z.string().max(100).optional() },
  async ({ serial, thirdPartyOnly, filter }) => {
    try {
      const args = ["shell", "pm", "list", "packages", ...(thirdPartyOnly ? ["-3"] : [])];
      const { stdout } = await adb(args, { serial: assertSerial(serial) });
      let pkgs = parsePackages(stdout);
      if (filter) pkgs = pkgs.filter((p) => p.includes(filter));
      return text(pkgs.join("\n") || "(none)");
    } catch (e) {
      return fail(e);
    }
  }
);

server.tool(
  "install_apk",
  "Install (or reinstall with replace=true) an APK from a path on the machine running this server.",
  { serial: serialArg, apkPath: z.string().endsWith(".apk"), replace: z.boolean().default(true) },
  async ({ serial, apkPath, replace }) => {
    try {
      const args = ["install", ...(replace ? ["-r"] : []), apkPath];
      const { stdout } = await adb(args, { serial: assertSerial(serial), timeoutMs: 120_000 });
      return text(stdout.trim());
    } catch (e) {
      return fail(e);
    }
  }
);

server.tool(
  "launch_app",
  "Start an app by package name using its launcher activity.",
  { serial: serialArg, packageName: z.string() },
  async ({ serial, packageName }) => {
    try {
      const pkg = assertPackageName(packageName);
      const { stdout } = await adb(
        ["shell", "monkey", "-p", pkg, "-c", "android.intent.category.LAUNCHER", "1"],
        { serial: assertSerial(serial) }
      );
      return text(stdout.trim());
    } catch (e) {
      return fail(e);
    }
  }
);

server.tool(
  "force_stop_app",
  "Force-stop an app.",
  { serial: serialArg, packageName: z.string() },
  async ({ serial, packageName }) => {
    try {
      await adb(["shell", "am", "force-stop", assertPackageName(packageName)], { serial: assertSerial(serial) });
      return text("stopped");
    } catch (e) {
      return fail(e);
    }
  }
);

server.tool(
  "clear_app_data",
  "DESTRUCTIVE: wipe all data of an app (like a fresh install). Use for reproducing first-run bugs.",
  { serial: serialArg, packageName: z.string() },
  async ({ serial, packageName }) => {
    try {
      const { stdout } = await adb(["shell", "pm", "clear", assertPackageName(packageName)], {
        serial: assertSerial(serial),
      });
      return text(stdout.trim());
    } catch (e) {
      return fail(e);
    }
  }
);

server.tool(
  "grant_permission",
  "Grant or revoke a runtime permission for an app.",
  {
    serial: serialArg,
    packageName: z.string(),
    permission: z.string().describe("e.g. android.permission.BLUETOOTH_CONNECT"),
    grant: z.boolean().default(true),
  },
  async ({ serial, packageName, permission, grant }) => {
    try {
      await adb(
        ["shell", "pm", grant ? "grant" : "revoke", assertPackageName(packageName), assertPermission(permission)],
        { serial: assertSerial(serial) }
      );
      return text(grant ? "granted" : "revoked");
    } catch (e) {
      return fail(e);
    }
  }
);

server.tool(
  "get_logcat",
  "Return the last N logcat lines (default 200), optionally filtered by minimum priority and a tag or text filter.",
  {
    serial: serialArg,
    lines: z.number().int().min(1).max(2000).default(200),
    minPriority: z.enum(["V", "D", "I", "W", "E", "F"]).default("I"),
    contains: z.string().max(200).optional().describe("Only keep lines containing this text"),
  },
  async ({ serial, lines, minPriority, contains }) => {
    try {
      const { stdout } = await adb(["logcat", "-d", "-t", String(lines), `*:${minPriority}`], {
        serial: assertSerial(serial),
      });
      const out = contains ? stdout.split("\n").filter((l) => l.includes(contains)).join("\n") : stdout;
      return text(out.trim() || "(no matching log lines)");
    } catch (e) {
      return fail(e);
    }
  }
);

server.tool(
  "clear_logcat",
  "Clear the device log buffer, so the next get_logcat shows only new output.",
  { serial: serialArg },
  async ({ serial }) => {
    try {
      await adb(["logcat", "-c"], { serial: assertSerial(serial) });
      return text("cleared");
    } catch (e) {
      return fail(e);
    }
  }
);

server.tool(
  "take_screenshot",
  "Capture the current screen as a PNG image.",
  { serial: serialArg },
  async ({ serial }) => {
    try {
      const { execFile } = await import("node:child_process");
      const s = assertSerial(serial);
      const args = [...(s ? ["-s", s] : []), "exec-out", "screencap", "-p"];
      const buf: Buffer = await new Promise((resolve, reject) =>
        execFile(
          process.env.ADB_PATH ?? "adb",
          args,
          { encoding: "buffer", maxBuffer: 30 * 1024 * 1024, timeout: 30_000 },
          (err, stdout) => (err ? reject(err) : resolve(stdout as Buffer))
        )
      );
      return { content: [{ type: "image" as const, data: buf.toString("base64"), mimeType: "image/png" }] };
    } catch (e) {
      return fail(e);
    }
  }
);

server.tool(
  "tap",
  "Tap at screen coordinates (pixels).",
  { serial: serialArg, x: z.number().int().min(0), y: z.number().int().min(0) },
  async ({ serial, x, y }) => {
    try {
      await adb(["shell", "input", "tap", String(x), String(y)], { serial: assertSerial(serial) });
      return text(`tapped ${x},${y}`);
    } catch (e) {
      return fail(e);
    }
  }
);

server.tool(
  "type_text",
  "Type text into the focused field. Only letters, digits, spaces and basic punctuation are allowed.",
  { serial: serialArg, text: z.string().max(200).regex(/^[A-Za-z0-9 ._,@:\-]*$/) },
  async ({ serial, text: t }) => {
    try {
      await adb(["shell", "input", "text", t.replace(/ /g, "%s")], { serial: assertSerial(serial) });
      return text("typed");
    } catch (e) {
      return fail(e);
    }
  }
);

server.tool(
  "press_key",
  "Press a hardware key.",
  { serial: serialArg, key: z.enum(["HOME", "BACK", "ENTER", "APP_SWITCH", "VOLUME_UP", "VOLUME_DOWN", "POWER"]) },
  async ({ serial, key }) => {
    try {
      await adb(["shell", "input", "keyevent", `KEYCODE_${key}`], { serial: assertSerial(serial) });
      return text(`pressed ${key}`);
    } catch (e) {
      return fail(e);
    }
  }
);

const transport = new StdioServerTransport();
await server.connect(transport);
