# Uji lokal — wasend-merged (10 Des 2026)

Lingkungan uji: venv `.venv` (Python 3.12, fastapi 0.128.8, streamlit 1.54.0),
Caddy 2.10.2 (amd64, unduh dari release resmi), DB uji BARU di
`/tmp/wasend-merged-test/run/wasend.db` (bukan DB live), GoWA diarahkan ke
`http://127.0.0.1:9` (sengaja tidak terjangkau — status perangkat jadi
`unknown`, ini perilaku fallback yang diharapkan). Kredensial uji
(`ADMIN_PASSWORD=test-admin-123`, `GOWA_WEBHOOK_SECRET=test-secret-123`)
hanya untuk pengujian lokal, bukan kredensial live.

Cara menjalankan ulang: `APP_DIR=$PWD DB_PATH=/tmp/.../wasend.db
ADMIN_USERNAME=admin ADMIN_PASSWORD=test-admin-123 GOWA_BASE_URL=http://127.0.0.1:9
GOWA_WEBHOOK_SECRET=test-secret-123 WA_PROVIDER=gowa
PATH=$PWD/.venv/bin:/tmp/wasend-merged-test/bin:$PATH bash start.sh`
(lalu buka http://127.0.0.1:8080/).

## Hasil

| # | Uji | Hasil |
|---|-----|-------|
| 1 | `GET /` lewat Caddy | 200, halaman Streamlit asli |
| 2 | `GET /panel/` tanpa login | 302 → `/panel/login` (prefix root_path benar) |
| 3 | `GET /panel` (tanpa slash) | 308 → `/panel/` |
| 4 | `GET /panel/static/style.css` | 200 |
| 5 | `GET /health` | 200 `{"status":"ok","bot":"WhatsApp Bulk Sender",...,"provider":"gowa"}` |
| 6 | `POST /gowa-incoming` tanpa signature | `{"status":"ignored"}` |
| 7 | `GET /_stcore/health` | 200 |
| 8 | Websocket `/_stcore/stream` lewat Caddy | **101 Switching Protocols** (Tornado di belakang Caddy) |
| 9 | HTML `/panel/login` | semua href/action berprefix `/panel` |
| 10 | Register panel `uji1` → login → `/panel/api/me` | 302 → `/panel/devices`; `{"ok":true,"username":"uji1",...}`; logout + login ulang berhasil |
| 11 | Perangkat `wapl-uji1` (dimasukkan langsung ke DB bersama) | panel `/api/devices` menampilkannya (state `unknown`, GoWA tidak terjangkau); wasend `get_user_devices` mengembalikan baris yang sama; `get_user_id_by_device` → user id benar |
| 12 | PBKDF2 silang | hash panel terverifikasi wasend dan sebaliknya; format `pbkdf2$200000$...` sama |
| 13 | Webhook HMAC (event `message`, device `wapl-uji1`) | `{"status":"ok"}`; masuk `incoming_replies` DAN `chat_messages` (chat_jid, nama, arah, isi, wa_message_id benar) |
| 14 | Panel baca jembatan webhook | `/api/messages` menampilkan pesan; `/api/chats` menampilkan chat (nama "Andi"); `/api/updates?since=0` menampilkan pesan |
| 15 | Webhook duplikat (wa_message_id sama) | `chat_messages` tetap 1 baris (dedup oleh unique index); `incoming_replies` jadi 2 baris (perilaku lama wasend, tanpa dedup — bukan regresi) |
| 16 | Panel standalone (tanpa `--root-path`, port 8002) | `/login` HTML tanpa prefix `/panel`; `/devices` → 302 `/login`; static 200 — mode standalone tetap jalan |
| 17 | `st.link_button("💬 WA Panel", "/panel/")` | AppTest minimal: proto ter-render `label: "💬 WA Panel" url: "/panel/" type: "secondary"`, tanpa exception — URL relatif diterima Streamlit 1.54 |
| 18 | Migrasi `scripts/migrate_merge.py` (DB sintetis) | path live ditolak (exit 2); dry-run benar; apply benar (user sama/hash-beda, user baru, perangkat baru + default, konflik pemilik dilaporkan, sessions + chat_messages disalin, duplikat ter-skip); konflik pemilik terverifikasi terpisah |
| 19 | Dashboard asli (AppTest + login admin) | **LOLOS**: login admin berhasil tanpa exception; proto `link_button` ditemukan di tree sidebar: `label: "💬 WA Panel" url: "/panel/" type: "secondary"` — tombol WA Panel ter-render di sidebar dashboard asli setelah login |

## Catatan

- Satu-satunya "error" di log proses uji adalah kegagalan koneksi ke GoWA
  `127.0.0.1:9` (sengaja tidak terjangkau) — fallback `unknown`/best-effort
  bekerja seperti dirancang, bukan kegagalan aplikasi.
- `incoming_replies` tidak mendedup webhook ganda (baris 15) — perilaku lama
  wasend; `chat_messages` mendedup lewat unique index.
- Pesan keluar lewat wasend tetap tidak masuk `chat_messages` (hanya balasan
  webhook + kiriman dari panel) — kekurangan yang sudah diketahui sejak
  perancangan.
- Login panel tetap sesi terpisah (username/sandi sama, login sekali lagi di
  `/panel`).
- Bila satu proses anak mati, tidak ada auto-restart di dalam container
  (restart mengandalkan container/Dokploy).
