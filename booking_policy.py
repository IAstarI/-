def cancel_booking(connection, event_id, user, now):
    """在调用方的写事务内取消本人的未来预约，并保留历史记录。

    调用方配置 ``sqlite3.Row`` 并开启 ``BEGIN IMMEDIATE``。
    ``user['id']`` 为整数，``now`` 为北京时间 ``YYYY-MM-DDTHH:mm``。
    """
    event = connection.execute(
        "SELECT kind, user_id, status, start FROM events WHERE id = ?",
        (event_id,),
    ).fetchone()

    if event is None or event["kind"] != "booking":
        return "missing"
    if event["user_id"] != user["id"]:
        return "forbidden"
    if event["status"] != "confirmed" or event["start"] <= now:
        return "conflict"

    connection.execute(
        "UPDATE events SET status = 'cancelled' WHERE id = ?",
        (event_id,),
    )
    return "cancelled"
