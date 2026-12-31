# app/service/email_service.py
import logging
import smtplib
from email.message import EmailMessage

import httpx
from app.core.config import settings

logger = logging.getLogger(__name__)

RESEND_URL = "https://api.resend.com/emails"


class EmailSendError(Exception):
    """Raised when the Resend API call fails."""


def _send_with_smtp(to: str, subject: str, text: str) -> None:
    """Send with a normal mail server, e.g. Gmail (SMTP_* settings in .env)."""
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = settings.SMTP_FROM or settings.SMTP_USER
    msg["To"] = to
    msg.set_content(text)
    try:
        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15) as server:
            server.starttls()
            server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
            server.send_message(msg)
    except Exception as e:
        raise EmailSendError(f"SMTP error: {e}") from e


def send_verification_code(to: str, code: str) -> None:
    """Send a 6-digit verification code to `to`.
    Order: Resend API (if RESEND_API_KEY is set) -> SMTP (if SMTP_* is set)
    -> print it in the backend log (local development, no email set up)."""
    subject = "Your verification code"
    text = f"Your verification code is {code}. It expires in 10 minutes."

    if not settings.RESEND_API_KEY:
        if settings.SMTP_HOST and settings.SMTP_USER and settings.SMTP_PASSWORD:
            _send_with_smtp(to, subject, text)
            logger.info("[verify] code sent to %s by SMTP", to)
        else:
            logger.warning("[verify] no email service set. Verification code for %s: %s", to, code)
        return

    resp = httpx.post(
        RESEND_URL,
        headers={"Authorization": f"Bearer {settings.RESEND_API_KEY}"},
        json={
            "from": settings.RESEND_FROM_EMAIL,
            "to": [to],
            "subject": "Your verification code",
            "text": f"Your verification code is {code}. It expires in 10 minutes.",
        },
        timeout=10.0,
    )
    if resp.status_code >= 400:
        raise EmailSendError(f"Resend API error {resp.status_code}: {resp.text}")
