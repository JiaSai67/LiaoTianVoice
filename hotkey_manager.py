"""全域快捷鍵監聽模組 (支援任意自訂組合鍵，例如 Alt+U、Ctrl+Shift+Space、F8、Right Alt)。"""

from __future__ import annotations

import threading
from typing import Callable

from pynput import keyboard

SUPPORTED_HOTKEYS: list[str] = [
    "F8",
    "Alt+U",
    "F9",
    "F10",
    "Right Alt",
    "Ctrl+Shift+Space",
    "Alt+V",
    "Ctrl+Shift+D",
]

MOD_ORDER = ("ctrl", "alt", "shift", "win")

_VK_SPECIAL: dict[int, str] = {
    0x20: "space",
    0x09: "tab",
    0x0D: "enter",
    0x1B: "esc",
    0x08: "backspace",
    0x2D: "insert",
    0x2E: "delete",
    0x24: "home",
    0x23: "end",
    0x21: "pageup",
    0x22: "pagedown",
    0x25: "left",
    0x26: "up",
    0x27: "right",
    0x28: "down",
    0x14: "capslock",
    0x90: "numlock",
    0x91: "scrolllock",
    0x13: "pause",
    0x2C: "printscreen",
    0x6A: "num*",
    0x6B: "num+",
    0x6D: "num-",
    0x6E: "num.",
    0x6F: "num/",
    0xC0: "`",
    0xBD: "-",
    0xBB: "=",
    0xDB: "[",
    0xDD: "]",
    0xDC: "\\",
    0xBA: ";",
    0xDE: "'",
    0xBC: ",",
    0xBE: ".",
    0xBF: "/",
}

for _i in range(1, 13):
    _VK_SPECIAL[0x6F + _i] = f"f{_i}"  # VK_F1..VK_F12
for _n in range(10):
    _VK_SPECIAL[0x60 + _n] = f"num{_n}"  # VK_NUMPAD0..VK_NUMPAD9


def normalize_key_token(key) -> str | None:
    """將 pynput 的 key 物件正規化為統一字串 token（支援整把鍵盤任意鍵）。"""
    if isinstance(key, keyboard.Key):
        name_map = {
            keyboard.Key.alt_r: "alt_r",
            keyboard.Key.alt_gr: "alt_r",
            keyboard.Key.alt_l: "alt",
            keyboard.Key.alt: "alt",
            keyboard.Key.ctrl_l: "ctrl",
            keyboard.Key.ctrl_r: "ctrl_r",
            keyboard.Key.ctrl: "ctrl",
            keyboard.Key.shift_l: "shift",
            keyboard.Key.shift_r: "shift_r",
            keyboard.Key.shift: "shift",
            keyboard.Key.cmd_l: "win",
            keyboard.Key.cmd_r: "win",
            keyboard.Key.cmd: "win",
            keyboard.Key.space: "space",
            keyboard.Key.tab: "tab",
            keyboard.Key.enter: "enter",
            keyboard.Key.esc: "esc",
            keyboard.Key.backspace: "backspace",
            keyboard.Key.insert: "insert",
            keyboard.Key.delete: "delete",
            keyboard.Key.home: "home",
            keyboard.Key.end: "end",
            keyboard.Key.page_up: "pageup",
            keyboard.Key.page_down: "pagedown",
            keyboard.Key.left: "left",
            keyboard.Key.right: "right",
            keyboard.Key.up: "up",
            keyboard.Key.down: "down",
            keyboard.Key.caps_lock: "capslock",
            keyboard.Key.num_lock: "numlock",
            keyboard.Key.scroll_lock: "scrolllock",
            keyboard.Key.pause: "pause",
            keyboard.Key.print_screen: "printscreen",
        }
        if key in name_map:
            return name_map[key]
        kname = getattr(key, "name", "") or ""
        if kname.startswith("f") and kname[1:].isdigit():
            return kname.lower()
        return None

    if isinstance(key, keyboard.KeyCode):
        vk = key.vk
        if vk is not None:
            if 65 <= vk <= 90:  # A-Z
                return chr(vk + 32)
            if 48 <= vk <= 57:  # 0-9
                return chr(vk)
            if vk in _VK_SPECIAL:
                return _VK_SPECIAL[vk]
        if key.char:
            ch = key.char.lower()
            if ch.isprintable() and ch.strip():
                return ch
    return None


def _token_for_match(tok: str, strict_side_mod: str) -> str:
    if strict_side_mod and tok == strict_side_mod:
        return tok
    if tok == "alt_r":
        return "alt"
    if tok == "ctrl_r":
        return "ctrl"
    if tok == "shift_r":
        return "shift"
    return tok


