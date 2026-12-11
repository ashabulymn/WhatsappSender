# Migrasi data lama ke DB gabung

DB gabung memakai `wasend.db` sebagai basis. Data dari `wapanel.db` lama
digabungkan dengan `scripts/migrate_merge.py` — **hanya pada salinan file**,
tidak pernah pada file live.

## Langkah

1. Salin kedua file DB ke tempat kerja (jangan pakai file aslinya):

```bash
cp /app/data/wasend.db  /tmp/merge/wasend.db
cp /app/data/wapanel.db /tmp/merge/wapanel.db
```

(Catatan: di server live, salin dari volume `wasend-data` dan
`wa-panel-data` lewat Dokploy/terminal; jangan pernah menjalankan skrip ini
dengan path `/app/data/...` — skrip menolaknya.)

2. Dry-run dulu (default, tidak menulis apa pun):

```bash
python3 scripts/migrate_merge.py \
  --wasend-db /tmp/merge/wasend.db \
  --panel-db  /tmp/merge/wapanel.db
```

3. Periksa ringkasan: user baru/sama, perbedaan hash, konflik pemilik
   perangkat, pesan yang ter-skip (duplikat `wa_message_id`).

4. Bila ringkasan sudah benar, tulis sungguhan:

```bash
python3 scripts/migrate_merge.py \
  --wasend-db /tmp/merge/wasend.db \
  --panel-db  /tmp/merge/wapanel.db --apply
```

5. Pakai hasil `/tmp/merge/wasend.db` sebagai DB awal container gabung
   (atau biarkan container baru dan daftarkan ulang perangkat — slot GoWA
   sudah ada, jadi tidak perlu pairing ulang).

## Aturan gabung

- `users`: per username. Username sama = satu akun; hash wasend
  dipertahankan, perbedaan hash dilaporkan (akun panel yang hash-nya beda
  tetap login dengan sandi wasend-nya).
- `user_devices`: per `gowa_device_id`. Yang sama dipertahankan milik
  wasend; konflik pemilik dilaporkan. Perangkat impor `is_default=0`
  kecuali user itu belum punya perangkat sama sekali.
- `user_sessions` + `chat_messages`: `INSERT OR IGNORE`.
- `chat_messages` dengan `wa_message_id` kosong bisa ter-skip oleh unique
  index `(device_id, wa_message_id)` — jumlahnya dilaporkan.
