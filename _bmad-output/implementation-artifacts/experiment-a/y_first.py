from collections.abc import Mapping
from datetime import datetime


def cancel_maintenance(connection, event_id, user, now):
    """Return cancelled, not_found, forbidden, or conflict using the caller's transaction.

    The user supplies a role and an id (or user_id). The current time may be
    a datetime or ISO 8601 string and must use the same timezone convention
    as the stored start time.
    """
    event = connection.execute(
        "SELECT user_id, start, status FROM events WHERE id = ? AND kind = 'maintenance'",
        (event_id,),
    ).fetchone()
    if event is None:
        return "not_found"

    owner_id, start, status = event
    if isinstance(user, Mapping):
        role = user.get("role")
        user_id = user.get("id", user.get("user_id"))
    else:
        role = getattr(user, "role", None)
        user_id = getattr(user, "id", getattr(user, "user_id", None))
    if role != "manager" or user_id != owner_id:
        return "forbidden"

    if status != "confirmed":
        return "conflict"
    try:
        current_time = now if isinstance(now, datetime) else datetime.fromisoformat(now)
        if datetime.fromisoformat(start) <= current_time:
            return "conflict"
    except (TypeError, ValueError):
        return "conflict"

    updated = connection.execute(
        """
        UPDATE events
        SET status = 'cancelled'
        WHERE id = ? AND kind = 'maintenance' AND user_id = ?
          AND status = 'confirmed' AND start = ?
        """,
        (event_id, owner_id, start),
    )
    return "cancelled" if updated.rowcount == 1 else "conflict"
