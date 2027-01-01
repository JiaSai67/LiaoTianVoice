"""零相依 CDP WebSocket 橋接器：自動將既有 content.js / content_yuanbao.js 注入專用 Chrome 分頁。"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import struct
import threading
import time
import urllib.parse
import urllib.request
from typing import Any

from bridge_server import BridgeState

APP_DIR = os.path.dirname(os.path.abspath(__file__))
EXT_DIR = os.path.join(APP_DIR, "chrome_extension")
DOUBAO_JS_PATH = os.path.join(EXT_DIR, "content.js")
YUANBAO_JS_PATH = os.path.join(EXT_DIR, "content_yuanbao.js")

BINDING_NAME = "__liaotianCdpSend"


class _SimpleWS:
    """僅用於 127.0.0.1 loopback CDP 通訊的精簡 RFC-6455 WebSocket 客戶端。"""

    def __init__(self, ws_url: str, timeout: float = 5.0) -> None:
        parsed = urllib.parse.urlparse(ws_url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or 80
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query

        self._sock = socket.create_connection((host, port), timeout=timeout)
        self._sock.settimeout(timeout)
        self._buf = bytearray()
        self._send_lock = threading.Lock()
        self.closed = False

        key = base64.b64encode(os.urandom(16)).decode("ascii")
        handshake = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self._sock.sendall(handshake.encode("ascii"))

        header_end = -1
        while header_end < 0:
            chunk = self._sock.recv(4096)
            if not chunk:
                raise ConnectionError("WS handshake closed")
            self._buf.extend(chunk)
            header_end = self._buf.find(b"\r\n\r\n")

        header_bytes = bytes(self._buf[:header_end])
        del self._buf[: header_end + 4]
        expected_accept = base64.b64encode(
            hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()
        ).decode("ascii")
        if b"101" not in header_bytes.splitlines()[0] or expected_accept.encode("ascii") not in header_bytes:
            raise ConnectionError("WS handshake rejected")

    def _recv_exact(self, n: int) -> bytes:
        while len(self._buf) < n:
            chunk = self._sock.recv(65536)
            if not chunk:
                raise ConnectionError("WS EOF")
            self._buf.extend(chunk)
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out

    def send_text(self, text: str) -> None:
        payload = text.encode("utf-8")
        mask = os.urandom(4)
        length = len(payload)
        frame = bytearray([0x81])  # FIN + text frame
        if length < 126:
            frame.append(0x80 | length)
        elif length < 65536:
            frame.append(0x80 | 126)
            frame.extend(struct.pack("!H", length))
        else:
            frame.append(0x80 | 127)
            frame.extend(struct.pack("!Q", length))
        frame.extend(mask)
        frame.extend(bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))
        with self._send_lock:
            self._sock.sendall(frame)

    def _send_pong(self, payload: bytes) -> None:
        mask = os.urandom(4)
        length = len(payload)
        frame = bytearray([0x8A, 0x80 | length])
        frame.extend(mask)
        frame.extend(bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))
        with self._send_lock:
            self._sock.sendall(frame)

    def recv_text(self) -> str | None:
        chunks = bytearray()
        while True:
            b0, b1 = self._recv_exact(2)
            fin = (b0 & 0x80) != 0
            opcode = b0 & 0x0F
            masked = (b1 & 0x80) != 0
            length = b1 & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._recv_exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._recv_exact(8))[0]
            mask = self._recv_exact(4) if masked else None
            payload = self._recv_exact(length)
            if mask:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))

            if opcode == 0x8:  # close
                self.close()
                return None
            if opcode == 0x9:  # ping
                self._send_pong(payload)
                continue
            if opcode == 0xA:  # pong
                continue
            chunks.extend(payload)
            if fin:
                return chunks.decode("utf-8", errors="replace")

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        try:
            self._sock.close()
        except Exception:
            pass


def _build_cdp_shim_js(site: str) -> str:
    """
    在專用 Chrome 頁面注入輕量 chrome.runtime.sendMessage shim，
    讓既有的 content.js / content_yuanbao.js 不需修改就能透過 CDP 與 Python 即時雙向通訊。
    """
    return f"""
