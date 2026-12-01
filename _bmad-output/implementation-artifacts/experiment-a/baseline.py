import sqlite3

SCHEMA = """
CREATE TABLE events (
    id INTEGER PRIMARY KEY,
    equipment_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    start TEXT NOT NULL,
    end TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('booking', 'maintenance')),
    status TEXT NOT NULL CHECK (status IN ('confirmed', 'cancelled')),
    reason TEXT NOT NULL DEFAULT ''
);
"""


def run_cancel(policy, event_id, user, now):
    connection = sqlite3.connect(':memory:')
    connection.row_factory = sqlite3.Row
    connection.executescript(SCHEMA)
    connection.execute('BEGIN IMMEDIATE')
    result = policy(connection, event_id, user, now)
    connection.commit()
    return result
