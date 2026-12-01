import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

import app
import db


DEMO_PASSWORDS = {username: password for username, _, _, password in db.DEMO_USERS}


class QuietHandler(app.BookingHandler):
    def log_message(self, format, *args):
        pass


class BookingHTTPTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.data_path = Path(directory.name) / "booking.sqlite3"
        db.initialize(self.data_path, True, "admin", None)
        self.server = app.BookingServer(("127.0.0.1", 0), self.data_path, demo=True, handler=QuietHandler)
        self.addCleanup(self.server.server_close)
        server_thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        server_thread.start()
        self.addCleanup(server_thread.join)
        self.addCleanup(self.server.shutdown)
        self.day = db.next_business_day(datetime.now(db.SHANGHAI).date() + timedelta(days=7))

    def request(self, method, path, *, body=None, cookie=None, headers=None):
        headers = dict(headers or {})
        if cookie:
            headers["Cookie"] = cookie
        if body is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(body).encode("utf-8")
        with closing(HTTPConnection("127.0.0.1", self.server.server_port, timeout=8)) as client:
            client.request(method, path, body=body, headers=headers)
            response = client.getresponse()
            raw_body = response.read()
            output = json.loads(raw_body) if "application/json" in response.getheader("Content-Type", "") else raw_body
            return response.status, output, dict(response.getheaders())

    def login(self, username, password=None):
        if password is None:
            password = DEMO_PASSWORDS[username]
        status, payload, headers = self.request(
            "POST", "/api/login", body={"username": username, "password": password}
        )
        self.assertEqual(status, 200, payload)
        self.assertEqual(set(payload["user"]), {"id", "name", "role"})
        self.assertIn("HttpOnly", headers["Set-Cookie"])
        self.assertIn("SameSite=Strict", headers["Set-Cookie"])
        return headers["Set-Cookie"].split(";", 1)[0]

    def booking(self, start="10:00", end="11:00", equipment_id=4):
        return {"equipment_id": equipment_id, "start": f"{self.day}T{start}",
                "end": f"{self.day}T{end}", "reason": "设备用途"}

    def assert_error(self, response, status):
        actual, payload, _ = response
        self.assertEqual(actual, status, payload)
        self.assertEqual(set(payload), {"error"})
        self.assertTrue(payload["error"])

    def test_authentication_cookie_logout_and_origin(self):
        self.assertEqual(self.request("GET", "/api/session")[1], {"user": None, "demo": True})
        self.assert_error(self.request("GET", "/api/equipment"), 401)
        self.assert_error(self.request("GET", f"/api/schedule?date={self.day}"), 401)
        self.assert_error(self.request("POST", "/api/login", body={"username": "member", "password": "wrong-password"}), 401)
        member = self.login("member")
        self.assertEqual(self.request("GET", "/api/session", cookie=member)[1]["user"]["role"], "member")
        self.assert_error(self.request("POST", "/api/logout", cookie=member, headers={"Origin": "http://other.invalid"}), 403)
        self.assertEqual(self.request("GET", "/api/session", cookie=member)[1]["user"]["role"], "member")
        status, _, headers = self.request("POST", "/api/logout", cookie=member)
        self.assertEqual(status, 200)
        self.assertIn("Max-Age=0", headers["Set-Cookie"])
        self.assert_error(self.request("GET", "/api/equipment", cookie=member), 401)
        self.assert_error(self.request("GET", "/app.py"), 404)

    def test_member_cannot_manage_equipment_or_see_all_bookings(self):
        member = self.login("member")
        before = self.request("GET", "/api/equipment", cookie=member)[1]
        proposed = {"name": "越权新增", "category": "测试", "location": "B101", "description": ""}
        self.assert_error(self.request("GET", "/api/bookings?scope=all", cookie=member), 403)
        self.assert_error(self.request("GET", "/api/equipment?include_inactive=1", cookie=member), 403)
        self.assert_error(self.request("POST", "/api/equipment", body=proposed, cookie=member), 403)
        self.assert_error(self.request("PATCH", "/api/equipment/1", body={"active": False}, cookie=member), 403)
        self.assert_error(self.request("POST", "/api/maintenance", body=self.booking(), cookie=member), 403)
        self.assert_error(self.request("POST", "/api/maintenance/999999/cancel", cookie=member), 403)
        self.assertEqual(self.request("GET", "/api/equipment", cookie=member)[1], before)

    def test_schedule_redacts_other_users_and_returns_only_requested_day(self):
        member, teammate, admin = (self.login(name) for name in ("member", "teammate", "admin"))
        request = self.booking()
        request["reason"] = "私人项目用途"
        status, created, _ = self.request("POST", "/api/bookings", body=request, cookie=member)
        self.assertEqual(status, 201, created)
        schedule = f"/api/schedule?date={self.day}"
        own, public, privileged = [self.request("GET", schedule, cookie=cookie)[1] for cookie in (member, teammate, admin)]
        self.assertEqual([row["id"] for row in public], [created["id"]])
        self.assertEqual((own[0]["kind"], own[0]["status"], own[0]["owner"], own[0]["reason"]),
                         ("booking", "confirmed", "member", "私人项目用途"))
        self.assertEqual(privileged[0]["reason"], "私人项目用途")
        self.assertIsNone(public[0]["owner"])
        self.assertIsNone(public[0]["reason"])
        self.assertNotIn(created["id"], [row["id"] for row in self.request("GET", "/api/bookings?scope=mine", cookie=teammate)[1]])
        next_day = db.next_business_day(self.day + timedelta(days=1))
        maintenance = {**self.booking(), "start": f"{next_day}T10:00", "end": f"{next_day}T11:00"}
        status, other, _ = self.request("POST", "/api/maintenance", body=maintenance, cookie=admin)
        self.assertEqual(status, 201, other)
        next_schedule = self.request("GET", f"/api/schedule?date={next_day}", cookie=teammate)[1]
        self.assertEqual([(row["id"], row["kind"], row["status"]) for row in next_schedule],
                         [(other["id"], "maintenance", "confirmed")])
        self.assertEqual(self.request("GET", schedule, cookie=teammate)[1], public)

    def test_conflicts_use_half_open_intervals_for_booking_and_maintenance(self):
        member = self.login("member")
        admin = self.login("admin")
        self.assertEqual(self.request("POST", "/api/bookings", body=self.booking(), cookie=member)[0], 201)
        self.assert_error(self.request("POST", "/api/maintenance", body=self.booking("10:30", "11:30"), cookie=admin), 409)
        self.assertEqual(self.request("POST", "/api/maintenance", body=self.booking("11:00", "14:00"), cookie=admin)[0], 201)
        self.assert_error(self.request("POST", "/api/bookings", body=self.booking("13:30", "14:30"), cookie=member), 409)
        self.assertEqual(self.request("POST", "/api/bookings", body=self.booking("14:00", "14:30"), cookie=member)[0], 201)
        self.assertEqual(self.request("POST", "/api/bookings", body=self.booking(equipment_id=5), cookie=member)[0], 201)

    def test_invalid_intervals_and_equipment_are_rejected(self):
        member = self.login("member")
        before = self.request("GET", "/api/bookings?scope=mine", cookie=member)[1]
        saturday = self.day + timedelta(days=(5 - self.day.weekday()) % 7)
        invalid = (
            self.booking("10:15"), self.booking("08:30"), self.booking("17:30", "18:30"),
            self.booking("10:00", "10:00"), self.booking("11:00", "10:00"), self.booking("10:00", "12:30"),
            {**self.booking(), "end": f"{self.day + timedelta(days=1)}T11:00"},
            {**self.booking(), "start": "2000-01-03T10:00", "end": "2000-01-03T11:00"},
            {**self.booking(), "start": f"{saturday}T10:00", "end": f"{saturday}T11:00"},
            {**self.booking(), "equipment_id": True}, {**self.booking(), "reason": ["invalid"]},
        )
        for body in invalid:
            with self.subTest(body=body):
                self.assert_error(self.request("POST", "/api/bookings", body=body, cookie=member), 400)
        self.assert_error(self.request("POST", "/api/bookings", body=self.booking(equipment_id=1000), cookie=member), 404)
        self.assert_error(self.request("GET", "/api/schedule?date=2026-02-31", cookie=member), 400)
        self.assertEqual(self.request("GET", "/api/bookings?scope=mine", cookie=member)[1], before)

    def test_maintenance_requires_bounded_reason_and_valid_schedule(self):
        admin = self.login("admin")
        schedule = f"/api/schedule?date={self.day}"
        for body in ({**self.booking(), "reason": "   "}, {**self.booking(), "reason": "长" * 201},
                     {**self.booking(), "reason": "🔧" * 201},
                     self.booking("08:30")):
            with self.subTest(body=body):
                self.assert_error(self.request("POST", "/api/maintenance", body=body, cookie=admin), 400)
        self.assertEqual(self.request("GET", schedule, cookie=admin)[1], [])
        status, record, _ = self.request("POST", "/api/maintenance",
                                         body={**self.booking("09:00", "18:00"), "reason": " 校准仪器 "}, cookie=admin)
        self.assertEqual(status, 201, record)
        entries = self.request("GET", schedule, cookie=admin)[1]
        self.assertEqual([(entry["id"], entry["kind"], entry["reason"]) for entry in entries],
                         [(record["id"], "maintenance", "校准仪器")])
        reason = "🔧" * 200
        status, other, _ = self.request("POST", "/api/maintenance", body={
            **self.booking(equipment_id=5), "reason": "　" + reason + "　",
        }, cookie=admin)
        self.assertEqual(status, 201, other)
        self.assertEqual(other["reason"], reason)

    def test_equipment_lifecycle_and_maintenance_cancellation(self):
        admin = self.login("admin")
        member = self.login("member")
        new = {"name": "测试设备", "category": "分析", "location": "实验室 B101", "description": "测试"}
        status, equipment, _ = self.request("POST", "/api/equipment", body=new, cookie=admin)
        self.assertEqual(status, 201, equipment)
        self.assertEqual(equipment["name"], new["name"])
        self.assertIs(equipment["active"], True)
        equipment_id = equipment["id"]
        self.assertEqual(equipment, {**new, "id": equipment_id, "active": True})
        self.assertIn(equipment, self.request("GET", "/api/equipment", cookie=member)[1])
        change = f"/api/equipment/{equipment_id}"
        details = self.booking(equipment_id=equipment_id)
        status, event, _ = self.request("POST", "/api/maintenance", body=details, cookie=admin)
        self.assertEqual(status, 201, event)
        all_records = self.request("GET", "/api/bookings?scope=all", cookie=admin)[1]
        own_bookings = self.request("GET", "/api/bookings?scope=mine", cookie=admin)[1]
        self.assertIn(event["id"], [record["id"] for record in all_records])
        self.assertNotIn(event["id"], [record["id"] for record in own_bookings])
        self.assert_error(self.request("PATCH", change, body={"active": False}, cookie=admin), 409)
        cancel = f"/api/maintenance/{event['id']}/cancel"
        self.assert_error(self.request("POST", cancel, cookie=member), 403)
        with patch.object(db, "now_text", return_value=event["start"]):
            self.assert_error(self.request("POST", cancel, cookie=admin), 409)
            self.assert_error(self.request("PATCH", change, body={"active": False}, cookie=admin), 409)
        relief_password = "relief-admin-test-password"
        with closing(db.connect(self.data_path)) as connection:
            db.add_user(connection, "relief_admin", "接班管理员", "admin", relief_password)
        relief_admin = self.login("relief_admin", relief_password)
        status, cancelled, _ = self.request("POST", cancel, cookie=relief_admin)
        self.assertEqual(status, 200, cancelled)
        self.assertEqual(cancelled, {**event, "status": "cancelled"})
        self.assert_error(self.request("POST", cancel, cookie=admin), 409)
        self.assertEqual(self.request("GET", f"/api/schedule?date={self.day}", cookie=member)[1], [])
        self.assertEqual(self.request("PATCH", change, body={"active": False}, cookie=admin)[1]["active"], False)
        all_equipment = self.request("GET", "/api/equipment?include_inactive=1", cookie=admin)[1]
        self.assertIn(equipment_id, [item["id"] for item in all_equipment if not item["active"]])
        self.assertNotIn(equipment_id, [item["id"] for item in self.request("GET", "/api/equipment", cookie=member)[1]])
        self.assert_error(self.request("POST", "/api/bookings", body=details, cookie=member), 409)
        self.assertEqual(self.request("PATCH", change, body={"active": True}, cookie=admin)[1]["active"], True)
        self.assertIn(equipment, self.request("GET", "/api/equipment", cookie=member)[1])
        status, booking, _ = self.request("POST", "/api/bookings", body=details, cookie=member)
        self.assertEqual(status, 201, booking)
        by_id = {record["id"]: record for record in self.request("GET", "/api/bookings?scope=all", cookie=admin)[1]}
        self.assertEqual((by_id[event["id"]]["kind"], by_id[event["id"]]["status"], by_id[booking["id"]]["kind"]),
                         ("maintenance", "cancelled", "booking"))

    def test_only_owner_can_cancel_and_slot_can_be_booked_again(self):
        member, teammate, admin = (self.login(name) for name in ("member", "teammate", "admin"))
        body = self.booking()
        status, event, _ = self.request("POST", "/api/bookings", body=body, cookie=member)
        self.assertEqual(status, 201, event)
        cancel = f"/api/bookings/{event['id']}/cancel"
        self.assert_error(self.request("POST", "/api/bookings/999999/cancel", cookie=member), 404)
        self.assert_error(self.request("POST", cancel, cookie=teammate), 403)
        self.assert_error(self.request("POST", cancel, cookie=admin), 403)
        self.assert_error(self.request("POST", f"/api/maintenance/{event['id']}/cancel", cookie=admin), 404)
        with patch.object(db, "now_text", return_value=event["start"]):
            self.assert_error(self.request("POST", cancel, cookie=member), 409)
        self.assertEqual(self.request("GET", "/api/bookings?scope=mine", cookie=member)[1][0], event)
        self.assertEqual(self.request("POST", cancel, cookie=member)[1]["status"], "cancelled")
        self.assert_error(self.request("POST", cancel, cookie=member), 409)
        self.assertEqual(self.request("GET", f"/api/schedule?date={self.day}", cookie=member)[1], [])
        status, other, _ = self.request("POST", "/api/bookings", body=body, cookie=teammate)
        self.assertEqual(status, 201, other)
        own = self.request("GET", "/api/bookings?scope=mine", cookie=member)[1]
        self.assertIn({**event, "status": "cancelled"}, own)
        self.assertTrue(event["equipment_name"])
        self.assertNotIn(other["id"], [row["id"] for row in own])

    def test_concurrent_same_slot_has_one_confirmed_booking(self):
        cookies = [self.login("member"), self.login("teammate")]
        entry = self.booking()
        attempts = 10
        start = threading.Barrier(attempts, timeout=4)

        def reserve(cookie):
            start.wait()
            return self.request("POST", "/api/bookings", body=entry, cookie=cookie)[0]

        with ThreadPoolExecutor(max_workers=attempts) as pool:
            statuses = sorted(pool.map(reserve, cookies * (attempts // len(cookies))))
        self.assertEqual(statuses, [201] + [409] * (attempts - 1))
        schedule = self.request("GET", f"/api/schedule?date={self.day}", cookie=cookies[0])[1]
        self.assertEqual(len(schedule), 1)
        self.assertEqual(schedule[0]["status"], "confirmed")
        with closing(db.connect(self.data_path)) as connection:
            rows = connection.execute("SELECT status FROM events WHERE equipment_id = ? AND start = ?",
                                      (entry["equipment_id"], entry["start"])).fetchall()
        self.assertEqual([row["status"] for row in rows], ["confirmed"])

    def test_archived_equipment_is_hidden_from_member_schedule_but_keeps_history(self):
        member, admin = self.login("member"), self.login("admin")
        body = self.booking("10:00", "10:30")
        status, event, _ = self.request("POST", "/api/bookings", body=body, cookie=member)
        self.assertEqual(status, 201, event)
        day_schedule = f"/api/schedule?date={self.day}"
        before = self.request("GET", day_schedule, cookie=member)[1]
        self.assertEqual([row["id"] for row in before], [event["id"]])

        equipment = f"/api/equipment/{event['equipment_id']}"
        with patch.object(db, "now_text", return_value=f"{self.day}T10:31"):
            status, archived, _ = self.request("PATCH", equipment, body={"active": False}, cookie=admin)
            self.assertEqual(status, 200, archived)
            self.assertIs(archived["active"], False)
            self.assertEqual(self.request("GET", day_schedule, cookie=member)[:2], (200, []))
            self.assertEqual(self.request("GET", day_schedule, cookie=admin)[:2], (200, before))
            self.assertIn(event, self.request("GET", "/api/bookings?scope=mine", cookie=member)[1])
            self.assertIn(event, self.request("GET", "/api/bookings?scope=all", cookie=admin)[1])

            status, enabled, _ = self.request("PATCH", equipment, body={"active": True}, cookie=admin)
            self.assertEqual(status, 200, enabled)
            self.assertEqual(self.request("GET", day_schedule, cookie=member)[:2], (200, before))

    def test_booking_reason_is_optional_and_limited_after_trimming(self):
        member = self.login("member")
        allowed = (
            ("10:00", "10:30", "", ""),
            ("10:30", "11:00", "  测量传感器  ", "测量传感器"),
            ("11:00", "11:30", " " + "测" * 200 + " ", "测" * 200),
            ("12:00", "12:30", "　" + "🔬" * 200 + "　", "🔬" * 200),
        )
        for start, end, supplied, expected in allowed:
            with self.subTest(start=start):
                body = {**self.booking(start, end), "reason": supplied}
                status, event, _ = self.request("POST", "/api/bookings", body=body, cookie=member)
                self.assertEqual(status, 201, event)
                self.assertEqual(event["reason"], expected)
        personal = "/api/bookings?scope=mine"
        before = self.request("GET", personal, cookie=member)[1]
        for symbol in ("测", "🔬"):
            too_long = {**self.booking("11:30", "12:00"), "reason": symbol * 201}
            self.assert_error(self.request("POST", "/api/bookings", body=too_long, cookie=member), 400)
        self.assertEqual(self.request("GET", personal, cookie=member)[1], before)


class InitializationTests(unittest.TestCase):
    def test_non_demo_database_persists_and_rejects_demo_reuse(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "production.sqlite3"
            with self.assertRaises(ValueError):
                db.initialize(path, False, "operator", None)
            db.initialize(path, False, "operator", "example-long-password")
            with closing(db.connect(path)) as connection:
                db.add_user(connection, "student", "张同学", "member", "user-long-password")
            db.initialize(path, False, "ignored-after-boot", None)
            with closing(db.connect(path)) as connection:
                self.assertEqual(db.verify_credentials(connection, "operator", "example-long-password")["role"], "admin")
                self.assertEqual(db.verify_credentials(connection, "student", "user-long-password")["role"], "member")
                self.assertEqual(connection.execute("SELECT count(*) FROM equipment").fetchone()[0], 0)
                self.assertIsNone(db.verify_credentials(connection, "member", "member-demo-2026"))
            with self.assertRaises(ValueError):
                db.initialize(path, True, "admin", None)


if __name__ == "__main__":
    unittest.main()
