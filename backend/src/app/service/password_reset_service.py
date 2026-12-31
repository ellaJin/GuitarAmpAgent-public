# app/service/password_reset_service.py
"""
Forgot password / reset password.

How it works:
1. User enters their email. If an account with a password exists, we make a
   reset link and send it. We ALWAYS answer the same way, whether the email exists
   or not, so nobody can use this page to find out who has an account.
2. The link holds a signed token (JWT) that lasts 30 minutes, with purpose="reset".
3. The token also holds a short fingerprint of the current password hash.
   After the password changes, the fingerprint no longer matches, so the same
   link can't be used again (one-time use, without a new database table).

Sending:
- If SMTP_HOST / SMTP_USER / SMTP_PASSWORD are set in .env (e.g. Gmail) -> real email.
- If not -> the link is printed in the backend log (for local development).
"""
import hashlib
import logging
import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

from jose import JWTError, jwt

from app.core.config import settings
from app.core.security import hash_password
from app.db import get_db_con

logger = logging.getLogger(__name__)

RESET_TOKEN_MINUTES = 30
RESET_PURPOSE = "reset"


class ResetTokenError(Exception):
    """The reset link is wrong, expired, or was already used."""


def _fingerprint(password_hash: str) -> str:
    return hashlib.sha256(password_hash.encode("utf-8")).hexdigest()[:16]


def _make_reset_token(user_id: str, password_hash: str) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=RESET_TOKEN_MINUTES)
    payload = {
        "sub": user_id,
        "purpose": RESET_PURPOSE,   # so a normal login token can't be used here
        "fp": _fingerprint(password_hash),
        "exp": expire,
    }
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALG)


def _send_reset_email(to_email: str, link: str) -> None:
    if not (settings.SMTP_HOST and settings.SMTP_USER and settings.SMTP_PASSWORD):
        # Development: no email server set up, so print the link instead
        logger.warning("[password reset] SMTP not set. Reset link for %s: %s", to_email, link)
        return

    msg = EmailMessage()
    msg["Subject"] = "Reset your GuitarFX password"
    msg["From"] = settings.SMTP_FROM or settings.SMTP_USER
    msg["To"] = to_email
    msg.set_content(
        "Someone asked to reset the password for your GuitarFX account.\n\n"
        f"Open this link to choose a new password (it works for {RESET_TOKEN_MINUTES} minutes):\n"
        f"{link}\n\n"
        "If you didn't ask for this, you can ignore this email."
    )
    with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15) as server:
        server.starttls()
        server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
        server.send_message(msg)
    logger.info("[password reset] email sent to %s", to_email)


def request_password_reset(email: str) -> None:
    """Send a reset link if the account exists. Never tells the caller whether it does."""
    with get_db_con() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, password_hash FROM users WHERE email = %s", (email,))
            row = cur.fetchone()

    # No account, or no password (Google-only or guest account): do nothing, same answer
    if not row or not row[1]:
        logger.info("[password reset] no password account for this email; nothing sent")
        return

    user_id, password_hash = str(row[0]), row[1]
    token = _make_reset_token(user_id, password_hash)
    link = f"{settings.FRONTEND_URL.rstrip('/')}/reset-password?token={token}"
    try:
        _send_reset_email(email, link)
    except Exception:
        # Log it, but still give the user the same answer
        logger.exception("[password reset] could not send the email")


def reset_password(token: str, new_password: str) -> None:
    """Check the token and set the new password. Raises ResetTokenError if the link is bad."""
    try:
        payload = jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALG])
    except JWTError:
        raise ResetTokenError("This reset link is invalid or has expired.")

    if payload.get("purpose") != RESET_PURPOSE or not payload.get("sub"):
        raise ResetTokenError("This reset link is invalid or has expired.")

    user_id = str(payload["sub"])
    with get_db_con() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT password_hash FROM users WHERE id = %s", (user_id,))
            row = cur.fetchone()
            if not row or not row[0] or _fingerprint(row[0]) != payload.get("fp"):
                # Password already changed with this link (or account gone)
                raise ResetTokenError("This reset link was already used. Please ask for a new one.")

            cur.execute(
                "UPDATE users SET password_hash = %s WHERE id = %s",
                (hash_password(new_password), user_id),
            )
        conn.commit()
    logger.info("[password reset] password changed for user %s", user_id)
