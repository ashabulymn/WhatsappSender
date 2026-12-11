# wa-panel — UI multi-user perangkat GoWA + chat (domain terpisah dari GoWA)
FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*
ENV TZ=Asia/Jakarta

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# DB SQLite di volume persisten (/app/data) bila DB_PATH diarahkan ke sana
EXPOSE 8000

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]
