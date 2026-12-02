"""Send an approved message through an SMTP server (EMAIL_PROVIDER=smtp).

Works with any mailbox that offers SMTP submission (Microsoft 365, Google
Workspace, a transactional provider). It is called only by the action
executor, only for an approved message, and only when
EXTERNAL_ACTIONS_ENABLED is true.
"""

from __future__ import annotations

import asyncio
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import make_msgid
from typing import Any

from insani_api.core.config import settings

TIMEOUT_SECONDS = 30


class EmailNotConfigured(RuntimeError):
    pass


def _send_blocking(payload: dict[str, Any]) -> str:
    if not settings.smtp_host:
        raise EmailNotConfigured("SMTP_HOST is not set")
    sender = payload.get("from") or settings.email_from
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = sender, payload["to"], payload["subject"]
    message["Message-ID"] = make_msgid(idstring=str(payload.get("correlation_id", ""))[:40] or None)
    # Lets us tie a bounce or reply back to the message we recorded.
    message["X-Mardana-Correlation-Id"] = str(payload.get("correlation_id", ""))
    message.set_content(payload["body"])

    implicit_tls = settings.smtp_port == 465
    if settings.smtp_username and not (implicit_tls or settings.smtp_starttls):
        raise EmailNotConfigured("Refusing to send a password over an unencrypted connection; enable SMTP_STARTTLS")
    context = ssl.create_default_context()
    server_class = smtplib.SMTP_SSL if implicit_tls else smtplib.SMTP
    kwargs = {"context": context} if implicit_tls else {}
    with server_class(settings.smtp_host, settings.smtp_port, timeout=TIMEOUT_SECONDS, **kwargs) as server:
        if settings.smtp_starttls and not implicit_tls:
            server.starttls(context=context)
        if settings.smtp_username:
            server.login(settings.smtp_username, settings.smtp_password)
        server.send_message(message)
    return message["Message-ID"]


async def send(payload: dict[str, Any]) -> dict[str, Any]:
    """Returns {"external_message_id": <Message-ID>}. Raises on any failure; nothing is retried silently."""
    return {"external_message_id": await asyncio.to_thread(_send_blocking, payload)}
