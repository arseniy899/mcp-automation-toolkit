# MCP Automation Toolkit

Three small, tested [Model Context Protocol](https://modelcontextprotocol.io) servers that let AI assistants such as Claude, ChatGPT or Cursor work with real business tools. Each runs locally over stdio, validates every input, and keeps destructive actions out of reach.

| Package | What it does | Tools |
|---|---|---|
| [`android-adb`](packages/android-adb) | Inspect and control Android devices and emulators over `adb` | `list_devices`, `get_device_info`, `list_packages`, `install_apk`, `launch_app`, `force_stop_app`, `clear_app_data`, `grant_permission`, `get_logcat`, `clear_logcat`, `take_screenshot`, `tap`, `type_text`, `press_key` |
| [`sheets-crm`](packages/sheets-crm) | Use a Google Sheet (or CSV) as a simple CRM. Read and append only, no delete, no bulk edit | `search_contacts`, `count_contacts`, `add_contact` |
| [`support-desk`](packages/support-desk) | First-line customer support: FAQ search, case status, document requests, human handoff | `search_faq`, `get_case_status`, `request_document`, `handoff_to_human` |
| [`ticket-triage`](packages/ticket-triage) | Helpdesk triage: classify, explainable effort score, priority, internal notes, Slack escalation. Never messages the customer | `list_tickets`, `get_ticket`, `analyze_ticket`, `set_priority`, `add_tags`, `add_internal_note`, `escalate` |
| [`email-outbox`](packages/email-outbox) | Email with a human gate: the assistant drafts, a person gives a one-time code, then it sends. Allowlist, rate limit, dry run by default | `create_draft`, `list_drafts`, `get_draft`, `send_draft`, `reject_draft` |

## Quick start

```bash
npm install
npm run build
npm test
```

Add a server to Claude Desktop (`claude_desktop_config.json`) or Claude Code (`claude mcp add`):

```json
{
  "mcpServers": {
    "sheets-crm": {
      "command": "node",
      "args": ["/path/to/mcp-automation-toolkit/packages/sheets-crm/dist/index.js"],
      "env": {
        "SHEETS_SPREADSHEET_ID": "your-sheet-id",
        "GOOGLE_SERVICE_ACCOUNT_FILE": "/path/to/service-account.json"
      }
    }
  }
}
```

## Design choices

- **Safe by construction.** Commands run through `execFile` with argument arrays (no shell), and package names, serials, permissions and text are validated before use.
- **Least privilege.** The CRM server has no delete or update path and has a `READ_ONLY=1` mode. Spreadsheet formula injection (`=`, `+`, `-`, `@`) is neutralised on write.
- **No data leaks.** The support desk reveals a case only when the case ID and email both match, and returns the same message for "wrong email" and "no such case".
- **Few dependencies.** Google Sheets access uses a service-account JWT and plain `fetch`, with no heavy SDK.
- **Tested.** Unit tests cover parsing, validation, search ranking, CSV round trips and a mocked Google Sheets API. Each server was also exercised over the real MCP stdio protocol.

## Configuration

**android-adb:** `ADB_PATH` (default `adb`). Needs Android platform-tools installed.

**sheets-crm:**
- `SHEETS_SPREADSHEET_ID` and `GOOGLE_SERVICE_ACCOUNT_FILE` use a Google Sheet. Share the sheet with the service account's email. Optional `SHEETS_RANGE` (default `Contacts!A:F`).
- Without them, `CRM_CSV_PATH` (default `./contacts.csv`) is used. See `packages/sheets-crm/data/contacts.sample.csv`.
- `READ_ONLY=1` hides `add_contact`.
- Columns: `name, email, phone, company, notes, added_at`.

**support-desk:** `DESK_DATA_DIR` (default `packages/support-desk/data`, holding `faq.json` and `cases.json`) and `DESK_TICKETS_FILE` (default `data/tickets.jsonl`, where requests and handoffs are appended as JSON lines).

## Adapting this to your business

The servers are intentionally small. Typical customisations: swap the FAQ and case JSON for your database or helpdesk API, add more document types, or point the CRM at HubSpot or Airtable by implementing the two-method `Store` interface.

## License

MIT
