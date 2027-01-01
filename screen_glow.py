"""全螢幕邊緣光芒提示覆蓋層（完全滑鼠穿透、不搶焦點、三態呼吸光效）。"""

from __future__ import annotations

import math

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QLinearGradient, QPainter
from PySide6.QtWidgets import QApplication, QWidget

import win32_bridge


class ScreenEdgeGlow(QWidget):
    """
    螢幕四邊內緣柔光覆蓋層：
    - off / idle：隱藏零干擾
    - disconnected：琥珀橘黃光芒（豆包／元寶尚未接入）
    - listening：紅色呼吸光芒（錄音中）
    - processing：藍色呼吸光芒（擷取／轉換語音文字中）
    - done：短暫綠色閃光（貼上完成）
    """

    MODE_OFF = "off"
    MODE_DISCONNECTED = "disconnected"
    MODE_LISTENING = "listening"
    MODE_PROCESSING = "processing"
    MODE_DONE = "done"

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self._enabled: bool = True
        self._mode: str = self.MODE_OFF
        self._phase: float = 0.0
        self._fit_screen()

        self._timer = QTimer(self)
        self._timer.setInterval(33)  # ~30fps 流暢又省 CPU
        self._timer.timeout.connect(self._tick)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        try:
            hwnd = int(self.winId())
            win32_bridge.apply_click_through(hwnd)
            win32_bridge.place_below_taskbar(hwnd)
        except Exception:
            pass

    def _fit_screen(self) -> None:
        screen = QApplication.primaryScreen()
        if screen:
            # 四邊內縮 2px，避免 Windows 誤判為全螢幕 topmost 覆蓋層而鎖住「自動隱藏工作列」的滑鼠喚醒！
            self.setGeometry(screen.geometry().adjusted(2, 2, -2, -2))

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        if not self._enabled:
            self._timer.stop()
            self.hide()
        else:
            self.set_mode(self._mode)

    def mode(self) -> str:
        return self._mode

    def set_mode(self, mode: str) -> None:
        self._mode = mode or self.MODE_OFF
        if not self._enabled or self._mode == self.MODE_OFF:
            self._timer.stop()
            self.hide()
            return
        self._fit_screen()
        if not self.isVisible():
            self.show()
        try:
            hwnd = int(self.winId())
            win32_bridge.apply_click_through(hwnd)
            win32_bridge.place_below_taskbar(hwnd)
        except Exception:
            pass
        if not self._timer.isActive():
            self._timer.start()
        self.update()

    def _tick(self) -> None:
        if self._mode == self.MODE_LISTENING:
            self._phase += 0.14
        elif self._mode == self.MODE_PROCESSING:
            self._phase += 0.18
        elif self._mode == self.MODE_DISCONNECTED:
            self._phase += 0.07
        else:
            self._phase += 0.1
        self.update()

    def _glow_params(self) -> tuple[QColor, int, float]:
        pulse = 0.5 + 0.5 * math.sin(self._phase)
        if self._mode == self.MODE_LISTENING:
            # 鮮明紅色錄影邊框
            alpha = 115 + pulse * 85
            return QColor(255, 58, 72), 42, alpha
        if self._mode == self.MODE_PROCESSING:
            # 明亮藍色擷取邊框
            alpha = 105 + pulse * 85
            return QColor(42, 162, 255), 40, alpha
        if self._mode == self.MODE_DISCONNECTED:
            # 柔和琥珀黃未接入提示（低干擾）
            alpha = 46 + pulse * 44
            return QColor(255, 180, 48), 28, alpha
        if self._mode == self.MODE_DONE:
            return QColor(64, 210, 118), 32, 130
        return QColor(0, 0, 0), 0, 0

    def paintEvent(self, event) -> None:  # noqa: N802
        if not self._enabled or self._mode == self.MODE_OFF:
            return
        color, thickness, alpha_f = self._glow_params()
        if thickness <= 0 or alpha_f <= 0:
            return

        w = float(self.width())
        h = float(self.height())
        t = float(thickness)
        c_edge = QColor(color.red(), color.green(), color.blue(), int(min(255, alpha_f)))
        c_mid = QColor(color.red(), color.green(), color.blue(), int(min(255, alpha_f * 0.35)))
        c_zero = QColor(color.red(), color.green(), color.blue(), 0)

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.setPen(Qt.PenStyle.NoPen)

        # 上緣
        g_top = QLinearGradient(0, 0, 0, t)
        g_top.setColorAt(0.0, c_edge)
        g_top.setColorAt(0.45, c_mid)
        g_top.setColorAt(1.0, c_zero)
        painter.fillRect(0, 0, int(w), int(t), g_top)

        # 下緣
        g_bot = QLinearGradient(0, h, 0, h - t)
        g_bot.setColorAt(0.0, c_edge)
        g_bot.setColorAt(0.45, c_mid)
        g_bot.setColorAt(1.0, c_zero)
        painter.fillRect(0, int(h - t), int(w), int(t), g_bot)

        # 左緣
        g_left = QLinearGradient(0, 0, t, 0)
        g_left.setColorAt(0.0, c_edge)
        g_left.setColorAt(0.45, c_mid)
        g_left.setColorAt(1.0, c_zero)
        painter.fillRect(0, 0, int(t), int(h), g_left)

        # 右緣
        g_right = QLinearGradient(w, 0, w - t, 0)
        g_right.setColorAt(0.0, c_edge)
        g_right.setColorAt(0.45, c_mid)
        g_right.setColorAt(1.0, c_zero)
        painter.fillRect(int(w - t), 0, int(t), int(h), g_right)

        # 外框細亮線強化「螢幕邊緣光芒」辨識度
        c_line = QColor(color.red(), color.green(), color.blue(), int(min(255, alpha_f * 1.15)))
        painter.fillRect(0, 0, int(w), 3, c_line)
        painter.fillRect(0, int(h) - 3, int(w), 3, c_line)
        painter.fillRect(0, 0, 3, int(h), c_line)
        painter.fillRect(int(w) - 3, 0, 3, int(h), c_line)
        painter.end()
