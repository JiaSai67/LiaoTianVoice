"""LiaoTian Voice v1.5.0 主程式 — 專注通義千問 + 浮動即時字幕預覽（方案 A）+ 智慧自動收尾。"""

from __future__ import annotations

import json
import os
import queue
import sys
import time
import traceback
import webbrowser
from datetime import datetime

from PySide6.QtCore import QObject, QRect, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QCursor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon
from qfluentwidgets import Theme, setTheme

import chrome_launcher
import theme_utils
import win32_bridge
from bridge_server import BridgeServer
from config_manager import ConfigManager
from control_panel import ControlPanel
from floating_pill import FloatingPill
from hotkey_manager import HotkeyManager
from live_preview import LivePreviewBanner, PreviewEditorPopup
from screen_glow import ScreenEdgeGlow
from text_converter import SCRIPT_LABELS, TextConverter
from text_polisher import UserDictStore, locate_edited_segment, polish_punctuation

VERSION = "1.7.3"
APP_DIR = os.path.dirname(os.path.abspath(__file__))
EXTENSION_DIR = os.path.join(APP_DIR, "chrome_extension")
LOG_DIR = os.path.join(APP_DIR, ".scratch")
LOG_PATH = os.path.join(LOG_DIR, "runtime.log")

# 智慧自動收尾參數：按結束後最少保留 250ms；若千問仍在吐字，延至停頓 300ms 後停止（上限 950ms）
SMART_STOP_MIN_S = 0.25
SMART_STOP_QUIET_S = 0.30
SMART_STOP_MAX_S = 0.95
# 誤觸防呆：低於 0.6s 且無任何即時文字 → 視為誤觸直接無聲取消；整段無語音逾時 3.0s
SHORT_MISCLICK_S = 0.60
EMPTY_WAIT_TIMEOUT_MS = 3000


def _log(msg: str) -> None:
    line = f"[{datetime.now().strftime('%H:%M:%S.%f')[:-3]}] {msg}"
    try:
        if sys.stdout is not None:
            print(line, flush=True)
    except Exception:
        pass
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def _build_tray_icon() -> QIcon:
    pix = QPixmap(64, 64)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p = theme_utils.palette()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(p["accent"]))
    painter.drawEllipse(6, 6, 52, 52)
    painter.setBrush(QColor("#FFFFFF"))
    painter.drawRoundedRect(25, 16, 14, 22, 7, 7)
    painter.drawRect(29, 41, 6, 8)
    painter.drawRoundedRect(22, 47, 20, 4, 2, 2)
    painter.end()
    return QIcon(pix)


