"""浮動即時字幕預覽條 (免搶焦點、滑鼠穿透、主題自適應、智慧貼邊防裁切)。"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QGuiApplication, QKeyEvent, QPainter, QPen
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

import theme_utils
import win32_bridge


class LivePreviewBanner(QWidget):
    """方案 A：於浮球上方顯示即時語音辨識文字（繁中預覽），不碰觸目標對話框與剪貼簿。"""

    PAD = 10
    MIN_W = 190
    MAX_W = 460
    MAX_DISPLAY_CHARS = 120

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self._enabled: bool = True
        self._text: str = ""
        self._stage: str = "listening"  # "listening" | "finishing"
        self._anchor_rect: QRect = QRect()
        self._prefer_below: bool = True
        self._align_left: bool = True
        self._anchor_label: str = "即時預覽"
        self._card_w: int = self.MIN_W
        self._card_h: int = 44

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        try:
            win32_bridge.apply_no_activate(int(self.winId()))
            win32_bridge.apply_click_through(int(self.winId()))
        except Exception:
            pass

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        if not self._enabled:
            self.hide()

    def show_preview(
        self,
        anchor_rect: QRect,
        text: str = "",
        stage: str = "listening",
        prefer_below: bool | None = None,
        anchor_label: str | None = None,
        align_left: bool | None = None,
    ) -> None:
        if not self._enabled:
            return
        self._anchor_rect = QRect(anchor_rect)
        self._stage = stage
        if prefer_below is not None:
            self._prefer_below = bool(prefer_below)
        if align_left is not None:
            self._align_left = bool(align_left)
        if anchor_label is not None:
            self._anchor_label = anchor_label
        self._set_display_text(text)
        self._relayout_and_position()
        if not self.isVisible():
            self.show()
        self.update()

    def update_text(self, text: str, stage: str | None = None) -> None:
        if not self._enabled:
            return
        if stage is not None:
            self._stage = stage
        self._set_display_text(text)
        self._relayout_and_position()
        if not self.isVisible() and not self._anchor_rect.isNull():
            self.show()
        self.update()

    def update_anchor(self, anchor_rect: QRect) -> None:
        self._anchor_rect = QRect(anchor_rect)
        if self.isVisible():
            self._relayout_and_position()

    def clear_and_hide(self) -> None:
        self._text = ""
        self.hide()

    def _set_display_text(self, text: str) -> None:
        t = (text or "").replace("\r", " ").replace("\n", " ").strip()
        if len(t) > self.MAX_DISPLAY_CHARS:
            t = "…" + t[-(self.MAX_DISPLAY_CHARS - 1) :]
        self._text = t

    def _display_string(self) -> str:
        if self._text:
            return self._text
        return "正在聆聽中…" if self._stage == "listening" else "智慧收尾辨識中…"

    def _tag_text(self) -> str:
        if self._stage == "finishing":
            return "智慧收尾中 · 辨識完自動覆蓋貼上"
        return f"即時預覽 · {self._anchor_label}" if self._anchor_label else "即時預覽 · 通義千問"

    def _relayout_and_position(self) -> None:
        body_text = self._display_string()
        tag_text = self._tag_text()
        fm = QFontMetrics(theme_utils.make_font(10))
        fm_tag = QFontMetrics(theme_utils.make_font(8, bold=True))
        inner_max_w = self.MAX_W - 28
        single_w = max(fm.horizontalAdvance(body_text) + 32, fm_tag.horizontalAdvance(tag_text) + 40)
        card_w = max(self.MIN_W, min(self.MAX_W, single_w))
        text_rect = fm.boundingRect(
            0, 0, min(inner_max_w, card_w - 28), 300,
            Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignLeft,
            body_text,
        )
        # 標題列 18px + 間距 4px + 內文 + 上下內距 18px
        card_h = max(52, min(148, 40 + text_rect.height()))
        self._card_w = int(card_w)
        self._card_h = int(card_h)
        total_w = self._card_w + self.PAD * 2
        total_h = self._card_h + self.PAD * 2
        self.resize(total_w, total_h)

        if self._anchor_rect.isNull():
            return

        # 游標（Caret）預設顯示在正下方不擋打字列；輸入框預設貼齊左側正上方；滑鼠預設置中正上方；邊緣自動翻面與夾限
        if self._align_left:
            target_x = self._anchor_rect.left() - self.PAD
        else:
            target_x = self._anchor_rect.center().x() - total_w // 2
        if self._prefer_below:
            target_y = self._anchor_rect.bottom() + 4
        else:
            target_y = self._anchor_rect.top() - total_h + 2

        screen = QGuiApplication.screenAt(self._anchor_rect.center()) or QGuiApplication.primaryScreen()
        if screen:
            geo = screen.availableGeometry()
            if self._prefer_below and target_y + total_h > geo.bottom() - 4:
                target_y = self._anchor_rect.top() - total_h - 2
            elif not self._prefer_below and target_y < geo.top() + 4:
                target_y = self._anchor_rect.bottom() + 4
            target_x = max(geo.left() + 8, min(geo.right() - total_w - 8, target_x))
            target_y = max(geo.top() + 4, min(geo.bottom() - total_h - 4, target_y))

        self.move(target_x, target_y)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        p = theme_utils.palette()
        card_rect = QRectF(self.PAD, self.PAD, self._card_w, self._card_h)
        radius = 12.0

        # 柔和陰影
        for i, alpha in ((3, 18), (2, 26), (1, 36)):
            shadow = card_rect.adjusted(-i, -i + 1.5, i, i + 2.5)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, alpha))
            painter.drawRoundedRect(shadow, radius + i, radius + i)

        is_finishing = self._stage == "finishing"
        border_color = QColor(p["pill_processing_border"] if is_finishing else p["pill_listening_border"])
        bg_color = QColor(p["pill_processing"] if is_finishing else p["pill_bg"])
        bg_color.setAlpha(242)

        painter.setPen(QPen(border_color, 1.4))
        painter.setBrush(bg_color)
        painter.drawRoundedRect(card_rect, radius, radius)

        # 上方標籤列：小圓點 + 即時預覽 / 智慧收尾中
        dot_c = QColor(p["accent"] if is_finishing else p["wave"])
        dot_cx = card_rect.left() + 14.0
        dot_cy = card_rect.top() + 14.5
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(dot_c)
        painter.drawEllipse(QRectF(dot_cx - 3.0, dot_cy - 3.0, 6.0, 6.0))

        painter.setFont(theme_utils.make_font(8, bold=True))
        painter.setPen(QColor(p["text_muted"]))
        tag = self._tag_text()
        painter.drawText(
            QRectF(card_rect.left() + 23.0, card_rect.top() + 6.0, card_rect.width() - 32.0, 16.0),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            tag,
        )

        # 內文預覽（自動簡轉繁）
        painter.setFont(theme_utils.make_font(10, bold=False))
        painter.setPen(QColor(p["text"] if self._text else p["text_muted"]))
        text_rect = QRectF(
            card_rect.left() + 13.0,
            card_rect.top() + 25.0,
            card_rect.width() - 26.0,
            card_rect.height() - 32.0,
        )
        painter.drawText(
            text_rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
            self._display_string(),
        )
        painter.end()


class _SubmitTextEdit(QPlainTextEdit):
    """Enter 直接送出貼上；Shift+Enter 換行；Esc 取消。"""

    submit_requested = Signal()
    cancel_requested = Signal()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        key = event.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                super().keyPressEvent(event)
                return
            event.accept()
            self.submit_requested.emit()
            return
        if key == Qt.Key.Key_Escape:
            event.accept()
            self.cancel_requested.emit()
            return
        super().keyPressEvent(event)


class PreviewEditorPopup(QWidget):
    """與 LivePreviewBanner 外觀完全一致的無縫可編輯框：
    - 取消額外內框與底部按鈕列，切換時框體零跳動！
    - Enter 立即學習並貼上；Shift+Enter 換行；Esc（或右上角 ×）放棄。
    - 編輯中若使用者直接按快捷鍵開新一輪錄音，由主程式呼叫 current_text() 先自動送出貼上。
    """

    submitted = Signal(str)
    cancelled = Signal()

    PAD = 10
    MIN_W = 240
    MAX_W = 460

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._original_text = ""
        self._card_w = self.MIN_W
        self._card_h = 56
        self._anchor_rect = QRect()
        self._exact_pos: QPoint | None = None
        self._min_card_w_override: int = 0
        self._prefer_below = True
        self._align_left = True

        # 與 LivePreviewBanner 相同的內部留白座標：
        # 標題列位於 (card.left+23, card.top+6, h=16)；內文位於 (card.left+13, card.top+25)
        self._lbl_tag = QLabel("編輯 · Enter 貼上 · Esc 取消", self)
        self._lbl_tag.setFont(theme_utils.make_font(8, bold=True))

        self._btn_ok = QPushButton("✓", self)
        self._btn_ok.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_ok.setToolTip("確認貼上並學習 (Enter)")
        self._btn_ok.clicked.connect(self._on_submit)

        self._btn_cancel = QPushButton("×", self)
        self._btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_cancel.setToolTip("取消不貼上 (Esc)")
        self._btn_cancel.clicked.connect(self._on_cancel)

        self._editor = _SubmitTextEdit(self)
        self._editor.setFont(theme_utils.make_font(10))
        self._editor.setFrameShape(QPlainTextEdit.Shape.NoFrame)
        self._editor.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._editor.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._editor.document().setDocumentMargin(0)
        self._editor.submit_requested.connect(self._on_submit)
        self._editor.cancel_requested.connect(self._on_cancel)
        self._editor.textChanged.connect(self._resize_to_content)

        self._apply_theme()

    def current_text(self) -> str:
        return self._editor.toPlainText().strip()

    def _apply_theme(self) -> None:
        p = theme_utils.palette()
        self._lbl_tag.setStyleSheet(f"color: {p['text_muted']}; background: transparent;")
        self._editor.setStyleSheet(
            f"QPlainTextEdit {{ background: transparent; color: {p['text']}; border: none; padding: 0px; }}"
        )
        self._btn_ok.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {p['success']}; border: none; "
            f"font-weight: 700; font-size: 12px; padding: 0px; }}"
            f"QPushButton:hover {{ color: {p['text']}; }}"
        )
        self._btn_cancel.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {p['text_muted']}; border: none; "
            f"font-weight: 700; font-size: 13px; padding: 0px; }}"
            f"QPushButton:hover {{ color: {p['error']}; }}"
        )

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p = theme_utils.palette()
        card_rect = QRectF(self.PAD, self.PAD, self._card_w, self._card_h)
        radius = 12.0

        # 與 LivePreviewBanner 完全一致的陰影與卡片外框
        for i, alpha in ((3, 18), (2, 26), (1, 36)):
            shadow = card_rect.adjusted(-i, -i + 1.5, i, i + 2.5)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, alpha))
            painter.drawRoundedRect(shadow, radius + i, radius + i)

        bg_color = QColor(p["pill_bg"])
        bg_color.setAlpha(245)
        painter.setPen(QPen(QColor(p["pill_processing_border"]), 1.4))
        painter.setBrush(bg_color)
        painter.drawRoundedRect(card_rect, radius, radius)

        # 左上角小圓點（與 LivePreviewBanner 同座標）
        dot_cx = card_rect.left() + 14.0
        dot_cy = card_rect.top() + 14.5
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(p["accent"]))
        painter.drawEllipse(QRectF(dot_cx - 3.0, dot_cy - 3.0, 6.0, 6.0))
        painter.end()

    def _layout_children(self) -> None:
        text = self._editor.toPlainText() or " "
        fm = QFontMetrics(theme_utils.make_font(10))
        fm_tag = QFontMetrics(theme_utils.make_font(8, bold=True))
        inner_max_w = self.MAX_W - 28
        single_w = max(
            fm.horizontalAdvance(text) + 36,
            fm_tag.horizontalAdvance(self._lbl_tag.text()) + 76,
            self._min_card_w_override,
        )
        card_w = int(max(self.MIN_W, min(self.MAX_W, single_w)))
        text_rect = fm.boundingRect(
            0, 0, min(inner_max_w, card_w - 26), 400,
            Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignLeft,
            text,
        )
        card_h = int(max(52, min(156, 40 + text_rect.height())))
        self._card_w = card_w
        self._card_h = card_h
        total_w = card_w + self.PAD * 2
        total_h = card_h + self.PAD * 2
        self.resize(total_w, total_h)

        cx = self.PAD
        cy = self.PAD
        self._lbl_tag.setGeometry(cx + 23, cy + 6, card_w - 68, 16)
        self._btn_ok.setGeometry(cx + card_w - 40, cy + 5, 16, 18)
        self._btn_cancel.setGeometry(cx + card_w - 22, cy + 4, 16, 18)
        self._editor.setGeometry(cx + 13, cy + 25, card_w - 26, card_h - 32)

        if self._exact_pos is not None:
            x, y = self._exact_pos.x(), self._exact_pos.y()
            screen = QGuiApplication.screenAt(QPoint(x + 20, y + 20)) or QGuiApplication.primaryScreen()
            if screen:
                geo = screen.availableGeometry()
                x = max(geo.left() + 8, min(geo.right() - total_w - 8, x))
                y = max(geo.top() + 4, min(geo.bottom() - total_h - 4, y))
            self.move(x, y)
            return

        if not self._anchor_rect.isNull():
            if self._align_left:
                x = self._anchor_rect.left() - self.PAD
            else:
                x = self._anchor_rect.center().x() - total_w // 2
            y = (self._anchor_rect.bottom() + 4) if self._prefer_below else (self._anchor_rect.top() - total_h + 2)
            screen = QGuiApplication.screenAt(self._anchor_rect.center()) or QGuiApplication.primaryScreen()
            if screen:
                geo = screen.availableGeometry()
                if self._prefer_below and y + total_h > geo.bottom() - 4:
                    y = self._anchor_rect.top() - total_h - 2
                elif not self._prefer_below and y < geo.top() + 4:
                    y = self._anchor_rect.bottom() + 4
                x = max(geo.left() + 8, min(geo.right() - total_w - 8, x))
                y = max(geo.top() + 4, min(geo.bottom() - total_h - 4, y))
            self.move(x, y)

    def _resize_to_content(self) -> None:
        if self.isVisible():
            self._layout_children()
            self.update()

    def open_for_edit(
        self,
        text: str,
        anchor_rect: QRect,
        target_title: str = "",
        prefer_below: bool = True,
        align_left: bool = True,
        exact_pos: QPoint | None = None,
        min_card_w: int = 0,
    ) -> None:
        self._apply_theme()
        self._original_text = text
        self._anchor_rect = QRect(anchor_rect)
        self._exact_pos = QPoint(exact_pos) if exact_pos is not None else None
        self._min_card_w_override = int(min_card_w or 0)
        self._prefer_below = bool(prefer_below)
        self._align_left = bool(align_left)
        self._editor.blockSignals(True)
        self._editor.setPlainText(text)
        self._editor.blockSignals(False)
        cur = self._editor.textCursor()
        cur.movePosition(cur.MoveOperation.End)
        self._editor.setTextCursor(cur)

        self._layout_children()
        self.show()
        self.raise_()
        self._force_focus_editor()
        # 補一次 30ms 後焦點確認，防止 Windows Foreground Lock 或 Electron 搶回鍵盤焦點
        QTimer.singleShot(30, self._force_focus_editor)
        self.update()

    def _force_focus_editor(self) -> None:
        if not self.isVisible():
            return
        try:
            win32_bridge.focus_window(int(self.winId()))
        except Exception:
            pass
        self.raise_()
        self.activateWindow()
        self._editor.setFocus(Qt.FocusReason.ActiveWindowFocusReason)

    def _on_submit(self) -> None:
        edited = self._editor.toPlainText().strip()
        self.hide()
        self.submitted.emit(edited)

    def _on_cancel(self) -> None:
        self.hide()
        self.cancelled.emit()
