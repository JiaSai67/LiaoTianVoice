"""Typeless 風格常駐置頂浮動語音按鈕 (免搶焦點、動態聲波、主題自適應)。"""

from __future__ import annotations

import math

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QCursor,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import QMenu, QWidget

import theme_utils
import win32_bridge


class FloatingPill(QWidget):
    """常駐螢幕上的膠囊型語音按鈕，點擊不搶走目標輸入框焦點。"""

    clicked = Signal()
    open_panel_requested = Signal()
    send_prompt_requested = Signal()
    grab_latest_requested = Signal()
    cancel_voice_requested = Signal()
    paste_clipboard_requested = Signal()
    toggle_auto_send_requested = Signal()
    open_doubao_requested = Signal()
    quit_requested = Signal()
    position_changed = Signal(int, int)

    STATE_IDLE = "idle"
    STATE_LISTENING = "listening"
    STATE_PROCESSING = "processing"
    STATE_DONE = "done"
    STATE_ERROR = "error"

    PAD = 12  # 陰影與光暈留白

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
        self.setMouseTracking(True)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))

        self._state: str = self.STATE_IDLE
        self._label: str = ""
        self._connected: bool = False
        self._logged_in: bool | None = None
        self._error_msg: str = ""
        self._platform_name: str = ""
        self._auto_send: bool = False
        self._hotkey_label: str = "F8"
        self._hovered: bool = False
        self._dragging: bool = False
        self._press_pos: QPoint = QPoint()
        self._window_start: QPoint = QPoint()
        self._drag_moved: bool = False

        # 動畫參數
        self._cur_w: float = 96.0
        self._target_w: float = 96.0
        self._pill_h: float = 42.0
        self._phase: float = 0.0
        self._spin_angle: float = 0.0

        self._resize_canvas(self._cur_w)

        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(16)
        self._anim_timer.timeout.connect(self._tick_animation)
        self._anim_timer.start()

        self._revert_timer = QTimer(self)
        self._revert_timer.setSingleShot(True)
        self._revert_timer.timeout.connect(lambda: self.set_state(self.STATE_IDLE, ""))

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        try:
            win32_bridge.apply_no_activate(int(self.winId()))
        except Exception:
            pass

    def _resize_canvas(self, pill_w: float) -> None:
        total_w = int(round(pill_w + self.PAD * 2))
        total_h = int(round(self._pill_h + self.PAD * 2))
        if self.width() != total_w or self.height() != total_h:
            # 保持中心水平點穩定
            old_center_x = self.x() + self.width() // 2
            self.resize(total_w, total_h)
            if self.isVisible():
                self.move(old_center_x - total_w // 2, self.y())

    def set_connection_status(
        self,
        connected: bool,
        logged_in: bool | None,
        error_msg: str = "",
        platform_name: str = "",
    ) -> None:
        self._connected = bool(connected)
        self._logged_in = logged_in
        self._error_msg = (error_msg or "").strip()
        self._platform_name = (platform_name or "").strip()

        kind, _label = self._idle_issue()
        if kind == "not_logged_in":
            self.setToolTip(f"{self._platform_name or '目前平台'}尚未登入，請先在 Chrome 完成登入")
        elif kind == "error":
            self.setToolTip(f"{self._platform_name or '目前平台'}啟動異常：{self._error_msg}")
        elif kind == "disconnected":
            self.setToolTip(f"{self._platform_name or '目前平台'}尚未連線，請開啟網頁並確認擴充已啟用")
        else:
            name = self._platform_name or "語音平台"
            self.setToolTip(f"{name}已就緒（{self._hotkey_label}）")

        if self._state == self.STATE_IDLE:
            self._target_w = self._idle_width()
        self.update()

    def _idle_issue(self) -> tuple[str, str]:
        """回傳待機時的異常狀態：(類型, 簡短標籤)。"""
        prefix = self._platform_name or ""
        if not self._connected:
            return "disconnected", f"{prefix}未連線" if prefix else "未連線"
        if self._logged_in is False:
            return "not_logged_in", f"{prefix}未登入" if prefix else "未登入"
        if self._error_msg:
            return "error", f"{prefix}異常" if prefix else "啟動異常"
        return "none", ""

    def _idle_width(self) -> float:
        kind, issue_label = self._idle_issue()
        if kind != "none" and not self._hovered:
            return max(124.0, min(208.0, 68.0 + len(issue_label) * 11.5))
        if kind != "none" and self._hovered:
            return max(118.0, min(198.0, 68.0 + len("重試 / 異常") * 8.5))
        text = self._hotkey_label if not self._hovered else "說話"
        return max(92.0, min(176.0, 62.0 + len(text) * 7.2))

    def set_hotkey_label(self, hotkey: str) -> None:
        self._hotkey_label = hotkey
        if self._state == self.STATE_IDLE:
            self._target_w = self._idle_width()
        self.update()

    def set_auto_send(self, auto_send: bool) -> None:
        self._auto_send = auto_send

    def set_state(self, state: str, label: str = "", auto_revert_ms: int = 0) -> None:
        self._revert_timer.stop()
        self._state = state
        self._label = label

        if state == self.STATE_IDLE:
            self._target_w = self._idle_width()
        elif state == self.STATE_LISTENING:
            self._target_w = 198.0
        elif state == self.STATE_PROCESSING:
            self._target_w = 192.0
        elif state == self.STATE_DONE:
            self._target_w = 178.0
        elif state == self.STATE_ERROR:
            self._target_w = 224.0
        else:
            self._target_w = 104.0

        if label and state != self.STATE_IDLE:
            extra = max(0, len(label) - 6) * 11.5
            self._target_w = min(290.0, self._target_w + extra)

        if auto_revert_ms > 0:
            self._revert_timer.start(auto_revert_ms)
        self.update()

    def _tick_animation(self) -> None:
        changed = False
        diff = self._target_w - self._cur_w
        if abs(diff) > 0.4:
            self._cur_w += diff * 0.22
            self._resize_canvas(self._cur_w)
            changed = True
        elif self._cur_w != self._target_w:
            self._cur_w = self._target_w
            self._resize_canvas(self._cur_w)
            changed = True

        if self._state in (self.STATE_LISTENING, self.STATE_PROCESSING):
            self._phase += 0.16
            self._spin_angle = (self._spin_angle + 6.5) % 360.0
            changed = True

        if changed:
            self.update()

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hovered = True
        if self._state == self.STATE_IDLE:
            self._target_w = self._idle_width()
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hovered = False
        if self._state == self.STATE_IDLE:
            self._target_w = self._idle_width()
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._drag_moved = False
            self._press_pos = event.globalPosition().toPoint()
            self._window_start = self.pos()
            event.accept()
            return
        if event.button() == Qt.MouseButton.RightButton:
            self._show_context_menu(event.globalPosition().toPoint())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._dragging:
            delta = event.globalPosition().toPoint() - self._press_pos
            if delta.manhattanLength() > 5:
                self._drag_moved = True
                self.move(self._window_start + delta)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            if self._drag_moved:
                self.position_changed.emit(self.x(), self.y())
            else:
                self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _show_context_menu(self, global_pos: QPoint) -> None:
        p = theme_utils.palette()
        menu = QMenu(self)
        menu.setFont(theme_utils.make_font(9))
        menu.setStyleSheet(
            f"QMenu {{ background-color: {p['bg_card']}; color: {p['text']}; "
            f"border: 1px solid {p['border']}; border-radius: 8px; padding: 6px; }}"
            f"QMenu::item {{ padding: 6px 14px; border-radius: 5px; }}"
            f"QMenu::item:selected {{ background-color: {p['accent_soft']}; }}"
            f"QMenu::separator {{ height: 1px; background: {p['border']}; margin: 4px 8px; }}"
        )

        act_toggle = menu.addAction(f"開始 / 結束語音 ({self._hotkey_label})")
        act_cancel = menu.addAction("取消目前錄音 (×)")
        act_grab = menu.addAction("擷取最新一句並貼上")
        act_clip = menu.addAction("剪貼簿判別簡繁並貼上")
        menu.addSeparator()

        auto_send_text = "貼上後自動按 Enter：開" if self._auto_send else "貼上後自動按 Enter：關"
        act_auto_send = menu.addAction(auto_send_text)
        act_qwen = menu.addAction("在 Chrome 開啟通義千問")
        act_panel = menu.addAction("開啟控制中心…")
        menu.addSeparator()
        act_quit = menu.addAction("結束 LiaoTian Voice")

        chosen = menu.exec(global_pos)
        if chosen == act_toggle:
            self.clicked.emit()
        elif chosen == act_cancel:
            self.cancel_voice_requested.emit()
        elif chosen == act_grab:
            self.grab_latest_requested.emit()
        elif chosen == act_clip:
            self.paste_clipboard_requested.emit()
        elif chosen == act_auto_send:
            self.toggle_auto_send_requested.emit()
        elif chosen == act_qwen:
            self.open_doubao_requested.emit()
        elif chosen == act_panel:
            self.open_panel_requested.emit()
        elif chosen == act_quit:
            self.quit_requested.emit()

    # ── 自繪向量元件 ────────────────────────────────────────────

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        p = theme_utils.palette()
        pill_rect = QRectF(self.PAD, self.PAD, self._cur_w, self._pill_h)
        radius = self._pill_h / 2.0

        # 柔和陰影層
        for i, alpha in ((3, 18), (2, 26), (1, 36)):
            shadow_rect = pill_rect.adjusted(-i, -i + 1.5, i, i + 2.5)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, alpha))
            painter.drawRoundedRect(shadow_rect, radius + i, radius + i)

        # 依狀態決定底色與邊框
        idle_kind, idle_issue_label = self._idle_issue()
        if self._state == self.STATE_LISTENING:
            bg = QColor(p["pill_listening"])
            border = QColor(p["pill_listening_border"])
            border_w = 1.6
        elif self._state == self.STATE_PROCESSING:
            bg = QColor(p["pill_processing"])
            border = QColor(p["pill_processing_border"])
            border_w = 1.6
        elif self._state == self.STATE_DONE:
            bg = QColor(p["pill_done"])
            border = QColor(p["pill_done_border"])
            border_w = 1.5
        elif self._state == self.STATE_ERROR:
            bg = QColor(p["pill_listening"])
            border = QColor(p["error"])
            border_w = 1.6
        elif idle_kind == "not_logged_in":
            bg = QColor(p["pill_hover"] if self._hovered else p["pill_bg"])
            border = QColor(p["warning"])
            border_w = 1.6
        elif idle_kind in ("error", "disconnected"):
            bg = QColor(p["pill_listening"])
            border = QColor(p["error"])
            border_w = 1.6
        else:
            bg = QColor(p["pill_hover"] if self._hovered else p["pill_bg"])
            border = QColor(p["pill_border"])
            border_w = 1.2

        painter.setPen(QPen(border, border_w))
        painter.setBrush(bg)
        painter.drawRoundedRect(pill_rect, radius, radius)

        # 左側：狀態圓點 + 圖示
        cy = pill_rect.center().y()
        if self._state == self.STATE_IDLE:
            if idle_kind == "not_logged_in":
                dot_color = QColor(p["warning"])
                mic_color = QColor(p["warning"])
                label = idle_issue_label if not self._hovered else "重試 / 登入"
                text_color = QColor(p["warning"])
                badge_color = QColor(p["warning"])
            elif idle_kind in ("error", "disconnected"):
                dot_color = QColor(p["error"])
                mic_color = QColor(p["error"])
                label = idle_issue_label if not self._hovered else "重試 / 異常"
                text_color = QColor(p["error"])
                badge_color = QColor(p["error"])
            else:
                dot_color = QColor(p["success"])
                mic_color = QColor(p["mic_idle"])
                label = self._hotkey_label if not self._hovered else "說話"
                text_color = QColor(p["text"])
                badge_color = None

            # 狀態點
            dot_x = pill_rect.left() + 17.0
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(dot_color)
            painter.drawEllipse(QRectF(dot_x - 3.5, cy - 3.5, 7.0, 7.0))

            # 麥克風向量圖示（異常／未登入時直接疊加警示標記）
            mic_cx = pill_rect.left() + 35.0
            self._draw_mic_icon(painter, mic_cx, cy, mic_color)
            if badge_color is not None:
                self._draw_alert_badge(painter, mic_cx + 6.5, cy - 5.5, badge_color, bg)

            # 簡短提示
            text_left = pill_rect.left() + (54.0 if badge_color is not None else 50.0)
            text_rect = QRectF(text_left, pill_rect.top(), pill_rect.right() - text_left - 10.0, pill_rect.height())
            painter.setFont(theme_utils.make_font(9, bold=True))
            painter.setPen(text_color)
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)

        elif self._state == self.STATE_LISTENING:
            # 動態聲波條
            self._draw_waveform(painter, pill_rect.left() + 20.0, cy, QColor(p["wave"]))
            painter.setFont(theme_utils.make_font(9, bold=True))
            painter.setPen(QColor(p["text"]))
            txt = self._label or "聆聽中… 再按結束"
            text_rect = QRectF(pill_rect.left() + 56.0, pill_rect.top(), pill_rect.width() - 68.0, pill_rect.height())
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, txt)

        elif self._state == self.STATE_PROCESSING:
            self._draw_spinner(painter, pill_rect.left() + 24.0, cy, QColor(p["accent"]))
            painter.setFont(theme_utils.make_font(9, bold=True))
            painter.setPen(QColor(p["text"]))
            txt = self._label or "處理語音文字…"
            text_rect = QRectF(pill_rect.left() + 44.0, pill_rect.top(), pill_rect.width() - 56.0, pill_rect.height())
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, txt)

        elif self._state == self.STATE_DONE:
            self._draw_check(painter, pill_rect.left() + 23.0, cy, QColor(p["success"]))
            painter.setFont(theme_utils.make_font(9, bold=True))
            painter.setPen(QColor(p["text"]))
            txt = self._label or "已貼上繁中結果"
            text_rect = QRectF(pill_rect.left() + 42.0, pill_rect.top(), pill_rect.width() - 54.0, pill_rect.height())
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, txt)

        elif self._state == self.STATE_ERROR:
            painter.setPen(QPen(QColor(p["error"]), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            cx = pill_rect.left() + 23.0
            painter.drawLine(QPoint(int(cx - 4), int(cy - 4)), QPoint(int(cx + 4), int(cy + 4)))
            painter.drawLine(QPoint(int(cx + 4), int(cy - 4)), QPoint(int(cx - 4), int(cy + 4)))
            painter.setFont(theme_utils.make_font(9, bold=True))
            painter.setPen(QColor(p["text"]))
            txt = self._label or "操作失敗"
            text_rect = QRectF(pill_rect.left() + 40.0, pill_rect.top(), pill_rect.width() - 52.0, pill_rect.height())
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, txt)

        painter.end()

    def _draw_mic_icon(self, painter: QPainter, cx: float, cy: float, color: QColor) -> None:
        painter.save()
        painter.setPen(QPen(color, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        # 麥克風頭
        painter.setBrush(color)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(QRectF(cx - 3.3, cy - 8.2, 6.6, 10.6), 3.3, 3.3)
        # U 型支架
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(color, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        arc_rect = QRectF(cx - 6.2, cy - 3.0, 12.4, 8.6)
        painter.drawArc(arc_rect, 180 * 16, 180 * 16)
        # 底座
        painter.drawLine(QPoint(int(round(cx)), int(round(cy + 5.6))), QPoint(int(round(cx)), int(round(cy + 8.6))))
        painter.drawLine(QPoint(int(round(cx - 3.6)), int(round(cy + 8.6))), QPoint(int(round(cx + 3.6)), int(round(cy + 8.6))))
        painter.restore()

    def _draw_alert_badge(self, painter: QPainter, cx: float, cy: float, color: QColor, ring_bg: QColor) -> None:
        """在麥克風右上角繪製帶外框隔離的高對比驚嘆號圓標。"""
        painter.save()
        r = 5.8
        painter.setPen(QPen(ring_bg, 1.6))
        painter.setBrush(color)
        painter.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))
        lum = 0.299 * color.red() + 0.587 * color.green() + 0.114 * color.blue()
        fg = QColor("#18181B") if lum > 155 else QColor("#FFFFFF")
        painter.setPen(QPen(fg, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPoint(int(round(cx)), int(round(cy - 2.6))), QPoint(int(round(cx)), int(round(cy + 0.5))))
        painter.drawPoint(QPoint(int(round(cx)), int(round(cy + 2.9))))
        painter.restore()

    def _draw_waveform(self, painter: QPainter, start_x: float, cy: float, color: QColor) -> None:
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        for i in range(5):
            amp = 0.5 + 0.5 * math.sin(self._phase + i * 0.9)
            bar_h = 5.0 + amp * 13.0
            x = start_x + i * 6.0
            painter.drawRoundedRect(QRectF(x, cy - bar_h / 2.0, 3.2, bar_h), 1.6, 1.6)
        painter.restore()

    def _draw_spinner(self, painter: QPainter, cx: float, cy: float, color: QColor) -> None:
        painter.save()
        rect = QRectF(cx - 8.0, cy - 8.0, 16.0, 16.0)
        bg_c = QColor(color)
        bg_c.setAlpha(60)
        painter.setPen(QPen(bg_c, 2.2))
        painter.drawEllipse(rect)
        painter.setPen(QPen(color, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawArc(rect, int(-self._spin_angle * 16), int(105 * 16))
        painter.restore()

    def _draw_check(self, painter: QPainter, cx: float, cy: float, color: QColor) -> None:
        painter.save()
        path = QPainterPath()
        path.moveTo(cx - 5.5, cy + 0.2)
        path.lineTo(cx - 1.5, cy + 4.3)
        path.lineTo(cx + 6.0, cy - 4.0)
        painter.setPen(
            QPen(color, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        )
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)
        painter.restore()
