"""浮動即時字幕預覽條 (免搶焦點、滑鼠穿透、主題自適應、智慧貼邊防裁切)。"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetrics, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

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
