"""本機迴環 HTTP 橋接伺服器 (127.0.0.1)，專供通義千問 (chat.qwen.ai) 長輪詢、即時預覽串流與結果回傳。"""

from __future__ import annotations

import json
import queue
import sys
import threading
import time
import uuid
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

KNOWN_SITES = ("qwen",)


def _empty_site_info(site: str) -> dict[str, Any]:
    return {
        "site": site,
        "connected": False,
        "ext_alive": False,
        "tab_open": False,
        "content_ready": False,
        "logged_in": None,
        "url": "",
        "title": "",
        "voice_active": False,
        "recording_ui": False,
        "version": "",
        "last_error": "",
    }


class BridgeState:
    """線程安全的多站點橋接狀態與獨立指令佇列。"""

    def __init__(self) -> None:
        self.cond = threading.Condition()
        self.active_site: str = "qwen"
        self.site_commands: dict[str, deque[dict[str, Any]]] = {s: deque() for s in KNOWN_SITES}
        self.site_heartbeats: dict[str, float] = {s: 0.0 for s in KNOWN_SITES}
        self.ext_heartbeats: dict[str, float] = {s: 0.0 for s in KNOWN_SITES}
        self.site_info: dict[str, dict[str, Any]] = {s: _empty_site_info(s) for s in KNOWN_SITES}

        self.event_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.on_status_change: Callable[[dict[str, Any]], None] | None = None
        self.on_result: Callable[[str, str, dict[str, Any]], None] | None = None
        self.on_voice_state: Callable[[bool, str], None] | None = None
        self.on_action_ack: Callable[[dict[str, Any]], None] | None = None

        self.last_ack: dict[str, Any] = {}
        self.last_result: dict[str, Any] = {}
        self._ack_cond = threading.Condition()

    def _norm_site(self, site: str | None) -> str:
        s = (site or "").strip().lower()
        return s if s in KNOWN_SITES else "qwen"

    def set_active_site(self, site: str) -> None:
        with self.cond:
            self.active_site = self._norm_site(site)

    def push_event(self, kind: str, payload: Any) -> None:
        self.event_queue.put((kind, payload))

    def drain_events(self) -> list[tuple[str, Any]]:
        items: list[tuple[str, Any]] = []
        while True:
            try:
                items.append(self.event_queue.get_nowait())
            except queue.Empty:
                break
        return items

    def resolve_target_site(self, preferred: str | None = None) -> str:
        """優先回傳指定（或目前設定的）已連線站點；若未連線則自動退回另一個已連線站點。"""
        with self.cond:
            pref = self._norm_site(preferred or self.active_site)
            now = time.time()
            pref_alive = self.site_heartbeats[pref] > 0 and (now - self.site_heartbeats[pref]) < 10.0
            if pref_alive:
                return pref
            for other in KNOWN_SITES:
                if other != pref and self.site_heartbeats[other] > 0 and (now - self.site_heartbeats[other]) < 10.0:
                    return other
            return pref

    def enqueue(self, cmd_type: str, payload: dict[str, Any] | None = None, site: str | None = None) -> str:
        cmd_id = uuid.uuid4().hex[:10]
        target = self._norm_site(site) if site else self.resolve_target_site()
        cmd = {
            "id": cmd_id,
            "type": cmd_type,
            "site": target,
            "payload": payload or {},
            "created_at": time.time(),
        }
        with self.cond:
            self.site_commands[target].append(cmd)
            self.cond.notify_all()
        return cmd_id

    def _pop_commands_locked(self, site: str) -> list[dict[str, Any]]:
        now = time.time()
        dq = self.site_commands[site]
        out: list[dict[str, Any]] = []
        while dq:
            cmd = dq.popleft()
            if now - cmd.get("created_at", 0) <= 30:
                out.append(cmd)
        return out

    def pop_commands(self, site: str = "qwen", wait_ms: int = 0) -> list[dict[str, Any]]:
        norm = self._norm_site(site)
        deadline = time.time() + max(0, min(wait_ms, 5000)) / 1000.0
        with self.cond:
            while True:
                cmds = self._pop_commands_locked(norm)
                if cmds:
                    return cmds
                rem = deadline - time.time()
                if rem <= 0:
                    return []
                self.cond.wait(timeout=rem)

    def wake_all(self) -> None:
        with self.cond:
            self.cond.notify_all()

    def record_ack(self, data: dict[str, Any]) -> None:
        with self._ack_cond:
            self.last_ack = dict(data)
            self._ack_cond.notify_all()

    def wait_ack(self, cmd_id: str, timeout_s: float = 4.0) -> dict[str, Any]:
        deadline = time.time() + timeout_s
        with self._ack_cond:
            while True:
                if self.last_ack.get("id") == cmd_id:
                    return dict(self.last_ack)
                rem = deadline - time.time()
                if rem <= 0:
                    return {"ok": False, "error": "ack_timeout", "last_ack": dict(self.last_ack)}
                self._ack_cond.wait(timeout=rem)

    def update_heartbeat(self, data: dict[str, Any]) -> str:
        site = self._norm_site(data.get("site"))
        now = time.time()
        tab_open = bool(data.get("tab_open", True))
        content_ready = bool(data.get("content_ready", tab_open))
        with self.cond:
            self.ext_heartbeats[site] = now
            if tab_open and content_ready:
                self.site_heartbeats[site] = now
            self.site_info[site].update(
                {
                    "site": site,
                    "ext_alive": True,
                    "tab_open": tab_open,
                    "content_ready": content_ready,
                    "connected": tab_open and content_ready,
                    "logged_in": data.get("logged_in") if tab_open else None,
                    "url": str(data.get("url", "")) if tab_open else "",
                    "title": str(data.get("title", "")) if tab_open else "",
                    "voice_active": bool(data.get("voice_active", False)) if (tab_open and content_ready) else False,
                    "recording_ui": bool(data.get("recording_ui", False)) if (tab_open and content_ready) else False,
                    "version": str(data.get("version", "")),
                    "last_error": str(data.get("last_error", "")) if (tab_open and content_ready) else "",
                }
            )
            snapshot = self._build_status_locked()
        self.push_event("status", snapshot)
        if self.on_status_change:
            self.on_status_change(snapshot)
        return site

    def _build_status_locked(self) -> dict[str, Any]:
        now = time.time()
        sites_out: dict[str, dict[str, Any]] = {}
        for s in KNOWN_SITES:
            ext_alive = self.ext_heartbeats[s] > 0 and (now - self.ext_heartbeats[s]) < 10.0
            tab_connected = self.site_heartbeats[s] > 0 and (now - self.site_heartbeats[s]) < 10.0
            snap = dict(self.site_info[s])
            snap["ext_alive"] = ext_alive
            snap["connected"] = tab_connected
            if not ext_alive:
                snap["tab_open"] = False
                snap["content_ready"] = False
                snap["logged_in"] = None
            if not tab_connected:
                snap["voice_active"] = False
                snap["recording_ui"] = False
            sites_out[s] = snap

        primary = self.active_site if sites_out[self.active_site]["connected"] else next(
            (s for s in KNOWN_SITES if sites_out[s]["connected"]),
            self.active_site,
        )
        merged = dict(sites_out[primary])
        merged["active_site"] = self.active_site
        merged["effective_site"] = primary
        merged["sites"] = sites_out
        return merged

    def get_status(self) -> dict[str, Any]:
        with self.cond:
            return self._build_status_locked()


