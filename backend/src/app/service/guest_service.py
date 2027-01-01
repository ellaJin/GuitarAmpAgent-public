# app/service/guest_service.py
"""
Guest mode: try the app without an account.

- "Continue as guest" creates a temporary user with no password
  (so nobody can log in to it with a password) and an email like guest-xxxx@guest.local.
- The guest gets a fixed demo device (Helix LT) and a token that lasts 24 hours.
- Chats are NOT saved for guests, and guests can't save songs (routers/songs.py returns 403).
- Each guest can send at most MAX_GUEST_MESSAGES messages, so the AI API bill can't blow up.
"""
import logging
import threading
import uuid
from collections import defaultdict

from app.db import get_db_con

logger = logging.getLogger(__name__)

GUEST_EMAIL_DOMAIN = "@guest.local"
GUEST_DISPLAY_NAME = "Guest"
GUEST_DEVICE_MODEL_LIKE = "%Helix%"   # the fixed demo device
GUEST_TOKEN_MINUTES = 24 * 60
MAX_GUEST_MESSAGES = 10

# Message count per guest, kept in memory.
# Limitation: it resets when the backend restarts. For a real launch, store it in the
# database or Redis. That is fine for a demo, because guest tokens expire in 24 hours.
_message_counts = defaultdict(int)
_lock = threading.Lock()


class GuestSetupError(Exception):
    """The demo device or its manual is missing, so guest mode can't start."""


def is_guest(user_info: dict) -> bool:
    email = (user_info or {}).get("email") or ""
    return email.endswith(GUEST_EMAIL_DOMAIN)


def create_guest_user() -> str:
    """Create a guest user with the demo device turned on. Returns the new user id."""
    user_id = str(uuid.uuid4())
    email = f"guest-{user_id[:8]}{GUEST_EMAIL_DOMAIN}"

    with get_db_con() as conn:
        with conn.cursor() as cur:
            # Find the demo device and its public manual
            cur.execute(
                """
                SELECT dm.id, k.id
                FROM device_models dm
                JOIN kb_sources k ON k.device_model_id = dm.id
                WHERE dm.model ILIKE %s AND k.is_public AND k.is_active
                ORDER BY k.created_at
                LIMIT 1
                """,
                (GUEST_DEVICE_MODEL_LIKE,),
            )
            row = cur.fetchone()
            if not row:
                raise GuestSetupError("Demo device not found")
            device_model_id, kb_source_id = row

            # password_hash is NULL: login with a password is impossible for this account
            cur.execute(
                "INSERT INTO users (id, email, password_hash, display_name) VALUES (%s, %s, NULL, %s)",
                (user_id, email, GUEST_DISPLAY_NAME),
            )
            cur.execute(
                """
                INSERT INTO user_devices (user_id, device_model_id, kb_source_id, is_active, nickname)
                VALUES (%s, %s, %s, TRUE, %s)
                """,
                (user_id, device_model_id, kb_source_id, "Demo device"),
            )
        conn.commit()

    logger.info("Guest user created: %s", user_id)
    return user_id


def use_guest_message(user_id: str) -> int:
    """Count one message. Returns how many are left AFTER this one, or -1 if over the limit."""
    with _lock:
        if _message_counts[user_id] >= MAX_GUEST_MESSAGES:
            return -1
        _message_counts[user_id] += 1
        return MAX_GUEST_MESSAGES - _message_counts[user_id]


def guest_messages_left(user_id: str) -> int:
    with _lock:
        return max(0, MAX_GUEST_MESSAGES - _message_counts[user_id])
