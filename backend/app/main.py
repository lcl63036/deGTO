"""FastAPI 入口：WebSocket 对局通道 + 前端静态资源托管。"""
import asyncio
import json
import logging
import secrets
import uuid
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from .config import ACCESS_TOKEN, APP_HOST, APP_PORT, GATE_ALIAS, LOCAL_DIRECT
from .room import Room

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("card")


class ConnectionManager:
    """WebSocket 连接管理：按 uid 定向推送与全房间广播。"""

    def __init__(self):
        self._conns: dict[str, WebSocket] = {}

    async def register(self, uid, ws):
        old = self._conns.get(uid)
        self._conns[uid] = ws
        if old is not None and old is not ws:
            try:
                await old.close(code=4000)
            except Exception:
                pass

    def unregister(self, uid, ws):
        if self._conns.get(uid) is ws:
            self._conns.pop(uid, None)

    def uids(self):
        return list(self._conns.keys())

    def has(self, uid):
        return uid in self._conns

    async def send(self, uid, obj):
        ws = self._conns.get(uid)
        if ws is None:
            return
        try:
            await ws.send_text(json.dumps(obj, ensure_ascii=False, default=str))
        except Exception:
            self._conns.pop(uid, None)

    async def broadcast(self, obj):
        text = json.dumps(obj, ensure_ascii=False, default=str)
        for uid, ws in list(self._conns.items()):
            try:
                await ws.send_text(text)
            except Exception:
                self._conns.pop(uid, None)


app = FastAPI(title="GTO策略学习")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

MANAGER = ConnectionManager()
ROOM = Room(MANAGER)

# ---------------- 访问门禁：URL 后缀校验（不使用 cookie / 浏览器缓存） ----------------
# 入口后缀由 GATE_ALIAS 环境变量控制，默认 /depoker
# 令牌优先读取 ACCESS_TOKEN，保证服务重启后访问地址不变
_GATE = {"token": ACCESS_TOKEN or secrets.token_urlsafe(16)}
# 临时免校验入口：仅 2026-12-05 当天有效，过期自动失效
TEMP_OPEN_PATH = "/open-9k3x7m2q"
TEMP_OPEN_UNTIL = datetime(2026, 12, 5, 23, 59, 59)


def current_token():
    """服务端保存的访问后缀，仅在服务重启或手动重新生成后变化。"""
    return _GATE["token"]


def _is_local_host(host):
    if not LOCAL_DIRECT:
        return False
    name = (host or "").split(":")[0].lower()
    return name in ("127.0.0.1", "localhost")


def _gate_ok(ws):
    """WebSocket 连接校验：前端把页面 URL 的后缀作为 key 参数带上。"""
    if _is_local_host(ws.headers.get("host")):
        return True
    return ws.query_params.get("key") == current_token()


