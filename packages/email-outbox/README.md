# email-outbox-mcp

Email automation with a human in the loop. The assistant writes drafts. A person reads them and gives the assistant a one-time approval code. Only then does the server send.

## Tools
`create_draft`, `list_drafts`, `get_draft`, `send_draft`, `reject_draft`

## Safety
- Dry run by default. Set `EMAIL_SEND_LIVE=1` and `RESEND_API_KEY` to really send.
- Only recipients on `EMAIL_ALLOWED_DOMAINS` are accepted. Empty list means nothing can be sent.
- Approval code is shown on the server console and stored hashed. The assistant never sees it.
- Subject and addresses with line breaks are rejected (header injection).
- Max `EMAIL_MAX_PER_HOUR` sends (default 10).

## Config
| Variable | Purpose |
|---|---|
| `EMAIL_ALLOWED_DOMAINS` | Comma separated recipient domains |
| `EMAIL_FROM` | Sender, must be a verified Resend domain for live mode |
| `RESEND_API_KEY` | Resend API key (live mode only) |
| `EMAIL_SEND_LIVE` | `1` to send for real |
| `OUTBOX_DIR` | Where drafts are stored |

## Status
Tested with a mocked provider and over MCP stdio in dry-run mode. A real Resend send has not been tested. The approval code is also written to `approval-codes.txt` in `OUTBOX_DIR` for convenience; if the assistant has file access to that folder, use console-only mode or a different folder.
