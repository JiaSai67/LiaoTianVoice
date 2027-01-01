"""動態語意色彩與字體工具 (遵循 AI Tool Standard 自適應淺/深色主題規範)"""

from PySide6.QtGui import QColor, QFont
from qfluentwidgets import isDarkTheme


PRIMARY_FONT_FAMILY = "Segoe UI Variable Display"
FALLBACK_FONT_FAMILY = "Microsoft YaHei UI"


def make_font(size: int = 10, bold: bool = False) -> QFont:
    font = QFont(PRIMARY_FONT_FAMILY, size)
    font.setFamilies([PRIMARY_FONT_FAMILY, FALLBACK_FONT_FAMILY])
    font.setBold(bold)
    return font


def palette() -> dict[str, str]:
    """依目前系統深/淺色主題回傳語意色彩表。"""
    if isDarkTheme():
        return {
            "bg_window": "#202020",
            "bg_card": "#2B2B2B",
            "bg_stripe_a": "#222222",
            "bg_stripe_b": "#2B2B2B",
            "border": "#3F3F46",
            "text": "#FFFFFF",
            "text_muted": "#B3B3B3",
            "success": "#6CCB5F",
            "warning": "#FCE100",
            "error": "#FF99A4",
            "accent": "#60CDFF",
            "accent_soft": "#1F3B4D",
            "pill_bg": "#1F1F23",
            "pill_border": "#3E3E47",
            "pill_hover": "#2A2A32",
            "pill_listening": "#2D1C22",
            "pill_listening_border": "#FF6B7D",
            "pill_processing": "#1E2B38",
            "pill_processing_border": "#60CDFF",
            "pill_done": "#1E3321",
            "pill_done_border": "#6CCB5F",
            "mic_idle": "#F4F4F5",
            "wave": "#FF7A8A",
        }
    return {
        "bg_window": "#F5F5F7",
        "bg_card": "#FFFFFF",
        "bg_stripe_a": "#F9F9F9",
        "bg_stripe_b": "#F0F0F0",
        "border": "#D9D9DF",
        "text": "#000000",
        "text_muted": "#5A5A66",
        "success": "#107C41",
        "warning": "#9D5D00",
        "error": "#C42B1C",
        "accent": "#0067C0",
        "accent_soft": "#E5F1FB",
        "pill_bg": "#FFFFFF",
        "pill_border": "#D4D4DC",
        "pill_hover": "#F3F4F8",
        "pill_listening": "#FFF0F2",
        "pill_listening_border": "#C42B1C",
        "pill_processing": "#EDF6FF",
        "pill_processing_border": "#0067C0",
        "pill_done": "#EEF9F0",
        "pill_done_border": "#107C41",
        "mic_idle": "#18181B",
        "wave": "#D93848",
    }


def qcolor(key: str, alpha: int = 255) -> QColor:
    c = QColor(palette()[key])
    c.setAlpha(alpha)
    return c