class AppController(QObject):
    """完全在 Qt 主執行緒處理所有事件（Queue + QTimer 輪詢）。"""

    def __init__(self, app: QApplication) -> None:
        super().__init__()
        self.app = app
        self.config = ConfigManager()
        self.converter = TextConverter()
        self.user_dict = UserDictStore()
        self._hk_queue: queue.Queue[str] = queue.Queue()

        # 貼上後靜默學習觀察狀態
        self._learn_hwnd: int = 0
        self._learn_title: str = ""
        self._learn_pasted: str = ""
        self._learn_deadline: float = 0.0
        self._learn_last_seen_input: str = ""
        self._learn_edit_ts: float = 0.0
        self._learn_saw_nonempty: bool = False
        self._learn_empty_streak: int = 0

        # 預覽窗編輯確認狀態
        self._edit_target_hwnd: int = 0
        self._edit_target_title: str = ""
        self._edit_original_text: str = ""
        self._edit_script_badge: str = ""

        self._my_pid = os.getpid()
        self._target_hwnd: int = 0
        self._target_title: str = ""
        self._last_external_hwnd: int = 0
        self._last_external_title: str = ""
        self._voice_active: bool = False
        self._waiting_result: bool = False
        self._hold_active: bool = False
        self._round_id: int = 0
        self._completed_round_id: int = -1
        self._last_interim_ts: float = 0.0
        self._last_interim_text: str = ""
        self._start_press_ts: float = 0.0
        self._stop_press_ts: float = 0.0
        self._pending_stop_round: int = 0
        self._preview_anchor_rect: QRect = QRect()
        self._preview_below: bool = True
        self._preview_align_left: bool = True
        self._preview_anchor_label: str = "游標位置"
        self._last_clip_text: str = win32_bridge.get_clipboard_text()
        self._ignore_next_clip: str = ""

        # 建立浮球 UI
        self.pill = FloatingPill()
        self.pill.set_hotkey_label(self.config.get("hotkey", "CapsLock"))
        self.pill.set_auto_send(bool(self.config.get("auto_send", False)))
        self._restore_pill_position()

        # 方案 A：浮動即時字幕預覽條（於游標／輸入框上方即時顯示繁中預覽）
        self.preview = LivePreviewBanner()
        self.preview.set_enabled(bool(self.config.get("live_preview", True)))

        # 辨識完成後的可編輯預覽確認窗（改錯字按 Enter → 100% 精準自動學習並貼回原視窗）
        self.preview_editor = PreviewEditorPopup()
        self.preview_editor.submitted.connect(self._on_preview_editor_submitted)
        self.preview_editor.cancelled.connect(self._on_preview_editor_cancelled)

        # 全螢幕邊緣光芒（黃=未接入、紅=錄音、藍=智慧收尾／擷取、綠閃=完成）
        self.glow = ScreenEdgeGlow()
        self.glow.set_enabled(bool(self.config.get("screen_glow", True)))
        self._glow_done_timer = QTimer(self)
        self._glow_done_timer.setSingleShot(True)
        self._glow_done_timer.timeout.connect(self._sync_glow_state)
        self._glow_done_flash = False

        self.panel = ControlPanel(VERSION, self.config, EXTENSION_DIR)

        # 建立系統匣圖示
        self.tray = QSystemTrayIcon(_build_tray_icon(), self)
        self.tray.setToolTip(f"LiaoTian Voice v{VERSION} (通義千問極速語音)")
        tray_menu = QMenu()
        a_show = QAction("開啟控制中心", tray_menu)
        a_pill = QAction("顯示 / 隱藏浮動語音按鈕", tray_menu)
        a_grab = QAction("擷取最新一句並貼上", tray_menu)
        a_cancel = QAction("取消目前錄音 (×)", tray_menu)
        a_quit = QAction("結束程式", tray_menu)
        a_show.triggered.connect(self.show_panel)
        a_pill.triggered.connect(lambda: self._toggle_pill(not self.pill.isVisible()))
        a_grab.triggered.connect(self.grab_latest_bubble)
        a_cancel.triggered.connect(self.cancel_voice)
        a_quit.triggered.connect(self.quit_app)
        tray_menu.addAction(a_show)
        tray_menu.addAction(a_pill)
        tray_menu.addSeparator()
        tray_menu.addAction(a_grab)
        tray_menu.addAction(a_cancel)
        tray_menu.addSeparator()
        tray_menu.addAction(a_quit)
        self.tray.setContextMenu(tray_menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

        # 啟動本機長輪詢橋接伺服器（專注 Qwen）
        host = str(self.config.get("bridge_host", "127.0.0.1"))
        port = int(self.config.get("bridge_port", 18765))
        self.bridge = BridgeServer(host, port)
        ok, msg = self.bridge.start()
        self.bridge.state.set_active_site("qwen")
        _log(f"=== LiaoTian Voice v{VERSION} 啟動 (Qwen 專版) | bridge={ok} -> {msg} ===")
        if not ok:
            self.panel.show_toast("橋接啟動失敗", msg, "error")

        # 啟動全域快捷鍵
        self.hotkeys = HotkeyManager(
            on_press=lambda: self._hk_queue.put("press"),
            on_release=lambda: self._hk_queue.put("release"),
        )
        self.hotkeys.start(self.config.get("hotkey", "CapsLock"))

        # 連結 UI 事件
        self.pill.clicked.connect(self.trigger_voice_toggle)
        self.pill.open_panel_requested.connect(self.show_panel)
        self.pill.grab_latest_requested.connect(self.grab_latest_bubble)
        self.pill.cancel_voice_requested.connect(self.cancel_voice)
        self.pill.paste_clipboard_requested.connect(self.convert_and_paste_clipboard)
        self.pill.toggle_auto_send_requested.connect(self._toggle_auto_send)
        self.pill.open_doubao_requested.connect(self.open_qwen)
        self.pill.quit_requested.connect(self.quit_app)
        self.pill.position_changed.connect(self._on_pill_moved)

        self.panel.grab_latest_clicked.connect(self.grab_latest_bubble)
        self.panel.paste_clipboard_clicked.connect(self.convert_and_paste_clipboard)
        self.panel.open_qwen_clicked.connect(self.open_qwen)
        self.panel.open_extension_dir_clicked.connect(self.open_extension_dir)
        self.panel.copy_extension_dir_clicked.connect(self.copy_extension_dir)
        self.panel.copy_extensions_url_clicked.connect(self.copy_extensions_url)
        self.panel.toggle_pill_requested.connect(self._toggle_pill)
        self.panel.toggle_preview_requested.connect(self._toggle_preview)
        self.panel.toggle_glow_requested.connect(self._toggle_glow)
        self.panel.lab_settings_changed.connect(self._on_lab_settings_changed)
        self.panel.add_dict_rule_requested.connect(self._on_add_dict_rule)
        self.panel.remove_dict_rule_requested.connect(self._on_remove_dict_rule)
        self.panel.clear_candidates_requested.connect(self._on_clear_candidates)
        self.panel.settings_changed.connect(self._on_settings_changed)
        self.panel.hotkey_recording_changed.connect(self.hotkeys.set_paused)
        self._sync_dict_panel()

        # 主執行緒 25ms 事件泵
        self._event_timer = QTimer(self)
        self._event_timer.setInterval(25)
        self._event_timer.timeout.connect(self._drain_all_events)
        self._event_timer.start()

        self._fg_timer = QTimer(self)
        self._fg_timer.setInterval(200)
        self._fg_timer.timeout.connect(self._poll_foreground_and_clipboard)
        self._fg_timer.start()

        self._status_timer = QTimer(self)
        self._status_timer.setInterval(1200)
        self._status_timer.timeout.connect(self._refresh_status_ui)
        self._status_timer.start()

        self._wait_timeout_timer = QTimer(self)
        self._wait_timeout_timer.setSingleShot(True)
        self._wait_timeout_timer.timeout.connect(self._on_wait_timeout)

        # 智慧自動收尾輪詢器（40ms 檢查一次是否還在吐字）
        self._smart_stop_timer = QTimer(self)
        self._smart_stop_timer.setInterval(40)
        self._smart_stop_timer.timeout.connect(self._tick_smart_stop)

        # 實驗性：貼上後靜默學習觀察計時器（每 650ms 讀回目標輸入框比對使用者改動）
        self._learn_timer = QTimer(self)
        self._learn_timer.setInterval(650)
        self._learn_timer.timeout.connect(self._tick_auto_learn)

        self.pill.show()
        self._refresh_status_ui()

        if not os.path.exists(self.config.path):
            self.show_panel()

    def _drain_all_events(self) -> None:
        while True:
            try:
                ev = self._hk_queue.get_nowait()
            except queue.Empty:
                break
            try:
                if ev == "press":
                    self._on_hotkey_press()
                elif ev == "release":
                    self._on_hotkey_release()
            except Exception:
                _log("Hotkey handler error:\n" + traceback.format_exc())

        for kind, payload in self.bridge.state.drain_events():
            try:
                if kind == "status":
                    self._on_bridge_status(payload)
                elif kind == "interim":
                    text, round_id, ts = payload
                    self._on_interim_received(text, round_id, ts)
                elif kind == "result":
                    text, source, meta = payload
                    self._on_result_received(text, source, meta)
                elif kind == "voice_state":
                    active, note = payload
                    self._on_voice_state(active, note)
                elif kind == "ack":
                    self._on_action_ack(payload)
            except Exception:
                _log(f"Bridge event error ({kind}):\n" + traceback.format_exc())

    def _restore_pill_position(self) -> None:
        px = self.config.get("pill_x")
        py = self.config.get("pill_y")
        if isinstance(px, int) and isinstance(py, int):
            self.pill.move(px, py)
            return
        screen = self.app.primaryScreen()
        if screen:
            geo = screen.availableGeometry()
            self.pill.move(geo.center().x() - self.pill.width() // 2, geo.bottom() - self.pill.height() - 28)

    def _on_pill_moved(self, x: int, y: int) -> None:
        self.config.set("pill_x", x, autosave=False)
        self.config.set("pill_y", y, autosave=True)

    def _resolve_preview_anchor(self) -> tuple[QRect, bool, bool, str]:
        """優先方法一（Win32 Caret → UI Automation 游標／輸入框），無則方法二（滑鼠游標位置）。
        回傳：(anchor_rect, prefer_below, align_left, label)
        """
        hwnd, _title = self._resolve_paste_target()
        if not hwnd:
            fg = win32_bridge.get_foreground_hwnd()
            if fg and win32_bridge.get_window_pid(fg) != self._my_pid:
                hwnd = fg

        # 方法一 A：傳統 Win32 文字游標 Caret（記事本、Word 等）
        if hwnd and win32_bridge.is_valid_window(hwnd):
            caret_phys = win32_bridge.get_caret_screen_rect(hwnd)
            if caret_phys is not None:
                dpr = win32_bridge.get_window_dpi_scale(hwnd)
                l, t, r, b = caret_phys
                rect = QRect(
                    int(round(l / dpr)),
                    int(round(t / dpr)),
                    max(2, int(round((r - l) / dpr))),
                    max(12, int(round((b - t) / dpr))),
                )
                return rect, True, True, "跟隨文字游標"

        # 方法一 B：UI Automation（支援 VS Code、Antigravity IDE、Chrome、ChatGPT、Discord 等現代視窗！）
        if hwnd and win32_bridge.is_valid_window(hwnd):
            uia_hit = win32_bridge.get_uia_anchor_rect(hwnd)
            if uia_hit is not None:
                l, t, r, b, kind = uia_hit
                dpr = win32_bridge.get_window_dpi_scale(hwnd)
                rect = QRect(
                    int(round(l / dpr)),
                    int(round(t / dpr)),
                    max(2, int(round((r - l) / dpr))),
                    max(12, int(round((b - t) / dpr))),
                )
                if kind == "caret":
                    return rect, True, True, "跟隨文字游標"
                return rect, False, True, "跟隨輸入框"

        # 方法二：滑鼠游標目前位置（多螢幕通用保底）
        mouse_pos = QCursor.pos()
        if hwnd and win32_bridge.is_valid_window(hwnd):
            wr = win32_bridge.get_window_rect(hwnd)
            if wr:
                dpr = win32_bridge.get_window_dpi_scale(hwnd)
                wl, wt, wr_r, wb = (int(round(v / dpr)) for v in wr)
                win_rect = QRect(wl, wt, wr_r - wl, wb - wt)
                if win_rect.contains(mouse_pos):
                    return QRect(mouse_pos.x() - 1, mouse_pos.y() - 10, 2, 20), False, False, "跟隨滑鼠位置"
                return QRect(win_rect.center().x() - 1, win_rect.bottom() - 96, 2, 20), False, False, "目標視窗下方"

        return QRect(mouse_pos.x() - 1, mouse_pos.y() - 10, 2, 20), False, False, "跟隨滑鼠位置"

    def _toggle_pill(self, visible: bool) -> None:
        self.pill.setVisible(visible)
        if not visible:
            self.preview.clear_and_hide()

    def _toggle_preview(self, enabled: bool) -> None:
        self.config.set("live_preview", bool(enabled), autosave=True)
        self.preview.set_enabled(bool(enabled))
        if enabled and (self._voice_active or self._smart_stop_timer.isActive()):
            if self._preview_anchor_rect.isNull():
                self._preview_anchor_rect, self._preview_below, self._preview_align_left, self._preview_anchor_label = self._resolve_preview_anchor()
            self.preview.show_preview(
                self._preview_anchor_rect,
                self._last_interim_text,
                "finishing" if self._smart_stop_timer.isActive() else "listening",
                prefer_below=self._preview_below,
                anchor_label=self._preview_anchor_label,
                align_left=self._preview_align_left,
            )

    def _toggle_glow(self, enabled: bool) -> None:
        self.config.set("screen_glow", bool(enabled), autosave=True)
        self.glow.set_enabled(bool(enabled))
        self._sync_glow_state()

    def _flash_glow_done(self, ms: int = 750) -> None:
        self._glow_done_flash = True
        self.glow.set_mode(ScreenEdgeGlow.MODE_DONE)
        self._glow_done_timer.start(ms)

    def _sync_glow_state(self) -> None:
        self._glow_done_flash = False
        if self._voice_active:
            self.glow.set_mode(ScreenEdgeGlow.MODE_LISTENING)
            return
        if self._waiting_result or self._smart_stop_timer.isActive():
            self.glow.set_mode(ScreenEdgeGlow.MODE_PROCESSING)
            return
        st = self.bridge.state.get_status()
        if not st.get("connected") or st.get("logged_in") is False:
            self.glow.set_mode(ScreenEdgeGlow.MODE_DISCONNECTED)
        else:
            self.glow.set_mode(ScreenEdgeGlow.MODE_OFF)

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.DoubleClick, QSystemTrayIcon.ActivationReason.Trigger):
            self.show_panel()

    def show_panel(self) -> None:
        self.panel.show()
        self.panel.raise_()
        self.panel.activateWindow()

    def _is_platform_window(self, title: str) -> bool:
        t = (title or "").lower()
        return any(k in t for k in ("qwen", "千问", "千問"))

    def open_qwen(self) -> None:
        url = str(self.config.get("qwen_url", "https://chat.qwen.ai/"))
        ok, msg = chrome_launcher.open_in_default_chrome(url, background=True)
        _log(f"OPEN_QWEN: {ok} -> {msg}")
        if not ok:
            webbrowser.open(url)
            self.panel.show_toast("開啟失敗", msg, "warning")

    def _poll_foreground_and_clipboard(self) -> None:
        hwnd = win32_bridge.get_foreground_hwnd()
        if hwnd and win32_bridge.get_window_pid(hwnd) != self._my_pid:
            title = win32_bridge.get_window_title(hwnd)
            if title:
                self._target_hwnd = hwnd
                self._target_title = title
                if not self._is_platform_window(title):
                    self._last_external_hwnd = hwnd
                    self._last_external_title = title

        if self.config.get("clipboard_watch", False):
            cur = win32_bridge.get_clipboard_text()
            if cur and cur != self._last_clip_text:
                self._last_clip_text = cur
                if cur == self._ignore_next_clip:
                    self._ignore_next_clip = ""
                    return
                self._process_incoming_text(
                    raw_text=cur,
                    source="clipboard",
                    force_paste=bool(self.config.get("clipboard_auto_paste", False)),
                )

    def _resolve_paste_target(self) -> tuple[int, str]:
        if self._last_external_hwnd and win32_bridge.is_valid_window(self._last_external_hwnd):
            return self._last_external_hwnd, self._last_external_title
        if self._target_hwnd and win32_bridge.is_valid_window(self._target_hwnd):
            return self._target_hwnd, self._target_title
        return 0, "目前焦點視窗"

    def _refresh_status_ui(self) -> None:
        st = self.bridge.state.get_status()
        _, tgt_title = self._resolve_paste_target()
        self.pill.set_connection_status(
            bool(st.get("connected")),
            st.get("logged_in"),
            str(st.get("last_error") or ""),
            "千問",
        )
        self.panel.update_bridge_status(st, tgt_title)
        if not self._glow_done_flash:
            self._sync_glow_state()

    def _on_bridge_status(self, status: dict) -> None:
        _, tgt_title = self._resolve_paste_target()
        self.pill.set_connection_status(
            bool(status.get("connected")),
            status.get("logged_in"),
            str(status.get("last_error") or ""),
            "千問",
        )
        self.panel.update_bridge_status(status, tgt_title)
        if not self._glow_done_flash:
            self._sync_glow_state()

    def _dbg(self, msg: str) -> None:
        line = f"[{datetime.now().strftime('%H:%M:%S')}] {msg}"
        _log(f"LAB {msg}")
        self.panel.append_debug_log(line)

    def _sync_dict_panel(self) -> None:
        self.panel.refresh_dict_view(
            self.user_dict.rules,
            self.user_dict.rule_meta,
            self.user_dict.candidates,
        )

    def _on_lab_settings_changed(self) -> None:
        self._dbg(
            f"設定更新：標點修飾={self.config.get('punct_polish')} | "
            f"靜默學習={self.config.get('auto_learn')} | "
            f"僅同音={self.config.get('auto_learn_homophone_only')} | "
            f"門檻={self.config.get('auto_learn_threshold')}"
        )

    def _on_add_dict_rule(self, wrong: str, right: str) -> None:
        if self.user_dict.add_rule(wrong, right, source="manual", reason="手動新增"):
            self._sync_dict_panel()
            self._dbg(f"手動新增詞庫：「{wrong}」→「{right}」")
            self.panel.show_toast("已加入詞庫", f"「{wrong}」→「{right}」已生效。")

    def _on_remove_dict_rule(self, wrong: str) -> None:
        if self.user_dict.remove_rule(wrong):
            self._sync_dict_panel()
            self._dbg(f"移除詞庫：「{wrong}」")

    def _on_clear_candidates(self) -> None:
        self.user_dict.clear_candidates()
        self._sync_dict_panel()
        self._dbg("已清空觀察中候選詞。")

    def _arm_auto_learn(self, target_hwnd: int, target_title: str, pasted_text: str) -> None:
        self._learn_timer.stop()
        if not self.config.get("auto_learn", True):
            return
        if not target_hwnd or not pasted_text or len(pasted_text.strip()) < 2:
            return
        self._learn_hwnd = target_hwnd
        self._learn_title = target_title
        self._learn_pasted = pasted_text.strip()
        self._learn_deadline = time.time() + 10.0
        self._learn_last_seen_input = ""
        self._learn_edit_ts = 0.0
        self._learn_saw_nonempty = False
        self._learn_empty_streak = 0
        self._dbg(f"👀 開始觀察修正（視窗：{target_title} | 最多 10 秒）")
        self._learn_timer.start()

    def _stop_auto_learn(self, reason: str = "") -> None:
        if self._learn_timer.isActive():
            self._learn_timer.stop()
            if reason:
                self._dbg(f"停止觀察：{reason}")
        self._learn_pasted = ""
        self._learn_hwnd = 0

    def _tick_auto_learn(self) -> None:
        now = time.time()
        if not self._learn_pasted or not self._learn_hwnd or now > self._learn_deadline:
            self._stop_auto_learn("觀察時間結束，無偵測到修正")
            return
        if not win32_bridge.is_valid_window(self._learn_hwnd):
            self._stop_auto_learn("目標視窗已關閉")
            return
        fg = win32_bridge.get_foreground_hwnd()
        if fg and fg != self._learn_hwnd and win32_bridge.get_window_pid(fg) != self._my_pid:
            self._stop_auto_learn("已切換至其他視窗")
            return

        txt, src = win32_bridge.read_focused_input_text(self._learn_hwnd)
        if txt is None:
            self._stop_auto_learn(f"無法讀取輸入框 ({src})")
            return
        cur = txt.strip()
        if not cur:
            # 剛貼上時部分 Electron/VS Code 視窗會短暫回傳空字串，先容忍 3 次避免誤停；
            # 若曾經讀到過非空文字再變空，才代表使用者已送出或清空
            self._learn_empty_streak += 1
            if self._learn_saw_nonempty or self._learn_empty_streak >= 3:
                self._stop_auto_learn("輸入框已清空／已送出")
            return
        self._learn_saw_nonempty = True
        self._learn_empty_streak = 0

        # 還沒看到與貼上文本不同的編輯，先記住基準
        if self._learn_pasted in cur:
            self._learn_last_seen_input = cur
            self._learn_edit_ts = 0.0
            return

        # 偵測到文字已改變，等使用者停手 1.0s 再執行比對分析
        if cur != self._learn_last_seen_input:
            self._learn_last_seen_input = cur
            self._learn_edit_ts = now
            return
        if self._learn_edit_ts <= 0 or (now - self._learn_edit_ts) < 1.0:
            return

        segment = locate_edited_segment(self._learn_pasted, cur)
        if not segment or segment == self._learn_pasted:
            return

        self._dbg(f"比對來源 [{src}] | 原文：「{self._learn_pasted[:40]}」| 改後：「{segment[:40]}」")
        logs = self.user_dict.record_observation(
            self._learn_pasted,
            segment,
            threshold=int(self.config.get("auto_learn_threshold", 2)),
            homophone_only=bool(self.config.get("auto_learn_homophone_only", True)),
        )
        for line in logs:
            self._dbg("  " + line)
        if not logs:
            self._dbg("  ℹ️ 未萃取出可學習的替換詞差異")
        self._sync_dict_panel()
        self._stop_auto_learn("已完成本次比對")

    def _on_interim_received(self, raw_text: str, round_id: int, ts: float) -> None:
        if round_id > 0 and round_id <= self._completed_round_id:
            return
        if not (self._voice_active or self._waiting_result or self._smart_stop_timer.isActive()):
            return
        self._last_interim_ts = float(ts or time.time())
        cc_mode = str(self.config.get("opencc_mode", "s2twp"))
        disp, _script, _changed = self.converter.convert_with_info(raw_text, mode=cc_mode)
        disp, _hits = self.user_dict.apply_rules(disp or raw_text)
        self._last_interim_text = disp or raw_text
        stage = "finishing" if (self._smart_stop_timer.isActive() or not self._voice_active) else "listening"
        if self._preview_anchor_rect.isNull():
            self._preview_anchor_rect, self._preview_below, self._preview_align_left, self._preview_anchor_label = self._resolve_preview_anchor()
        self.preview.show_preview(
            self._preview_anchor_rect,
            self._last_interim_text,
            stage,
            prefer_below=self._preview_below,
            anchor_label=self._preview_anchor_label,
            align_left=self._preview_align_left,
        )

    def _on_voice_state(self, active: bool, note: str) -> None:
        self._voice_active = active
        if active:
            self.pill.set_state(FloatingPill.STATE_LISTENING, note or "聆聽中… 再按結束")
            if self._preview_anchor_rect.isNull():
                self._preview_anchor_rect, self._preview_below, self._preview_align_left, self._preview_anchor_label = self._resolve_preview_anchor()
            self.preview.show_preview(
                self._preview_anchor_rect,
                self._last_interim_text,
                "listening",
                prefer_below=self._preview_below,
                anchor_label=self._preview_anchor_label,
                align_left=self._preview_align_left,
            )
        elif self._waiting_result:
            self.pill.set_state(FloatingPill.STATE_PROCESSING, note or "擷取語音文字…")
            self.preview.update_text(self._last_interim_text, "finishing")
        else:
            self.pill.set_state(FloatingPill.STATE_IDLE, "")
            self.preview.clear_and_hide()
        self._sync_glow_state()

    def _on_wait_timeout(self) -> None:
        if self._waiting_result and not self._voice_active:
            _log(f"WAIT_TIMEOUT round={self._round_id} had_interim={bool(self._last_interim_text)}")
            self._waiting_result = False
            self._preview_anchor_rect = QRect()
            self.preview.clear_and_hide()
            if not self._last_interim_text:
                self.pill.set_state(FloatingPill.STATE_DONE, "未偵測到語音，已取消", 1200)
            else:
                self.pill.set_state(FloatingPill.STATE_ERROR, "未抓到語音文字，可按右鍵擷取", 2400)

    def _on_action_ack(self, data: dict) -> None:
        _log(f"ACK {data}")
        action = str(data.get("action", ""))
        ok = bool(data.get("ok", False))
        msg = str(data.get("message", ""))
        ack_round = int(data.get("round_id") or 0)

        if action == "stop_voice" and ack_round > 0 and ack_round <= self._completed_round_id:
            _log(f"IGNORE stale stop_voice ACK round={ack_round} (completed={self._completed_round_id})")
            return

        if not ok:
            self._smart_stop_timer.stop()
            self._wait_timeout_timer.stop()
            self._waiting_result = False
            self._voice_active = False
            self._hold_active = False
            self.preview.clear_and_hide()
            self.pill.set_state(FloatingPill.STATE_ERROR, msg or "操作失敗", 2600)
            if self.panel.isVisible():
                self.panel.show_toast("Chrome 擴充回報", msg or "找不到對應按鈕", "warning")
            return

        if action in ("start_voice", "stop_voice", "toggle_voice"):
            state = data.get("voice_active")
            if action == "stop_voice" and bool(data.get("recording_ui", False)):
                self._wait_timeout_timer.stop()
                self._waiting_result = False
                self._voice_active = True
                self.pill.set_state(FloatingPill.STATE_ERROR, "錄音尚未關閉，請再按一次", 2600)
                return

            if state is True:
                if self._hold_active:
                    self._wait_timeout_timer.stop()
                    self._voice_active = True
                    self._waiting_result = True
                    self.pill.set_state(FloatingPill.STATE_LISTENING, "按住說話中… 放開結束")
                elif self.config.get("hotkey_mode", "toggle") == "hold" and self._waiting_result:
                    self._voice_active = True
                else:
                    self._wait_timeout_timer.stop()
                    self._voice_active = True
                    self._waiting_result = True
                    self.pill.set_state(FloatingPill.STATE_LISTENING, "聆聽中… 再按結束")
                self.preview.show_preview(
                    self._preview_anchor_rect,
                    self._last_interim_text,
                    "listening",
                    prefer_below=self._preview_below,
                    anchor_label=self._preview_anchor_label,
                    align_left=self._preview_align_left,
                )
            elif state is False:
                if self._waiting_result or action == "stop_voice":
                    self._voice_active = False
                    self._hold_active = False
                    self._waiting_result = True
                    self.pill.set_state(FloatingPill.STATE_PROCESSING, "擷取語音文字…")
                    self.preview.update_text(self._last_interim_text, "finishing")
                    timeout_ms = 10000 if self._last_interim_text else EMPTY_WAIT_TIMEOUT_MS
                    self._wait_timeout_timer.start(timeout_ms)
        elif action == "no_speech":
            self._smart_stop_timer.stop()
            self._wait_timeout_timer.stop()
            self._voice_active = False
            self._hold_active = False
            self._waiting_result = False
            self._last_interim_text = ""
            self._preview_anchor_rect = QRect()
            self.preview.clear_and_hide()
            _log(f"NO_SPEECH round={ack_round} (auto dismissed)")
            self.pill.set_state(FloatingPill.STATE_DONE, "未偵測到語音，已取消", 1200)
        elif action == "cancel_voice":
            self._smart_stop_timer.stop()
            self._wait_timeout_timer.stop()
            self._voice_active = False
            self._hold_active = False
            self._waiting_result = False
            self.preview.clear_and_hide()
            self.pill.set_state(FloatingPill.STATE_DONE, "已取消錄音", 1300)
        elif action == "grab_latest" and not data.get("found", True):
            self._wait_timeout_timer.stop()
            self._waiting_result = False
            self.preview.clear_and_hide()
            self.pill.set_state(FloatingPill.STATE_ERROR, "輸入框沒有語音文字", 2200)

    def _on_hotkey_press(self) -> None:
        if self.config.get("hotkey_mode", "toggle") == "hold":
            if not self._hold_active:
                self._hold_active = True
                self.start_voice()
        else:
            self.trigger_voice_toggle()

    def _on_hotkey_release(self) -> None:
        if self.config.get("hotkey_mode", "toggle") == "hold" and self._hold_active:
            self._hold_active = False
            self.stop_voice()

    def start_voice(self) -> None:
        st = self.bridge.state.get_status()
        if not st.get("connected"):
            self._hold_active = False
            self._voice_active = False
            self._waiting_result = False
            _log("BLOCKED start_voice: 未連線通義千問")
            self.pill.set_state(FloatingPill.STATE_ERROR, "尚未連線通義千問", 1800)
            return
        self._stop_auto_learn("開始新一輪錄音")
        # 關鍵 UX：若使用者還在編輯上一輪預覽框時直接又按快捷鍵 → 先把上一輪文字學習並送出貼上，絕不當垃圾丟掉！
        if self.preview_editor.isVisible():
            pending_txt = self.preview_editor.current_text()
            self.preview_editor.hide()
            self._dbg("編輯中直接按快捷鍵開始新一輪 → 自動將上一輪內容學習並送出貼上！")
            self._on_preview_editor_submitted(pending_txt)
        self._smart_stop_timer.stop()
        self._wait_timeout_timer.stop()
        self._round_id += 1
        self._last_interim_ts = 0.0
        self._last_interim_text = ""
        self._start_press_ts = time.time()
        self._voice_active = True
        self._waiting_result = True
        self._preview_anchor_rect, self._preview_below, self._preview_align_left, self._preview_anchor_label = self._resolve_preview_anchor()
        _log(f"START_VOICE round={self._round_id} preview_anchor={self._preview_anchor_label} rect={self._preview_anchor_rect.getRect()}")
        self.pill.set_state(
            FloatingPill.STATE_LISTENING,
            "按住說話中… 放開結束" if self._hold_active else "聆聽中… 再按結束",
        )
        self.preview.show_preview(
            self._preview_anchor_rect,
            "",
            "listening",
            prefer_below=self._preview_below,
            anchor_label=self._preview_anchor_label,
            align_left=self._preview_align_left,
        )
        self._sync_glow_state()
        self.bridge.state.enqueue("start_voice", {"auto_grab": True, "round_id": self._round_id}, site="qwen")

    def _tick_smart_stop(self) -> None:
        now = time.time()
        elapsed = now - self._stop_press_ts
        if elapsed < SMART_STOP_MIN_S:
            return
        # 若錄音期間有收到即時文字更新，則等文字停止變動 300ms；否則過了 250ms 即可收尾；最長不超過 950ms
        quiet_for = now - max(self._stop_press_ts, self._last_interim_ts)
        if quiet_for >= SMART_STOP_QUIET_S or elapsed >= SMART_STOP_MAX_S:
            reason = "quiet" if quiet_for >= SMART_STOP_QUIET_S else "cap"
            self._flush_stop_voice(reason=f"{reason}:{int(elapsed * 1000)}ms")

    def _flush_stop_voice(self, reason: str = "immediate") -> None:
        self._smart_stop_timer.stop()
        round_id = self._pending_stop_round or self._round_id
        self._pending_stop_round = 0
        _log(f"STOP_VOICE round={round_id} ({reason})")
        self.pill.set_state(FloatingPill.STATE_PROCESSING, "結束錄音並擷取文字…")
        self.preview.update_text(self._last_interim_text, "finishing")
        self._sync_glow_state()
        timeout_ms = 10000 if self._last_interim_text else EMPTY_WAIT_TIMEOUT_MS
        self._wait_timeout_timer.start(timeout_ms)
        self.bridge.state.enqueue("stop_voice", {"auto_grab": True, "round_id": round_id}, site="qwen")

    def stop_voice(self) -> None:
        st = self.bridge.state.get_status()
        if not st.get("connected"):
            self._smart_stop_timer.stop()
            self._voice_active = False
            self._waiting_result = False
            self._hold_active = False
            self.preview.clear_and_hide()
            self._sync_glow_state()
            return
        if self._smart_stop_timer.isActive():
            self._flush_stop_voice(reason="double_press")
            return
        # 誤觸防呆：錄音不到 0.6s 且完全沒有即時文字 → 直接無聲取消，不強制等轉錄！
        dur = (time.time() - self._start_press_ts) if self._start_press_ts else 999.0
        if dur < SHORT_MISCLICK_S and not self._last_interim_text:
            _log(f"SHORT_MISCLICK round={self._round_id} dur={dur:.3f}s -> auto cancel")
            self.cancel_voice(silent_reason="未偵測到語音，已取消")
            return
        self._voice_active = False
        self._waiting_result = True
        self._pending_stop_round = self._round_id
        self._stop_press_ts = time.time()
        _log(f"SMART_STOP_ARMED round={self._round_id} last_interim_age={round(self._stop_press_ts - self._last_interim_ts, 3) if self._last_interim_ts else -1}s")
        self.pill.set_state(FloatingPill.STATE_PROCESSING, "智慧收尾中…")
        self.preview.update_text(self._last_interim_text, "finishing")
        self._sync_glow_state()
        self._smart_stop_timer.start()

    def cancel_voice(self, silent_reason: str = "") -> None:
        st = self.bridge.state.get_status()
        self._smart_stop_timer.stop()
        self._pending_stop_round = 0
        self._wait_timeout_timer.stop()
        self._voice_active = False
        self._hold_active = False
        self._waiting_result = False
        self._last_interim_text = ""
        self._preview_anchor_rect = QRect()
        self.preview.clear_and_hide()
        _log(f"CANCEL_VOICE round={self._round_id}" + (f" ({silent_reason})" if silent_reason else ""))
        if st.get("connected"):
            self.bridge.state.enqueue("cancel_voice", {"round_id": self._round_id}, site="qwen")
        if silent_reason:
            self.pill.set_state(FloatingPill.STATE_DONE, silent_reason, 1100)
        else:
            self.pill.set_state(FloatingPill.STATE_IDLE, "")
        self._sync_glow_state()

    def trigger_voice_toggle(self) -> None:
        if self._smart_stop_timer.isActive():
            self._flush_stop_voice(reason="double_press")
            return
        st = self.bridge.state.get_status()
        if not st.get("connected"):
            self._voice_active = False
            self._waiting_result = False
            self._hold_active = False
            self.preview.clear_and_hide()
            _log("BLOCKED trigger_voice_toggle: 未連線通義千問")
            self.pill.set_state(FloatingPill.STATE_ERROR, "尚未連線通義千問", 1800)
            return
        rec_ui = bool(st.get("recording_ui", False))
        if self._waiting_result and not self._voice_active and not rec_ui:
            self._wait_timeout_timer.stop()
            self._waiting_result = False
            self.preview.clear_and_hide()
            self.pill.set_state(FloatingPill.STATE_IDLE, "")
            return
        if self._voice_active or rec_ui:
            self.stop_voice()
        else:
            self.start_voice()

    def grab_latest_bubble(self) -> None:
        st = self.bridge.state.get_status()
        if not st.get("connected"):
            _log("BLOCKED grab_latest_bubble: 未連線通義千問")
            self.pill.set_state(FloatingPill.STATE_ERROR, "尚未連線通義千問", 1800)
            return
        self._waiting_result = True
        self.pill.set_state(FloatingPill.STATE_PROCESSING, "擷取最新一句…")
        self._wait_timeout_timer.start(6000)
        self.bridge.state.enqueue("grab_latest", {}, site="qwen")

    def _on_result_received(self, raw_text: str, source: str, meta: dict) -> None:
        res_round = int(meta.get("round_id") or 0)
        if source in ("qwen_input", "qwen_user_voice") and res_round > 0 and res_round <= self._completed_round_id:
            _log(f"IGNORE duplicate RESULT round={res_round} (completed={self._completed_round_id}) text={raw_text[:40]}")
            return
        if res_round > self._completed_round_id:
            self._completed_round_id = res_round
        self._stop_auto_learn("收到新一輪辨識結果")
        self._smart_stop_timer.stop()
        self._wait_timeout_timer.stop()
        self._voice_active = False
        self._hold_active = False
        self._waiting_result = False
        self._last_interim_text = ""
        _log(f"RESULT round={res_round} src={source} text={raw_text[:80]}")
        will_edit = (
            source in ("qwen_input", "qwen_user_voice")
            and bool(self.config.get("auto_paste", True))
            and bool(self.config.get("edit_before_paste", True))
        )
        # 若接著要進原地編輯模式，先保留預覽視窗墊底，等編輯窗繪製上層後才無縫收起（零閃爍！）
        if not will_edit:
            self._preview_anchor_rect = QRect()
            self.preview.clear_and_hide()
        self._process_incoming_text(
            raw_text=raw_text,
            source=source,
            force_paste=bool(self.config.get("auto_paste", True)),
        )

    def convert_and_paste_clipboard(self) -> None:
        raw = win32_bridge.get_clipboard_text().strip()
        if not raw:
            self.pill.set_state(FloatingPill.STATE_ERROR, "剪貼簿為空", 2200)
            return
        self._process_incoming_text(raw_text=raw, source="clipboard", force_paste=True)

    def _process_incoming_text(self, raw_text: str, source: str, force_paste: bool) -> None:
        cc_mode = str(self.config.get("opencc_mode", "s2twp"))
        conv_text, script, _changed = self.converter.convert_with_info(raw_text, mode=cc_mode)
        if not conv_text:
            return

        badge = SCRIPT_LABELS.get(script, "原文輸出")
        final_text = conv_text
        self._dbg(f"─── 新回合 [{source}] 簡繁：{badge} ───")
        self._dbg(f"  原始：{raw_text}")

        # 實驗性 1：本地智慧標點修飾
        if self.config.get("punct_polish", True):
            polished, p_logs = polish_punctuation(final_text)
            if p_logs:
                for pl in p_logs:
                    self._dbg(f"  [標點] {pl}")
                final_text = polished
            else:
                self._dbg("  [標點] 無需修改")
        else:
            self._dbg("  [標點] 已停用")

        # 實驗性 2：套用個人記憶詞庫（手動＋全自動靜默學習）
        replaced, d_hits = self.user_dict.apply_rules(final_text)
        if d_hits:
            for dh in d_hits:
                self._dbg(f"  [詞庫] {dh}")
            final_text = replaced
        elif self.user_dict.rules:
            self._dbg("  [詞庫] 未命中")

        if final_text != conv_text:
            self._dbg(f"  最終：{final_text}")

        self._ignore_next_clip = final_text
        self._last_clip_text = final_text

        ts = datetime.now().strftime("%H:%M:%S")
        self.config.history.insert(
            0,
            {"time": ts, "source": source, "script": script, "raw": raw_text, "text": final_text},
        )
        self.config.history = self.config.history[:30]
        try:
            with open(self.config.history_path, "w", encoding="utf-8") as f:
                json.dump(self.config.history, f, ensure_ascii=False, indent=2)
        except Exception as e:
            _log(f"history write failed: {e}")

        _log(f"CONVERT ({badge}) {raw_text[:40]} -> {final_text[:40]}")

        if force_paste:
            target_hwnd, target_title = self._resolve_paste_target()
            # 新流程（推薦）：若啟用「辨識後先在預覽窗編輯」，直接留住預覽窗給使用者編輯 → Enter 自動學習並貼回！
            if source in ("qwen_input", "qwen_user_voice") and self.config.get("edit_before_paste", True):
                self._edit_target_hwnd = target_hwnd
                self._edit_target_title = target_title
                self._edit_original_text = final_text
                self._edit_script_badge = badge
                anchor = self._preview_anchor_rect
                below = self._preview_below
                align_left = self._preview_align_left
                if anchor.isNull():
                    anchor, below, align_left, _lbl = self._resolve_preview_anchor()
                exact_pos = self.preview.pos() if self.preview.isVisible() else None
                match_card_w = (self.preview.width() - self.preview.PAD * 2) if self.preview.isVisible() else 0
                self._preview_anchor_rect = QRect()
                self.pill.set_state(FloatingPill.STATE_PROCESSING, "等待確認編輯…")
                self._dbg(f"✏️ 原地無縫切換為編輯模式（目標視窗：{target_title}）")
                self.preview_editor.open_for_edit(
                    final_text,
                    anchor,
                    target_title=target_title,
                    prefer_below=below,
                    align_left=align_left,
                    exact_pos=exact_pos,
                    min_card_w=match_card_w,
                )
                # 延遲 35ms 待編輯框已完成第一幀繪製後才隱藏底層預覽框，徹底消除閃爍空白幀
                QTimer.singleShot(35, self._hide_preview_if_idle)
                return

            ok, info = win32_bridge.paste_text_to_window(
                final_text,
                target_hwnd=target_hwnd,
                delay_ms=int(self.config.get("paste_delay_ms", 120)),
                auto_send=bool(self.config.get("auto_send", False)),
            )
            if ok:
                self.pill.set_state(FloatingPill.STATE_DONE, f"{badge}・已貼上", 1800)
                self._flash_glow_done(750)
                _log(f"PASTE OK -> {target_title}")
                if not bool(self.config.get("auto_send", False)):
                    self._arm_auto_learn(target_hwnd, target_title, final_text)
            else:
                self.pill.set_state(FloatingPill.STATE_ERROR, info, 2600)
                self._sync_glow_state()
                _log(f"PASTE FAIL -> {info}")
        else:
            win32_bridge.set_clipboard_text(final_text)
            self.pill.set_state(FloatingPill.STATE_DONE, f"{badge}・已複製", 1800)
            self._flash_glow_done(750)

    def _hide_preview_if_idle(self) -> None:
        if not self._voice_active and not self._waiting_result and not self._smart_stop_timer.isActive():
            self.preview.clear_and_hide()

    def _on_preview_editor_submitted(self, edited_text: str) -> None:
        self.preview.clear_and_hide()
        orig = self._edit_original_text
        hwnd = self._edit_target_hwnd
        title = self._edit_target_title
        badge = self._edit_script_badge or "已確認"
        self._edit_original_text = ""

        if not edited_text:
            self.pill.set_state(FloatingPill.STATE_DONE, "已清空，未貼上", 1200)
            self._sync_glow_state()
            return

        # 100% 精準比對：直接拿預覽窗改前 vs 改後做靜默學習！
        if edited_text != orig and self.config.get("auto_learn", True):
            self._dbg(f"比對來源 [預覽窗編輯] | 原文：「{orig[:40]}」| 改後：「{edited_text[:40]}」")
            logs = self.user_dict.record_observation(
                orig,
                edited_text,
                threshold=int(self.config.get("auto_learn_threshold", 2)),
                homophone_only=bool(self.config.get("auto_learn_homophone_only", True)),
            )
            for line in logs:
                self._dbg("  " + line)
            self._sync_dict_panel()
        elif edited_text == orig:
            self._dbg("預覽窗未做修改，直接貼上。")

        self._ignore_next_clip = edited_text
        self._last_clip_text = edited_text
        ok, info = win32_bridge.paste_text_to_window(
            edited_text,
            target_hwnd=hwnd,
            delay_ms=int(self.config.get("paste_delay_ms", 120)),
            auto_send=bool(self.config.get("auto_send", False)),
        )
        if ok:
            self.pill.set_state(FloatingPill.STATE_DONE, f"{badge}・已貼上", 1800)
            self._flash_glow_done(750)
            _log(f"PASTE OK (editor) -> {title}")
        else:
            self.pill.set_state(FloatingPill.STATE_ERROR, info, 2600)
            self._sync_glow_state()
            _log(f"PASTE FAIL (editor) -> {info}")

    def _on_preview_editor_cancelled(self) -> None:
        self.preview.clear_and_hide()
        self._edit_original_text = ""
        self._dbg("已取消預覽窗貼上。")
        self.pill.set_state(FloatingPill.STATE_DONE, "已取消貼上", 1100)
        self._sync_glow_state()

    def _toggle_auto_send(self) -> None:
        new_val = not bool(self.config.get("auto_send", False))
        self.config.set("auto_send", new_val)
        self.pill.set_auto_send(new_val)
        self.pill.set_state(FloatingPill.STATE_DONE, "自動按 Enter：開" if new_val else "自動按 Enter：關", 1500)

    def _on_settings_changed(self) -> None:
        hk = self.config.get("hotkey", "CapsLock")
        self.pill.set_hotkey_label(hk)
        self.pill.set_auto_send(bool(self.config.get("auto_send", False)))
        self.hotkeys.start(hk)

    def open_extension_dir(self) -> None:
        if os.path.isdir(EXTENSION_DIR):
            os.startfile(EXTENSION_DIR)  # type: ignore[attr-defined]

    def copy_extension_dir(self) -> None:
        self._ignore_next_clip = EXTENSION_DIR
        self._last_clip_text = EXTENSION_DIR
        win32_bridge.set_clipboard_text(EXTENSION_DIR)
        self.panel.show_toast("已複製資料夾路徑", f"{EXTENSION_DIR}\n可直接貼到 Chrome 擴充功能載入視窗。")

    def copy_extensions_url(self) -> None:
        url = "chrome://extensions"
        self._ignore_next_clip = url
        self._last_clip_text = url
        win32_bridge.set_clipboard_text(url)
        self.panel.show_toast("已複製擴充頁網址", "請貼到 Chrome 網址列按下 Enter（因 Chrome 安全限制無法由外部直接開啟）。", "info")

    def quit_app(self) -> None:
        _log("APP QUIT")
        self._learn_timer.stop()
        self._smart_stop_timer.stop()
        self.preview_editor.hide()
        self.preview.hide()
        self.glow.hide()
        self.hotkeys.stop()
        self.bridge.stop()
        self.tray.hide()
        self.app.quit()


def main() -> int:
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setFont(theme_utils.make_font(10))
    setTheme(Theme.AUTO)

    _controller = AppController(app)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