(() => {{
  if (window.__liaotianCdpShimReady) return;
  window.__liaotianCdpShimReady = true;
  window.__liaotianCdpSite = {json.dumps(site)};
  const _cbs = new Map();
  let _seq = 1;
  const _pollWaiters = [];

  window.__liaotianCdpResolve = (reqId, resp) => {{
    const fn = _cbs.get(reqId);
    if (fn) {{
      _cbs.delete(reqId);
      try {{ fn(resp); }} catch (_e) {{}}
    }}
  }};

  window.__liaotianCdpPushCommands = (commands) => {{
    if (!Array.isArray(commands) || commands.length === 0) return;
    if (_pollWaiters.length > 0) {{
      const fn = _pollWaiters.shift();
      try {{ fn({{ ok: true, data: {{ ok: true, commands }} }}); }} catch (_e) {{}}
    }} else {{
      window.__liaotianCdpPending = (window.__liaotianCdpPending || []).concat(commands);
    }}
  }};

  const _origChrome = window.chrome || {{}};
  const _fakeStorage = {{
    local: {{
      get: (_k, cb) => {{ if (typeof cb === "function") cb({{}}); }},
      set: (_v, cb) => {{ if (typeof cb === "function") cb(); }},
    }},
    onChanged: {{ addListener: () => {{}} }},
  }};

  const _fakeRuntime = {{
    lastError: null,
    onMessage: {{ addListener: () => {{}} }},
    sendMessage: (msg, cb) => {{
      if (msg && msg.type === "BRIDGE_POLL") {{
        const pend = window.__liaotianCdpPending || [];
        if (pend.length > 0) {{
          window.__liaotianCdpPending = [];
          if (typeof cb === "function") cb({{ ok: true, data: {{ ok: true, commands: pend }} }});
          return;
        }}
        let settled = false;
        const timer = setTimeout(() => {{
          if (settled) return;
          settled = true;
          const idx = _pollWaiters.indexOf(wrap);
          if (idx >= 0) _pollWaiters.splice(idx, 1);
          if (typeof cb === "function") cb({{ ok: true, data: {{ ok: true, commands: [] }} }});
        }}, 1200);
        const wrap = (res) => {{
          if (settled) return;
          settled = true;
          clearTimeout(timer);
          if (typeof cb === "function") cb(res);
        }};
        _pollWaiters.push(wrap);
        return;
      }}

      const reqId = "cdp_" + (_seq++);
      if (typeof cb === "function") _cbs.set(reqId, cb);
      if (typeof window.{BINDING_NAME} === "function") {{
        try {{
          window.{BINDING_NAME}(JSON.stringify({{ reqId, site: window.__liaotianCdpSite, msg }}));
        }} catch (_e) {{
          if (typeof cb === "function") {{
            _cbs.delete(reqId);
            cb({{ ok: false }});
          }}
        }}
      }}
    }},
  }};

  try {{
    window.chrome = {{ ..._origChrome, runtime: _fakeRuntime, storage: _fakeStorage }};
  }} catch (_e) {{
    try {{
      Object.defineProperty(window, "chrome", {{
        value: {{ ..._origChrome, runtime: _fakeRuntime, storage: _fakeStorage }},
        configurable: true,
      }});
    }} catch (_e2) {{}}
  }}
}})();
"""


def _site_for_url(url: str) -> str | None:
    u = (url or "").lower()
    if "doubao.com" in u:
        return "doubao"
    if "yuanbao.tencent.com" in u:
        return "yuanbao"
    return None


class _TabSession:
    def __init__(self, target_id: str, site: str, ws_url: str, state: BridgeState, script_src: str) -> None:
        self.target_id = target_id
        self.site = site
        self.ws_url = ws_url
        self.state = state
        self.script_src = script_src
        self._ws = _SimpleWS(ws_url, timeout=5.0)
        self._cmd_id = 1
        self._alive = True
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._pusher = threading.Thread(target=self._push_loop, daemon=True)

        self._combined_js = _build_cdp_shim_js(site) + "\n" + script_src
        self._cdp_send("Runtime.enable")
        self._cdp_send("Page.enable")
        self._cdp_send("Runtime.addBinding", {"name": BINDING_NAME})
        self._cdp_send("Page.addScriptToEvaluateOnNewDocument", {"source": self._combined_js})
        self._cdp_send("Runtime.evaluate", {"expression": self._combined_js, "includeCommandLineAPI": False})

        self._reader.start()
        self._pusher.start()

    @property
    def alive(self) -> bool:
        return self._alive and not self._ws.closed

    def _cdp_send(self, method: str, params: dict[str, Any] | None = None) -> None:
        if self._ws.closed:
            return
        msg = {"id": self._cmd_id, "method": method}
        self._cmd_id += 1
        if params:
            msg["params"] = params
        try:
            self._ws.send_text(json.dumps(msg, ensure_ascii=False))
        except Exception:
            self._alive = False

    def _push_loop(self) -> None:
        while self.alive:
            cmds = self.state.pop_commands(site=self.site, wait_ms=1000)
            if cmds and self.alive:
                payload = json.dumps(cmds, ensure_ascii=False)
                self._cdp_send(
                    "Runtime.evaluate",
                    {"expression": f"window.__liaotianCdpPushCommands && window.__liaotianCdpPushCommands({payload});"},
                )

    def _handle_binding(self, raw_payload: str) -> None:
        try:
            envelope = json.loads(raw_payload)
        except Exception:
            return
        req_id = envelope.get("reqId", "")
        msg = envelope.get("msg") or {}
        mtype = msg.get("type", "")
        payload = msg.get("payload") or {}
        payload.setdefault("site", self.site)

        resp: dict[str, Any] = {"ok": True, "data": {"ok": True}}
        if mtype == "BRIDGE_HEARTBEAT":
            site = self.state.update_heartbeat(payload)
            cmds = self.state.pop_commands(site=site, wait_ms=0)
            resp = {"ok": True, "data": {"ok": True, "commands": cmds}}
        elif mtype == "BRIDGE_RESULT":
            text = str(payload.get("text", "")).strip()
            source = str(payload.get("source", f"{self.site}_cdp"))
            with self.state.cond:
                self.state.last_result = {
                    "text": text,
                    "source": source,
                    "site": self.site,
                    "round_id": payload.get("round_id"),
                    "time": time.time(),
                }
            if text:
                self.state.push_event("result", (text, source, payload))
        elif mtype == "BRIDGE_ACK":
            self.state.record_ack(payload)
            self.state.push_event("ack", payload)
        elif mtype == "BRIDGE_VOICE_STATE":
            active = bool(payload.get("active", False))
            note = str(payload.get("note", ""))
            self.state.push_event("voice_state", (active, note))
        elif mtype == "BRIDGE_STATUS":
            resp = {"ok": True, "data": {"ok": True, "status": self.state.get_status()}}

        if req_id:
            js = f"window.__liaotianCdpResolve && window.__liaotianCdpResolve({json.dumps(req_id)}, {json.dumps(resp, ensure_ascii=False)});"
            self._cdp_send("Runtime.evaluate", {"expression": js})

    def _read_loop(self) -> None:
        while self.alive:
            try:
                raw = self._ws.recv_text()
                if raw is None:
                    break
                data = json.loads(raw)
                if data.get("method") == "Runtime.bindingCalled":
                    params = data.get("params") or {}
                    if params.get("name") == BINDING_NAME:
                        self._handle_binding(str(params.get("payload", "")))
            except socket.timeout:
                continue
            except Exception:
                break
        self._alive = False
        self._ws.close()

    def close(self) -> None:
        self._alive = False
        self._ws.close()


class CdpBridge:
    """監控專用 Chrome 的 CDP 埠並自動注入豆包／騰訊元寶腳本（免裝任何擴充功能）。"""

    def __init__(self, state: BridgeState, port: int = 19222) -> None:
        self.state = state
        self.port = port
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._sessions: dict[str, _TabSession] = {}
        self._scripts: dict[str, str] = {}

    def _load_script(self, site: str) -> str:
        if site not in self._scripts:
            path = YUANBAO_JS_PATH if site == "yuanbao" else DOUBAO_JS_PATH
            with open(path, "r", encoding="utf-8") as f:
                self._scripts[site] = f.read()
        return self._scripts[site]

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._monitor_loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        for sess in list(self._sessions.values()):
            sess.close()
        self._sessions.clear()
        self._thread = None

    def _monitor_loop(self) -> None:
        while not self._stop.is_set():
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json/list", timeout=1.0) as resp:
                    targets = json.loads(resp.read().decode("utf-8"))
                active_ids: set[str] = set()
                for t in targets:
                    if t.get("type") != "page":
                        continue
                    tid = str(t.get("id", ""))
                    url = str(t.get("url", ""))
                    ws_url = str(t.get("webSocketDebuggerUrl", ""))
                    site = _site_for_url(url)
                    if not tid or not ws_url or not site:
                        continue
                    active_ids.add(tid)
                    existing = self._sessions.get(tid)
                    if existing and existing.alive and existing.site == site:
                        continue
                    if existing:
                        existing.close()
                    try:
                        self._sessions[tid] = _TabSession(tid, site, ws_url, self.state, self._load_script(site))
                    except Exception:
                        pass

                for tid in list(self._sessions.keys()):
                    if tid not in active_ids or not self._sessions[tid].alive:
                        self._sessions.pop(tid).close()
            except Exception:
                # 專用 Chrome 尚未開啟時安靜等待
                for sess in list(self._sessions.values()):
                    sess.close()
                self._sessions.clear()
            self._stop.wait(1.2)
