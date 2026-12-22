import re
from typing import Annotated, Any, Literal

from fastmcp import FastMCP
from fastmcp.server.auth import AuthProvider
from fastmcp.utilities.types import Image
from pydantic import Field

from ..runtime import ServerSpec, new_server, scope_check
from .core import (
    adb,
    adb_bytes,
    check_package,
    check_permission,
    check_text,
    parse_devices,
    parse_packages,
    resolve_apk,
)

READ, CONTROL = "android:read", "android:control"

Serial = Annotated[
    str | None,
    Field(description="Device serial from list_devices. Optional when exactly one device is connected."),
]
Package = Annotated[str, Field(max_length=200, description="For example com.example.app")]
Pixel = Annotated[int, Field(ge=0, le=20_000)]


def build(auth: AuthProvider | None = None) -> FastMCP:
    server = new_server("android-adb", "Inspect and control Android devices and emulators over adb.", auth)
    needs = scope_check(auth)
    read = {"annotations": {"readOnlyHint": True}, "auth": needs(READ)}
    control = {"annotations": {"destructiveHint": False}, "auth": needs(CONTROL)}
    destructive = {"annotations": {"destructiveHint": True}, "auth": needs(CONTROL)}

    @server.tool(**read)
    async def list_devices() -> list[dict[str, Any]]:
        """List connected Android devices and emulators with state and model."""
        return parse_devices(await adb("devices", "-l"))

    @server.tool(**read)
    async def get_device_info(serial: Serial = None) -> dict[str, Any]:
        """Model, Android version, SDK level, ABI and battery level of a device."""
        props = {
            "model": "ro.product.model",
            "manufacturer": "ro.product.manufacturer",
            "androidVersion": "ro.build.version.release",
            "sdk": "ro.build.version.sdk",
            "abi": "ro.product.cpu.abi",
        }
        info: dict[str, Any] = {
            key: await adb("shell", "getprop", prop, serial=serial) for key, prop in props.items()
        }
        level = re.search(r"level:\s*(\d+)", await adb("shell", "dumpsys", "battery", serial=serial))
        info["batteryPercent"] = int(level[1]) if level else None
        return info

    @server.tool(**read)
    async def list_packages(
        serial: Serial = None,
        third_party_only: bool = True,
        contains: Annotated[str, Field(max_length=100)] = "",
    ) -> list[str]:
        """List installed packages, optionally only third-party ones or those containing a text."""
        only = ["-3"] if third_party_only else []
        packages = parse_packages(await adb("shell", "pm", "list", "packages", *only, serial=serial))
        return [name for name in packages if contains in name]

    @server.tool(**control)
    async def install_apk(
        apk: Annotated[str, Field(max_length=300, description="File name inside ADB_APK_DIR")],
        serial: Serial = None,
        replace: bool = True,
    ) -> str:
        """Install an APK from the server's APK folder, or reinstall it with replace=true."""
        flags = ["-r"] if replace else []
        return await adb("install", *flags, resolve_apk(apk), serial=serial, timeout=120)

    @server.tool(**control)
    async def launch_app(package: Package, serial: Serial = None) -> str:
        """Start an app through its launcher activity."""
        launcher = ["-c", "android.intent.category.LAUNCHER", "1"]
        return await adb("shell", "monkey", "-p", check_package(package), *launcher, serial=serial)

    @server.tool(**control)
    async def force_stop_app(package: Package, serial: Serial = None) -> str:
        """Force-stop an app."""
        await adb("shell", "am", "force-stop", check_package(package), serial=serial)
        return "stopped"

    @server.tool(**destructive)
    async def clear_app_data(package: Package, serial: Serial = None) -> str:
        """DESTRUCTIVE: wipe all data of an app, like a fresh install."""
        return await adb("shell", "pm", "clear", check_package(package), serial=serial)

    @server.tool(**control)
    async def grant_permission(
        package: Package,
        permission: Annotated[str, Field(description="For example android.permission.BLUETOOTH_CONNECT")],
        grant: bool = True,
        serial: Serial = None,
    ) -> str:
        """Grant a runtime permission to an app, or revoke it with grant=false."""
        verb = "grant" if grant else "revoke"
        await adb("shell", "pm", verb, check_package(package), check_permission(permission), serial=serial)
        return "granted" if grant else "revoked"

    @server.tool(**read)
    async def get_logcat(
        serial: Serial = None,
        lines: Annotated[int, Field(ge=1, le=2000)] = 200,
        min_priority: Literal["V", "D", "I", "W", "E", "F"] = "I",
        contains: Annotated[str, Field(max_length=200, description="Only keep lines with this text")] = "",
    ) -> str:
        """Return the last logcat lines, by minimum priority and optional text."""
        output = await adb("logcat", "-d", "-t", str(lines), f"*:{min_priority}", serial=serial)
        return (
            "\n".join(line for line in output.splitlines() if contains in line) or "(no matching log lines)"
        )

    @server.tool(**destructive)
    async def clear_logcat(serial: Serial = None) -> str:
        """Clear the device log, so the next get_logcat shows only new output."""
        await adb("logcat", "-c", serial=serial)
        return "cleared"

    @server.tool(**read)
    async def take_screenshot(serial: Serial = None) -> Image:
        """Capture the current screen as a PNG image."""
        return Image(data=await adb_bytes("exec-out", "screencap", "-p", serial=serial), format="png")

    @server.tool(**control)
    async def tap(x: Pixel, y: Pixel, serial: Serial = None) -> str:
        """Tap at screen coordinates, in pixels."""
        await adb("shell", "input", "tap", str(x), str(y), serial=serial)
        return f"tapped {x},{y}"

    @server.tool(**control)
    async def type_text(
        text: Annotated[str, Field(min_length=1, max_length=200)], serial: Serial = None
    ) -> str:
        """Type into the focused field. Only letters, digits, spaces and . _ , @ : - are allowed."""
        await adb("shell", "input", "text", check_text(text).replace(" ", "%s"), serial=serial)
        return "typed"

    @server.tool(**control)
    async def press_key(
        key: Literal["HOME", "BACK", "ENTER", "APP_SWITCH", "VOLUME_UP", "VOLUME_DOWN", "POWER"],
        serial: Serial = None,
    ) -> str:
        """Press a hardware key."""
        await adb("shell", "input", "keyevent", f"KEYCODE_{key}", serial=serial)
        return f"pressed {key}"

    return server


SPEC = ServerSpec(slug="android", title="Android adb", scopes=[READ, CONTROL], build=build)
