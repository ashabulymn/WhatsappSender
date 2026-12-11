# wasend-merged — satu container, satu domain, satu DB

Gabungan **wasend** (pengirim broadcast, Streamlit + webhook FastAPI) dan
**WA Panel** (chat ala WhatsApp Web, FastAPI) di atas backend GoWA yang sama.

Rancangan yang disetujui pengguna (10 Des 2026): satu domain saja
`wasend.masyamin.biz.id`; WA Panel masuk menu wasend; satu container; satu
database SQLite bersama (`wasend.db` master); penghubung antar-aplikasi adalah
`gowa_device_id` (ID slot perangkat di GoWA).

## Arsitektur

```
wasend.masyamin.biz.id
  │  Caddy :8080 (satu port keluar)
  ├─ /               → Streamlit dashboard wasend :8501
  │     (menu sidebar ada tombol "💬 WA Panel" → /panel/)
  ├─ /panel/*        → WA Panel :8001 (uvicorn --root-path /panel)
  └─ /gowa-incoming, /webhook*, /twilio-status, /health
                     → webhook wasend :8000
```

Proses di `start.sh` (4 proses): webhook :8000, Streamlit :8501, panel :8001,
Caddy :8080. Tanpa auto-restart per proses — restart mengandalkan container.

## Layout tree

- `src/` — kode wasend (dashboard Streamlit, webhook, database, sender, ...)
- `wapanel/` — kode WA Panel (app FastAPI, db, gowa, templates, static)
- `scripts/migrate_merge.py` — gabungkan salinan DB lama (lihat MIGRATION.md)
- `requirements.txt`, `Dockerfile`, `start.sh`, `Caddyfile` — build gabungan

## Database bersama

Satu file `wasend.db` (`DB_PATH`, default `/app/data/wasend.db`). DDL kedua
sisi adalah superset yang sama: `users` (dengan kolom legacy wasend
`gowa_device_id`/`device_name`), `user_devices` (kolom gabungan: `phone` dari
panel + `is_default`/`last_logged_in_at` dari wasend), `user_sessions`
(identik di kedua sisi; wasend pakai token `?s=`, panel pakai cookie
`wapl_session`), `chat_messages` (chat panel; diisi kiriman panel + balasan
webhook wasend lewat jembatan di `webhook.py`).

Auth PBKDF2 identik (`pbkdf2$200000$salt$hash`) di kedua sisi — satu akun
(username + sandi yang sama) bisa login ke wasend maupun ke panel, walau
sesinya tetap terpisah (login sekali lagi di `/panel`).

## Yang sengaja TIDAK digabung

- Pesan keluar lewat wasend tidak masuk `chat_messages` — hanya balasan
  webhook + kiriman dari panel yang tampil di chat WA Panel.
- Login panel tetap sesi terpisah (SSO sejati tidak termasuk).
- Webhook GoWA tetap satu URL global milik wasend (`/gowa-incoming`).

## Migrasi data lama

Lihat `MIGRATION.md` + `scripts/migrate_merge.py` (hanya salinan DB,
dry-run default, menolak path live).

## Uji lokal

Lihat `TEST-LOCAL.md` (dibuat saat verifikasi 10 Des 2026).
