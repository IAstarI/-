import hashlib
import hmac
import re
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone


SHANGHAI = timezone(timedelta(hours=8), name="Asia/Shanghai")
USERNAME = re.compile(r"[a-z0-9][a-z0-9_.-]{0,39}")
PASSWORD_ROUNDS = 600_000
DUMMY_SALT = bytes(16)
DUMMY_HASH = bytes(32)

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('member', 'admin')),
    salt BLOB NOT NULL,
    password_hash BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash BLOB PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    expires_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_by_expiry ON sessions(expires_at);
CREATE TABLE IF NOT EXISTS equipment (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    location TEXT NOT NULL,
    description TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    UNIQUE(name, location)
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    equipment_id INTEGER NOT NULL REFERENCES equipment(id),
    user_id INTEGER NOT NULL REFERENCES users(id),
    start TEXT NOT NULL,
    end TEXT NOT NULL CHECK (end > start),
    kind TEXT NOT NULL CHECK (kind IN ('booking', 'maintenance')),
    status TEXT NOT NULL DEFAULT 'confirmed' CHECK (status IN ('confirmed', 'cancelled')),
    reason TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS events_by_equipment ON events(equipment_id, status, start, end);
CREATE INDEX IF NOT EXISTS events_by_day ON events(status, start);
CREATE INDEX IF NOT EXISTS events_by_owner ON events(user_id, start);
"""

DEMO_USERS = (
    ("member", "林晓", "member", "member-demo-2026"),
    ("teammate", "陈嘉", "member", "teammate-demo-2026"),
    ("admin", "周老师", "admin", "admin-demo-2026"),
)
DEMO_EQUIPMENT = (
    ("倒置荧光显微镜", "光学成像", "实验楼 A301", "支持明场与多通道荧光成像，使用前请联系管理员确认物镜。"),
    ("高速冷冻离心机", "样品制备", "实验楼 A302", "使用前确认配平并选择适配的转子。"),
    ("台式三维打印机", "数字制造", "实验楼 B204", "使用 PLA 耗材，预约时请预留装卸时间。"),
    ("数字示波器", "电子测量", "实验楼 B205", "可进行四通道波形测量，探头由实验室提供。"),
    ("紫外可见分光光度计", "分析仪器", "实验楼 A303", "提供常用波长扫描和定点吸光度测量。"),
    ("恒温振荡培养箱", "样品制备", "实验楼 A304", "请在预约时段开始前确认样品容器尺寸。"),
)


def connect(path):
    connection = sqlite3.connect(path, timeout=5, isolation_level=None)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def now_text():
    return datetime.now(SHANGHAI).isoformat(timespec="minutes")[:16]


def password_digest(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PASSWORD_ROUNDS)


def valid_password(password):
    return isinstance(password, str) and 12 <= len(password) <= 256


def verify_credentials(connection, username, password):
    row = connection.execute(
        "SELECT id, username, name, role, salt, password_hash FROM users WHERE username = ?",
        (username,),
    ).fetchone()
    salt = row["salt"] if row else DUMMY_SALT
    expected = row["password_hash"] if row else DUMMY_HASH
    matched = hmac.compare_digest(password_digest(password, salt), expected)
    return row if row and matched else None


def add_user(connection, username, name, role, password):
    if not USERNAME.fullmatch(username):
        raise ValueError("用户名须为 1 至 40 个字符，由小写字母、数字、点、横线或下划线组成。")
    if not 1 <= len(name) <= 80:
        raise ValueError("显示姓名须为 1 至 80 个字符。")
    if not valid_password(password):
        raise ValueError("密码须为 12 至 256 个字符。")
    salt = secrets.token_bytes(16)
    connection.execute(
        "INSERT INTO users(username, name, role, salt, password_hash) VALUES (?, ?, ?, ?, ?)",
        (username, name, role, salt, password_digest(password, salt)),
    )


def next_business_day(day):
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day


def seed_demo(connection):
    for user in DEMO_USERS:
        add_user(connection, *user)
    connection.executemany(
        "INSERT INTO equipment(name, category, location, description) VALUES (?, ?, ?, ?)",
        DEMO_EQUIPMENT,
    )
    today = next_business_day(datetime.now(SHANGHAI).date())
    following_day = next_business_day(today + timedelta(days=1))
    examples = (
        (1, "teammate", today, "10:00", "11:00", "booking", "荧光样品成像"),
        (2, "admin", today, "14:00", "16:00", "maintenance", "例行维护与转子检查"),
        (3, "member", following_day, "10:00", "11:00", "booking", "打印演示模型"),
    )
    connection.executemany(
        """INSERT INTO events(equipment_id, user_id, start, end, kind, reason)
        VALUES (?, (SELECT id FROM users WHERE username = ?), ?, ?, ?, ?)""",
        [(equipment_id, username, f"{day}T{start}", f"{day}T{end}", kind, reason)
         for equipment_id, username, day, start, end, kind, reason in examples],
    )


def initialize(path, demo, admin_username, admin_password):
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = "demo" if demo else "normal"
    with closing(connect(path)) as connection:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.executescript(SCHEMA)
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            setting = connection.execute("SELECT value FROM settings WHERE key = 'mode'").fetchone()
            if setting:
                if setting["value"] != mode:
                    raise ValueError("演示与普通模式应使用不同的数据文件，请用 --data 指定路径。")
                return
            if demo:
                seed_demo(connection)
            else:
                if not valid_password(admin_password):
                    raise ValueError("首次启动请设置 BOOKING_ADMIN_PASSWORD（12 至 256 个字符），或使用 --demo。")
                add_user(connection, admin_username, "实验室管理员", "admin", admin_password)
            connection.execute("INSERT INTO settings(key, value) VALUES ('mode', ?)", (mode,))
