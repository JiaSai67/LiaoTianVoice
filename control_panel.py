"""LiaoTian Voice v1.5.0 極簡控制中心 GUI — 專注通義千問 (chat.qwen.ai) + 即時字幕預覽 + 智慧自動收尾。"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QPlainTextEdit,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    CardWidget,
    ComboBox,
    InfoBar,
    InfoBarPosition,
    LineEdit,
    PrimaryPushButton,
    PushButton,
    StrongBodyLabel,
    SwitchButton,
    TitleLabel,
)

import theme_utils
from config_manager import ConfigManager
from hotkey_manager import format_hotkey_token

EXPECTED_EXT_VERSION = "1.4.2"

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
    lab_settings_changed = Signal()
    add_dict_rule_requested = Signal(str, str)
    remove_dict_rule_requested = Signal(str)
    clear_candidates_requested = Signal()
    settings_changed = Signal()
    hotkey_recording_changed = Signal(bool)

    def __init__(self, version: str, config: ConfigManager, extension_dir: str) -> None:
        super().__init__()
        self.version = version
        self.config = config
        self.extension_dir = extension_dir

        self.setWindowTitle(f"LiaoTian Voice v{version} — 通義千問語音橋接")
        self.resize(590, 505)
        self.setMinimumSize(540, 460)
        self.setFont(theme_utils.make_font(10))
        self._manual_wizard = False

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

        # 標題列（浮球開關僅在主設定頁顯示，教學頁保持純粹）
        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title_box.addWidget(TitleLabel(f"LiaoTian Voice  v{self.version}"))
        self.lbl_subtitle = CaptionLabel("正在檢測 Chrome 擴充環境…")
        title_box.addWidget(self.lbl_subtitle)
        header.addLayout(title_box, 1)

        self.pill_switch = SwitchButton("浮球")
        self.pill_switch.setOnText("浮球顯示")
        self.pill_switch.setOffText("浮球隱藏")
        self.pill_switch.setChecked(True)
        self.pill_switch.checkedChanged.connect(self.toggle_pill_requested.emit)
        self.pill_switch.setVisible(False)
        header.addWidget(self.pill_switch)
        layout.addLayout(header)

        # 雙頁切換：0 = 擴充環境建置教學（隱藏快捷鍵與開啟千問），1 = 主功能與設定頁
        self.stack = QStackedWidget(self)
        layout.addWidget(self.stack, 1)

        # ── Page 0：純粹的環境建置教學精靈 ───────────────────────────
        wizard_page = QWidget(self)
        wl = QVBoxLayout(wizard_page)
        wl.setContentsMargins(0, 0, 0, 0)
        wl.setSpacing(12)

        wiz_card = CardWidget(wizard_page)
        wc = QVBoxLayout(wiz_card)
        wc.setContentsMargins(20, 18, 20, 18)
        wc.setSpacing(10)

        self.lbl_wiz_title = StrongBodyLabel("步驟引導：先完成 Chrome 擴充環境建置")
        self.lbl_wiz_title.setFont(theme_utils.make_font(11, bold=True))
        self.lbl_wiz_badge = BodyLabel("● 尚未偵測到 Chrome 擴充功能")
        self.lbl_wiz_badge.setFont(theme_utils.make_font(10, bold=True))
        wc.addWidget(self.lbl_wiz_title)
        wc.addWidget(self.lbl_wiz_badge)

        self.wiz_step_labels: list[BodyLabel] = []
        for _ in range(4):
            sl = BodyLabel("")
            sl.setWordWrap(True)
            self.wiz_step_labels.append(sl)
            wc.addWidget(sl)

        wc.addSpacing(4)
        self.lbl_wiz_path = CaptionLabel(f"擴充資料夾：{self.extension_dir}")
        self.lbl_wiz_path.setWordWrap(True)
        wc.addWidget(self.lbl_wiz_path)

        wiz_btn_row = QHBoxLayout()
        wiz_btn_row.setSpacing(8)
        self.btn_copy_ext_url = PrimaryPushButton("複製擴充頁網址")
        self.btn_copy_ext_dir_wiz = PushButton("複製資料夾路徑")
        self.btn_open_ext_dir_wiz = PushButton("開啟資料夾")
        self.btn_back_main = PushButton("返回主畫面")
        self.btn_back_main.setVisible(False)
        self.btn_copy_ext_url.clicked.connect(self.copy_extensions_url_clicked.emit)
        self.btn_copy_ext_dir_wiz.clicked.connect(self.copy_extension_dir_clicked.emit)
        self.btn_open_ext_dir_wiz.clicked.connect(self.open_extension_dir_clicked.emit)
        self.btn_back_main.clicked.connect(self._close_manual_wizard)
        wiz_btn_row.addWidget(self.btn_copy_ext_url)
        wiz_btn_row.addWidget(self.btn_copy_ext_dir_wiz)
        wiz_btn_row.addWidget(self.btn_open_ext_dir_wiz)
        wiz_btn_row.addStretch(1)
        wiz_btn_row.addWidget(self.btn_back_main)
        wc.addLayout(wiz_btn_row)

        self.lbl_wiz_wait = CaptionLabel("● 正在自動偵測 Chrome 擴充狀態，完成後將自動進入設定畫面…")
        wc.addWidget(self.lbl_wiz_wait)
        wl.addWidget(wiz_card)
        wl.addStretch(1)
        self.stack.addWidget(wizard_page)

        # ── Page 1：環境就緒後的主功能與設定頁 ────────────────────────
        main_page = QWidget(self)
        ml = QVBoxLayout(main_page)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(12)

        cfg_card = CardWidget(main_page)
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

        guard_row = QHBoxLayout()
        guard_row.addWidget(BodyLabel("忽略模擬按鍵："))
        self.ignore_inj_switch = SwitchButton()
        self.ignore_inj_switch.setOnText("開")
        self.ignore_inj_switch.setOffText("關")
        self.ignore_inj_switch.setChecked(bool(self.config.get("ignore_injected_hotkeys", True)))
        self.ignore_inj_switch.checkedChanged.connect(self._on_guard_setting_changed)
        guard_row.addWidget(self.ignore_inj_switch)
        guard_row.addSpacing(18)
        guard_row.addWidget(BodyLabel("對戰防誤觸："))
        self.ignore_game_switch = SwitchButton()
        self.ignore_game_switch.setOnText("開（LoL 對戰中暫停）")
        self.ignore_game_switch.setOffText("關")
        self.ignore_game_switch.setChecked(bool(self.config.get("ignore_game_hotkeys", True)))
        self.ignore_game_switch.checkedChanged.connect(self._on_guard_setting_changed)
        guard_row.addWidget(self.ignore_game_switch)
        guard_row.addStretch(1)
        cc.addLayout(guard_row)

        smart_note = CaptionLabel(
            "已阻擋軟體／巨集注入按鍵並啟用實體修飾鍵校驗；極速智慧收尾停頓 ≥0.4s 即刻停止（140～750 ms）。"
        )
        smart_note.setWordWrap(True)
        cc.addWidget(smart_note)
        ml.addWidget(cfg_card)

        status_card = CardWidget(main_page)
        sc = QVBoxLayout(status_card)
        sc.setContentsMargins(18, 14, 18, 14)
        sc.setSpacing(8)
        sc.addWidget(StrongBodyLabel("通義千問語音狀態"))

        self.lbl_conn = BodyLabel("● 等待連線…")
        self.lbl_conn.setFont(theme_utils.make_font(10, bold=True))
        self.lbl_target = CaptionLabel("目標貼上對話框：尚未鎖定")
        sc.addWidget(self.lbl_conn)
        sc.addWidget(self.lbl_target)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.btn_open_qwen = PrimaryPushButton("開啟千問")
        self.btn_copy_ext_dir = PushButton("複製資料夾路徑")
        self.btn_open_ext_dir = PushButton("開啟資料夾")
        self.btn_open_lab = PushButton("實驗功能與除錯")
        self.btn_show_wizard = PushButton("查看安裝教學")
        self.btn_open_qwen.clicked.connect(self.open_qwen_clicked.emit)
        self.btn_copy_ext_dir.clicked.connect(self.copy_extension_dir_clicked.emit)
        self.btn_open_ext_dir.clicked.connect(self.open_extension_dir_clicked.emit)
        self.btn_open_lab.clicked.connect(self._open_lab_page)
        self.btn_show_wizard.clicked.connect(self._open_manual_wizard)
        btn_row.addWidget(self.btn_open_qwen)
        btn_row.addWidget(self.btn_copy_ext_dir)
        btn_row.addWidget(self.btn_open_ext_dir)
        btn_row.addWidget(self.btn_open_lab)
        btn_row.addStretch(1)
        btn_row.addWidget(self.btn_show_wizard)
        sc.addLayout(btn_row)

        ml.addWidget(status_card)
        ml.addStretch(1)
        self.stack.addWidget(main_page)

        # ── Page 2：實驗性功能與除錯監控面板 ─────────────────────────
        self._manual_lab = False
        lab_page = QWidget(self)
        ll = QVBoxLayout(lab_page)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(10)

        lab_top = QHBoxLayout()
        lab_top.addWidget(StrongBodyLabel("實驗性功能與除錯監控"))
        lab_top.addStretch(1)
        self.btn_lab_back = PushButton("返回主畫面")
        self.btn_lab_back.clicked.connect(self._close_lab_page)
        lab_top.addWidget(self.btn_lab_back)
        ll.addLayout(lab_top)

        # 設定區
        lab_cfg = CardWidget(lab_page)
        lc = QVBoxLayout(lab_cfg)
        lc.setContentsMargins(16, 12, 16, 12)
        lc.setSpacing(8)

        r1 = QHBoxLayout()
        r1.addWidget(BodyLabel("本地智慧標點修飾："))
        self.sw_punct = SwitchButton()
        self.sw_punct.setOnText("開（僅修重複標點與明確連接詞改逗號）")
        self.sw_punct.setOffText("關")
        self.sw_punct.setChecked(bool(self.config.get("punct_polish", False)))
        self.sw_punct.checkedChanged.connect(self._on_lab_setting_changed)
        r1.addWidget(self.sw_punct)
        r1.addStretch(1)
        lc.addLayout(r1)

        r2 = QHBoxLayout()
        r2.addWidget(BodyLabel("全自動靜默學習詞庫："))
        self.sw_learn = SwitchButton()
        self.sw_learn.setOnText("開（貼上後觀察你改過的錯字自動記憶）")
        self.sw_learn.setOffText("關")
        self.sw_learn.setChecked(bool(self.config.get("auto_learn", True)))
        self.sw_learn.checkedChanged.connect(self._on_lab_setting_changed)
        r2.addWidget(self.sw_learn)
        r2.addStretch(1)
        lc.addLayout(r2)

        r2b = QHBoxLayout()
        r2b.addWidget(BodyLabel("詞庫同音自動匹配："))
        self.sw_homo_dict = SwitchButton()
        self.sw_homo_dict.setOnText("開（3 字以上完全同音自動修正，如天福書→天賦樹）")
        self.sw_homo_dict.setOffText("關")
        self.sw_homo_dict.setChecked(bool(self.config.get("homophone_dict_match", True)))
        self.sw_homo_dict.checkedChanged.connect(self._on_lab_setting_changed)
        r2b.addWidget(self.sw_homo_dict)
        r2b.addStretch(1)
        lc.addLayout(r2b)

        r3 = QHBoxLayout()
        r3.addWidget(BodyLabel("僅學同音／近音詞："))
        self.sw_homo = SwitchButton()
        self.sw_homo.setOnText("開（防止把改寫句子誤學進詞庫）")
        self.sw_homo.setOffText("關")
        self.sw_homo.setChecked(bool(self.config.get("auto_learn_homophone_only", True)))
        self.sw_homo.checkedChanged.connect(self._on_lab_setting_changed)
        r3.addWidget(self.sw_homo)
        r3.addSpacing(14)
        r3.addWidget(BodyLabel("確認門檻："))
        self.combo_threshold = ComboBox()
        for label, val in (("1 次（立即學會）", 1), ("2 次（推薦）", 2), ("3 次（嚴謹）", 3)):
            self.combo_threshold.addItem(label, userData=val)
        cur_th = int(self.config.get("auto_learn_threshold", 2))
        self.combo_threshold.setCurrentIndex(max(0, min(2, cur_th - 1)))
        self.combo_threshold.currentIndexChanged.connect(self._on_lab_setting_changed)
        r3.addWidget(self.combo_threshold)
        r3.addStretch(1)
        lc.addLayout(r3)
        ll.addWidget(lab_cfg)

        # 個人詞庫區
        dict_card = CardWidget(lab_page)
        dc = QVBoxLayout(dict_card)
        dc.setContentsMargins(16, 12, 16, 12)
        dc.setSpacing(6)
        add_row = QHBoxLayout()
        self.in_wrong = LineEdit()
        self.in_wrong.setPlaceholderText("錯詞（例如：天賦數）")
        self.in_right = LineEdit()
        self.in_right.setPlaceholderText("正確詞（例如：天賦樹）")
        self.btn_add_rule = PrimaryPushButton("新增規則")
        self.btn_add_rule.clicked.connect(self._on_add_rule_clicked)
        self.btn_clear_cands = PushButton("清空觀察候選")
        self.btn_clear_cands.clicked.connect(self.clear_candidates_requested.emit)
        add_row.addWidget(self.in_wrong, 1)
        add_row.addWidget(BodyLabel("→"))
        add_row.addWidget(self.in_right, 1)
        add_row.addWidget(self.btn_add_rule)
        add_row.addWidget(self.btn_clear_cands)
        dc.addLayout(add_row)

        self.dict_table = QTableWidget(0, 4)
        self.dict_table.setHorizontalHeaderLabels(["錯詞", "正確詞", "來源／判斷依據", "操作"])
        self.dict_table.verticalHeader().setVisible(False)
        self.dict_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.dict_table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.dict_table.setMaximumHeight(140)
        dh = self.dict_table.horizontalHeader()
        dh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        dh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        dh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        dh.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.dict_table.setColumnWidth(3, 64)
        dc.addWidget(self.dict_table)

        self.lbl_cands = CaptionLabel("觀察中候選：目前無")
        self.lbl_cands.setWordWrap(True)
        dc.addWidget(self.lbl_cands)
        ll.addWidget(dict_card)

        # 即時除錯邏輯監控
        dbg_hdr = QHBoxLayout()
        dbg_hdr.addWidget(StrongBodyLabel("即時運作邏輯除錯紀錄"))
        dbg_hdr.addStretch(1)
        self.btn_clear_dbg = PushButton("清除紀錄")
        self.btn_clear_dbg.clicked.connect(lambda: self.dbg_box.clear())
        dbg_hdr.addWidget(self.btn_clear_dbg)
        ll.addLayout(dbg_hdr)

        self.dbg_box = QPlainTextEdit()
        self.dbg_box.setReadOnly(True)
        self.dbg_box.setMinimumHeight(145)
        self.dbg_box.setFont(theme_utils.make_font(9))
        p = theme_utils.palette()
        self.dbg_box.setStyleSheet(
            f"QPlainTextEdit {{ background-color: {p['bg_card']}; color: {p['text']}; "
            f"border: 1px solid {p['border']}; border-radius: 8px; padding: 6px; "
            f"font-family: 'Cascadia Mono', 'Consolas', 'Microsoft YaHei UI'; font-size: 12px; }}"
        )
        ll.addWidget(self.dbg_box, 1)
        self.stack.addWidget(lab_page)

        self.stack.setCurrentIndex(0)

    def _open_lab_page(self) -> None:
        self._manual_lab = True
        self._manual_wizard = False
        self.resize(740, 680)
        self.pill_switch.setVisible(True)
        self.stack.setCurrentIndex(2)

    def _close_lab_page(self) -> None:
        self._manual_lab = False
        self.resize(590, 505)
        self.stack.setCurrentIndex(1)

    def _on_lab_setting_changed(self) -> None:
        self.config.set("punct_polish", bool(self.sw_punct.isChecked()), autosave=False)
        self.config.set("auto_learn", bool(self.sw_learn.isChecked()), autosave=False)
        self.config.set("homophone_dict_match", bool(self.sw_homo_dict.isChecked()), autosave=False)
        self.config.set("auto_learn_homophone_only", bool(self.sw_homo.isChecked()), autosave=False)
        self.config.set("auto_learn_threshold", int(self.combo_threshold.currentData() or 2), autosave=True)
        self.lab_settings_changed.emit()

    def _on_add_rule_clicked(self) -> None:
        w = self.in_wrong.text().strip()
        r = self.in_right.text().strip()
        if not w or not r or w == r:
            self.show_toast("格式錯誤", "請填入不同的「錯詞」與「正確詞」。", "warning")
            return
        self.add_dict_rule_requested.emit(w, r)
        self.in_wrong.clear()
        self.in_right.clear()

    def append_debug_log(self, line: str) -> None:
        self.dbg_box.appendPlainText(line)
        doc = self.dbg_box.document()
        if doc.blockCount() > 250:
            cur = self.dbg_box.textCursor()
            cur.movePosition(cur.MoveOperation.Start)
            cur.select(cur.SelectionType.BlockUnderCursor)
            cur.removeSelectedText()
            cur.deleteChar()

    def refresh_dict_view(self, rules: dict, rule_meta: dict, candidates: dict) -> None:
        self.dict_table.setRowCount(len(rules))
        for row, wrong in enumerate(sorted(rules.keys(), key=lambda k: (rule_meta.get(k, {}).get("source") != "auto", k))):
            right = rules[wrong]
            meta = rule_meta.get(wrong) or {}
            src_txt = "自動" if meta.get("source") == "auto" else "手動"
            reason = str(meta.get("reason") or src_txt)
            self.dict_table.setItem(row, 0, QTableWidgetItem(wrong))
            self.dict_table.setItem(row, 1, QTableWidgetItem(right))
            self.dict_table.setItem(row, 2, QTableWidgetItem(f"[{src_txt}] {reason}"))
            btn_del = PushButton("刪除")
            btn_del.clicked.connect(lambda _=False, w=wrong: self.remove_dict_rule_requested.emit(w))
            self.dict_table.setCellWidget(row, 3, btn_del)

        if candidates:
            items = [
                f"{v.get('wrong')}→{v.get('right')} ({v.get('count', 0)} · {v.get('reason', '')})"
                for v in candidates.values()
            ]
            self.lbl_cands.setText("觀察中候選：" + "  ｜  ".join(items[:8]))
        else:
            self.lbl_cands.setText("觀察中候選：目前無")

    def _open_manual_wizard(self) -> None:
        self._manual_wizard = True
        self._manual_lab = False
        self.btn_back_main.setVisible(True)
        self.pill_switch.setVisible(False)
        self.stack.setCurrentIndex(0)

    def _close_manual_wizard(self) -> None:
        self._manual_wizard = False
        self.btn_back_main.setVisible(False)
        self.pill_switch.setVisible(True)
        self.stack.setCurrentIndex(1)

    def _on_hotkey_recorded(self, spec: str) -> None:
        self.btn_hotkey.set_hotkey(spec)
        self.config.set("hotkey", spec, autosave=True)
        self.settings_changed.emit()
        self.show_toast("已更新快捷鍵", f"全域快捷鍵已設為：{spec.replace('+', ' + ')}")

    def _on_guard_setting_changed(self) -> None:
        self.config.set("ignore_injected_hotkeys", bool(self.ignore_inj_switch.isChecked()), autosave=False)
        self.config.set("ignore_game_hotkeys", bool(self.ignore_game_switch.isChecked()), autosave=True)
        self.settings_changed.emit()

    def update_bridge_status(self, status: dict, target_title: str) -> None:
        p = theme_utils.palette()
        ext_alive = bool(status.get("ext_alive")) or bool(status.get("connected"))
        tab_open = bool(status.get("tab_open")) or bool(status.get("connected"))
        content_ready = bool(status.get("content_ready")) or bool(status.get("connected"))
        ext_ver = str(status.get("version") or "").strip()
        ver_ok = ext_alive and (ext_ver == EXPECTED_EXT_VERSION)
        logged_in = status.get("logged_in")
        rec_ui = bool(status.get("recording_ui", False))
        last_err = str(status.get("last_error") or "").strip()

        ext_env_ready = ext_alive and ver_ok

        # ── 更新 Page 0 教學文字（依「未安裝」或「版本過舊需更新」顯示對應步驟）──
        if not ext_alive:
            self.lbl_wiz_title.setText("環境建置教學：安裝 Chrome 擴充功能")
            self.lbl_wiz_badge.setText("● 尚未偵測到 Chrome 擴充功能（完成後將自動進入主畫面）")
            self.lbl_wiz_badge.setStyleSheet(f"color: {p['error']};")
            wiz_steps = [
                "1. 點下方「複製擴充頁網址」，貼到 Chrome 網址列前往 chrome://extensions",
                "2. 開啟右上角「開發人員模式」",
                "3. 點左上角「載入未封裝項目」，貼上「複製資料夾路徑」取得的資料夾",
                "4. 確認卡片已開啟（顯示為藍燈），本視窗就會自動進入設定頁！",
            ]
            self.lbl_wiz_wait.setText("● 正在等待 Chrome 擴充連線…（沿用你原本的預設 Chrome，不需另開瀏覽器）")
        elif not ver_ok:
            self.lbl_wiz_title.setText("環境建置教學：更新 Chrome 擴充功能")
            self.lbl_wiz_badge.setText(f"● 偵測到舊版擴充 (v{ext_ver or '未知'})，需更新至 v{EXPECTED_EXT_VERSION}")
            self.lbl_wiz_badge.setStyleSheet(f"color: {p['warning']};")
            wiz_steps = [
                "1. 點下方「複製擴充頁網址」，貼到 Chrome 網址列前往 chrome://extensions",
                "2. 找到「LiaoTian Voice — 通義千問」卡片",
                "3. 點卡片右下角的「重新載入 (↻)」圖示更新至最新版本",
                f"4. 偵測到 v{EXPECTED_EXT_VERSION} 後，本視窗會自動進入主畫面！",
            ]
            self.lbl_wiz_wait.setText("● 等待擴充版本更新完成…（若已有開啟千問分頁，更新後建議按 F5）")
        else:
            self.lbl_wiz_title.setText("Chrome 擴充功能安裝教學（參考）")
            self.lbl_wiz_badge.setText(f"● 擴充環境已就緒（v{ext_ver}）")
            self.lbl_wiz_badge.setStyleSheet(f"color: {p['success']};")
            wiz_steps = [
                "1. 擴充頁網址：chrome://extensions（右上角需開啟「開發人員模式」）",
                "2. 載入未封裝項目：指向本專案的 chrome_extension 資料夾",
                "3. 日後若擴充版本有更新，在擴充卡片按「重新載入 (↻)」即可",
                "4. 回到 chat.qwen.ai 按 F5 重新整理即可恢復連線",
            ]
            self.lbl_wiz_wait.setText("✅ 環境已就緒，可點右側「返回主畫面」。")

        for lbl, txt in zip(self.wiz_step_labels, wiz_steps):
            lbl.setText(txt)

        # ── 嚴格隔離：擴充環境未完善（或使用者手動開啟教學）時只顯示教學頁，隱藏快捷鍵與開啟千問 ──
        show_wizard = (not ext_env_ready) or self._manual_wizard
        if show_wizard:
            self.stack.setCurrentIndex(0)
            self.pill_switch.setVisible(False)
            self.btn_back_main.setVisible(ext_env_ready and self._manual_wizard)
            self.lbl_subtitle.setText("環境建置引導 · 請先完成 Chrome 擴充設定")
        elif self._manual_lab:
            self.stack.setCurrentIndex(2)
            self.pill_switch.setVisible(True)
            self.lbl_subtitle.setText("實驗性功能 · 標點修飾與靜默學習除錯監控")
        else:
            self.stack.setCurrentIndex(1)
            self.pill_switch.setVisible(True)
            self.lbl_subtitle.setText("通義千問 (chat.qwen.ai) · 即時字幕預覽 · 智慧收尾防吞字")

        # ── 更新 Page 1 通義千問狀態 ──
        if not tab_open:
            self.lbl_conn.setText("● 擴充已就緒，請點「開啟千問」啟動 chat.qwen.ai")
            self.lbl_conn.setStyleSheet(f"color: {p['accent']};")
        elif not content_ready:
            self.lbl_conn.setText("● 已偵測到千問分頁，請在該分頁按 F5 重新整理")
            self.lbl_conn.setStyleSheet(f"color: {p['warning']};")
        elif logged_in is False:
            self.lbl_conn.setText("● 請先在 Chrome 的通義千問頁面登入帳號")
            self.lbl_conn.setStyleSheet(f"color: {p['warning']};")
        elif last_err:
            self.lbl_conn.setText(f"● 通義千問異常：{last_err}")
            self.lbl_conn.setStyleSheet(f"color: {p['error']};")
        elif logged_in is True:
            rec_tag = " · 錄音中" if rec_ui else ""
            self.lbl_conn.setText(f"● 通義千問已就緒（v{ext_ver}{rec_tag}）")
            self.lbl_conn.setStyleSheet(f"color: {p['success']};")
        else:
            self.lbl_conn.setText(f"● 已連線通義千問（v{ext_ver}）")
            self.lbl_conn.setStyleSheet(f"color: {p['accent']};")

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
