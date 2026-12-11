# Deploy wa-panel ke Dokploy (domain terpisah dari GoWA)

Aplikasi ini **tidak mengubah** container/aplikasi GoWA sama sekali.
Ia hanya memanggil API resmi GoWA lewat `GOWA_BASE_URL` + Basic Auth.

## 1. Buat repo GitHub (sekali saja)

- Repo privat baru: `ashabulymn/wa-panel`
- Push isi folder ini ke branch `main`.

## 2. Buat aplikasi baru di Dokploy

- **Project**: LABS (sama seperti wasend)
- **Tipe**: Application → dari GitHub repo `ashabulymn/wa-panel`, branch `main`
- **Build**: Dockerfile (otomatis terdeteksi) — biarkan "Docker Context Path" kosong
  (Dockerfile ada di root repo, jadi tidak perlu diisi seperti kasus subdir).
- **Port**: `8000`
- **Domain**: tambahkan domain baru, misalnya `wa.masyamin.biz.id`
  (atau subdomain lain sesuai selera — atur juga DNS-nya ke VPS)
- **Volume**: mount persisten, mis. `wa-panel-data` → `/app/data`
  (agar database SQLite & akun tidak hilang saat redeploy)

## 3. Environment variables

| Key | Isi |
|---|---|
| `APP_NAME` | `WA Panel` (bebas) |
| `GOWA_BASE_URL` | `https://whatsapp.masyamin.biz.id` |
| `GOWA_USERNAME` | username Basic Auth GoWA (sama seperti di wasend) |
| `GOWA_PASSWORD` | password Basic Auth GoWA (sama seperti di wasend) |
| `GOWA_WEBHOOK_SECRET` | lihat catatan webhook di bawah |
| `DB_PATH` | `/app/data/wapanel.db` |
| `DEVICE_MAX_PER_USER` | `3` |

## 4. Webhook pesan masuk (opsional)

GoWA hanya punya **satu** URL webhook global. Saat ini webhook dipakai wasend
(`/gowa-incoming` di wasend). Dampaknya untuk panel ini:

- ✅ **Kirim pesan**: selalu jalan (langsung via API GoWA).
- ✅ **Riwayat chat**: pesan terkirim tersimpan otomatis; pesan masuk tampil
  setelah diterima.
- ⚠️ **Pesan masuk real-time**: hanya tampil jika URL webhook GoWA diarahkan ke
  `https://<domain-panel-ini>/gowa-incoming` **dan** `GOWA_WEBHOOK_SECRET`
  diisi sama dengan konfigurasi GoWA.

Jika webhook tetap milik wasend, chat di panel ini tetap berfungsi untuk
mengirim + melihat pesan terkirim; pesan masuk bisa dicek lewat tombol
"Sinkron" (best-effort, tergantung endpoint GoWA) atau tetap dibaca di wasend.

## 5. Verifikasi

1. Buka `https://<domain-baru>/health` → harus `{"status":"ok",...}`.
2. Buka domain → halaman login. Daftar akun pertama → otomatis jadi **admin**.
3. Login → "Tambah perangkat" → scan QR dari WhatsApp HP.
4. Maksimal **3 perangkat** per user — penambahan ke-4 ditolak dengan pesan jelas.
5. Klik "💬 Buka Chat" → tampilan ala WhatsApp Web (kiri daftar chat, kanan isi).

## Catatan keamanan

- Kredensial GoWA hanya disimpan sebagai env di Dokploy, tidak pernah ke browser.
- Tiap user hanya melihat perangkat & chat miliknya (`user_id ↔ device_id`).
- Admin (user pertama) bisa melihat semua — pakai untuk akun sendiri saja.
