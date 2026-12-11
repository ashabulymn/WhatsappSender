"""wa-panel — UI multi-user untuk perangkat GoWA + chat ala WhatsApp Web.

Berjalan sebagai container terpisah dengan domain sendiri.
Hanya memanggil API resmi GoWA (tidak mengubah sistem GoWA).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Form
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

import auth
import db
import gowa

logger = logging.getLogger(__name__)

APP_NAME = os.getenv("APP_NAME", "WA Panel")
GOWA_WEBHOOK_SECRET = os.getenv("GOWA_WEBHOOK_SECRET", "")
SESSION_COOKIE = "wapl_session"


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db.init()
    logger.info("%s started", APP_NAME)
    yield


app = FastAPI(title=APP_NAME, lifespan=lifespan)
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")


# -- helpers ----------------------------------------------------------

async def current_user(request: Request) -> dict | None:
    token = request.cookies.get(SESSION_COOKIE, "")
    if not token:
        return None
    return await db.get_session_user(auth.hash_token(token))


def _page(request: Request, name: str, **ctx):
    ctx.setdefault("app_name", APP_NAME)
    # root_path dari uvicorn --root-path ("/panel" saat gabung, "" saat standalone)
    ctx.setdefault("root_path", request.scope.get("root_path", ""))
    return templates.TemplateResponse(name, {"request": request, **ctx})


def _url(request: Request, path: str) -> str:
    """Path absolut dengan awalan root_path ('' standalone, '/panel' gabung)."""
    return request.scope.get("root_path", "") + path


def _need_login(request: Request):
    return RedirectResponse(_url(request, "/login"), status_code=302)


# -- auth pages --------------------------------------------------------

@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    if await current_user(request):
        return RedirectResponse(_url(request, "/devices"), status_code=302)
    return _page(request, "login.html")


@app.post("/login")
async def login(request: Request, username: str = Form(""), password: str = Form("")):
    user = await db.get_user_by_username(username)
    if not user or not auth.verify_password(password, user["password_hash"]):
        return _page(request, "login.html", error="Username atau password salah.")
    token = auth.new_token()
    await db.create_session(user["id"], auth.hash_token(token))
    resp = RedirectResponse(_url(request, "/devices"), status_code=302)
    resp.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="lax",
                    max_age=30 * 86400, path="/")
    return resp


@app.get("/register", response_class=HTMLResponse)
async def register_page(request: Request):
    if await current_user(request):
        return RedirectResponse(_url(request, "/devices"), status_code=302)
    return _page(request, "register.html")


@app.post("/register")
async def register(request: Request, username: str = Form(""),
                   password: str = Form(""), password2: str = Form("")):
    username = (username or "").strip()
    if len(username) < 3:
        return _page(request, "register.html", error="Username minimal 3 karakter.")
    if len(password) < 6:
        return _page(request, "register.html", error="Password minimal 6 karakter.")
    if password != password2:
        return _page(request, "register.html", error="Konfirmasi password tidak sama.")
    if await db.get_user_by_username(username):
        return _page(request, "register.html", error="Username sudah dipakai.")
    is_admin = (await db.count_users()) == 0  # user pertama = admin
    user = await db.create_user(username, auth.hash_password(password), is_admin)
    token = auth.new_token()
    await db.create_session(user["id"], auth.hash_token(token))
    resp = RedirectResponse(_url(request, "/devices"), status_code=302)
    resp.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="lax",
                    max_age=30 * 86400, path="/")
    return resp


@app.post("/logout")
async def logout(request: Request):
    token = request.cookies.get(SESSION_COOKIE, "")
    if token:
        await db.delete_session(auth.hash_token(token))
    resp = RedirectResponse(_url(request, "/login"), status_code=302)
    resp.delete_cookie(SESSION_COOKIE, path="/")
    return resp


# -- satu login (merged) -------------------------------------------------
# Dashboard wasend dan panel berbagi tabel user_sessions yang sama, jadi
# token sesi dashboard (?s=) valid di sini. /sso memvalidasinya lalu
# membuat sesi panel sendiri (cookie baru), tanpa login ulang.

@app.get("/sso")
async def sso_from_dashboard(request: Request, s: str = ""):
    user = await db.get_session_user(auth.hash_token(s)) if s else None
    if not user:
        return _need_login(request)
    token = auth.new_token()
    await db.create_session(user["id"], auth.hash_token(token))
    resp = RedirectResponse(_url(request, "/devices"), status_code=302)
    resp.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="lax",
                    max_age=30 * 86400, path="/")
    return resp


@app.get("/sso-dashboard")
async def sso_to_dashboard(request: Request):
    """Dari panel ke dashboard wasend tanpa login lagi (merged saja):
    buat token sesi baru di tabel bersama; dashboard memulihkan login
    dari ?s=. Standalone (tanpa root_path) tidak berlaku."""
    user = await current_user(request)
    if not user or not request.scope.get("root_path"):
        return _need_login(request)
    token = auth.new_token()
    await db.create_session(user["id"], auth.hash_token(token))
    return RedirectResponse(f"/?s={token}", status_code=302)


# -- pages -------------------------------------------------------------

@app.get("/")
async def index(request: Request):
    user = await current_user(request)
    return RedirectResponse(_url(request, "/devices" if user else "/login"), status_code=302)


@app.get("/devices", response_class=HTMLResponse)
async def devices_page(request: Request):
    user = await current_user(request)
    if not user:
        return _need_login(request)
    return _page(request, "devices.html", user=user,
                 max_devices=db.MAX_DEVICES_PER_USER)


@app.get("/chat", response_class=HTMLResponse)
async def chat_page(request: Request, device: str = ""):
    user = await current_user(request)
    if not user:
        return _need_login(request)
    scope = 0 if user["is_admin"] else user["id"]
    dev = await db.get_device(scope, device)
    if not dev:
        return RedirectResponse(_url(request, "/devices"), status_code=302)
    return _page(request, "chat.html", user=user, device=dev)


# -- API: self ----------------------------------------------------------

@app.get("/api/me")
async def api_me(request: Request):
    user = await current_user(request)
    if not user:
        return JSONResponse({"ok": False}, status_code=401)
    return {"ok": True, "username": user["username"],
            "is_admin": bool(user["is_admin"]),
            "max_devices": db.MAX_DEVICES_PER_USER}


# -- API: devices ---------------------------------------------------------

async def _live_status(dev: dict) -> dict:
    info = await gowa.device_info(dev["gowa_device_id"])
    out = dict(dev)
    out["state"] = info.get("state", "unknown") if info.get("ok") else "unknown"
    out["phone"] = info.get("phone", "") if info.get("ok") else dev.get("phone", "")
    out["wa_name"] = info.get("name", "") if info.get("ok") else ""
    if info.get("ok") and info.get("phone") and info["phone"] != dev.get("phone"):
        await db.update_device_phone(dev["gowa_device_id"], info["phone"])
        out["phone"] = info["phone"]
    return out


@app.get("/api/devices")
async def api_devices(request: Request):
    user = await current_user(request)
    if not user:
        return JSONResponse({"ok": False}, status_code=401)
    if user["is_admin"]:
        # admin: lihat semua user + perangkatnya
        users = await db.list_users()
        result = []
        for u in users:
            for d in await db.get_user_devices(u["id"]):
                d["owner"] = u["username"]
                result.append(await _live_status(d))
        return {"ok": True, "devices": result, "admin": True}
    devs = [await _live_status(d) for d in await db.get_user_devices(user["id"])]
    return {"ok": True, "devices": devs,
            "max_devices": db.MAX_DEVICES_PER_USER, "admin": False}


@app.post("/api/devices")
async def api_add_device(request: Request):
    user = await current_user(request)
    if not user:
        return JSONResponse({"ok": False}, status_code=401)
    try:
        body = await request.json()
    except Exception:
        body = {}
    device_name = (body.get("device_name") or "").strip()[:60]

    existing = await db.get_user_devices(user["id"])
    if len(existing) >= db.MAX_DEVICES_PER_USER:
        return JSONResponse(
            {"ok": False, "error": f"Maksimal {db.MAX_DEVICES_PER_USER} perangkat per user."},
            status_code=400)

    created = await gowa.create_device(user["username"])
    if not created.get("ok"):
        return JSONResponse({"ok": False,
                             "error": "GoWA: " + created.get("error", "")}, status_code=502)
    try:
        dev = await db.add_user_device(user["id"], created["id"], device_name)
    except ValueError:
        await gowa.device_delete(created["id"])  # rollback slot di GoWA
        return JSONResponse(
            {"ok": False, "error": f"Maksimal {db.MAX_DEVICES_PER_USER} perangkat per user."},
            status_code=400)
    return {"ok": True, "device": await _live_status(dev)}


@app.get("/api/devices/{did}/qr")
async def api_device_qr(request: Request, did: str):
    user = await current_user(request)
    if not user:
        return JSONResponse({"ok": False}, status_code=401)
    scope = 0 if user["is_admin"] else user["id"]
    if not await db.get_device(scope, did):
        return JSONResponse({"ok": False, "error": "Perangkat tidak ditemukan."},
                            status_code=404)
    res = await gowa.device_login_qr(did)
    if not res.get("ok"):
        return JSONResponse({"ok": False, "error": res.get("error")}, status_code=502)
    return {"ok": True, **res}


@app.post("/api/devices/{did}/pairing-code")
async def api_device_pairing(request: Request, did: str):
    user = await current_user(request)
    if not user:
        return JSONResponse({"ok": False}, status_code=401)
    scope = 0 if user["is_admin"] else user["id"]
    if not await db.get_device(scope, did):
        return JSONResponse({"ok": False, "error": "Perangkat tidak ditemukan."},
                            status_code=404)
    try:
        body = await request.json()
    except Exception:
        body = {}
    res = await gowa.device_login_code(did, body.get("phone", ""))
    if not res.get("ok"):
        return JSONResponse({"ok": False, "error": res.get("error")}, status_code=502)
    return {"ok": True, **res}


@app.post("/api/devices/{did}/logout")
async def api_device_logout(request: Request, did: str):
    user = await current_user(request)
    if not user:
        return JSONResponse({"ok": False}, status_code=401)
    scope = 0 if user["is_admin"] else user["id"]
    if not await db.get_device(scope, did):
        return JSONResponse({"ok": False}, status_code=404)
    res = await gowa.device_logout(did)
    return {"ok": True} if res.get("ok") else JSONResponse(
        {"ok": False, "error": res.get("error")}, status_code=502)


@app.delete("/api/devices/{did}")
async def api_device_delete(request: Request, did: str):
    user = await current_user(request)
    if not user:
        return JSONResponse({"ok": False}, status_code=401)
    scope = 0 if user["is_admin"] else user["id"]
    dev = await db.get_device(scope, did)
    if not dev:
        return JSONResponse({"ok": False}, status_code=404)
    await gowa.device_logout(did)   # best effort
    await gowa.device_delete(did)   # hapus slot di GoWA
    await db.remove_user_device(dev["user_id"], did)
    return {"ok": True}


@app.patch("/api/devices/{did}")
async def api_device_rename(request: Request, did: str):
    user = await current_user(request)
    if not user:
        return JSONResponse({"ok": False}, status_code=401)
    scope = 0 if user["is_admin"] else user["id"]
    dev = await db.get_device(scope, did)
    if not dev:
        return JSONResponse({"ok": False}, status_code=404)
    try:
        body = await request.json()
    except Exception:
        body = {}
    await db.rename_device(dev["user_id"],
                           did, (body.get("device_name") or "").strip()[:60])
    return {"ok": True}


# -- API: chat --------------------------------------------------------------

def _jid_name(jid: str) -> str:
    user = (jid or "").split("@", 1)[0]
    digits = "".join(c for c in user if c.isdigit())
    return f"+{digits}" if digits else jid


@app.get("/api/chats")
async def api_chats(request: Request, device: str = ""):
    user = await current_user(request)
    if not user:
        return JSONResponse({"ok": False}, status_code=401)
    scope = 0 if user["is_admin"] else user["id"]
    dev = await db.get_device(scope, device)
    if not dev:
        return JSONResponse({"ok": False, "error": "Perangkat tidak ditemukan."},
                            status_code=404)
    chats = await db.get_chats(dev["user_id"], device)
    for c in chats:
        if not c["chat_name"]:
            c["chat_name"] = _jid_name(c["chat_jid"])
    # Jika GoWA punya endpoint daftar chat, gabungkan (best effort)
    remote = await gowa.fetch_chats(device)
    seen = {c["chat_jid"] for c in chats}
    if remote.get("ok"):
        for rc in remote["chats"]:
            jid = rc.get("jid") or rc.get("id") or ""
            if jid and jid not in seen:
                chats.append({"chat_jid": jid,
                              "chat_name": rc.get("name") or _jid_name(jid),
                              "last_body": rc.get("last_message") or "",
                              "last_at": rc.get("last_active") or "",
                              "n": 0})
    return {"ok": True, "chats": chats}


@app.get("/api/messages")
async def api_messages(request: Request, device: str = "", chat: str = ""):
    user = await current_user(request)
    if not user:
        return JSONResponse({"ok": False}, status_code=401)
    scope = 0 if user["is_admin"] else user["id"]
    dev = await db.get_device(scope, device)
    if not dev or not chat:
        return JSONResponse({"ok": False, "error": "Parameter kurang."}, status_code=404)
    msgs = await db.get_messages(dev["user_id"], device, chat)
    # Riwayat dari GoWA (best effort, mis. sinkronisasi awal)
    if not msgs:
        remote = await gowa.fetch_messages(device, chat)
        if remote.get("ok"):
            for m in remote["messages"]:
                await db.save_message(
                    dev["user_id"], device, chat,
                    m.get("chat_name") or _jid_name(chat),
                    "in" if not m.get("is_from_me") else "out",
                    m.get("sender") or "", m.get("body") or "",
                    m.get("id") or "")
            msgs = await db.get_messages(dev["user_id"], device, chat)
    return {"ok": True, "messages": msgs,
            "chat_name": _jid_name(chat)}


@app.get("/api/updates")
async def api_updates(request: Request, device: str = "", since: int = 0):
    user = await current_user(request)
    if not user:
        return JSONResponse({"ok": False}, status_code=401)
    scope = 0 if user["is_admin"] else user["id"]
    dev = await db.get_device(scope, device)
    if not dev:
        return JSONResponse({"ok": False}, status_code=404)
    return {"ok": True,
            "updates": await db.get_updates(dev["user_id"], device, since)}


@app.post("/api/send")
async def api_send(request: Request):
    user = await current_user(request)
    if not user:
        return JSONResponse({"ok": False}, status_code=401)
    try:
        body = await request.json()
    except Exception:
        body = {}
    device, chat, text = (body.get("device") or "", body.get("chat") or "",
                          (body.get("body") or "").strip())
    if not device or not chat or not text:
        return JSONResponse({"ok": False, "error": "Parameter kurang."}, status_code=400)
    scope = 0 if user["is_admin"] else user["id"]
    dev = await db.get_device(scope, device)
    if not dev:
        return JSONResponse({"ok": False}, status_code=404)
    res = await gowa.send_text(device, chat, text)
    if not res.get("ok"):
        return JSONResponse({"ok": False, "error": res.get("error")}, status_code=502)
    await db.save_message(dev["user_id"], device, chat, _jid_name(chat),
                          "out", "me", text, res.get("message_id", ""))
    return {"ok": True, "message_id": res.get("message_id", "")}


# -- GoWA incoming webhook -----------------------------------------------------

def _verify_sig(raw: bytes, sig: str) -> bool:
    if not GOWA_WEBHOOK_SECRET or not sig:
        return False
    recv = sig[7:] if sig.startswith("sha256=") else sig
    exp = hmac.new(GOWA_WEBHOOK_SECRET.encode(), raw, hashlib.sha256).hexdigest()
    try:
        return hmac.compare_digest(exp, recv)
    except Exception:
        return False


@app.post("/gowa-incoming")
async def gowa_incoming(request: Request):
    raw = await request.body()
    if not _verify_sig(raw, request.headers.get("X-Hub-Signature-256", "")):
        return {"status": "ignored"}
    try:
        body = json.loads(raw.decode()) if raw else {}
    except Exception:
        return {"status": "ok"}
    try:
        if str(body.get("event", "")).lower() == "message":
            session_id = str(body.get("session_id") or "")
            payload = body.get("payload") or {}
            if not payload.get("is_from_me") and isinstance(payload.get("body"), str):
                user_id = await db.get_user_id_by_device(session_id)
                if user_id:
                    frm = str(payload.get("from") or "")
                    digits = "".join(c for c in frm.split("@")[0] if c.isdigit())
                    chat_jid = f"{digits}@s.whatsapp.net" if digits else frm
                    await db.save_message(
                        user_id, session_id, chat_jid,
                        payload.get("sender_name") or payload.get("push_name") or "",
                        "in", payload.get("sender") or "",
                        payload["body"].strip(),
                        str(payload.get("id") or ""))
    except Exception as e:
        logger.error("webhook handler: %s", e)
    return {"status": "ok"}


@app.get("/health")
async def health():
    return {"status": "ok", "app": APP_NAME}
