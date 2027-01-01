# app/dao/rate_limit_dao.py

WINDOW_SECONDS = 15 * 60
MAX_REQUESTS = 10


def check_and_increment(conn, ip: str, max_requests: int = MAX_REQUESTS):
    """
    Atomic lazy-reset + gate + increment for the per-IP register rate
    limit -- same upsert-with-guard shape as the users quota UPDATE, so
    concurrent requests from the same IP can't slip past.
    Returns the new request_count on success, or None if this IP is
    already at the cap for the current window.
    """
    with conn.cursor() as cur:
        cur.execute(
            f"""
            INSERT INTO register_rate_limits (ip, window_start, request_count)
            VALUES (%s, now(), 1)
            ON CONFLICT (ip) DO UPDATE SET
                request_count = CASE
                    WHEN register_rate_limits.window_start <= now() - interval '{WINDOW_SECONDS} seconds'
                        THEN 1
                    ELSE register_rate_limits.request_count + 1
                END,
                window_start = CASE
                    WHEN register_rate_limits.window_start <= now() - interval '{WINDOW_SECONDS} seconds'
                        THEN now()
                    ELSE register_rate_limits.window_start
                END
            WHERE register_rate_limits.window_start <= now() - interval '{WINDOW_SECONDS} seconds'
               OR register_rate_limits.request_count < %s
            RETURNING request_count
            """,
            (ip, max_requests),
        )
        row = cur.fetchone()
        return row[0] if row else None


# ---- Login limit: same table, keys look like "login:<ip>:<email>" ----

def is_blocked(conn, key: str, max_requests: int) -> bool:
    """True if this key already reached the limit in the current window."""
    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT request_count FROM register_rate_limits
            WHERE ip = %s
              AND window_start > now() - interval '{WINDOW_SECONDS} seconds'
            """,
            (key,),
        )
        row = cur.fetchone()
        return bool(row) and row[0] >= max_requests


def clear(conn, key: str) -> None:
    """Reset the counter (used after a successful login)."""
    with conn.cursor() as cur:
        cur.execute("DELETE FROM register_rate_limits WHERE ip = %s", (key,))