def format_hotkey_token(tok: str) -> str:
    t = tok.lower()
    special_names = {
        "alt_r": "Right Alt",
        "ctrl_r": "Right Ctrl",
        "shift_r": "Right Shift",
        "ctrl": "Ctrl",
        "alt": "Alt",
        "shift": "Shift",
        "win": "Win",
        "space": "Space",
        "tab": "Tab",
        "enter": "Enter",
        "backspace": "Backspace",
        "insert": "Insert",
        "delete": "Delete",
        "home": "Home",
        "end": "End",
        "pageup": "PageUp",
        "pagedown": "PageDown",
        "left": "Left",
        "right": "Right",
        "up": "Up",
        "down": "Down",
        "capslock": "CapsLock",
        "numlock": "NumLock",
        "scrolllock": "ScrollLock",
        "pause": "Pause",
        "printscreen": "PrintScreen",
    }
    if t in special_names:
        return special_names[t]
    if t.startswith("f") and t[1:].isdigit():
        return t.upper()
    if t.startswith("num"):
        return "Num" + t[3:]
    if len(t) == 1:
        return t.upper()
    return t.capitalize()


def format_hotkey_spec(mods: set[str], trigger: str) -> str:
    ordered = [format_hotkey_token(m) for m in MOD_ORDER if m in mods]
    if trigger:
        ordered.append(format_hotkey_token(trigger))
    return "+".join(ordered)


def parse_hotkey_spec(spec: str) -> tuple[set[str], str, str]:
    """回傳 (modifiers_set, trigger_token, strict_side_mod)。"""
    raw = (spec or "F8").strip().lower()
    solo_sides = {
        "right alt": "alt_r",
        "rightalt": "alt_r",
        "alt_r": "alt_r",
        "ralt": "alt_r",
        "left alt": "alt",
        "right ctrl": "ctrl_r",
        "rightctrl": "ctrl_r",
        "ctrl_r": "ctrl_r",
        "rctrl": "ctrl_r",
        "right shift": "shift_r",
        "rightshift": "shift_r",
        "shift_r": "shift_r",
        "rshift": "shift_r",
        "left ctrl": "ctrl",
        "left shift": "shift",
    }
    if raw in solo_sides:
        side_tok = solo_sides[raw]
        return set(), side_tok, side_tok

    parts = [p.strip() for p in raw.split("+") if p.strip()]
    if not parts:
        return set(), "f8", ""

    alias = {
        "control": "ctrl",
        "cmd": "win",
        "super": "win",
        "meta": "win",
        "option": "alt",
        "alt_l": "alt",
        "alt_r": "alt",
        "right alt": "alt",
        "ctrl_l": "ctrl",
        "ctrl_r": "ctrl",
        "right ctrl": "ctrl",
        "shift_l": "shift",
        "shift_r": "shift",
        "right shift": "shift",
    }
    norm = [alias.get(p, p) for p in parts]
    mods = set(norm[:-1])
    trigger = norm[-1]
    return mods, trigger, ""


class HotkeyManager:
    def __init__(
        self,
        on_press: Callable[[], None],
        on_release: Callable[[], None] | None = None,
    ) -> None:
        self._on_press = on_press
        self._on_release = on_release
        self._lock = threading.Lock()
        self._pressed: set[str] = set()
        self._combo_active = False
        self._mods: set[str] = set()
        self._trigger = "f8"
        self._strict_side_mod = ""
        self._paused = False
        self._spec = "F8"
        self._listener: keyboard.Listener | None = None

    def set_paused(self, paused: bool) -> None:
        with self._lock:
            self._paused = paused
            if paused:
                self._pressed.clear()
                self._combo_active = False

    def start(self, spec: str = "F8") -> None:
        self.stop()
        self._spec = spec
        self._mods, self._trigger, self._strict_side_mod = parse_hotkey_spec(spec)
        self._pressed.clear()
        self._combo_active = False

        def handle_press(key) -> None:
            raw_tok = normalize_key_token(key)
            if not raw_tok:
                return
            tok = _token_for_match(raw_tok, self._strict_side_mod)
            fire = False
            with self._lock:
                if self._paused:
                    return
                self._pressed.add(tok)
                if not self._combo_active and tok == self._trigger:
                    if self._mods.issubset(self._pressed):
                        # 確保沒有多按額外修飾鍵（避免 Alt+U 被 Ctrl+Alt+U 誤觸發，或單鍵 Q 被 Ctrl+Q 誤觸發）
                        held_mods = {m for m in self._pressed if m in MOD_ORDER}
                        if self._strict_side_mod:
                            fire = len(held_mods - {self._trigger}) == 0
                        else:
                            fire = held_mods == self._mods
                        if fire:
                            self._combo_active = True
            if fire:
                self._on_press()

        def handle_release(key) -> None:
            raw_tok = normalize_key_token(key)
            if not raw_tok:
                return
            tok = _token_for_match(raw_tok, self._strict_side_mod)
            fire_release = False
            with self._lock:
                self._pressed.discard(tok)
                if self._combo_active and (tok == self._trigger or tok in self._mods):
                    self._combo_active = False
                    fire_release = not self._paused
            if fire_release and self._on_release:
                self._on_release()

        try:
            self._listener = keyboard.Listener(on_press=handle_press, on_release=handle_release)
            self._listener.daemon = True
            self._listener.start()
        except Exception as e:
            print(f"[HotkeyManager] 啟動全域快捷鍵失敗 ({spec}): {e}")

    def stop(self) -> None:
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception:
                pass
            self._listener = None
        with self._lock:
            self._pressed.clear()
            self._combo_active = False
