"""本機簡繁偵測與台灣繁體轉換模組 (OpenCC s2twp / s2t)。"""

from __future__ import annotations

try:
    from opencc import OpenCC  # type: ignore

    _OPENCC_AVAILABLE = True
except ImportError:
    OpenCC = None  # type: ignore
    _OPENCC_AVAILABLE = False


class TextConverter:
    """自動判斷輸入文字為「簡體」「簡繁混雜」或「繁體」，簡體／混雜則轉為繁體，繁體原樣保留。"""

    def __init__(self) -> None:
        self._converters: dict[str, object] = {}

    @property
    def opencc_available(self) -> bool:
        return _OPENCC_AVAILABLE

    def _get_converter(self, mode: str):
        if not _OPENCC_AVAILABLE or mode == "none":
            return None
        if mode not in self._converters:
            self._converters[mode] = OpenCC(mode)
        return self._converters[mode]

    def detect_script(self, text: str) -> str:
        """
        回傳文字簡繁判定結果：
        - "simplified": 幾乎全為簡體（含簡體特徵字且無繁體獨有字）
        - "mixed": 簡繁混雜（豆包語音常見情況，例如「帮我開啟訓練场。」）
        - "traditional": 已是繁體（或不含需轉換之簡體字）
        - "neutral": 無中文或空白
        """
        clean = (text or "").strip()
        if not clean:
            return "neutral"

        has_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in clean)
        if not has_cjk:
            return "neutral"

        if not _OPENCC_AVAILABLE:
            return "traditional"

        conv_s2t = self._get_converter("s2t")
        conv_t2s = self._get_converter("t2s")
        assert conv_s2t is not None and conv_t2s is not None

        as_trad = conv_s2t.convert(clean)
        as_simp = conv_t2s.convert(clean)

        simp_diffs = sum(1 for a, b in zip(clean, as_trad) if a != b)
        trad_diffs = sum(1 for a, b in zip(clean, as_simp) if a != b)

        if simp_diffs == 0:
            return "traditional"
        if trad_diffs == 0:
            return "simplified"
        return "mixed"

    def convert_with_info(self, text: str, mode: str = "s2twp") -> tuple[str, str, bool]:
        """
        自動判斷簡繁並視需要轉為繁體。
        回傳：(輸出文字, 判定標籤, 是否有進行轉換)
        判定標籤："simplified" | "mixed" | "traditional" | "neutral"
        """
        raw = (text or "").strip()
        if not raw:
            return "", "neutral", False

        script = self.detect_script(raw)
        if mode == "none" or not _OPENCC_AVAILABLE or script in ("neutral", "traditional"):
            return raw, script, False

        converter = self._get_converter(mode)
        if converter is None:
            return raw, script, False

        try:
            converted = converter.convert(raw).strip()
        except Exception as e:
            print(f"[TextConverter] OpenCC 轉換失敗 ({mode}): {e}")
            return raw, script, False

        changed = converted != raw
        return converted, script, changed

    def convert(
        self,
        text: str,
        mode: str = "s2twp",
        strip_quotes: bool = False,
        ignore_prefixes: list[str] | None = None,
    ) -> str:
        """相容舊介面的簡易轉換函式。"""
        out, _script, _changed = self.convert_with_info(text, mode=mode)
        return out


SCRIPT_LABELS: dict[str, str] = {
    "simplified": "簡體→繁體",
    "mixed": "簡繁混雜→繁體",
    "traditional": "已是繁體",
    "neutral": "原文輸出",
}
