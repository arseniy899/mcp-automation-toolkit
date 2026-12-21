# ticket-triage-mcp

Lets an AI assistant triage a helpdesk queue: classify tickets, score how much effort they need, suggest a priority, add tags and internal notes, and escalate to Slack.

## Tools
`list_tickets`, `get_ticket`, `analyze_ticket`, `set_priority`, `add_tags`, `add_internal_note`, `escalate`

## Safety
- Never sends anything to the customer. Internal notes only.
- Notes are sanitized and length-limited.
- `escalate` posts to Slack only if `SLACK_WEBHOOK_URL` is set; otherwise it logs to `escalations.jsonl`.

## Config
| Variable | Purpose |
|---|---|
| `TRIAGE_DATA_DIR` | Folder with `tickets.json` (default: bundled sample) |
| `TRIAGE_ESCALATIONS_FILE` | Where escalations are logged |
| `SLACK_WEBHOOK_URL` | Optional Slack incoming webhook |

## Status
The data layer is a JSON file. A Zendesk or Freshdesk adapter would replace `tickets.json` loading; that is not built or tested.
