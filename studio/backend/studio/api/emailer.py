"""Outgoing email. Without an SMTP host, emails go to the API log, which is only suitable for development."""

import logging
import smtplib
from email.message import EmailMessage

from ..common.config import get_settings

log = logging.getLogger("studio.email")

# Tests read sent messages from here.
OUTBOX: list[dict] = []


def send(to: str, subject: str, body: str) -> None:
    settings = get_settings()
    if settings.environment == "test":
        OUTBOX.append({"to": to, "subject": subject, "body": body})
        return
    if not settings.smtp_host:
        if settings.is_production:
            log.error("STUDIO_SMTP_HOST is not set, so an email to %s was not sent: %s", to, subject)
        else:
            log.warning("Email not sent (no SMTP configured). To: %s | Subject: %s\n%s", to, subject, body)
        return
    message = EmailMessage()
    message["From"] = settings.smtp_from
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as smtp:
        if settings.smtp_starttls:
            smtp.starttls()
        if settings.smtp_user:
            smtp.login(settings.smtp_user, settings.smtp_password or "")
        smtp.send_message(message)


def send_verification(to: str, token: str) -> None:
    link = f"{get_settings().public_base_url}/verify-email?token={token}"
    send(to, "Verify your Rattle Studio email",
         f"Welcome to Rattle Studio.\n\nOpen this link to verify your email address:\n{link}\n\n"
         "The link works for 24 hours. If you didn't sign up, ignore this email.\n")


def send_password_reset(to: str, token: str) -> None:
    link = f"{get_settings().public_base_url}/reset-password?token={token}"
    send(to, "Reset your Rattle Studio password",
         f"Someone asked to reset the password for this account.\n\nOpen this link to choose a new password:\n"
         f"{link}\n\nThe link works for 1 hour. If you didn't ask for this, ignore this email.\n")
