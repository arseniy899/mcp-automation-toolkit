import test from "node:test";
import assert from "node:assert/strict";
import { parseDevices, parsePackages, assertPackageName, assertSerial, assertPermission } from "./adb.js";

test("parseDevices reads serial, state and details", () => {
  const out = `List of devices attached
emulator-5554          device product:sdk_gphone64 model:Pixel_8 device:emu64a transport_id:1
R58M123ABC             unauthorized transport_id:2
`;
  const d = parseDevices(out);
  assert.equal(d.length, 2);
  assert.equal(d[0].serial, "emulator-5554");
  assert.equal(d[0].state, "device");
  assert.equal(d[0].details.model, "Pixel_8");
  assert.equal(d[1].state, "unauthorized");
});

test("parseDevices handles no devices", () => {
  assert.deepEqual(parseDevices("List of devices attached\n\n"), []);
});

test("parsePackages strips prefix and sorts", () => {
  assert.deepEqual(parsePackages("package:com.b\npackage:com.a\n"), ["com.a", "com.b"]);
});

test("package name validation", () => {
  assert.equal(assertPackageName("com.example.app"), "com.example.app");
  assert.throws(() => assertPackageName("com.example; rm -rf /"));
  assert.throws(() => assertPackageName("nodots"));
});

test("serial and permission validation", () => {
  assert.equal(assertSerial("emulator-5554"), "emulator-5554");
  assert.equal(assertSerial("192.168.1.5:5555"), "192.168.1.5:5555");
  assert.equal(assertSerial(undefined), undefined);
  assert.throws(() => assertSerial("a b"));
  assert.equal(assertPermission("android.permission.CAMERA"), "android.permission.CAMERA");
  assert.throws(() => assertPermission("x; y"));
});
