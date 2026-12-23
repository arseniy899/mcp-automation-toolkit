# MCP Automation Toolkit

Five small, tested [Model Context Protocol](https://modelcontextprotocol.io) servers that let AI assistants such as Claude, ChatGPT or Cursor work with real business tools. Written in Python with [FastMCP](https://gofastmcp.com).

Run one on your own machine over stdio, or deploy them all for a team with Docker: OAuth sign-in, per-user permissions, and nginx with TLS in front.

| Server | What it does | Tools |
|---|---|---|
| `crm` | A Google Sheet (or CSV file) as a simple CRM. Reads and adds, never edits or deletes | `search_contacts`, `count_contacts`, `add_contact` |
| `desk` | First-line customer support | `search_faq`, `get_case_status`, `request_document`, `handoff_to_human` |
| `triage` | Helpdesk triage with an explainable effort score and Slack escalation. Never messages the customer | `list_tickets`, `get_ticket`, `analyze_ticket`, `set_priority`, `add_tags`, `add_internal_note`, `escalate` |
| `outbox` | Email with a human gate: the assistant drafts, a person releases it with a one-time code | `create_draft`, `list_drafts`, `get_draft`, `send_draft`, `reject_draft` |
| `android` | Inspect and control Android devices and emulators over `adb` | `list_devices`, `get_device_info`, `list_packages`, `install_apk`, `launch_app`, `force_stop_app`, `clear_app_data`, `grant_permission`, `get_logcat`, `clear_logcat`, `take_screenshot`, `tap`, `type_text`, `press_key` |

## Run one locally

You need [uv](https://docs.astral.sh/uv/). No sign-in is involved: the server runs as you, on your machine.

```bash
uv sync
claude mcp add crm --env SEED_SAMPLE_DATA=1 -- uv --directory "$PWD" run mcp-toolkit crm
```

For Claude Desktop, use the same command in `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "crm": {
      "command": "uv",
      "args": ["--directory", "/path/to/mcp-automation-toolkit", "run", "mcp-toolkit", "crm"],
      "env": { "SEED_SAMPLE_DATA": "1" }
    }
  }
}
```

`SEED_SAMPLE_DATA=1` starts with example data in `./data`. Leave it out for real data.

## Deploy for a team

You need Docker with Compose, about 3 GB of memory, and for real use a domain name.

```bash
deploy/init.sh https://mcp.example.com      # writes .env with random passwords, and a test certificate
docker compose up -d --build --wait
deploy/create-user.sh anna anna@example.com crm-read crm-write
```

Then add `https://mcp.example.com/crm/mcp` as a custom connector in Claude, or run:

```bash
claude mcp add --transport http crm https://mcp.example.com/crm/mcp
```

The assistant opens a sign-in page, the person logs in and agrees to the listed permissions, and the connection is ready.

To try it on your own machine, run `deploy/init.sh` without an address. It uses `https://localhost` with a self-signed certificate, which clients must be told to trust.

### How it fits together

```mermaid
flowchart LR
  client[AI assistant] -->|HTTPS| nginx
  nginx -->|/crm/mcp, /desk/mcp, ...| servers[MCP servers]
  nginx -->|/auth/realms/mcp| keycloak[Keycloak]
  servers -->|signing keys| keycloak
  keycloak --> postgres[(PostgreSQL)]
```

1. A call without a token gets `401` and a pointer to the server's metadata (RFC 9728).
2. The assistant finds Keycloak from there, registers itself, and sends the person to sign in with PKCE.
3. Keycloak issues a 10-minute token with only the scopes that the person's roles allow.
4. The server checks signature, issuer, expiry and audience, then the scope of the tool being called.

### Roles

Give each person only what they need: `deploy/create-user.sh <name> <email> <role>...`

| Role | Allows |
|---|---|
| `crm-read`, `crm-write` | Search contacts; add contacts |
| `desk-read`, `desk-write` | FAQ and case lookup; document requests and handoffs |
| `triage-read`, `triage-write` | Read and analyze tickets; change, tag and escalate them |
| `outbox-read`, `outbox-write`, `outbox-send` | Read drafts; write and reject them; send approved ones |
| `android-read`, `android-control` | Device info, logs, screenshots; control the device |
| `toolkit-admin` | Everything |

The `-read` role is needed to use a server at all. Tools a person may not use are not shown to their assistant.

The Keycloak admin console is not reachable from outside. Open a tunnel with `ssh -L 8081:localhost:8081 your-server`, go to `http://localhost:8081/auth/admin`, and sign in as `admin` with the password from `.env`.

### Before real use

- **Address.** Point the domain at the server, open ports 80 and 443, and choose `PUBLIC_BASE_URL` before the first start, because Keycloak stores it. If you tried the stack on localhost first, start clean: `docker compose down -v` deletes all its data, then delete `.env` and `deploy/certs/*.pem` and run `deploy/init.sh` again.
- **Certificate.** Set `ACME_EMAIL` in `.env` and run `deploy/certificate.sh` for a free Let's Encrypt certificate. Try it with `--staging` first, and then add `--force-renewal` to the first real run. To use your own certificate, put `fullchain.pem` and `privkey.pem` in `deploy/certs` and run `docker compose exec nginx nginx -s reload`.
- **Data.** Set `SEED_SAMPLE_DATA=0`.
- **Backups.** `deploy/backup.sh` saves users and all server data to one file while everything keeps running. `deploy/restore.sh <file> --yes` puts it back. Keep a copy of `.env` somewhere safe too.
- **Assistants.** Only assistants with a redirect address on localhost, claude.ai, claude.com or chatgpt.com can register. Change this under Clients > Client registration in the admin console.

Run the backup and the certificate renewal every day with `crontab -e`:

```cron
15 3 * * * cd /opt/mcp-automation-toolkit && deploy/backup.sh && deploy/certificate.sh
```

Old backups are not deleted, so clear them out or copy them elsewhere.

### Check a deployment

```bash
uv sync
SMOKE_PASSWORD=... uv run --no-sync deploy/smoke_test.py https://mcp.example.com anna crm
```

This signs in like a real MCP client and changes no business data. Add `SSL_CERT_FILE=deploy/certs/fullchain.pem` for a self-signed certificate. Run `uv sync` without it, because that setting would also block the package downloads.

### Use your own identity provider

Any provider that issues JWT access tokens works, for example Auth0 or Microsoft Entra ID. Set these on each server and leave Keycloak out:

| Variable | Meaning |
|---|---|
| `PUBLIC_BASE_URL` | Public address, for example `https://mcp.example.com` |
| `OAUTH_ISSUER` | Exact `iss` value in the tokens |
| `OAUTH_JWKS_URI` | Where the signing keys are |
| `OAUTH_AUDIENCE` | Expected `aud` value. Default: the server's own URL |
| `OAUTH_ALGORITHM` | Default `RS256` |

## Security choices

- **HTTP always needs OAuth.** The server refuses to start over HTTP without it. There is no switch to turn it off.
- **A token works on one server only,** because each server accepts only its own URL as the audience.
- **Strict sign-in.** PKCE with S256 is enforced. Implicit and password grants are off, refresh tokens are single-use, and repeated wrong passwords lock the account for a while.
- **Small attack surface.** nginx passes on only the MCP, sign-in and discovery paths, with rate limits. The server containers run without root, with a read-only file system and no Linux capabilities.
- **Audit log.** Every tool call is logged with user, client, tool and outcome, but never its arguments: `docker compose logs crm`.
- **No shell.** `adb` gets an argument list, and package names, serials, permissions and text are checked first. Only APKs in one folder can be installed.
- **Humans release email.** The approval code goes to the server log (`docker compose logs outbox`), never to the assistant. Five wrong codes reject the draft. Nothing is really sent until `EMAIL_SEND_LIVE=1`.
- **No leaks.** The desk gives the same answer for a wrong email and an unknown case. Formula injection into the sheet and Slack mentions from ticket text are neutralised.

## Settings

With Docker, set these in `.env`; [`.env.example`](.env.example) lists them all. Locally, set them as environment variables:

| Server | Variables |
|---|---|
| `crm` | `CRM_CSV_PATH`, or `SHEETS_SPREADSHEET_ID` with `GOOGLE_SERVICE_ACCOUNT_FILE` and optional `SHEETS_RANGE`. `READ_ONLY=1` removes `add_contact` |
| `desk` | `DESK_DATA_DIR` with `faq.json` and `cases.json` |
| `triage` | `TRIAGE_DATA_DIR` with `tickets.json`, optional `SLACK_WEBHOOK_URL` |
| `outbox` | `OUTBOX_DIR`, `EMAIL_ALLOWED_DOMAINS`, `EMAIL_FROM`, `EMAIL_MAX_PER_HOUR`, `EMAIL_SEND_LIVE`, `RESEND_API_KEY` |
| `android` | `ADB_PATH`, `ADB_APK_DIR` |

**Google Sheet:** share the sheet with the service account's email address. The columns are `name, email, phone, company, notes, added_at`. In Docker, put the key at `deploy/secrets/service-account.json`, readable by user ID 10001.

**Android in Docker:** the container uses the adb server on the Docker host, which owns the devices. That server only listens on localhost, so relay it to Docker's own network, then start the Android server:

```bash
adb start-server
socat TCP-LISTEN:5037,bind=172.17.0.1,fork,reuseaddr TCP:127.0.0.1:5037 &
docker compose --profile android up -d --build
```

Use your `docker0` address if it is not 172.17.0.1. Do not use `adb -a`: adb has no password, and that would open it to your whole network. If adb reports a version mismatch, install the same adb version on the host as in the container.

## Development

```bash
uv sync
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

Each server is a folder in `src/mcp_toolkit` with `core.py` (the logic) and `server.py` (the tools). To connect another system, replace the storage part: for example, a HubSpot CRM needs a class with the two methods of `Store` in `sheets_crm/core.py`.

**Not tested against live services:** a real Google Sheet, Slack, Resend or Android device. The tests use stand-ins for those. Identity providers other than Keycloak are also untested. Files are the storage for `desk`, `triage` and `outbox`, so run one container of each.

## License

MIT
