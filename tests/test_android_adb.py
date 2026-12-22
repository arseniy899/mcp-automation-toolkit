import json
import sys

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from mcp_toolkit.android_adb.core import (
    adb,
    check_package,
    check_permission,
    check_serial,
    check_text,
    parse_devices,
    parse_packages,
    resolve_apk,
)
from mcp_toolkit.android_adb.server import build


@pytest.fixture
def fake_adb(monkeypatch, tmp_path):
    """A stand-in adb that prints the arguments it got, or fails or hangs on request."""
    script = tmp_path / "adb"
    script.write_text(
        f"#!{sys.executable}\nimport json, sys, time\n"
        "args = sys.argv[1:]\n"
        "if 'screencap' in args: sys.stdout.buffer.write(b'\\x89PNG\\r\\n'); sys.exit()\n"
        "if 'hang' in args: time.sleep(30)\n"
        "if 'logcat' in args: print('I/App: hello\\nE/App: boom'); sys.exit()\n"
        "if 'offline' in args: print('error: device offline', file=sys.stderr); sys.exit(1)\n"
        "print(json.dumps(args))\n"
    )
    script.chmod(0o755)
    monkeypatch.setenv("ADB_PATH", str(script))


def test_parse_devices():
    output = """* daemon started successfully
List of devices attached
emulator-5554          device product:sdk_gphone64 model:Pixel_8 device:emu64a transport_id:1
R58M123ABC             unauthorized transport_id:2

"""
    first, second = parse_devices(output)
    assert first["serial"] == "emulator-5554" and first["state"] == "device"
    assert first["details"]["model"] == "Pixel_8"
    assert second["state"] == "unauthorized"
    assert parse_devices("List of devices attached\n\n") == []


def test_parse_packages():
    assert parse_packages("package:com.b\npackage:com.a\n") == ["com.a", "com.b"]


@pytest.mark.parametrize(
    ("check", "good", "bad"),
    [
        (check_package, "com.example.app", ["com.example; rm -rf /", "nodots", "com.example.app\n"]),
        (check_serial, "192.168.1.5:5555", ["a b", "", "x\n"]),
        (check_permission, "android.permission.CAMERA", ["x; y", "-g"]),
        (check_text, "Hello, a@b.c", ["$(reboot)", "a;b", "a\n", "`id`"]),
    ],
)
def test_validators(check, good, bad):
    assert check(good) == good
    for value in bad:
        with pytest.raises(ToolError, match="Invalid"):
            check(value)


def test_only_apks_in_the_folder_can_be_installed(monkeypatch, tmp_path):
    with pytest.raises(ToolError, match="disabled"):
        resolve_apk("app.apk")
    folder = tmp_path / "apks"
    folder.mkdir()
    (folder / "app.apk").touch()
    (tmp_path / "outside.apk").touch()
    (folder / "link.apk").symlink_to(tmp_path / "outside.apk")
    monkeypatch.setenv("ADB_APK_DIR", str(folder))
    assert resolve_apk("app.apk") == str(folder / "app.apk")
    for bad in ("../outside.apk", str(tmp_path / "outside.apk"), "link.apk", "missing.apk", "app.txt"):
        with pytest.raises(ToolError, match="No such APK"):
            resolve_apk(bad)


async def test_adb_arguments_errors_and_timeout(fake_adb):
    assert json.loads(await adb("shell", "x y", serial="emulator-5554")) == [
        "-s",
        "emulator-5554",
        "shell",
        "x y",
    ]
    with pytest.raises(ToolError, match="device offline"):
        await adb("offline")
    with pytest.raises(ToolError, match="did not finish"):
        await adb("hang", timeout=0.3)


async def test_missing_adb_is_a_clear_error(monkeypatch):
    monkeypatch.setenv("ADB_PATH", "/nonexistent/adb")
    with pytest.raises(ToolError, match="adb was not found"):
        await adb("devices")


async def test_server_tools(fake_adb):
    async with Client(build()) as client:
        assert len(await client.list_tools()) == 14
        launched = (await client.call_tool("launch_app", {"package": "com.example.app"})).data
        assert json.loads(launched)[:4] == ["shell", "monkey", "-p", "com.example.app"]
        log = await client.call_tool("get_logcat", {"contains": "boom"})
        assert log.data == "E/App: boom"
        (image,) = (await client.call_tool("take_screenshot")).content
        assert image.mime_type == "image/png"
        with pytest.raises(ToolError, match="Invalid text"):
            await client.call_tool("type_text", {"text": "a; reboot"})
