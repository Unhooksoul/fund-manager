"""SQLite 数据层：表结构、迁移、种子数据导入、用户与历史归档。"""
import json
import os
import secrets
import sqlite3
from datetime import date, datetime

from werkzeug.security import generate_password_hash

SCHEMA = """
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS deposits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account TEXT NOT NULL DEFAULT '',
    product TEXT NOT NULL DEFAULT '',
    principal REAL NOT NULL DEFAULT 0,
    interest REAL NOT NULL DEFAULT 0,
    total REAL NOT NULL DEFAULT 0,
    maturity_date TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    rate REAL NOT NULL DEFAULT 0,
    start_date TEXT NOT NULL DEFAULT '',
    term_days INTEGER NOT NULL DEFAULT 0,
    category TEXT NOT NULL DEFAULT '存款',
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ref_id INTEGER,
    action TEXT NOT NULL DEFAULT '结清',
    account TEXT NOT NULL DEFAULT '',
    product TEXT NOT NULL DEFAULT '',
    principal REAL NOT NULL DEFAULT 0,
    interest REAL NOT NULL DEFAULT 0,
    total REAL NOT NULL DEFAULT 0,
    maturity_date TEXT NOT NULL DEFAULT '',
    start_date TEXT NOT NULL DEFAULT '',
    term_days INTEGER NOT NULL DEFAULT 0,
    rate REAL NOT NULL DEFAULT 0,
    category TEXT NOT NULL DEFAULT '存款',
    note TEXT NOT NULL DEFAULT '',
    actual_interest REAL,
    actual_total REAL,
    actual_rate REAL,
    settled_date TEXT NOT NULL DEFAULT '',
    actual_days INTEGER,
    archived_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS insurance (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    seq TEXT, name TEXT, company TEXT, policy_no TEXT, coverage REAL,
    product TEXT, start_date TEXT, valid_until TEXT, premium REAL,
    channel TEXT, phone TEXT, note TEXT
);

CREATE TABLE IF NOT EXISTS bad_debts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    row_label TEXT, due_date TEXT, principal REAL, interest REAL,
    item TEXT, balance REAL, frozen REAL, owe REAL, note TEXT
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS notify_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    deposit_id INTEGER,
    channel TEXT,
    kind TEXT,
    message TEXT,
    status TEXT,
    sent_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    last_login TEXT
);

CREATE TABLE IF NOT EXISTS op_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT,
    action TEXT,
    detail TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
"""

DEFAULT_SETTINGS = {
    "app_name": "资金管理",
    "notify_channels": json.dumps({
        "dingtalk": {"enabled": False, "webhook": "", "secret": ""},
        "wecom": {"enabled": False, "webhook": ""},
        "feishu": {"enabled": False, "webhook": ""},
        "email": {"enabled": False, "smtp_host": "", "port": "465",
                  "user": "", "password": "", "to": "", "ssl": True},
        "telegram": {"enabled": False, "token": "", "chat_id": ""},
    }, ensure_ascii=False),
    "remind_days": "30,7,1,0,-1,-7",
    "remind_time": "08:00",
    "digest_enabled": "1",
}

# 老库可能缺少的列，按顺序补齐
DEPOSIT_EXTRA_COLUMNS = {
    "actual_interest": "REAL",
    "actual_total": "REAL",
    "actual_rate": "REAL",
    "settled_date": "TEXT NOT NULL DEFAULT ''",
    "actual_days": "INTEGER",
}


def connect(path):
    conn = sqlite3.connect(path, timeout=15)
    conn.row_factory = sqlite3.Row
    return conn


def ensure_columns(conn, table, columns):
    existing = {r["name"] for r in conn.execute("PRAGMA table_info({})".format(table))}
    for name, decl in columns.items():
        if name not in existing:
            conn.execute("ALTER TABLE {} ADD COLUMN {} {}".format(table, name, decl))


def init_db(path):
    conn = connect(path)
    try:
        conn.executescript(SCHEMA)
        ensure_columns(conn, "deposits", DEPOSIT_EXTRA_COLUMNS)
        for k, v in DEFAULT_SETTINGS.items():
            conn.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))
        # 默认管理员账号 admin / admin123
        if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
            conn.execute(
                "INSERT INTO users(username,password_hash) VALUES(?,?)",
                ("admin", generate_password_hash("admin123", method="pbkdf2:sha256")),
            )
        conn.commit()
    finally:
        conn.close()


def get_or_create_secret(data_dir):
    """持久化 SECRET_KEY，避免重启后会话失效。"""
    path = os.path.join(data_dir, "secret.key")
    env = os.environ.get("SECRET_KEY")
    if env:
        return env
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                value = f.read().strip()
            if value:
                return value
        except OSError:
            pass
    value = secrets.token_hex(32)
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(value)
    except OSError:
        pass
    return value


def get_setting(conn, key, default=""):
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(conn, key, value):
    conn.execute(
        "INSERT INTO settings(key,value) VALUES(?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, str(value)),
    )
    conn.commit()


def log_op(conn, username, action, detail=""):
    conn.execute(
        "INSERT INTO op_log(username,action,detail) VALUES(?,?,?)",
        (username or "", action, str(detail)[:1000]),
    )
    conn.commit()


def seed_if_empty(path):
    """不预置任何数据。所有存款、保单、坏账数据由用户自行录入，仅存于本机 /data。"""
    return


def log_notify(conn, deposit_id, channel, kind, message, status):
    conn.execute(
        "INSERT INTO notify_log(deposit_id,channel,kind,message,status) VALUES(?,?,?,?,?)",
        (deposit_id, channel, kind, message[:2000], status),
    )
    conn.commit()
