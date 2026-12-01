import argparse
import getpass
import hashlib
import json
import logging
import os
import re
import secrets
import sqlite3
import time
from contextlib import closing
from datetime import date, datetime, timedelta
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import db


ROOT = Path(__file__).resolve().parent
PUBLIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}
COOKIE_NAME = "bmad_booking_session"
SESSION_SECONDS = 12 * 60 * 60
MAX_BODY_BYTES = 16 * 1024
MAX_INTEGER = 2**63 - 1
DAY_FORMAT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
MINUTE_FORMAT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}")
EQUIPMENT_ITEM = re.compile(r"/api/equipment/([0-9]{1,19})")
CANCELLATION = re.compile(r"/api/(bookings|maintenance)/([0-9]{1,19})/cancel")
EVENT_FIELDS = """
SELECT events.id, events.equipment_id, events.user_id, events.start, events.end,
       events.kind, events.status, events.reason, users.username AS owner,
       equipment.name AS equipment_name
FROM events
JOIN users ON users.id = events.user_id
JOIN equipment ON equipment.id = events.equipment_id
"""


class RequestError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def user_payload(row):
    return {key: row[key] for key in ("id", "name", "role")} if row else None


def equipment_payload(row):
    result = dict(row)
    result["active"] = bool(result["active"])
    return result


def event_payload(row, user, schedule=False):
    result = dict(row)
    owner_id = result.pop("user_id")
    if schedule:
        result.pop("equipment_name")
        if result["kind"] == "booking" and user["role"] != "admin" and user["id"] != owner_id:
            result["owner"] = None
            result["reason"] = None
    return result


def field_text(body, field, label, maximum, required=True):
    value = body.get(field, "")
    if not isinstance(value, str):
        raise RequestError(HTTPStatus.BAD_REQUEST, f"{label}须为文本。")
    value = value.strip()
    if len(value) > maximum or (required and not value):
        minimum = 1 if required else 0
        raise RequestError(HTTPStatus.BAD_REQUEST, f"{label}须为 {minimum} 至 {maximum} 个字符。")
    return value


def positive_id(value):
    if type(value) is not int or not 1 <= value <= MAX_INTEGER:
        raise RequestError(HTTPStatus.BAD_REQUEST, "编号无效。")
    return value


def validate_day(value):
    try:
        if isinstance(value, str) and DAY_FORMAT.fullmatch(value):
            return date.fromisoformat(value).isoformat()
    except ValueError:
        pass
    raise RequestError(HTTPStatus.BAD_REQUEST, "日期格式应为 YYYY-MM-DD。")


def parse_minute(value):
    try:
        if isinstance(value, str) and MINUTE_FORMAT.fullmatch(value):
            return datetime.fromisoformat(value)
    except ValueError:
        pass
    raise RequestError(HTTPStatus.BAD_REQUEST, "日期和时间格式应为 YYYY-MM-DDTHH:mm。")


def validate_interval(body, kind, now):
    start, end = body.get("start"), body.get("end")
    begin_at, end_at = parse_minute(start), parse_minute(end)
    if begin_at.date() != end_at.date() or begin_at.weekday() >= 5:
        raise RequestError(HTTPStatus.BAD_REQUEST, "请在同一工作日内选择时间。")
    if begin_at.minute not in (0, 30) or end_at.minute not in (0, 30):
        raise RequestError(HTTPStatus.BAD_REQUEST, "开始和结束时间必须对齐到半小时。")
    if start[11:] < "09:00" or end[11:] > "18:00" or end <= start:
        raise RequestError(HTTPStatus.BAD_REQUEST, "请选择 09:00 到 18:00 内的有效时段。")
    if kind == "booking" and end_at - begin_at > timedelta(hours=2):
        raise RequestError(HTTPStatus.BAD_REQUEST, "单次预约最多 120 分钟。")
    if start <= now:
        raise RequestError(HTTPStatus.BAD_REQUEST, "开始时间须晚于当前时间。")
    return start, end


def token_hash(token):
    return hashlib.sha256(token.encode("ascii")).digest()


