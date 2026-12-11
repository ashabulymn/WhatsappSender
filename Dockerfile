# wasend-merged — wasend + WA Panel dalam satu container, satu DB bersama.
# Dasar python:3.11-slim (sama seperti kedua aplikasi asal).
FROM python:3.11-slim

WORKDIR /app

# Timezone Asia/Jakarta + curl untuk unduh Caddy
RUN apt-get update && apt-get install -y --no-install-recommends tzdata curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*
ENV TZ=Asia/Jakarta

# Caddy (reverse proxy satu port keluar). Arsitektur mengikuti build host
# (Dokploy LABS ARM64 -> arm64; amd64 di tempat lain). Pin versi 2.10.2.
RUN ARCH="$(dpkg --print-architecture)" && \
    curl -fsSL -o /tmp/caddy.tar.gz "https://github.com/caddyserver/caddy/releases/download/v2.10.2/caddy_2.10.2_linux_${ARCH}.tar.gz" && \
    tar -xzf /tmp/caddy.tar.gz -C /usr/local/bin caddy && \
    chmod +x /usr/local/bin/caddy && rm /tmp/caddy.tar.gz

# Dependencies gabungan (cache layer)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Source: wasend (src/) + WA Panel (wapanel/)
COPY src/ ./src/
COPY wapanel/ ./wapanel/
COPY start.sh Caddyfile ./

# Satu port keluar: Caddy :8080 (Streamlit :8501, webhook :8000, panel :8001 internal)
EXPOSE 8080

# DB SQLite di volume persisten (/app/data) bila DB_PATH diarahkan ke sana.
# start.sh menjalankan: uvicorn webhook :8000 + streamlit :8501
#                      + uvicorn panel :8001 + caddy :8080
CMD ["bash", "start.sh"]
