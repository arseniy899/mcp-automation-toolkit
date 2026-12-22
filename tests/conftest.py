import pytest

SETTINGS = [
    "SEED_SAMPLE_DATA", "READ_ONLY", "SHEETS_SPREADSHEET_ID", "CRM_CSV_PATH", "CRM_DATA_DIR",
    "DESK_DATA_DIR", "DESK_TICKETS_FILE", "TRIAGE_DATA_DIR", "TRIAGE_ESCALATIONS_FILE", "SLACK_WEBHOOK_URL",
    "OUTBOX_DIR", "OUTBOX_CODES_FILE", "EMAIL_ALLOWED_DOMAINS", "EMAIL_SEND_LIVE", "RESEND_API_KEY",
    "ADB_PATH", "ADB_APK_DIR", "PUBLIC_BASE_URL", "OAUTH_ISSUER", "OAUTH_JWKS_URI", "OAUTH_AUDIENCE",
]  # fmt: skip


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch, tmp_path):
    """Every test starts without settings, in its own folder, with the sample data available."""
    for name in SETTINGS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SEED_SAMPLE_DATA", "1")
