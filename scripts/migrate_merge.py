#!/usr/bin/env python3
"""Gabungkan salinan DB WA Panel ke salinan DB wasend (versi gabung).

KEAMANAN:
- Script ini HANYA bekerja pada SALINAN file DB. Path live ditolak:
  /app/data/wasend.db, /app/data/wapanel.db, dan apa pun di bawah /app/data.
- Default: --dry-run (rencana saja, rollback, tidak ada yang ditulis).
  Tulis sungguhan hanya dengan --apply.
- Target (--wasend-db) adalah BASIS: skema wasend dipertahankan; data panel
  digabungkan ke dalamnya. Tanpa pairing ulang (slot GoWA sudah ada).

Aturan gabung:
- users: digabung per username (username sama = satu akun; hash wasend
  dipertahankan, perbedaan hash dilaporkan). Pengguna panel yang belum ada
  dibuat baru (is_admin dipertahankan; admin pertama panel TIDAK otomatis
  jadi admin bila wasend sudah punya admin).
- user_devices: digabung per gowa_device_id (yang sama dipertahankan milik
  wasend; konflik pemilik dilaporkan). Perangkat impor is_default=0 kecuali
  user itu belum punya perangkat sama sekali di wasend.
- user_sessions + chat_messages: INSERT OR IGNORE.
- chat_messages dengan wa_message_id kosong bisa ter-skip oleh unique index
  (device_id, wa_message_id) — dilaporkan jumlahnya.

Pemakaian:
  python3 migrate_merge.py --wasend-db /tmp/salinan/wasend.db \
      --panel-db /tmp/salinan/wapanel.db [--apply]
"""
from __future__ import annotations

import argparse
import sqlite3
import sys

LIVE_PATHS = {"/app/data/wasend.db", "/app/data/wapanel.db"}


def _is_live(path: str) -> bool:
    p = path.rstrip("/")
    return p in LIVE_PATHS or p.startswith("/app/data/")


def _cols(con: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in con.execute(f"PRAGMA table_info({table})")}


