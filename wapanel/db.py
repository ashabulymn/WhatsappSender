"""wa-panel — SQLite storage: users, devices, chat messages, sessions.

Read-only terhadap GoWA: semua data sesi WhatsApp tetap milik GoWA,
di sini hanya peta user -> device dan salinan pesan untuk tampilan chat.
"""
from __future__ import annotations

import aiosqlite
import os
import time

DB_PATH = os.getenv("DB_PATH", "/app/data/wapanel.db")

MAX_DEVICES_PER_USER = int(os.getenv("DEVICE_MAX_PER_USER", "3") or 3)

_SCHEMA = """
-- Skema gabungan (shared DB dengan wasend): DDL ini superset dari kedua sisi,
-- siapa pun yang init duluan hasilnya sama. Kolom gowa_device_id/device_name
-- di users adalah kolom legacy wasend (dipakai get_all_users); kolom
-- is_default/last_logged_in_at di user_devices berasal dari wasend.
CREATE TABLE IF NOT EXISTS users (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    username        TEXT UNIQUE NOT NULL,
    password_hash   TEXT NOT NULL,
    is_admin        INTEGER DEFAULT 0,
    gowa_device_id  TEXT DEFAULT '',
    device_name     TEXT DEFAULT '',
    created_at      TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS user_devices (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    gowa_device_id  TEXT NOT NULL UNIQUE,
    device_name     TEXT DEFAULT '',
    phone           TEXT DEFAULT '',
    is_default      INTEGER DEFAULT 0,
    last_logged_in_at TEXT,
    created_at      TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_user_devices_user ON user_devices(user_id);

CREATE TABLE IF NOT EXISTS user_sessions (
    token_hash  TEXT PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at  TEXT DEFAULT (datetime('now')),
    expires_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_messages (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL,
    device_id       TEXT NOT NULL DEFAULT '',
    chat_jid        TEXT NOT NULL DEFAULT '',
    chat_name       TEXT DEFAULT '',
    direction       TEXT NOT NULL DEFAULT 'in',   -- 'in' | 'out'
    sender          TEXT DEFAULT '',
    body            TEXT DEFAULT '',
    wa_message_id   TEXT DEFAULT '',
    created_at      TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_chat_msg_lookup
    ON chat_messages(user_id, device_id, chat_jid, id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_chat_msg_waid
    ON chat_messages(device_id, wa_message_id);
"""


async def _connect() -> aiosqlite.Connection:
    db = await aiosqlite.connect(DB_PATH)
    db.row_factory = aiosqlite.Row
    return db


async def _ensure_columns(db) -> None:
    """Tambah kolom gabungan yang hilang (untuk DB panel lama / DB wasend
    yang dibuat sebelum kolom phone ada). Idempotent."""
    async def _cols(table: str) -> set[str]:
        cur = await db.execute(f"PRAGMA table_info({table})")
        return {r[1] for r in await cur.fetchall()}

    for table, wanted in (
        ("users", {"gowa_device_id": "TEXT DEFAULT ''",
                   "device_name": "TEXT DEFAULT ''"}),
        ("user_devices", {"phone": "TEXT DEFAULT ''",
                          "is_default": "INTEGER DEFAULT 0",
                          "last_logged_in_at": "TEXT"}),
    ):
        have = await _cols(table)
        for col, ddl in wanted.items():
            if col not in have:
                await db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")


async def init() -> None:
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    db = await _connect()
    try:
        await db.executescript(_SCHEMA)
        await _ensure_columns(db)
        await db.commit()
    finally:
        await db.close()


# -- users --------------------------------------------------------

async def count_users() -> int:
    db = await _connect()
    try:
        cur = await db.execute("SELECT COUNT(*) FROM users")
        return (await cur.fetchone())[0]
    finally:
        await db.close()


async def get_user_by_username(username: str) -> dict | None:
    db = await _connect()
    try:
        cur = await db.execute("SELECT * FROM users WHERE username = ?", (username.strip(),))
        row = await cur.fetchone()
        return dict(row) if row else None
    finally:
        await db.close()


