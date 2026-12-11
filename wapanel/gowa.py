"""wa-panel — klien API GoWA (read-only terhadap server GoWA).

Hanya memanggil endpoint resmi GoWA. Tidak mengubah konfigurasi,
database, atau container GoWA dengan cara apa pun.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import urllib.parse

import requests

logger = logging.getLogger(__name__)

GOWA_BASE_URL = os.getenv("GOWA_BASE_URL", "").rstrip("/")
GOWA_USERNAME = os.getenv("GOWA_USERNAME", "")
GOWA_PASSWORD = os.getenv("GOWA_PASSWORD", "")


def _auth() -> tuple[str, str]:
    return (GOWA_USERNAME, GOWA_PASSWORD)


def _call(method: str, path: str, body: dict | None = None,
          device_id: str = "", timeout: int = 30) -> dict:
    url = f"{GOWA_BASE_URL}{path}"
    headers = {"Content-Type": "application/json"}
    if device_id:
        headers["X-Device-Id"] = device_id
    try:
        resp = requests.request(method, url, json=body, headers=headers,
                                auth=_auth(), timeout=timeout)
        try:
            return resp.json()
        except ValueError:
            return {"code": "HTTP_ERROR",
                    "message": resp.text[:200] or f"HTTP {resp.status_code}"}
    except Exception as e:
        logger.error("GoWA %s %s gagal: %s", method, path, e)
        return {"code": "CONNECTION_ERROR", "message": str(e)}


async def _acall(method: str, path: str, body: dict | None = None,
                 device_id: str = "", timeout: int = 30) -> dict:
    return await asyncio.to_thread(_call, method, path, body, device_id, timeout)


def _ok(data: dict) -> bool:
    return data.get("code") == "SUCCESS"


# -- device slots ----------------------------------------------------

def device_id_for(username: str) -> str:
    safe = re.sub(r"[^a-zA-Z0-9._@-]", "-", (username or "user").strip()) or "user"
    return f"wapl-{safe}"


async def create_device(username: str, max_tries: int = 5) -> dict:
    """Buat slot perangkat. Return {'ok', 'id'}."""
    base = device_id_for(username)
    for i in range(1, max_tries + 1):
        did = base if i == 1 else f"{base}-{i}"
        data = await _acall("POST", "/devices", {"device_id": did})
        results = data.get("results") or {}
        if _ok(data) and results.get("id"):
            return {"ok": True, "id": results["id"]}
        if "already exists" not in (data.get("message") or ""):
            break
    data = await _acall("POST", "/devices", {})
    results = data.get("results") or {}
    if _ok(data) and results.get("id"):
        return {"ok": True, "id": results["id"]}
    return {"ok": False, "error": data.get("message", "unknown error")}


async def device_login_qr(device_id: str) -> dict:
    data = await _acall("GET", f"/devices/{device_id}/login")
    results = data.get("results") or {}
    qr = results.get("qr_link") or ""
    if qr.startswith("http://"):
        qr = "https://" + qr[len("http://"):]
    if _ok(data) and qr:
        return {"ok": True, "qr_link": qr,
                "qr_duration": results.get("qr_duration", 30),
                "device_id": results.get("device_id", device_id)}
    return {"ok": False, "error": data.get("message", "unknown error")}


async def device_login_code(device_id: str, phone: str) -> dict:
    digits = "".join(c for c in phone if c.isdigit())
    data = await _acall(
        "POST", f"/devices/{device_id}/login/code?phone={urllib.parse.quote(digits)}")
    results = data.get("results") or {}
    if _ok(data) and results.get("pair_code"):
        return {"ok": True, "pair_code": results["pair_code"],
                "device_id": results.get("device_id", device_id)}
    return {"ok": False, "error": data.get("message", "unknown error")}


async def device_info(device_id: str) -> dict:
    data = await _acall("GET", f"/devices/{device_id}", timeout=15)
    results = data.get("results") or {}
    if _ok(data):
        return {"ok": True,
                "state": results.get("state", "unknown"),
                "name": results.get("name") or results.get("display_name", ""),
                "phone": results.get("phone_number") or "",
                "jid": results.get("jid") or ""}
    return {"ok": False, "error": data.get("message", "unknown error")}


async def device_logout(device_id: str) -> dict:
    data = await _acall("GET", f"/devices/{device_id}/logout")
    return {"ok": True} if _ok(data) else {"ok": False, "error": data.get("message")}


async def device_delete(device_id: str) -> dict:
    data = await _acall("DELETE", f"/devices/{device_id}")
    if data.get("code") in ("SUCCESS", "CONNECTION_ERROR") and not data.get("message"):
        return {"ok": True}
    return {"ok": True} if _ok(data) else {"ok": False, "error": data.get("message")}


# -- messaging --------------------------------------------------------

def normalize_jid(phone: str) -> str:
    digits = re.sub(r"[^0-9]", "", phone or "")
    return f"{digits}@s.whatsapp.net" if digits else phone


async def send_text(device_id: str, to: str, body: str) -> dict:
    data = await _acall("POST", "/send/message",
                       {"phone": normalize_jid(to), "message": body},
                       device_id=device_id, timeout=60)
    results = data.get("results") or {}
    if _ok(data):
        return {"ok": True, "message_id": results.get("message_id", "")}
    return {"ok": False, "error": data.get("message") or data.get("results")
            or "gagal mengirim"}


# -- chat history (diisi setelah probe endpoint GoWA) ------------------
# Jika GoWA menyediakan endpoint daftar chat / riwayat pesan, daftarkan
# di sini. Selama belum ada, riwayat dibangun dari webhook + pesan terkirim.

async def fetch_chats(device_id: str) -> dict:
    """Coba ambil daftar chat dari GoWA. Return {'ok', 'chats'} atau {'ok': False}."""
    for path in ("/chats", "/api/chats"):
        data = await _acall("GET", path, device_id=device_id, timeout=15)
        if _ok(data):
            return {"ok": True, "chats": data.get("results") or []}
    return {"ok": False}


async def fetch_messages(device_id: str, chat_jid: str, limit: int = 50) -> dict:
    for path in (f"/messages?chat={urllib.parse.quote(chat_jid)}&limit={limit}",
                 f"/api/messages?chat={urllib.parse.quote(chat_jid)}&limit={limit}"):
        data = await _acall("GET", path, device_id=device_id, timeout=20)
        if _ok(data):
            return {"ok": True, "messages": data.get("results") or []}
    return {"ok": False}
