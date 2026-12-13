import base64
import datetime
import hashlib
import hmac
import os
import time
from collections import deque

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse, FileResponse
from fastapi.staticfiles import StaticFiles

import bot
import pronote_client

APP_PIN = os.environ.get("APP_PIN", "")
SECRET = os.environ.get("APP_SECRET", "")
_login_failures = deque()
_LOGIN_WINDOW = 15 * 60
_MAX_LOGIN_ATTEMPTS = 5

app = FastAPI(title="Espace Joseph")

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


def _sign(payload: str) -> str:
    sig = hmac.new(SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()[:32]
    return base64.urlsafe_b64encode(payload.encode()).decode() + "." + sig


def _check(token: str) -> bool:
    try:
        payload_b64, sig = token.rsplit(".", 1)
        payload = base64.urlsafe_b64decode(payload_b64.encode()).decode()
        expect = hmac.new(SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()[:32]
        if not hmac.compare_digest(sig, expect):
            return False
        exp = int(payload.split(":")[1])
        return exp > int(datetime.datetime.now().timestamp())
    except Exception:
        return False


def authed(request: Request) -> bool:
    if not APP_PIN or not SECRET:
        return False
    return _check(request.cookies.get("session", ""))


@app.middleware("http")
async def gate(request: Request, call_next):
    path = request.url.path
    open_paths = ("/login", "/api/login", "/manifest.webmanifest", "/sw.js", "/icon.png", "/health", "/favicon.ico")
    if path == "/favicon.ico":
        return RedirectResponse("/icon.png")
    if path.startswith("/api") or path == "/":
        if path not in open_paths and not authed(request):
            if path.startswith("/api"):
                return JSONResponse({"error": "auth"}, status_code=401)
            return RedirectResponse("/login")
    response = await call_next(request)
    if path.startswith("/api") or path == "/":
        response.headers["Cache-Control"] = "no-store"
    return response


@app.post("/api/login")
async def login(request: Request):
    if not APP_PIN or not SECRET:
        return JSONResponse({"ok": False}, status_code=503)
    body = await request.json()
    pin = str(body.get("pin", ""))
    now = time.monotonic()
    while _login_failures and now - _login_failures[0] >= _LOGIN_WINDOW:
        _login_failures.popleft()
    if len(_login_failures) >= _MAX_LOGIN_ATTEMPTS:
        retry = int(_LOGIN_WINDOW - (now - _login_failures[0])) + 1
        return JSONResponse({"ok": False, "retry_after": retry}, status_code=429,
                            headers={"Retry-After": str(retry)})
    if not hmac.compare_digest(pin.encode(), APP_PIN.encode()):
        _login_failures.append(now)
        return JSONResponse({"ok": False}, status_code=401)
    _login_failures.clear()
    exp = int(datetime.datetime.now().timestamp()) + 30 * 24 * 3600
    token = _sign(f"session:{exp}")
    resp = JSONResponse({"ok": True})
    resp.set_cookie("session", token, max_age=30 * 24 * 3600,
                    httponly=True, samesite="lax", secure=True)
    return resp


@app.get("/login")
async def login_page():
    return FileResponse(os.path.join(STATIC_DIR, "login.html"))


@app.get("/")
async def index():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


@app.get("/health")
async def health():
    return {"ok": True}


@app.get("/sw.js")
async def sw_root():
    # No-cache: a stale worker script would keep serving poisoned caches.
    return FileResponse(os.path.join(STATIC_DIR, "sw.js"), media_type="application/javascript",
                        headers={"Cache-Control": "no-store"})


@app.get("/icon.png")
async def icon_root():
    return FileResponse(os.path.join(STATIC_DIR, "icon.png"), media_type="image/png")


@app.get("/manifest.webmanifest")
async def manifest_root():
    return FileResponse(os.path.join(STATIC_DIR, "manifest.webmanifest"),
                        media_type="application/manifest+json")


def _data(request: Request):
    return pronote_client.fetch_all()


@app.get("/api/summary")
async def api_summary(request: Request):
    data = _data(request)
    today = datetime.date.today().strftime("%Y-%m-%d")
    tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).strftime("%Y-%m-%d")
    return {
        "fetched_at": data["fetched_at"],
        "today": [l for l in data["lessons"] if l["day"] == today],
        "tomorrow": [l for l in data["lessons"] if l["day"] == tomorrow],
        "homework_open": len([h for h in data["homework"] if not h["done"]]),
        "unread": len([d for d in data["discussions"] if d["unread"]]),
    }


@app.get("/api/edt")
async def api_edt(request: Request, date: str = ""):
    data = _data(request)
    if date:
        return {"lessons": [l for l in data["lessons"] if l["day"] == date]}
    return {"lessons": data["lessons"]}


@app.get("/api/homework")
async def api_homework(request: Request):
    return {"homework": _data(request)["homework"]}


@app.post("/api/homework/done")
async def api_homework_done(request: Request):
    body = await request.json()
    ok = pronote_client.set_homework_done(body.get("id"), bool(body.get("done")))
    return {"ok": ok}


@app.get("/api/discussions")
async def api_discussions(request: Request):
    return {"discussions": _data(request)["discussions"]}


@app.get("/api/info")
async def api_info(request: Request):
    return {"infos": _data(request).get("infos", [])}


@app.get("/api/viesco")
async def api_viesco(request: Request):
    return _data(request).get("viesco", {"absences": [], "delays": [], "punishments": []})


@app.get("/api/grades")
async def api_grades(request: Request):
    return {"grades": _data(request)["grades"]}


@app.get("/api/menus")
async def api_menus(request: Request):
    return {"menus": _data(request)["menus"]}


@app.get("/api/diag")
async def api_diag(request: Request):
    return {
        "last_error": pronote_client.last_error,
        "cache_age_s": int(__import__("time").time() - pronote_client._cache["ts"]) if pronote_client._cache["ts"] else None,
        "has_data": bool(pronote_client._cache["data"]),
    }


@app.post("/api/bootstrap")
async def api_bootstrap(request: Request):
    body = await request.json()
    qr = body.get("qr")
    pin = body.get("pin", "")
    if not isinstance(qr, dict) or "jeton" not in qr:
        return JSONResponse({"ok": False, "error": "bad qr payload"}, status_code=400)
    try:
        pronote_client.bootstrap(qr, pin)
    except Exception as e:
        return JSONResponse({"ok": False, "error": f"{type(e).__name__}: {e}"}, status_code=502)
    import threading
    threading.Thread(target=lambda: pronote_client.force_refresh(), daemon=True).start()
    return {"ok": True}


@app.post("/api/refresh")
def api_refresh(request: Request):
    try:
        data = pronote_client.fetch_all()
    except RuntimeError:
        return JSONResponse({"ok": False}, status_code=503)
    return {"ok": not data.get("stale", False), "fetched_at": data["fetched_at"]}


@app.post("/api/chat")
async def api_chat(request: Request):
    body = await request.json()
    message = str(body.get("message", "")).strip()[:1000]
    if not message:
        return JSONResponse({"error": "empty"}, status_code=400)
    data = _data(request)
    reply = bot.chat(message, data, body.get("history"))
    return {"reply": reply}


@app.on_event("startup")
async def startup():
    import threading
    threading.Thread(target=lambda: pronote_client.fetch_all(), daemon=True).start()
    pronote_client.start_background()


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