class _QuietHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address) -> None:
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, TimeoutError)):
            return
        super().handle_error(request, client_address)


class BridgeServer:
    """基於標準庫 _QuietHTTPServer 的本機 127.0.0.1 橋接器。"""

    def __init__(self, host: str = "127.0.0.1", port: int = 18765) -> None:
        self.host = host
        self.port = port
        self.state = BridgeState()
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> tuple[bool, str]:
        if self._httpd is not None:
            return True, f"http://{self.host}:{self.port}"

        state = self.state

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: Any) -> None:
                return

            def _is_allowed_origin(self, origin: str) -> bool:
                if not origin:
                    return True
                return (
                    origin.startswith("chrome-extension://")
                    or origin.startswith("https://chat.qwen.ai")
                    or origin.startswith("http://127.0.0.1")
                    or origin.startswith("http://localhost")
                )

            def _send_json(self, code: int, payload: dict[str, Any]) -> None:
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                origin = self.headers.get("Origin", "")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                if origin and self._is_allowed_origin(origin):
                    self.send_header("Access-Control-Allow-Origin", origin)
                    self.send_header("Vary", "Origin")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.end_headers()
                try:
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass

            def _read_json(self) -> dict[str, Any]:
                length = int(self.headers.get("Content-Length", "0") or 0)
                if length <= 0 or length > 2 * 1024 * 1024:
                    return {}
                raw = self.rfile.read(length)
                try:
                    data = json.loads(raw.decode("utf-8"))
                    return data if isinstance(data, dict) else {}
                except Exception:
                    return {}

            def do_OPTIONS(self) -> None:
                origin = self.headers.get("Origin", "")
                if not self._is_allowed_origin(origin):
                    self.send_response(403)
                    self.end_headers()
                    return
                self.send_response(204)
                if origin:
                    self.send_header("Access-Control-Allow-Origin", origin)
                    self.send_header("Vary", "Origin")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.send_header("Access-Control-Max-Age", "600")
                self.end_headers()

            def do_GET(self) -> None:
                parsed = urlparse(self.path)
                path = parsed.path
                if path == "/api/status":
                    self._send_json(200, {"ok": True, "status": state.get_status()})
                    return
                if path == "/api/poll":
                    qs = parse_qs(parsed.query)
                    site = qs.get("site", ["qwen"])[0]
                    try:
                        wait_ms = int(qs.get("wait", ["0"])[0])
                    except ValueError:
                        wait_ms = 0
                    cmds = state.pop_commands(site=site, wait_ms=wait_ms)
                    self._send_json(200, {"ok": True, "commands": cmds})
                    return
                self._send_json(404, {"ok": False, "error": "not_found"})

            def do_POST(self) -> None:
                path = urlparse(self.path).path
                data = self._read_json()

                if path == "/api/heartbeat":
                    site = state.update_heartbeat(data)
                    cmds = state.pop_commands(site=site, wait_ms=0)
                    self._send_json(200, {"ok": True, "commands": cmds})
                    return

                if path == "/api/interim":
                    text = str(data.get("text", "")).strip()
                    round_id = int(data.get("round_id") or 0)
                    state.push_event("interim", (text, round_id, time.time()))
                    self._send_json(200, {"ok": True})
                    return

                if path == "/api/result":
                    text = str(data.get("text", "")).strip()
                    source = str(data.get("source", "qwen_input"))
                    with state.cond:
                        state.last_result = {
                            "text": text,
                            "source": source,
                            "site": data.get("site", "qwen"),
                            "round_id": data.get("round_id"),
                            "time": time.time(),
                        }
                    if text:
                        state.push_event("result", (text, source, data))
                        if state.on_result:
                            state.on_result(text, source, data)
                    self._send_json(200, {"ok": True, "received": bool(text)})
                    return

                if path == "/api/cmd":
                    cmd_type = str(data.get("type", "")).strip()
                    payload = data.get("payload") if isinstance(data.get("payload"), dict) else {}
                    target_site = data.get("site")
                    wait_s = float(data.get("wait_s", 4.0))
                    if not cmd_type:
                        self._send_json(400, {"ok": False, "error": "missing_type"})
                        return
                    cmd_id = state.enqueue(cmd_type, payload, site=str(target_site) if target_site else None)
                    ack = state.wait_ack(cmd_id, timeout_s=min(max(wait_s, 0.5), 10.0)) if wait_s > 0 else {"id": cmd_id}
                    self._send_json(
                        200,
                        {"ok": True, "cmd_id": cmd_id, "ack": ack, "status": state.get_status(), "last_result": state.last_result},
                    )
                    return

                if path == "/api/voice_state":
                    active = bool(data.get("active", False))
                    note = str(data.get("note", ""))
                    site = state._norm_site(data.get("site"))
                    with state.cond:
                        state.site_info[site]["voice_active"] = active
                    state.push_event("voice_state", (active, note))
                    if state.on_voice_state:
                        state.on_voice_state(active, note)
                    self._send_json(200, {"ok": True})
                    return

                if path == "/api/ack":
                    state.record_ack(data)
                    state.push_event("ack", data)
                    if state.on_action_ack:
                        state.on_action_ack(data)
                    self._send_json(200, {"ok": True})
                    return

                self._send_json(404, {"ok": False, "error": "not_found"})

        try:
            self._httpd = _QuietHTTPServer((self.host, self.port), Handler)
            self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
            self._thread.start()
            return True, f"http://{self.host}:{self.port}"
        except OSError as e:
            return False, f"無法啟動本機橋接埠 {self.port}: {e}"

    def stop(self) -> None:
        self.state.wake_all()
        if self._httpd is not None:
            try:
                self._httpd.shutdown()
                self._httpd.server_close()
            except Exception:
                pass
            self._httpd = None
        self._thread = None