async def get_user(user_id: int) -> dict | None:
    db = await _connect()
    try:
        cur = await db.execute("SELECT * FROM users WHERE id = ?", (user_id,))
        row = await cur.fetchone()
        return dict(row) if row else None
    finally:
        await db.close()


async def create_user(username: str, password_hash: str, is_admin: bool = False) -> dict:
    db = await _connect()
    try:
        cur = await db.execute(
            "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
            (username.strip(), password_hash, 1 if is_admin else 0),
        )
        await db.commit()
        return await get_user(cur.lastrowid)
    finally:
        await db.close()


async def list_users() -> list[dict]:
    db = await _connect()
    try:
        cur = await db.execute(
            "SELECT id, username, is_admin, created_at FROM users ORDER BY id")
        return [dict(r) for r in await cur.fetchall()]
    finally:
        await db.close()


# -- sessions ------------------------------------------------------

async def create_session(user_id: int, token_hash: str, ttl_seconds: int = 30 * 86400) -> None:
    db = await _connect()
    try:
        expires = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() + ttl_seconds))
        await db.execute(
            "INSERT INTO user_sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
            (token_hash, user_id, expires),
        )
        await db.commit()
    finally:
        await db.close()


async def get_session_user(token_hash: str) -> dict | None:
    db = await _connect()
    try:
        cur = await db.execute(
            """SELECT u.* FROM user_sessions s JOIN users u ON u.id = s.user_id
               WHERE s.token_hash = ? AND s.expires_at > datetime('now')""",
            (token_hash,),
        )
        row = await cur.fetchone()
        return dict(row) if row else None
    finally:
        await db.close()


async def delete_session(token_hash: str) -> None:
    db = await _connect()
    try:
        await db.execute("DELETE FROM user_sessions WHERE token_hash = ?", (token_hash,))
        await db.commit()
    finally:
        await db.close()


# -- devices -------------------------------------------------------

async def get_user_devices(user_id: int) -> list[dict]:
    db = await _connect()
    try:
        cur = await db.execute(
            "SELECT * FROM user_devices WHERE user_id = ? ORDER BY id", (user_id,))
        return [dict(r) for r in await cur.fetchall()]
    finally:
        await db.close()


async def get_device(user_id: int, gowa_device_id: str) -> dict | None:
    """Device milik user (atau semua bila user_id=0 dipakai admin)."""
    db = await _connect()
    try:
        if user_id == 0:
            cur = await db.execute(
                "SELECT * FROM user_devices WHERE gowa_device_id = ?", (gowa_device_id,))
        else:
            cur = await db.execute(
                "SELECT * FROM user_devices WHERE user_id = ? AND gowa_device_id = ?",
                (user_id, gowa_device_id),
            )
        row = await cur.fetchone()
        return dict(row) if row else None
    finally:
        await db.close()


async def get_user_id_by_device(gowa_device_id: str) -> int | None:
    db = await _connect()
    try:
        cur = await db.execute(
            "SELECT user_id FROM user_devices WHERE gowa_device_id = ?", (gowa_device_id,))
        row = await cur.fetchone()
        return row["user_id"] if row else None
    finally:
        await db.close()


async def add_user_device(user_id: int, gowa_device_id: str, device_name: str = "") -> dict:
    """Catat slot GoWA untuk user. Raises ValueError('max_devices') bila penuh."""
    db = await _connect()
    try:
        cur = await db.execute(
            "SELECT COUNT(*) FROM user_devices WHERE user_id = ?", (user_id,))
        if (await cur.fetchone())[0] >= MAX_DEVICES_PER_USER:
            raise ValueError("max_devices")
        await db.execute(
            "INSERT OR IGNORE INTO user_devices (user_id, gowa_device_id, device_name)"
            " VALUES (?, ?, ?)",
            (user_id, gowa_device_id, device_name or ""),
        )
        await db.commit()
        cur = await db.execute(
            "SELECT * FROM user_devices WHERE gowa_device_id = ?", (gowa_device_id,))
        return dict(await cur.fetchone())
    finally:
        await db.close()