def _ensure_superset(con: sqlite3.Connection) -> None:
    """Pastikan kolom gabungan ada di DB target (idempotent)."""
    for table, wanted in (
        ("users", {"gowa_device_id": "TEXT DEFAULT ''",
                   "device_name": "TEXT DEFAULT ''"}),
        ("user_devices", {"phone": "TEXT DEFAULT ''",
                          "is_default": "INTEGER DEFAULT 0",
                          "last_logged_in_at": "TEXT"}),
    ):
        have = _cols(con, table)
        for col, ddl in wanted.items():
            if col not in have:
                con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--wasend-db", required=True,
                    help="Salinan wasend.db (basis, ditulis bila --apply)")
    ap.add_argument("--panel-db", required=True,
                    help="Salinan wapanel.db (sumber, hanya dibaca)")
    ap.add_argument("--apply", action="store_true",
                    help="Tulis perubahan (tanpa flag ini = dry-run)")
    args = ap.parse_args()

    if _is_live(args.wasend_db) or _is_live(args.panel_db):
        print("DITOLAK: script ini hanya untuk SALINAN DB, bukan path live "
              "(/app/data/...). Salin dulu file DB-nya ke /tmp.", file=sys.stderr)
        return 2
    if args.wasend_db == args.panel_db:
        print("DITOLAK: --wasend-db dan --panel-db tidak boleh sama.", file=sys.stderr)
        return 2

    mode = "APPLY" if args.apply else "DRY-RUN"
    print(f"[{mode}] wasend basis : {args.wasend_db}")
    print(f"[{mode}] panel sumber : {args.panel_db}")

    tgt = sqlite3.connect(args.wasend_db)
    tgt.row_factory = sqlite3.Row
    src = sqlite3.connect(f"file:{args.panel_db}?mode=ro", uri=True)
    src.row_factory = sqlite3.Row
    try:
        _ensure_superset(tgt)

        # -- users ---------------------------------------------------
        wasend_users = {r["username"]: dict(r)
                        for r in tgt.execute("SELECT * FROM users")}
        user_map: dict[int, int] = {}  # panel user id -> wasend user id
        n_user_new = n_user_same = n_hash_diff = 0
        for u in src.execute("SELECT * FROM users"):
            if u["username"] in wasend_users:
                w = wasend_users[u["username"]]
                user_map[u["id"]] = w["id"]
                n_user_same += 1
                if u["password_hash"] != w["password_hash"]:
                    n_hash_diff += 1
                    print(f"  ! hash beda untuk user '{u['username']}' "
                          f"(panel id {u['id']} vs wasend id {w['id']}): "
                          f"hash wasend dipertahankan")
            else:
                cur = tgt.execute(
                    "INSERT INTO users (username, password_hash, is_admin) "
                    "VALUES (?, ?, ?)",
                    (u["username"], u["password_hash"], u["is_admin"]))
                user_map[u["id"]] = cur.lastrowid
                wasend_users[u["username"]] = {"id": cur.lastrowid}
                n_user_new += 1
                print(f"  + user baru '{u['username']}' (id {cur.lastrowid}, "
                      f"admin={bool(u['is_admin'])})")

        # -- user_devices --------------------------------------------
        claimed = {r["gowa_device_id"]: dict(r) for r in
                   tgt.execute("SELECT * FROM user_devices")}
        n_dev_new = n_dev_same = n_dev_conflict = 0
        for d in src.execute("SELECT * FROM user_devices"):
            gid = d["gowa_device_id"]
            owner = user_map[d["user_id"]]
            if gid in claimed:
                n_dev_same += 1
                if claimed[gid]["user_id"] != owner:
                    n_dev_conflict += 1
                    print(f"  ! konflik pemilik perangkat '{gid}': "
                          f"wasend user {claimed[gid]['user_id']} vs "
                          f"panel user {d['user_id']} "
                          f"(pemilik wasend dipertahankan)")
                continue
            has_any = tgt.execute(
                "SELECT COUNT(*) FROM user_devices WHERE user_id = ?",
                (owner,)).fetchone()[0] > 0
            tgt.execute(
                "INSERT INTO user_devices "
                "(user_id, gowa_device_id, device_name, phone, is_default) "
                "VALUES (?, ?, ?, ?, ?)",
                (owner, gid, d["device_name"], d["phone"],
                 0 if has_any else 1))
            claimed[gid] = {"user_id": owner}
            n_dev_new += 1
            print(f"  + perangkat '{gid}' -> user {owner} "
                  f"(default={0 if has_any else 1})")

        # -- user_sessions -------------------------------------------
        n_sess = 0
        for s in src.execute("SELECT * FROM user_sessions"):
            cur = tgt.execute(
                "INSERT OR IGNORE INTO user_sessions "
                "(token_hash, user_id, created_at, expires_at) "
                "VALUES (?, ?, ?, ?)",
                (s["token_hash"], user_map[s["user_id"]],
                 s["created_at"], s["expires_at"]))
            n_sess += cur.rowcount or 0

        # -- chat_messages -------------------------------------------
        n_msg = n_msg_skip = 0
        for m in src.execute("SELECT * FROM chat_messages"):
            cur = tgt.execute(
                "INSERT OR IGNORE INTO chat_messages "
                "(user_id, device_id, chat_jid, chat_name, direction, "
                " sender, body, wa_message_id, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (user_map[m["user_id"]], m["device_id"], m["chat_jid"],
                 m["chat_name"], m["direction"], m["sender"], m["body"],
                 m["wa_message_id"], m["created_at"]))
            if cur.rowcount:
                n_msg += 1
            else:
                n_msg_skip += 1

        print(f"[{mode}] ringkasan: users sama={n_user_same} baru={n_user_new} "
              f"hash-beda={n_hash_diff}; devices sama={n_dev_same} "
              f"baru={n_dev_new} konflik-pemilik={n_dev_conflict}; "
              f"sessions disalin={n_sess}; chat_messages disalin={n_msg} "
              f"ter-skip(dup)={n_msg_skip}")
        if args.apply:
            tgt.commit()
            print("[APPLY] perubahan disimpan.")
        else:
            tgt.rollback()
            print("[DRY-RUN] tidak ada yang ditulis. Ulangi dengan --apply "
                  "untuk menulis.")
        return 0
    finally:
        tgt.close()
        src.close()


if __name__ == "__main__":
    raise SystemExit(main())
