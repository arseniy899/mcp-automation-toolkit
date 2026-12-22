from .android_adb.server import SPEC as ANDROID
from .email_outbox.server import SPEC as OUTBOX
from .runtime import ServerSpec
from .sheets_crm.server import SPEC as CRM
from .support_desk.server import SPEC as DESK
from .ticket_triage.server import SPEC as TRIAGE

SERVERS: dict[str, ServerSpec] = {spec.slug: spec for spec in (CRM, DESK, TRIAGE, OUTBOX, ANDROID)}
