"""SMTP sending for the notification email outbox (JR-U09).

Only the outbox worker may call send_email_message — never the request path.
"""

from __future__ import annotations

import smtplib
from email.message import EmailMessage
from email.utils import formataddr

from app.core.config import EmailConfig
from app.core.observability.logging import get_logger
from app.models.email_outbox import EmailOutbox

logger = get_logger("app.notifications.email")


def _build_message(config: EmailConfig, row: EmailOutbox) -> EmailMessage:
    message = EmailMessage()
    message["From"] = formataddr(("RDTools", config.smtp_from))
    message["To"] = row.recipient
    message["Subject"] = row.subject
    message.set_content(row.body_text or " ")
    message.add_alternative(row.body_html or "<p></p>", subtype="html")
    return message


def send_email_message(config: EmailConfig, row: EmailOutbox) -> None:
    """Send one outbox row synchronously. Raises on any SMTP failure."""
    message = _build_message(config, row)
    host = config.smtp_host.strip()
    with smtplib.SMTP(host, config.smtp_port, timeout=10) as smtp:
        if config.smtp_tls:
            smtp.starttls()
        if config.smtp_username or config.smtp_password:
            smtp.login(config.smtp_username, config.smtp_password)
        smtp.send_message(message)
