import sqlite3
import unittest

from baseline import SCHEMA, run_cancel
from x_final import cancel_booking

NOW = "2030-01-02T10:00"
FUTURE_START = "2030-01-02T10:01"
END = "2030-01-02T10:30"
OWNER = {"id": 7, "role": "member"}


class CancelBookingTests(unittest.TestCase):
    def database(self, *, start=FUTURE_START, status="confirmed", kind="booking"):
        connection = sqlite3.connect(":memory:")
        self.addCleanup(connection.close)
        connection.row_factory = sqlite3.Row
        connection.executescript(SCHEMA)
        connection.executemany(
            "INSERT INTO events VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (1, 2, OWNER["id"], start, END, kind, status, "原预约"),
                (2, 3, 20, FUTURE_START, END, "booking", "confirmed", "其他预约"),
            ],
        )
        connection.commit()
        connection.execute("BEGIN IMMEDIATE")
        return connection

    def rows(self, connection):
        return [dict(row) for row in connection.execute("SELECT * FROM events ORDER BY id")]

    def assert_unchanged(self, connection, event_id, user, expected):
        before = self.rows(connection)
        self.assertEqual(cancel_booking(connection, event_id, user, NOW), expected)
        self.assertEqual(self.rows(connection), before)
        self.assertTrue(connection.in_transaction)

    def test_missing_in_empty_baseline(self):
        self.assertEqual(run_cancel(cancel_booking, 1, OWNER, NOW), "missing")

    def test_missing_leaves_existing_rows_untouched(self):
        self.assert_unchanged(self.database(), 99, OWNER, "missing")

    def test_maintenance_masks_ownership_and_conflict(self):
        connection = self.database(kind="maintenance", status="cancelled", start=NOW)
        self.assert_unchanged(connection, 1, {"id": 8, "role": "admin"}, "missing")

    def test_ownership_masks_conflict_for_members_and_admins(self):
        for role in ("member", "admin"):
            with self.subTest(role=role):
                connection = self.database(status="cancelled", start=NOW)
                self.assert_unchanged(connection, 1, {"id": 8, "role": role}, "forbidden")

    def test_owner_cannot_cancel_cancelled_booking(self):
        self.assert_unchanged(self.database(status="cancelled"), 1, OWNER, "conflict")

    def test_owner_cannot_cancel_at_or_after_start(self):
        for start in (NOW, "2030-01-02T09:59"):
            with self.subTest(start=start):
                self.assert_unchanged(self.database(start=start), 1, OWNER, "conflict")

    def test_admin_can_cancel_own_booking(self):
        connection = self.database()
        admin = {"id": OWNER["id"], "role": "admin"}
        self.assertEqual(cancel_booking(connection, 1, admin, NOW), "cancelled")

    def test_only_status_changes_and_rollback_restores_row(self):
        connection = self.database()
        before = self.rows(connection)
        self.assertEqual(cancel_booking(connection, 1, OWNER, NOW), "cancelled")
        self.assertEqual(self.rows(connection), [dict(before[0], status="cancelled"), before[1]])
        self.assertTrue(connection.in_transaction)
        connection.rollback()
        self.assertEqual(self.rows(connection), before)

    def test_committed_cancel_releases_occupancy_and_cannot_repeat(self):
        connection = self.database()
        self.assertEqual(cancel_booking(connection, 1, OWNER, NOW), "cancelled")
        connection.commit()
        connection.execute("BEGIN IMMEDIATE")
        self.assert_unchanged(connection, 1, OWNER, "conflict")
        active = connection.execute(
            "SELECT id FROM events WHERE equipment_id = ? AND status = ? AND start < ? AND end > ?",
            (2, "confirmed", END, FUTURE_START),
        ).fetchall()
        self.assertEqual(active, [])
        connection.execute(
            "INSERT INTO events VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (3, 2, 9, FUTURE_START, END, "booking", "confirmed", "重新预约"),
        )
        connection.commit()
        self.assertEqual(
            [row["status"] for row in self.rows(connection)],
            ["cancelled", "confirmed", "confirmed"],
        )
