# @mcp-toolkit/android-adb

MCP server for Android developers and testers: let an AI assistant list devices, install and launch apps, read logcat, take screenshots and tap through a flow.

Requires `adb` (Android platform-tools) on PATH, or set `ADB_PATH`.

Safety: all commands use `execFile` with validated arguments. `clear_app_data` is the only destructive tool and says so in its description. `type_text` accepts only simple characters.

Example prompts: "Install app-debug.apk on the emulator, launch it, and show me the last 50 error lines from logcat." / "Grant BLUETOOTH_CONNECT to com.example.app and take a screenshot."
