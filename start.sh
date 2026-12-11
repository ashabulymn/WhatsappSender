#!/usr/bin/env bash
# wasend-merged — webhook wasend + dashboard Streamlit + WA Panel + Caddy.
# Satu port keluar: PROXY_PORT (default 8080). DB bersama via DB_PATH
# (default /app/data/wasend.db) — dipakai webhook, dashboard, dan panel.
set -euo pipefail

APP_DIR="${APP_DIR:-/app}"
WEBHOOK_PORT="${WEBHOOK_PORT:-8000}"
DASHBOARD_PORT="${DASHBOARD_PORT:-8501}"
PANEL_PORT="${PANEL_PORT:-8001}"
PROXY_PORT="${PROXY_PORT:-8080}"
export DB_PATH="${DB_PATH:-/app/data/wasend.db}"
export UPLOAD_DIR="${UPLOAD_DIR:-/app/data/uploads}"

cd "$APP_DIR"

echo "Starting GoWA webhook receiver on :${WEBHOOK_PORT} ..."
(cd src && uvicorn webhook:app --host 0.0.0.0 --port "${WEBHOOK_PORT}") &
WEBHOOK_PID=$!
sleep 2  # beri webhook kesempatan init DB bersama duluan

echo "Starting Streamlit dashboard on :${DASHBOARD_PORT} ..."
(cd src && streamlit run dashboard.py \
    --server.port="${DASHBOARD_PORT}" \
    --server.address=0.0.0.0 \
    --server.headless=true) &
DASH_PID=$!

echo "Starting WA Panel on :${PANEL_PORT} (root-path /panel) ..."
(cd wapanel && uvicorn app:app --host 0.0.0.0 --port "${PANEL_PORT}" --root-path /panel) &
PANEL_PID=$!

echo "Starting Caddy reverse proxy on :${PROXY_PORT} ..."
caddy run --config Caddyfile --adapter caddyfile &
CADDY_PID=$!

# Matikan semua anak bila sinyal datang; bila satu anak mati, matikan sisanya
# (tanpa auto-restart per proses — restart mengandalkan container).
trap 'kill ${WEBHOOK_PID} ${DASH_PID} ${PANEL_PID} ${CADDY_PID} 2>/dev/null; wait' TERM INT
wait -n || true
kill ${WEBHOOK_PID} ${DASH_PID} ${PANEL_PID} ${CADDY_PID} 2>/dev/null || true
wait || true
