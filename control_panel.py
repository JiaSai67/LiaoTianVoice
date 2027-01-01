"""LiaoTian Voice v1.5.0 極簡控制中心 GUI — 專注通義千問 (chat.qwen.ai) + 即時字幕預覽 + 智慧自動收尾。"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    CardWidget,
    InfoBar,
    InfoBarPosition,
    PrimaryPushButton,
    PushButton,
    StrongBodyLabel,
    SwitchButton,
    TitleLabel,
)

import theme_utils
from config_manager import ConfigManager
from hotkey_manager import format_hotkey_token

EXPECTED_EXT_VERSION = "1.4.1"

_QT_KEY_MAP: dict[int, str] = {
    Qt.Key.Key_Space: "space",
    Qt.Key.Key_Tab: "tab",
    Qt.Key.Key_Return: "enter",
    Qt.Key.Key_Enter: "enter",
    Qt.Key.Key_Backspace: "backspace",
    Qt.Key.Key_Insert: "insert",
    Qt.Key.Key_Delete: "delete",
    Qt.Key.Key_Home: "home",
    Qt.Key.Key_End: "end",
    Qt.Key.Key_PageUp: "pageup",
    Qt.Key.Key_PageDown: "pagedown",
    Qt.Key.Key_Left: "left",
    Qt.Key.Key_Right: "right",
    Qt.Key.Key_Up: "up",
    Qt.Key.Key_Down: "down",
    Qt.Key.Key_CapsLock: "capslock",
    Qt.Key.Key_NumLock: "numlock",
    Qt.Key.Key_ScrollLock: "scrolllock",
    Qt.Key.Key_Pause: "pause",
    Qt.Key.Key_Print: "printscreen",
    Qt.Key.Key_QuoteLeft: "`",
    Qt.Key.Key_Minus: "-",
    Qt.Key.Key_Equal: "=",
    Qt.Key.Key_BracketLeft: "[",
    Qt.Key.Key_BracketRight: "]",
    Qt.Key.Key_Backslash: "\\",
    Qt.Key.Key_Semicolon: ";",
    Qt.Key.Key_Apostrophe: "'",
    Qt.Key.Key_Comma: ",",
    Qt.Key.Key_Period: ".",
    Qt.Key.Key_Slash: "/",
}


class HotkeyRecorderButton(PushButton):
    """點擊即可自行錄製任意單鍵（如 CapsLock、Q、F8）或組合鍵（如 Alt+U、Alt+Q）。"""

    hotkey_recorded = Signal(str)
    recording_changed = Signal(bool)

    def __init__(self, initial_hotkey: str = "CapsLock", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._hotkey = initial_hotkey or "CapsLock"
        self._recording = False
        self._pending_solo_mod = ""
        self.setMinimumWidth(200)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.clicked.connect(self._toggle_recording)
        self._refresh_label()

    def hotkey(self) -> str:
        return self._hotkey

    def set_hotkey(self, spec: str) -> None:
        self._hotkey = (spec or "CapsLock").strip()
        self._recording = False
        self._pending_solo_mod = ""
        self._refresh_label()

    def _refresh_label(self) -> None:
        p = theme_utils.palette()
        if self._recording:
            self.setText("請按任意鍵或組合鍵… (Esc 取消)")
            self.setStyleSheet(
                f"PushButton {{ border: 1.5px solid {p['accent']}; background-color: {p['accent_soft']}; "
                f"color: {p['text']}; font-weight: 600; border-radius: 6px; padding: 5px 12px; }}"
            )
        else:
            display = self._hotkey.replace("+", " + ")
            self.setText(f"{display}（點擊錄製）")
            self.setStyleSheet("")

    def _toggle_recording(self) -> None:
        self._recording = not self._recording
        self._pending_solo_mod = ""
        self.recording_changed.emit(self._recording)
        if self._recording:
            self.setFocus(Qt.FocusReason.MouseFocusReason)
        self._refresh_label()

    def _stop_recording(self) -> None:
        if self._recording:
            self._recording = False
            self._pending_solo_mod = ""
            self.recording_changed.emit(False)
            self._refresh_label()

    def focusOutEvent(self, event) -> None:  # noqa: N802
        self._stop_recording()
        super().focusOutEvent(event)

    def _extract_mods(self, qt_mods: Qt.KeyboardModifier) -> list[str]:
        mods: list[str] = []
        if qt_mods & Qt.KeyboardModifier.ControlModifier:
            mods.append("Ctrl")
        if qt_mods & Qt.KeyboardModifier.AltModifier:
            mods.append("Alt")
        if qt_mods & Qt.KeyboardModifier.ShiftModifier:
            mods.append("Shift")
        if qt_mods & Qt.KeyboardModifier.MetaModifier:
            mods.append("Win")
        return mods

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if not self._recording:
            super().keyPressEvent(event)
            return

        event.accept()
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self._stop_recording()
            return

        if key in (
            Qt.Key.Key_Control,
            Qt.Key.Key_Shift,
            Qt.Key.Key_Alt,
            Qt.Key.Key_AltGr,
            Qt.Key.Key_Meta,
        ):
            vk = event.nativeVirtualKey()
            mods = self._extract_mods(event.modifiers())
            if len(mods) <= 1:
                solo_map = {165: "Right Alt", 164: "Left Alt", 163: "Right Ctrl", 162: "Left Ctrl", 161: "Right Shift", 160: "Left Shift"}
                self._pending_solo_mod = "Right Alt" if key == Qt.Key.Key_AltGr else solo_map.get(vk, "")
            else:
                self._pending_solo_mod = ""
            self.setText(" + ".join(mods) + " + …" if mods else "請按任意鍵或組合鍵…")
            return

        self._pending_solo_mod = ""
        mods = self._extract_mods(event.modifiers())
        vk = event.nativeVirtualKey()

        main_tok = ""
        if Qt.Key.Key_F1 <= key <= Qt.Key.Key_F12:
            main_tok = f"F{key - Qt.Key.Key_F1 + 1}"
        elif 0x60 <= vk <= 0x69:
            main_tok = f"Num{vk - 0x60}"
        elif vk == 0x6A:
            main_tok = "Num*"
        elif vk == 0x6B:
            main_tok = "Num+"
        elif vk == 0x6D:
            main_tok = "Num-"
        elif vk == 0x6E:
            main_tok = "Num."
        elif vk == 0x6F:
            main_tok = "Num/"
        elif Qt.Key.Key_A <= key <= Qt.Key.Key_Z:
            main_tok = chr(key)
        elif Qt.Key.Key_0 <= key <= Qt.Key.Key_9:
            main_tok = chr(key)
        elif key in _QT_KEY_MAP:
            main_tok = format_hotkey_token(_QT_KEY_MAP[key])
        elif 65 <= vk <= 90:
            main_tok = chr(vk)
        elif 48 <= vk <= 57:
            main_tok = chr(vk)
        else:
            ch = event.text()
            if ch and ch.isprintable() and ch.strip():
                main_tok = ch.upper()

        if not main_tok:
            return

        spec = "+".join(mods + [main_tok]) if mods else main_tok
        self._hotkey = spec
        self._stop_recording()
        self.hotkey_recorded.emit(spec)

    def keyReleaseEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if not self._recording:
            super().keyReleaseEvent(event)
            return
        if self._pending_solo_mod and event.key() in (
            Qt.Key.Key_Alt,
            Qt.Key.Key_AltGr,
            Qt.Key.Key_Control,
            Qt.Key.Key_Shift,
        ):
            spec = self._pending_solo_mod
            self._hotkey = spec
            self._stop_recording()
            self.hotkey_recorded.emit(spec)
            return
        super().keyReleaseEvent(event)


class ControlPanel(QWidget):
    """極簡控制中心（專注通義千問 chat.qwen.ai）。"""

    grab_latest_clicked = Signal()
    paste_clipboard_clicked = Signal()
    open_qwen_clicked = Signal()
    open_extension_dir_clicked = Signal()
    copy_extension_dir_clicked = Signal()
    copy_extensions_url_clicked = Signal()
    toggle_pill_requested = Signal(bool)
    toggle_preview_requested = Signal(bool)
    toggle_glow_requested = Signal(bool)
    settings_changed = Signal()
    hotkey_recording_changed = Signal(bool)

    def __init__(self, version: str, config: ConfigManager, extension_dir: str) -> None:
        super().__init__()
        self.version = version
        self.config = config
        self.extension_dir = extension_dir

        self.setWindowTitle(f"LiaoTian Voice v{version} — 通義千問語音橋接")
        self.resize(620, 560)
        self.setMinimumSize(560, 510)
        self.setFont(theme_utils.make_font(10))

        self._build_ui()
        self._apply_adaptive_chrome()

    def closeEvent(self, event) -> None:  # noqa: N802
        self.hide()
        event.ignore()

    def _apply_adaptive_chrome(self) -> None:
        p = theme_utils.palette()
        self.setStyleSheet(f"ControlPanel {{ background-color: {p['bg_window']}; }}")

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(12)

        # 標題列
        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title_box.addWidget(TitleLabel(f"LiaoTian Voice  v{self.version}"))
        title_box.addWidget(CaptionLabel("通義千問 (chat.qwen.ai) · 即時字幕預覽 · 智慧收尾防吞字"))
        header.addLayout(title_box, 1)

        self.pill_switch = SwitchButton("浮球")
        self.pill_switch.setOnText("浮球顯示")
        self.pill_switch.setOffText("浮球隱藏")
        self.pill_switch.setChecked(True)
        self.pill_switch.checkedChanged.connect(self.toggle_pill_requested.emit)
        header.addWidget(self.pill_switch)
        layout.addLayout(header)

        # 卡片 1：快捷鍵與視覺顯示
        cfg_card = CardWidget(self)
        cc = QVBoxLayout(cfg_card)
        cc.setContentsMargins(18, 14, 18, 14)
        cc.setSpacing(10)

        hk_row = QHBoxLayout()
        hk_row.addWidget(BodyLabel("全域快捷鍵："))
        self.btn_hotkey = HotkeyRecorderButton(self.config.get("hotkey", "CapsLock"))
        self.btn_hotkey.hotkey_recorded.connect(self._on_hotkey_recorded)
        self.btn_hotkey.recording_changed.connect(self.hotkey_recording_changed.emit)
        hk_row.addWidget(self.btn_hotkey)
        self.btn_reset_hk = PushButton("重設 CapsLock")
        self.btn_reset_hk.clicked.connect(lambda: self._on_hotkey_recorded("CapsLock"))
        hk_row.addWidget(self.btn_reset_hk)
        hk_row.addStretch(1)
        cc.addLayout(hk_row)

        prev_row = QHBoxLayout()
        prev_row.addWidget(BodyLabel("即時字幕預覽："))
        self.preview_switch = SwitchButton()
        self.preview_switch.setOnText("開（優先跟隨文字游標，無游標則跟隨滑鼠位置）")
        self.preview_switch.setOffText("關")
        self.preview_switch.setChecked(bool(self.config.get("live_preview", True)))
        self.preview_switch.checkedChanged.connect(self.toggle_preview_requested.emit)
        prev_row.addWidget(self.preview_switch)
        prev_row.addStretch(1)
        cc.addLayout(prev_row)

        glow_row = QHBoxLayout()
        glow_row.addWidget(BodyLabel("螢幕邊緣光芒："))
        self.glow_switch = SwitchButton()
        self.glow_switch.setOnText("開（黃=未接入 / 紅=錄音 / 藍=收尾擷取）")
        self.glow_switch.setOffText("關")
        self.glow_switch.setChecked(bool(self.config.get("screen_glow", True)))
        self.glow_switch.checkedChanged.connect(self.toggle_glow_requested.emit)
        glow_row.addWidget(self.glow_switch)
        glow_row.addStretch(1)
        cc.addLayout(glow_row)

        smart_note = CaptionLabel(
            "智慧自動收尾已啟用：按結束鍵時會依千問即時吐字動態等待（停止後 250～950 ms），不再需要手動調整延遲。"
        )
        smart_note.setWordWrap(True)
        cc.addWidget(smart_note)
        layout.addWidget(cfg_card)

        # 卡片 2：智慧檢測與逐步引導精靈
        status_card = CardWidget(self)
        sc = QVBoxLayout(status_card)
        sc.setContentsMargins(18, 14, 18, 14)
        sc.setSpacing(8)
        head_row = QHBoxLayout()
        head_row.addWidget(StrongBodyLabel("連線狀態與智慧安裝精靈"))
        head_row.addStretch(1)
        self.btn_toggle_guide = PushButton("顯示完整教學")
        self.btn_toggle_guide.clicked.connect(self._toggle_manual_guide)
        head_row.addWidget(self.btn_toggle_guide)
        sc.addLayout(head_row)

        self.lbl_conn = BodyLabel("● 等待檢測 Chrome 擴充狀態…")
        self.lbl_conn.setFont(theme_utils.make_font(10, bold=True))
        self.lbl_target = CaptionLabel("目標貼上對話框：尚未鎖定")
        sc.addWidget(self.lbl_conn)
        sc.addWidget(self.lbl_target)

        # 5 步驟即時檢測清單（✅ 已完成 / 👉 目前步驟 / ○ 待完成）
        self.step_labels: list[CaptionLabel] = []
        self._step_box = QVBoxLayout()
        self._step_box.setSpacing(4)
        for _ in range(5):
            lbl = CaptionLabel("")
            lbl.setWordWrap(True)
            self.step_labels.append(lbl)
            self._step_box.addWidget(lbl)
        sc.addLayout(self._step_box)

        self.lbl_guide_action = BodyLabel("")
        self.lbl_guide_action.setWordWrap(True)
        self.lbl_guide_action.setFont(theme_utils.make_font(9, bold=True))
        sc.addWidget(self.lbl_guide_action)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.btn_open_qwen = PrimaryPushButton("開啟千問")
        self.btn_copy_ext_url = PushButton("複製擴充頁網址")
        self.btn_copy_ext_dir = PushButton("複製資料夾路徑")
        self.btn_open_ext_dir = PushButton("開啟資料夾")
        self.btn_open_qwen.clicked.connect(self.open_qwen_clicked.emit)
        self.btn_copy_ext_url.clicked.connect(self.copy_extensions_url_clicked.emit)
        self.btn_copy_ext_dir.clicked.connect(self.copy_extension_dir_clicked.emit)
        self.btn_open_ext_dir.clicked.connect(self.open_extension_dir_clicked.emit)
        btn_row.addWidget(self.btn_open_qwen)
        btn_row.addWidget(self.btn_copy_ext_url)
        btn_row.addWidget(self.btn_copy_ext_dir)
        btn_row.addWidget(self.btn_open_ext_dir)
        btn_row.addStretch(1)
        sc.addLayout(btn_row)

        self.manual_guide = CaptionLabel(
            "首次安裝只需一次（沿用預設 Chrome 的登入與麥克風權限）：\n"
            "1. 點「複製擴充頁網址」，貼到 Chrome 網址列前往 chrome://extensions\n"
            "2. 打開右上角「開發人員模式」→ 點「載入未封裝項目」\n"
            f"3. 點「複製資料夾路徑」並貼上：{self.extension_dir}\n"
            "4. 點「開啟千問」，登入帳號後按 F5 重新整理（若更新版本，請在擴充頁按 ↻ 重新載入再回千問按 F5）"
        )
        self.manual_guide.setWordWrap(True)
        self.manual_guide.setVisible(False)
        self._force_show_guide = False
        sc.addWidget(self.manual_guide)

        layout.addWidget(status_card, 1)

    def _toggle_manual_guide(self) -> None:
        self._force_show_guide = not self._force_show_guide
        self.manual_guide.setVisible(self._force_show_guide)
        self.btn_toggle_guide.setText("隱藏完整教學" if self._force_show_guide else "顯示完整教學")

    def _on_hotkey_recorded(self, spec: str) -> None:
        self.btn_hotkey.set_hotkey(spec)
        self.config.set("hotkey", spec, autosave=True)
        self.settings_changed.emit()
        self.show_toast("已更新快捷鍵", f"全域快捷鍵已設為：{spec.replace('+', ' + ')}")

    def update_bridge_status(self, status: dict, target_title: str) -> None:
        p = theme_utils.palette()
        ext_alive = bool(status.get("ext_alive")) or bool(status.get("connected"))
        tab_open = bool(status.get("tab_open")) or bool(status.get("connected"))
        content_ready = bool(status.get("content_ready")) or bool(status.get("connected"))
        ext_ver = str(status.get("version") or "").strip()
        ver_ok = ext_alive and (ext_ver == EXPECTED_EXT_VERSION)
        logged_in = status.get("logged_in")
        login_ok = content_ready and (logged_in is True)
        rec_ui = bool(status.get("recording_ui", False))
        last_err = str(status.get("last_error") or "").strip()

        # 動態決定目前需要使用者完成的步驟
        if not ext_alive:
            next_step = 0
            self.lbl_conn.setText("● 尚未偵測到 Chrome 擴充功能")
            self.lbl_conn.setStyleSheet(f"color: {p['error']};")
            action_hint = "👉 下一步：點「複製擴充頁網址」貼到 Chrome → 開啟「開發人員模式」→ 點「載入未封裝項目」並貼上「複製資料夾路徑」。"
            action_color = p["warning"]
        elif not ver_ok:
            next_step = 1
            self.lbl_conn.setText(f"● 偵測到舊版擴充 (v{ext_ver or '未知'})，需要更新至 v{EXPECTED_EXT_VERSION}")
            self.lbl_conn.setStyleSheet(f"color: {p['warning']};")
            action_hint = "👉 下一步：開啟 chrome://extensions → 在 LiaoTian Voice 按「重新載入 (↻)」，再回千問分頁按 F5。"
            action_color = p["warning"]
        elif not tab_open:
            next_step = 2
            self.lbl_conn.setText("● 擴充已就緒！尚未開啟通義千問分頁")
            self.lbl_conn.setStyleSheet(f"color: {p['accent']};")
            action_hint = "👉 下一步：點擊「開啟千問」按鈕，程式會在背景開啟 chat.qwen.ai。"
            action_color = p["accent"]
        elif not content_ready:
            next_step = 3
            self.lbl_conn.setText("● 已偵測到千問分頁，但腳本尚未掛載")
            self.lbl_conn.setStyleSheet(f"color: {p['warning']};")
            action_hint = "👉 下一步：切到 Chrome 的通義千問分頁，按一次 F5 重新整理即可！"
            action_color = p["warning"]
        elif logged_in is False:
            next_step = 4
            self.lbl_conn.setText("● 通義千問尚未登入帳號")
            self.lbl_conn.setStyleSheet(f"color: {p['warning']};")
            action_hint = "👉 下一步：請在 Chrome 的 chat.qwen.ai 完成登入（登入後輸入框才會顯示麥克風按鈕）。"
            action_color = p["warning"]
        elif last_err:
            next_step = 5
            self.lbl_conn.setText(f"● 通義千問啟動異常：{last_err}")
            self.lbl_conn.setStyleSheet(f"color: {p['error']};")
            action_hint = "👉 建議：確認千問頁面沒有殘留文字或彈窗，或按一次 F5 重新整理。"
            action_color = p["error"]
        else:
            next_step = 5
            rec_tag = " · 錄音中" if rec_ui else ""
            self.lbl_conn.setText(f"● 所有檢查皆通過 · 通義千問已就緒（v{ext_ver}{rec_tag}）")
            self.lbl_conn.setStyleSheet(f"color: {p['success']};")
            action_hint = f"✅ 可以直接使用！按下 {self.config.get('hotkey', 'CapsLock')} 開始說話，再按一次智慧收尾並貼上。"
            action_color = p["success"]

        steps = [
            (ext_alive, "安裝 Chrome 擴充功能（載入未封裝項目）"),
            (ver_ok, f"擴充版本為最新（v{EXPECTED_EXT_VERSION}，舊版需在擴充頁按 ↻ 更新）"),
            (tab_open, "開啟通義千問分頁（chat.qwen.ai）"),
            (content_ready, "千問頁面腳本已掛載（若未掛載請按 F5 重新整理）"),
            (login_ok, "已登入通義千問帳號（顯示語音輸入麥克風鍵）"),
        ]
        for i, (done, text) in enumerate(steps):
            lbl = self.step_labels[i]
            if done:
                lbl.setText(f"✅  {i + 1}. {text}")
                lbl.setStyleSheet(f"color: {p['success']};")
            elif i == next_step:
                lbl.setText(f"👉  {i + 1}. {text}（目前需要這一步）")
                lbl.setStyleSheet(f"color: {p['warning']}; font-weight: 600;")
            else:
                lbl.setText(f"○   {i + 1}. {text}")
                lbl.setStyleSheet(f"color: {p['text_muted']};")

        self.lbl_guide_action.setText(action_hint)
        self.lbl_guide_action.setStyleSheet(f"color: {action_color};")

        # 只有未完成步驟 1 或 2 時自動顯示教學提示，全部就緒後保持清爽（也可手動點按鈕展開）
        if not self._force_show_guide:
            self.manual_guide.setVisible(not ext_alive or (ext_alive and not ver_ok))

        tgt = target_title.strip() if target_title else "尚未鎖定（點擊目標對話框後自動記住）"
        self.lbl_target.setText(f"目標貼上對話框：{tgt}")

    def set_auto_send_checked(self, _checked: bool) -> None:
        return

    def refresh_history(self) -> None:
        return

    def show_toast(self, title: str, content: str, level: str = "success") -> None:
        fn = InfoBar.success
        if level == "warning":
            fn = InfoBar.warning
        elif level == "error":
            fn = InfoBar.error
        elif level == "info":
            fn = InfoBar.info
        fn(
            title=title,
            content=content,
            orient=Qt.Orientation.Horizontal,
            isClosable=True,
            position=InfoBarPosition.TOP,
            duration=2800,
            parent=self,
        )
