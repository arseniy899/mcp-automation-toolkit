"""Run adb safely and parse its output."""

import asyncio
import os
import re
from pathlib import Path
from typing import Any

from fastmcp.exceptions import ToolError

PACKAGE_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+")
SERIAL_RE = re.compile(r"[A-Za-z0-9._:\-]+")
PERMISSION_RE = re.compile(r"[A-Za-z][A-Za-z0-9_.]*")
# `adb shell` hands its arguments to a shell on the device, so only harmless characters may pass.
TEXT_RE = re.compile(r"[A-Za-z0-9 ._,@:\-]*")


def _check(pattern: re.Pattern[str], value: str, what: str) -> str:
    if not pattern.fullmatch(value):
        raise ToolError(f"Invalid {what}: {value!r}")
    return value


def check_package(value: str) -> str:
    return _check(PACKAGE_RE, value, "package name")


def check_serial(value: str) -> str:
    return _check(SERIAL_RE, value, "device serial")


def check_permission(value: str) -> str:
    return _check(PERMISSION_RE, value, "permission")


def check_text(value: str) -> str:
    return _check(TEXT_RE, value, "text")


def resolve_apk(value: str) -> str:
    """Only APKs inside ADB_APK_DIR can be installed, whatever path the caller sends."""
    root = os.environ.get("ADB_APK_DIR")
    if not root:
        raise ToolError("Installing is disabled. Set ADB_APK_DIR to the folder that holds your APKs.")
    folder = Path(root).resolve()
    path = (folder / value).resolve()
    if not path.is_relative_to(folder) or path.suffix != ".apk" or not path.is_file():
        raise ToolError("No such APK in ADB_APK_DIR.")
    return str(path)


async def adb_bytes(*args: str, serial: str | None = None, timeout: float = 30) -> bytes:  # noqa: ASYNC109
    """Run adb with an argument list. No shell on this machine, so no injection."""
    command = [os.environ.get("ADB_PATH") or "adb"]
    if serial is not None:
        command += ["-s", check_serial(serial)]
    try:
        process = await asyncio.create_subprocess_exec(
            *command,
            *args,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError as error:
        raise ToolError("adb was not found. Install Android platform-tools or set ADB_PATH.") from error
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout)
    except BaseException as error:
        if process.returncode is None:
            process.kill()
            await process.wait()
        if isinstance(error, TimeoutError):
            raise ToolError(f"adb did not finish within {timeout:g} seconds.") from error
        raise
    if process.returncode != 0:
        message = (stderr or stdout).decode(errors="replace").strip()
        raise ToolError(message[:2000] or f"adb failed with exit code {process.returncode}.")
    return stdout


async def adb(*args: str, serial: str | None = None, timeout: float = 30) -> str:  # noqa: ASYNC109
    return (await adb_bytes(*args, serial=serial, timeout=timeout)).decode(errors="replace").strip()


def parse_devices(output: str) -> list[dict[str, Any]]:
    """Parse `adb devices -l`."""
    devices = []
    for line in output.splitlines():
        parts = line.split()
        if len(parts) < 2 or line.startswith(("List of devices", "*")):
            continue
        details = dict(part.split(":", 1) for part in parts[2:] if ":" in part)
        devices.append({"serial": parts[0], "state": parts[1], "details": details})
    return devices


def parse_packages(output: str) -> list[str]:
    """Parse `pm list packages`."""
    return sorted(line.strip().removeprefix("package:") for line in output.splitlines() if line.strip())