class BookingServer(ThreadingHTTPServer):
    request_queue_size = 32

    def __init__(self, address, data_path, demo=False, handler=None):
        self.data_path = data_path
        self.demo = demo
        super().__init__(address, handler or BookingHandler)


class BookingHandler(BaseHTTPRequestHandler):
    server_version = "BookingServer"
    sys_version = ""
    timeout = 10

    def do_GET(self):
        self.dispatch()

    def do_HEAD(self):
        self.dispatch()

    def do_POST(self):
        self.dispatch()

    def do_PATCH(self):
        self.dispatch()

    def do_PUT(self):
        self.dispatch()

    def do_DELETE(self):
        self.dispatch()

    def do_OPTIONS(self):
        self.dispatch()

    def dispatch(self):
        try:
            self.check_request_origin()
            try:
                url = urlsplit(self.path)
                query = parse_qs(url.query, keep_blank_values=True, max_num_fields=16)
            except ValueError:
                raise RequestError(HTTPStatus.BAD_REQUEST, "请求地址无效。") from None
            if url.scheme or url.netloc or url.fragment:
                raise RequestError(HTTPStatus.BAD_REQUEST, "请求地址无效。")
            if url.path.startswith("/api/"):
                if self.command not in ("GET", "POST", "PATCH"):
                    raise RequestError(HTTPStatus.METHOD_NOT_ALLOWED, "此接口不支持该请求方法。")
                with closing(db.connect(self.server.data_path)) as connection:
                    self.handle_api(connection, url.path, query)
                return
            self.serve_public(url.path)
        except RequestError as exc:
            self.send_json(exc.status, {"error": str(exc)})
        except (ConnectionError, TimeoutError):
            self.close_connection = True
        except Exception:
            logging.exception("Unhandled request failure")
            self.send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "服务暂时无法处理请求。"})

    def check_request_origin(self):
        port = self.server.server_port
        allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if port == 80:
            allowed_hosts.update(("127.0.0.1", "localhost"))
        host = self.headers.get("Host", "").lower()
        if host not in allowed_hosts:
            raise RequestError(HTTPStatus.FORBIDDEN, "请通过本机地址访问系统。")
        origin = self.headers.get("Origin")
        if self.command not in ("GET", "HEAD") and origin is not None and origin.lower() != f"http://{host}":
            raise RequestError(HTTPStatus.FORBIDDEN, "请求来源与当前站点不一致。")

    def write_content(self, status, data, content_type, cookie=None, cache="no-store"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def send_json(self, status, data, cookie=None):
        self.write_content(status, json.dumps(data, ensure_ascii=False).encode("utf-8"),
                           "application/json; charset=utf-8", cookie)

    def serve_public(self, path):
        public_file = PUBLIC_FILES.get(path)
        if public_file is None:
            raise RequestError(HTTPStatus.NOT_FOUND, "页面不存在。")
        if self.command not in ("GET", "HEAD"):
            raise RequestError(HTTPStatus.METHOD_NOT_ALLOWED, "此页面不支持该请求方法。")
        filename, content_type = public_file
        try:
            data = (ROOT / "public" / filename).read_bytes()
        except FileNotFoundError:
            raise RequestError(HTTPStatus.NOT_FOUND, "页面不存在。") from None
        self.write_content(HTTPStatus.OK, data, content_type, cache="no-cache")

    def read_json(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise RequestError(HTTPStatus.BAD_REQUEST, "请求长度无效。") from None
        if length > MAX_BODY_BYTES:
            raise RequestError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "请求内容过长。")
        if self.headers.get_content_type() != "application/json":
            raise RequestError(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "请求内容须为 JSON。")
        if length < 1:
            raise RequestError(HTTPStatus.BAD_REQUEST, "请求内容不能为空。")
        try:
            result = json.loads(self.rfile.read(length).decode("utf-8"))
            json.dumps(result, ensure_ascii=False).encode("utf-8")
        except (ValueError, RecursionError):
            raise RequestError(HTTPStatus.BAD_REQUEST, "JSON 请求内容无效。") from None
        if not isinstance(result, dict):
            raise RequestError(HTTPStatus.BAD_REQUEST, "请求内容须为 JSON 对象。")
        return result

    def session_hash(self):
        cookies = SimpleCookie()
        try:
            cookies.load(self.headers.get("Cookie", ""))
        except CookieError:
            return None
        value = cookies.get(COOKIE_NAME)
        if value and re.fullmatch(r"[A-Za-z0-9_-]{43}", value.value):
            return token_hash(value.value)
        return None

    def session_user(self, connection):
        digest = self.session_hash()
        if digest is None:
            return None
        return connection.execute(
            """SELECT users.id, users.name, users.role FROM sessions
               JOIN users ON users.id = sessions.user_id
               WHERE token_hash = ? AND expires_at > ?""",
            (digest, int(time.time())),
        ).fetchone()

    def handle_api(self, connection, path, query):
        method = self.command
        if (method, path) == ("GET", "/api/session"):
            self.send_json(HTTPStatus.OK, {"user": user_payload(self.session_user(connection)), "demo": self.server.demo})
            return
        if (method, path) == ("POST", "/api/login"):
            self.login(connection)
            return
        if (method, path) == ("POST", "/api/logout"):
            self.logout(connection)
            return

        user = user_payload(self.session_user(connection))
        if user is None:
            raise RequestError(HTTPStatus.UNAUTHORIZED, "请先登录。")

        if (method, path) == ("GET", "/api/equipment"):
            self.list_equipment(connection, user, query)
        elif (method, path) == ("POST", "/api/equipment"):
            self.create_equipment(connection, user)
        elif method == "PATCH" and (match := EQUIPMENT_ITEM.fullmatch(path)):
            self.set_equipment_active(connection, user, positive_id(int(match[1])))
        elif (method, path) == ("GET", "/api/schedule"):
            self.schedule(connection, user, query)
        elif (method, path) == ("GET", "/api/bookings"):
            self.list_bookings(connection, user, query)
        elif (method, path) in (("POST", "/api/bookings"), ("POST", "/api/maintenance")):
            kind = "booking" if path == "/api/bookings" else "maintenance"
            self.create_event(connection, user, kind)
        elif method == "POST" and (match := CANCELLATION.fullmatch(path)):
            self.cancel_event(connection, user, match[1], positive_id(int(match[2])))
        else:
            raise RequestError(HTTPStatus.NOT_FOUND, "接口不存在。")

    def login(self, connection):
        body = self.read_json()
        username = field_text(body, "username", "用户名", 40).lower()
        password = body.get("password")
        if not db.valid_password(password):
            raise RequestError(HTTPStatus.UNAUTHORIZED, "用户名或密码错误。")
        user = db.verify_credentials(connection, username, password)
        if user is None:
            raise RequestError(HTTPStatus.UNAUTHORIZED, "用户名或密码错误。")
        token = secrets.token_urlsafe(32)
        now = int(time.time())
        previous_hash = self.session_hash()
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("DELETE FROM sessions WHERE expires_at <= ? OR token_hash = ?", (now, previous_hash))
            connection.execute("INSERT INTO sessions(token_hash, user_id, expires_at) VALUES (?, ?, ?)",
                               (token_hash(token), user["id"], now + SESSION_SECONDS))
        self.send_json(HTTPStatus.OK, {"user": user_payload(user), "demo": self.server.demo},
                       f"{COOKIE_NAME}={token}; Path=/; Max-Age={SESSION_SECONDS}; HttpOnly; SameSite=Strict")

    def logout(self, connection):
        digest = self.session_hash()
        if digest is not None:
            connection.execute("DELETE FROM sessions WHERE token_hash = ?", (digest,))
        self.send_json(HTTPStatus.OK, {"ok": True},
                       f"{COOKIE_NAME}=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict")

    @staticmethod
    def require_admin(user):
        if user["role"] != "admin":
            raise RequestError(HTTPStatus.FORBIDDEN, "此操作限管理员使用。")

    def list_equipment(self, connection, user, query):
        include_inactive = query.get("include_inactive") == ["1"]
        if include_inactive:
            self.require_admin(user)
            rows = connection.execute("SELECT * FROM equipment ORDER BY active DESC, id")
        else:
            rows = connection.execute("SELECT * FROM equipment WHERE active = 1 ORDER BY id")
        self.send_json(HTTPStatus.OK, [equipment_payload(row) for row in rows])

    def create_equipment(self, connection, user):
        self.require_admin(user)
        body = self.read_json()
        fields = (field_text(body, "name", "设备名称", 80), field_text(body, "category", "设备类别", 40),
                  field_text(body, "location", "设备位置", 100),
                  field_text(body, "description", "设备说明", 200, required=False))
        try:
            row = connection.execute(
                "INSERT INTO equipment(name, category, location, description) VALUES (?, ?, ?, ?) RETURNING *",
                fields,
            ).fetchone()
        except sqlite3.IntegrityError:
            raise RequestError(HTTPStatus.CONFLICT, "该位置已存在同名设备。") from None
        self.send_json(HTTPStatus.CREATED, equipment_payload(row))

    def set_equipment_active(self, connection, user, equipment_id):
        self.require_admin(user)
        active = self.read_json().get("active")
        if type(active) is not bool:
            raise RequestError(HTTPStatus.BAD_REQUEST, "设备状态须为布尔值。")
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("SELECT * FROM equipment WHERE id = ?", (equipment_id,)).fetchone()
            if row is None:
                raise RequestError(HTTPStatus.NOT_FOUND, "设备不存在。")
            if not active and connection.execute(
                "SELECT 1 FROM events WHERE equipment_id = ? AND status = 'confirmed' AND end > ? LIMIT 1",
                (equipment_id, db.now_text()),
            ).fetchone():
                raise RequestError(HTTPStatus.CONFLICT, "该设备还有进行中或未开始的预约或维护。")
            row = connection.execute("UPDATE equipment SET active = ? WHERE id = ? RETURNING *",
                                     (active, equipment_id)).fetchone()
        self.send_json(HTTPStatus.OK, equipment_payload(row))

    def schedule(self, connection, user, query):
        day = validate_day(query.get("date", [None])[0])
        rows = connection.execute(
            EVENT_FIELDS + "WHERE events.status = 'confirmed' AND events.start >= ? AND events.start < ? "
                           "AND (equipment.active = 1 OR ? = 'admin') "
                           "ORDER BY events.start, events.equipment_id, events.id",
            (f"{day}T00:00", f"{day}T24:00", user["role"]),
        )
        self.send_json(HTTPStatus.OK, [event_payload(row, user, schedule=True) for row in rows])

    def list_bookings(self, connection, user, query):
        scope = query.get("scope", ["mine"])
        if scope == ["all"]:
            self.require_admin(user)
            rows = connection.execute(EVENT_FIELDS + "ORDER BY events.start DESC, events.id DESC")
        elif scope == ["mine"]:
            rows = connection.execute(
                EVENT_FIELDS + "WHERE events.user_id = ? AND events.kind = 'booking' ORDER BY events.start DESC, events.id DESC",
                (user["id"],),
            )
        else:
            raise RequestError(HTTPStatus.BAD_REQUEST, "预约查询范围无效。")
        self.send_json(HTTPStatus.OK, [event_payload(row, user) for row in rows])

    def create_event(self, connection, user, kind):
        if kind == "maintenance":
            self.require_admin(user)
        body = self.read_json()
        equipment_id = positive_id(body.get("equipment_id"))
        reason = field_text(body, "reason", "用途或原因", 200, required=kind == "maintenance")
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            start, end = validate_interval(body, kind, db.now_text())
            equipment = connection.execute("SELECT active FROM equipment WHERE id = ?", (equipment_id,)).fetchone()
            if equipment is None:
                raise RequestError(HTTPStatus.NOT_FOUND, "设备不存在。")
            if not equipment["active"]:
                raise RequestError(HTTPStatus.CONFLICT, "该设备已停用。")
            if connection.execute(
                """SELECT 1 FROM events WHERE equipment_id = ? AND status = 'confirmed'
                   AND start < ? AND end > ? LIMIT 1""",
                (equipment_id, end, start),
            ).fetchone():
                raise RequestError(HTTPStatus.CONFLICT, "该时段与已有预约或维护冲突。")
            event_id = connection.execute(
                "INSERT INTO events(equipment_id, user_id, start, end, kind, reason) VALUES (?, ?, ?, ?, ?, ?)",
                (equipment_id, user["id"], start, end, kind, reason),
            ).lastrowid
            row = connection.execute(EVENT_FIELDS + "WHERE events.id = ?", (event_id,)).fetchone()
        self.send_json(HTTPStatus.CREATED, event_payload(row, user))

    def cancel_event(self, connection, user, route, event_id):
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            now = db.now_text()
            if route == "bookings":
                from booking_policy import cancel_booking

                result = cancel_booking(connection, event_id, user, now)
                if result == "missing":
                    raise RequestError(HTTPStatus.NOT_FOUND, "预约不存在。")
                if result == "forbidden":
                    raise RequestError(HTTPStatus.FORBIDDEN, "仅预约人可以取消自己的预约。")
                if result == "conflict":
                    raise RequestError(HTTPStatus.CONFLICT, "仅可取消尚未开始的有效预约。")
                if result != "cancelled":
                    raise RuntimeError("Unexpected booking cancellation result")
            else:
                self.require_admin(user)
                event = connection.execute("SELECT kind, status, start FROM events WHERE id = ?", (event_id,)).fetchone()
                if event is None or event["kind"] != "maintenance":
                    raise RequestError(HTTPStatus.NOT_FOUND, "维护记录不存在。")
                if event["status"] != "confirmed" or event["start"] <= now:
                    raise RequestError(HTTPStatus.CONFLICT, "仅可取消尚未开始的有效维护。")
                connection.execute("UPDATE events SET status = 'cancelled' WHERE id = ?", (event_id,))
            row = connection.execute(EVENT_FIELDS + "WHERE events.id = ?", (event_id,)).fetchone()
        self.send_json(HTTPStatus.OK, event_payload(row, user))


def main():
    parser = argparse.ArgumentParser(description="实验室设备预约与冲突检测系统")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--data", type=Path, default=ROOT / "data" / "booking.sqlite3")
    parser.add_argument("--demo", action="store_true", help="启用内置演示账号与数据")
    parser.add_argument("--add-user", metavar="USERNAME", help="创建普通成员或管理员后退出")
    parser.add_argument("--name", help="新用户的显示姓名")
    parser.add_argument("--role", choices=("member", "admin"), default="member", help="新用户角色")
    args = parser.parse_args()
    admin_username = os.environ.get("BOOKING_ADMIN_USERNAME", "admin").strip().lower()
    try:
        db.initialize(args.data, args.demo, admin_username, os.environ.get("BOOKING_ADMIN_PASSWORD"))
        if args.add_user:
            password = os.environ.get("BOOKING_NEW_USER_PASSWORD") or getpass.getpass("新用户密码: ")
            username = args.add_user.strip().lower()
            name = args.name.strip() if args.name else username
            with closing(db.connect(args.data)) as connection:
                db.add_user(connection, username, name, args.role, password)
            print(f"用户已创建：{username}")
            return
        if not 0 <= args.port <= 65535:
            parser.error("端口须在 0 至 65535 之间。")
        with BookingServer(("127.0.0.1", args.port), args.data, demo=args.demo) as server:
            print(f"实验室设备预约系统  http://127.0.0.1:{server.server_port}", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError) as error:
        parser.exit(1, f"启动失败：{error}\n")
    except sqlite3.IntegrityError:
        parser.exit(1, "无法创建用户，用户名可能已经存在。\n")
    except sqlite3.Error:
        parser.exit(1, "无法访问 SQLite 数据文件。\n")


if __name__ == "__main__":
    main()
