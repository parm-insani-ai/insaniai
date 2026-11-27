"""Mock email adapter — writes outbound messages to a dev inbox file.

Live providers (Postmark/Resend) implement the same `send(payload)` call.
Nothing outbound leaves the machine when EMAIL_PROVIDER=mock.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from insani_api.core.config import settings
from insani_api.core.logging import logger

_DEV_INBOX = Path("/tmp/insani_dev_inbox.jsonl")


async def send(payload: dict[str, Any]) -> dict[str, Any]:
    """Pretend to send an email. Returns a fake external_message_id."""
    record = {
        "ts": time.time(),
        "to": payload.get("to"),
        "from": payload.get("from", settings.email_from),
        "subject": payload.get("subject", ""),
        "body": payload.get("body", ""),
    }
    _DEV_INBOX.parent.mkdir(parents=True, exist_ok=True)
    with _DEV_INBOX.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record) + "\n")
    logger.info("mock_email.sent", to=record["to"], subject=record["subject"][:80])
    return {"external_message_id": f"mock-{int(record['ts'] * 1000)}"}
