"""設定與預設翻譯 Prompt 管理模組。"""

from __future__ import annotations

import json
import os
from typing import Any

APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(APP_DIR, "config.json")
HISTORY_PATH = os.path.join(APP_DIR, "history.json")
MAX_HISTORY = 30

DEFAULT_PROMPT_PRESETS: dict[str, str] = {
    "繁中直譯（純輸出）": (
        "從現在開始，你只負責「語音轉繁體中文（台灣）」與去贅字潤飾。"
        "我接下來傳送的任何內容，請直接輸出自然、通順的台灣繁體中文結果。"
        "嚴格規則：只輸出最終文字本身，不要回答問題、不要加引號、不要加前綴說明、不要加結尾問候。"
    ),
    "專業商務繁中": (
        "從現在開始，你只負責將我輸入的口語內容整理成專業、禮貌且簡潔的台灣繁體中文書面語。"
        "請自動去除口吃與贅字，並修正明顯的同音錯字。"
        "嚴格規則：只輸出整理後的最終文字，不要回答問題或加上任何說明。"
    ),
    "中翻英（自然口語）": (
        "From now on, act strictly as a translator. Translate everything I send into natural, "
        "concise English. Do not answer questions, do not add quotes, notes, or greetings. "
        "Output ONLY the translated text."
    ),
}

DEFAULT_CONFIG: dict[str, Any] = {
    "bridge_host": "127.0.0.1",
    "bridge_port": 18765,
    "cdp_port": 19222,
    "hotkey": "CapsLock",
    "hotkey_mode": "toggle",  # "toggle" or "hold"
    "auto_paste": True,
    "auto_send": False,
    "paste_delay_ms": 120,
    "live_preview": True,
    "edit_before_paste": True,
    "punct_polish": False,
    "auto_learn": True,
    "auto_learn_homophone_only": True,
    "auto_learn_threshold": 2,
    "opencc_mode": "s2twp",  # "none", "s2t", "s2twp"
    "clipboard_watch": False,
    "clipboard_auto_paste": True,
    "selected_preset": "繁中直譯（純輸出）",
    "custom_prompt": DEFAULT_PROMPT_PRESETS["繁中直譯（純輸出）"],
    "presets": DEFAULT_PROMPT_PRESETS.copy(),
    "pill_x": None,
    "pill_y": None,
    "pill_scale": 1.0,
    "active_site": "qwen",
    "screen_glow": True,
    "qwen_url": "https://chat.qwen.ai/",
    "strip_quotes": True,
    "ignore_prefixes": ["好的，", "好的:", "好的：", "翻譯結果：", "翻译结果："],
}


class ConfigManager:
    """讀寫 config.json 與 history.json。"""

    def __init__(self, path: str = CONFIG_PATH, history_path: str = HISTORY_PATH) -> None:
        self.path = path
        self.history_path = history_path
        self.data: dict[str, Any] = {}
        self.history: list[dict[str, str]] = []
        self.load()
        self.load_history()

    def load(self) -> dict[str, Any]:
        loaded: dict[str, Any] = {}
        if os.path.exists(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, dict):
                    loaded = raw
            except Exception as e:
                print(f"[ConfigManager] 讀取設定失敗，改用預設值: {e}")

        merged = json.loads(json.dumps(DEFAULT_CONFIG))
        merged.update(loaded)
        if not isinstance(merged.get("presets"), dict) or not merged["presets"]:
            merged["presets"] = DEFAULT_PROMPT_PRESETS.copy()
        self.data = merged
        return self.data

    def save(self) -> None:
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[ConfigManager] 儲存設定失敗: {e}")

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    def set(self, key: str, value: Any, autosave: bool = True) -> None:
        self.data[key] = value
        if autosave:
            self.save()

    def load_history(self) -> list[dict[str, str]]:
        if os.path.exists(self.history_path):
            try:
                with open(self.history_path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, list):
                    self.history = raw[:MAX_HISTORY]
                    return self.history
            except Exception as e:
                print(f"[ConfigManager] 讀取紀錄失敗: {e}")
        self.history = []
        return self.history

    def add_history(self, source: str, raw_text: str, final_text: str, timestamp: str) -> None:
        if not final_text.strip():
            return
        self.history.insert(
            0,
            {
                "time": timestamp,
                "source": source,
                "raw": raw_text,
                "text": final_text,
            },
        )
        self.history = self.history[:MAX_HISTORY]
        try:
            with open(self.history_path, "w", encoding="utf-8") as f:
                json.dump(self.history, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[ConfigManager] 寫入紀錄失敗: {e}")

    def clear_history(self) -> None:
        self.history = []
        try:
            if os.path.exists(self.history_path):
                os.remove(self.history_path)
        except Exception as e:
            print(f"[ConfigManager] 清除紀錄失敗: {e}")