GATE_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>GTO策略学习 · 访问入口</title>
<style>
  * { box-sizing: border-box; }
  body { margin:0; min-height:100vh; display:flex; align-items:center; justify-content:center;
         font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif;
         background:#f2f5f9; color:#1e293b; padding:20px; }
  .card { width:100%; max-width:440px; background:#fff; border-radius:18px; padding:28px 24px;
          box-shadow:0 12px 34px rgba(15,23,42,.12); }
  h1 { font-size:18px; margin:0 0 8px; }
  p { font-size:13px; color:#64748b; margin:0 0 18px; line-height:1.6; }
  .url { word-break:break-all; background:#f1f5f9; border:1px solid #e2e8f0; border-radius:12px;
         padding:12px; font-size:13px; color:#0f172a; min-height:44px; }
  .row { display:flex; gap:10px; margin-top:12px; }
  button { flex:1; height:44px; border-radius:12px; border:1px solid #dbe3ee; background:#fff;
           color:#334155; font-size:14px; font-weight:600; cursor:pointer; }
  button.primary { background:#2563eb; border-color:#2563eb; color:#fff; }
  button.danger { background:#fee2e2; border-color:#fecaca; color:#b91c1c; }
  button:active { transform:scale(.98); }
  .tip { margin-top:14px; font-size:12px; color:#94a3b8; min-height:16px; }
</style>
</head>
<body>
  <div class="card">
    <h1>临时访问地址</h1>
    <p>本页显示当前访问地址；地址只在服务重启或点击「重新生成」后才更新，更新后旧地址立即失效。</p>
    <div class="url" id="url">生成中…</div>
    <div class="row">
      <button class="primary" id="open">直接进入</button>
      <button id="copy">复制地址</button>
    </div>
    <div class="row">
      <button id="regen">重新生成</button>
    </div>
    <div class="row">
      <button id="force" class="danger">强行结束对局</button>
    </div>
    <div class="tip" id="tip"></div>
  </div>
<script>
  const BASE = location.pathname.endsWith('/') ? location.pathname.slice(0, -1) : location.pathname;
  let current = '';
  async function load() {
    document.getElementById('url').textContent = '加载中…';
    document.getElementById('tip').textContent = '';
    try {
      const r = await fetch(BASE + '/api/current', { cache: 'no-store' });
      const d = await r.json();
      current = d.url || '';
      document.getElementById('url').textContent = current || '获取失败';
    } catch (e) {
      document.getElementById('url').textContent = '获取失败，请重试';
    }
  }
  async function gen() {
    document.getElementById('url').textContent = '生成中…';
    document.getElementById('tip').textContent = '';
    try {
      const r = await fetch(BASE + '/api/refresh', { cache: 'no-store' });
      const d = await r.json();
      current = d.url || '';
      document.getElementById('url').textContent = current || '生成失败';
      if (current) document.getElementById('tip').textContent = '旧地址已失效';
    } catch (e) {
      document.getElementById('url').textContent = '生成失败，请重试';
    }
  }
  document.getElementById('open').onclick = () => { if (current) location.href = current; };
  document.getElementById('copy').onclick = async () => {
    if (!current) return;
    try { await navigator.clipboard.writeText(current); document.getElementById('tip').textContent = '已复制'; }
    catch (e) { document.getElementById('tip').textContent = '复制失败，请手动选择'; }
  };
  document.getElementById('regen').onclick = gen;
  document.getElementById('force').onclick = async () => {
    if (!confirm('确定强行结束当前对局？所有玩家会被请出牌桌，访问地址保持不变。')) return;
    document.getElementById('tip').textContent = '正在结束对局…';
    try {
      const r = await fetch(BASE + '/api/force_end', { method: 'POST', cache: 'no-store' });
      await r.json();
      document.getElementById('tip').textContent = '对局已结束，访问地址保持不变';
    } catch (e) {
      document.getElementById('tip').textContent = '操作失败，请重试';
    }
  };
  load();
</script>
</body>
</html>"""


GATE_EXPIRED_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>403 Forbidden</title>
<style>
  * { box-sizing: border-box; }
  body { margin:0; min-height:100vh; display:flex; align-items:center; justify-content:center;
         font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif;
         background:#f2f5f9; color:#1e293b; padding:20px; }
  .card { width:100%; max-width:400px; background:#fff; border-radius:18px; padding:30px 24px;
          box-shadow:0 12px 34px rgba(15,23,42,.12); text-align:center; }
  h1 { font-size:18px; margin:0 0 10px; color:#dc2626; }
  p { font-size:13px; color:#64748b; margin:0; line-height:1.7; }
</style>
</head>
<body>
  <div class="card">
    <h1>403 该访问地址已失效</h1>
    <p>临时地址在重新生成或服务重启后会自动失效。</p>
  </div>
</body>
</html>"""


GATE_FORBIDDEN_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>403 Forbidden</title>
<style>
  * { box-sizing: border-box; }
  body { margin:0; min-height:100vh; display:flex; align-items:center; justify-content:center;
         font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif;
         background:#f2f5f9; color:#1e293b; padding:20px; }
  .card { width:100%; max-width:400px; background:#fff; border-radius:18px; padding:30px 24px;
          box-shadow:0 12px 34px rgba(15,23,42,.12); text-align:center; }
  h1 { font-size:18px; margin:0 0 10px; color:#dc2626; }
  p { font-size:13px; color:#64748b; margin:0; line-height:1.7; }
</style>
</head>
<body>
  <div class="card">
    <h1>403 禁止访问</h1>
    <p>该地址未通过入口访问，或访问凭证已失效。</p>
  </div>
</body>
</html>"""


@app.middleware("http")
async def access_gate(request: Request, call_next):
    path = request.url.path
    gate_root = f"/{GATE_ALIAS}"
    # 本机直连、私密入口页、入口接口、访问页、静态资源与临时地址放行
    allowed = (
        _is_local_host(request.headers.get("host"))
        or (LOCAL_DIRECT and path.rstrip("/") == gate_root)
        or (LOCAL_DIRECT and path.startswith(gate_root + "/api/"))
        or path.startswith("/access/")
        or path.startswith("/assets/")
        or path == TEMP_OPEN_PATH
        or path == "/api/health"
    )
    if not allowed:
        # 根路径与其他未匹配路径一律拒绝
        if path == "/":
            return HTMLResponse(GATE_FORBIDDEN_HTML, status_code=403)
        if path.startswith("/api/"):
            return JSONResponse({"detail": "访问地址已失效"}, status_code=401)
        return HTMLResponse(GATE_FORBIDDEN_HTML, status_code=403)
    response = await call_next(request)
    # HTML 禁用缓存，避免浏览器复用旧页面、引用已失效的静态资源导致白屏
    if response.headers.get("content-type", "").startswith("text/html"):
        response.headers["Cache-Control"] = "no-store, must-revalidate"
    return response


@app.get("/gate")
def gate_page(request: Request):
    # 旧入口仅限本机跳转到私密入口，公网一律拒绝
    if _is_local_host(request.headers.get("host")):
        return RedirectResponse(f"/{GATE_ALIAS}", status_code=302)
    return HTMLResponse(GATE_FORBIDDEN_HTML, status_code=403)


@app.get(f"/{GATE_ALIAS}", response_class=HTMLResponse)
def gate_alias_page():
    return GATE_HTML


@app.get(f"/{GATE_ALIAS}/api/current")
def gate_current(request: Request):
    """只返回当前访问地址，不重新生成（仅服务重启或手动刷新时才变化）。"""
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    host = request.headers.get("host") or request.url.netloc
    return {"url": f"{proto}://{host}/access/{_GATE['token']}"}


@app.get(f"/{GATE_ALIAS}/api/refresh")
def gate_refresh(request: Request):
    _GATE["token"] = secrets.token_urlsafe(16)
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    host = request.headers.get("host") or request.url.netloc
    return {"url": f"{proto}://{host}/access/{_GATE['token']}"}


@app.post(f"/{GATE_ALIAS}/api/force_end")
async def gate_force_end(request: Request):
    """强制结束当前对局，访问地址保持不变（仅重启或手动重新生成时才更换）。"""
    await ROOM.force_reset()
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    host = request.headers.get("host") or request.url.netloc
    return {"url": f"{proto}://{host}/access/{_GATE['token']}"}


@app.get("/access/{token}")
def gate_enter(token: str):
    # 直接比对 URL 后缀与服务端保存的后缀，不写 cookie
    if token != current_token():
        return HTMLResponse(GATE_EXPIRED_HTML, status_code=403)
    index = FRONTEND_DIST / "index.html"
    if not index.exists():
        return JSONResponse({"detail": "前端资源未构建，请先执行 npm run build"}, status_code=404)
    return FileResponse(str(index))


@app.get("/api/health")
def health():
    return {"ok": True, "phase": ROOM.phase, "players": len(ROOM.players)}


@app.get("/api/room")
def room_info():
    return {
        "phase": ROOM.phase,
        "players": [{"uid": p.uid, "nickname": p.nickname, "seat": p.seat,
                     "chips": p.chips, "is_bot": p.is_bot} for p in ROOM.seated_players()],
        "owner": ROOM.owner_uid,
        "blinds": ROOM.blind_payload(),
    }


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    if not _gate_ok(ws):
        await ws.close(code=4003)
        return
    uid = None
    try:
        while True:
            raw = await ws.receive_text()
            if not _gate_ok(ws):
                await ws.close(code=4003)
                return
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                await ws.send_text(json.dumps({"type": "toast", "level": "error", "msg": "消息格式错误"},
                                              ensure_ascii=False))
                continue
            if not isinstance(msg, dict):
                continue
            mtype = msg.get("type")

            if mtype == "hello":
                new_uid = str(msg.get("uid") or "").strip()[:64]
                if not new_uid:
                    new_uid = uuid.uuid4().hex
                if uid and uid != new_uid:
                    MANAGER.unregister(uid, ws)
                    await ROOM.mark_disconnected(uid)
                uid = new_uid
                await MANAGER.register(uid, ws)
                await ROOM.mark_connected(uid)
                await MANAGER.send(uid, {
                    "type": "welcome",
                    "uid": uid,
                    "is_owner": ROOM.owner_uid == uid,
                    "known": uid in ROOM.players,
                    "phase": ROOM.phase,
                })
                await MANAGER.send(uid, ROOM.snapshot(uid))
                continue

            if not uid:
                await ws.send_text(json.dumps({"type": "toast", "level": "error", "msg": "请先握手"},
                                              ensure_ascii=False))
                continue
            await ROOM.handle_message(uid, msg)

    except WebSocketDisconnect:
        pass
    except Exception as exc:
        logger.warning("WebSocket 异常: %s", exc)
    finally:
        if uid:
            MANAGER.unregister(uid, ws)
            await ROOM.mark_disconnected(uid)


# ---------------- 前端静态资源（单服务部署） ----------------
FRONTEND_DIST = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"

if (FRONTEND_DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="assets")


@app.get(TEMP_OPEN_PATH)
def gate_temp_open():
    """临时免校验入口：仅当天有效，过期后自动拒绝；有效时跳到当前访问地址。"""
    if datetime.now() > TEMP_OPEN_UNTIL:
        return HTMLResponse(GATE_EXPIRED_HTML, status_code=403)
    return RedirectResponse(f"/access/{current_token()}", status_code=302)


@app.get("/{full_path:path}", include_in_schema=False)
async def spa_fallback(request: Request, full_path: str):
    # 仅本机可直连任意路径，公网未匹配的路径一律拒绝
    if not _is_local_host(request.headers.get("host")):
        return HTMLResponse(GATE_FORBIDDEN_HTML, status_code=403)
    index = FRONTEND_DIST / "index.html"
    if index.exists():
        return FileResponse(str(index))
    return JSONResponse({"detail": "前端资源未构建，请先执行 npm run build"}, status_code=404)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host=APP_HOST, port=APP_PORT)