async def rename_device(user_id: int, gowa_device_id: str, device_name: str) -> None:
    db = await _connect()
    try:
        await db.execute(
            "UPDATE user_devices SET device_name = ? WHERE user_id = ? AND gowa_device_id = ?",
            (device_name, user_id, gowa_device_id),
        )
        await db.commit()
    finally:
        await db.close()


async def update_device_phone(gowa_device_id: str, phone: str) -> None:
    db = await _connect()
    try:
        await db.execute(
            "UPDATE user_devices SET phone = ? WHERE gowa_device_id = ?",
            (phone, gowa_device_id),
        )
        await db.commit()
    finally:
        await db.close()


async def remove_user_device(user_id: int, gowa_device_id: str) -> None:
    db = await _connect()
    try:
        await db.execute(
            "DELETE FROM user_devices WHERE user_id = ? AND gowa_device_id = ?",
            (user_id, gowa_device_id),
        )
        await db.commit()
    finally:
        await db.close()


# -- chat messages --------------------------------------------------

async def save_message(user_id: int, device_id: str, chat_jid: str, chat_name: str,
                       direction: str, sender: str, body: str,
                       wa_message_id: str = "") -> None:
    db = await _connect()
    try:
        await db.execute(
            """INSERT OR IGNORE INTO chat_messages
               (user_id, device_id, chat_jid, chat_name, direction, sender, body, wa_message_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (user_id, device_id, chat_jid, chat_name or "", direction,
             sender or "", body or "", wa_message_id or ""),
        )
        # keep chat display name fresh
        if chat_name:
            await db.execute(
                """UPDATE chat_messages SET chat_name = ?
                   WHERE user_id = ? AND device_id = ? AND chat_jid = ?
                     AND (chat_name IS NULL OR chat_name = '')""",
                (chat_name, user_id, device_id, chat_jid),
            )
        await db.commit()
    finally:
        await db.close()


async def get_chats(user_id: int, device_id: str, limit: int = 100) -> list[dict]:
    """Daftar chat terurut pesan terakhir, agregat dari pesan lokal."""
    db = await _connect()
    try:
        cur = await db.execute(
            """SELECT chat_jid,
                      MAX(chat_name) AS chat_name,
                      MAX(id) AS last_id,
                      MAX(created_at) AS last_at,
                      (SELECT body FROM chat_messages m2
                        WHERE m2.user_id = ? AND m2.device_id = ? AND m2.chat_jid = m.chat_jid
                        ORDER BY m2.id DESC LIMIT 1) AS last_body,
                      (SELECT direction FROM chat_messages m3
                        WHERE m3.user_id = ? AND m3.device_id = ? AND m3.chat_jid = m.chat_jid
                        ORDER BY m3.id DESC LIMIT 1) AS last_dir,
                      COUNT(*) AS n
               FROM chat_messages m
               WHERE user_id = ? AND device_id = ?
               GROUP BY chat_jid
               ORDER BY last_id DESC LIMIT ?""",
            (user_id, device_id, user_id, device_id, user_id, device_id, limit),
        )
        return [dict(r) for r in await cur.fetchall()]
    finally:
        await db.close()


async def get_messages(user_id: int, device_id: str, chat_jid: str,
                       limit: int = 200) -> list[dict]:
    db = await _connect()
    try:
        cur = await db.execute(
            """SELECT id, direction, sender, body, wa_message_id, created_at
               FROM chat_messages
               WHERE user_id = ? AND device_id = ? AND chat_jid = ?
               ORDER BY id DESC LIMIT ?""",
            (user_id, device_id, chat_jid, limit),
        )
        rows = [dict(r) for r in await cur.fetchall()]
        rows.reverse()
        return rows
    finally:
        await db.close()


async def get_updates(user_id: int, device_id: str, since_id: int,
                      limit: int = 100) -> list[dict]:
    db = await _connect()
    try:
        cur = await db.execute(
            """SELECT id, chat_jid, chat_name, direction, sender, body, created_at
               FROM chat_messages
               WHERE user_id = ? AND device_id = ? AND id > ?
               ORDER BY id ASC LIMIT ?""",
            (user_id, device_id, since_id, limit),
        )
        return [dict(r) for r in await cur.fetchall()]
    finally:
        await db.close()
