"""Desktop Companion HTTP proxy client & LAN Web Input server for 46-key Chinese helper."""
from __future__ import annotations

from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import queue
import socket
import threading
from typing import Any, Callable
import urllib.request


def local_lan_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return str(s.getsockname()[0])
    except Exception:
        return "127.0.0.1"


class DesktopCompanion:
    """Talks to upstream Amadeus desktop server (/mobile/*)."""

    def __init__(self, base_url: str, token: str = "") -> None:
        self.base_url = (base_url or "").strip().rstrip("/")
        self.token = (token or "").strip()

    def _headers(self) -> dict[str, str]:
        h = {"Content-Type": "application/json", "User-Agent": "cp0-amadeus/0.1"}
        if self.token:
            h["Authorization"] = f"Bearer {self.token}"
        return h

    def health(self, timeout: float = 5.0) -> dict[str, Any]:
        if not self.base_url:
            return {"ok": False, "error": "未配置桌面端地址"}
        req = urllib.request.Request(f"{self.base_url}/mobile/health", headers=self._headers())
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read(65536).decode("utf-8", errors="replace"))
        except Exception as err:
            return {"ok": False, "error": str(err)}

    def chat(self, user_text: str, timeout: float = 45.0) -> dict[str, Any]:
        if not self.base_url:
            return {"ok": False, "error": "未配置桌面端地址"}
        payload = json.dumps({"text": user_text, "origin": "cp0"}, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/mobile/chat", data=payload, method="POST", headers=self._headers()
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read(1 << 20).decode("utf-8", errors="replace"))
        except Exception as err:
            return {"ok": False, "error": str(err)}


_WEB_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Amadeus Zero · 掌机协同输入</title>
<style>
  body { background:#061116; color:#D4F8EF; font-family:system-ui,sans-serif; margin:0; padding:18px; }
  .card { max-width:520px; margin:0 auto; background:#0A1D22; border:1px solid #248C7E; border-radius:12px; padding:16px; }
  h2 { margin:0 0 8px; color:#2FA996; font-size:18px; }
  p { color:#95C5BA; font-size:13px; margin:0 0 12px; }
  textarea { width:100%; box-sizing:border-box; min-height:96px; background:#061116; color:#D4F8EF; border:1px solid #248C7E; border-radius:8px; padding:10px; font-size:15px; }
  button { margin-top:10px; width:100%; padding:12px; background:#248C7E; color:#031418; font-weight:700; border:none; border-radius:8px; font-size:15px; cursor:pointer; }
  .status { margin-top:10px; font-size:13px; color:#91F0C1; }
  .log { margin-top:14px; font-size:13px; border-top:1px solid #16444A; padding-top:10px; max-height:220px; overflow-y:auto; }
  .row { margin-bottom:6px; line-height:1.4; }
</style>
</head>
<body>
<div class="card">
  <h2>AMADEUS ZERO · LAN 输入助手</h2>
  <p>在手机或电脑浏览器输入长句，直接推送到 CardputerZero 掌机发送给红莉栖。</p>
  <textarea id="msg" placeholder="输入想对她说的话（回车或点击发送）..."></textarea>
  <button onclick="sendMsg()">发送至掌机</button>
  <div id="st" class="status"></div>
  <div id="log" class="log"></div>
</div>
<script>
async function sendMsg(){
  const el = document.getElementById('msg');
  const txt = el.value.trim();
  if(!txt) return;
  const r = await fetch('/api/send', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({text:txt})});
  const d = await r.json();
  document.getElementById('st').textContent = d.ok ? '已送达掌机' : ('失败: ' + (d.error||''));
  if(d.ok){ el.value=''; refresh(); }
}
async function refresh(){
  const r = await fetch('/api/status');
  const d = await r.json();
  const box = document.getElementById('log');
  box.innerHTML = (d.recent||[]).map(x => `<div class="row"><b>${x.who}:</b> ${x.text}</div>`).join('');
}
refresh(); setInterval(refresh, 3000);
</script>
</body>
</html>
"""


class _WebHandler(BaseHTTPRequestHandler):
    def __init__(
        self,
        *args: Any,
        inbox: queue.Queue[str],
        status_fn: Callable[[], dict[str, Any]],
        **kwargs: Any,
    ) -> None:
        self.inbox = inbox
        self.status_fn = status_fn
        super().__init__(*args, **kwargs)

    def log_message(self, format: str, *args: Any) -> None:
        return  # Keep terminal clean

    def do_GET(self) -> None:
        if self.path == "/" or self.path.startswith("/?"):
            raw = _WEB_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        elif self.path == "/api/status":
            data = self.status_fn()
            raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        else:
            self.send_error(404)

    def do_POST(self) -> None:
        if self.path != "/api/send":
            self.send_error(404)
            return
        n = int(self.headers.get("Content-Length", "0") or "0")
        raw = self.rfile.read(min(n, 32768))
        try:
            obj = json.loads(raw.decode("utf-8", errors="replace"))
            txt = str(obj.get("text", "")).strip()
            if not txt:
                resp = {"ok": False, "error": "empty"}
            else:
                self.inbox.put(txt)
                resp = {"ok": True}
        except Exception as err:
            resp = {"ok": False, "error": str(err)}
        out = json.dumps(resp, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


class WebInputServer:
    """Lightweight LAN HTTP server so phones can type Chinese into CardputerZero."""

    def __init__(
        self,
        port: int = 18765,
        host: str = "0.0.0.0",
        status_fn: Callable[[], dict[str, Any]] | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.inbox: queue.Queue[str] = queue.Queue()
        self._status_fn = status_fn or (lambda: {"ok": True, "recent": []})
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> int:
        if self._server is not None:
            return int(self._server.server_port)
        handler = partial(_WebHandler, inbox=self.inbox, status_fn=self._status_fn)
        srv = ThreadingHTTPServer((self.host, self.port), handler)
        srv.daemon_threads = True
        self._server = srv
        self.port = int(srv.server_port)
        self._thread = threading.Thread(target=srv.serve_forever, name="cp0-web-input", daemon=True)
        self._thread.start()
        return self.port

    def poll_texts(self) -> list[str]:
        items: list[str] = []
        while True:
            try:
                items.append(self.inbox.get_nowait())
            except queue.Empty:
                break
        return items

    def url(self) -> str:
        ip = local_lan_ip() if self.host == "0.0.0.0" else self.host
        return f"http://{ip}:{self.port}/"

    def stop(self) -> None:
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
            self._server = None
