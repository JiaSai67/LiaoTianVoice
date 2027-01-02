"""Windows 視窗焦點追蹤、免搶焦點樣式、剪貼簿與自動貼上工具。"""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

import win32clipboard
import win32con
import win32gui
import win32process

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

# SendInput structs
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
VK_CONTROL = 0x11
VK_V = 0x56
VK_RETURN = 0x0D
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
GWL_EXSTYLE = -20

ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


class GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hwndActive", wintypes.HWND),
        ("hwndFocus", wintypes.HWND),
        ("hwndCapture", wintypes.HWND),
        ("hwndMenuOwner", wintypes.HWND),
        ("hwndMoveSize", wintypes.HWND),
        ("hwndCaret", wintypes.HWND),
        ("rcCaret", wintypes.RECT),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("ki", KEYBDINPUT),
        ("mi", MOUSEINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("union", _INPUT_UNION),
    ]


def apply_no_activate(hwnd: int) -> None:
    """讓浮動視窗點擊時不搶走其他程式的輸入焦點（類 Typeless 體驗核心）。"""
    if not hwnd:
        return
    try:
        ex_style = win32gui.GetWindowLong(hwnd, GWL_EXSTYLE)
        ex_style |= WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
        win32gui.SetWindowLong(hwnd, GWL_EXSTYLE, ex_style)
    except Exception as e:
        print(f"[win32_bridge] 套用 WS_EX_NOACTIVATE 失敗: {e}")


def apply_click_through(hwnd: int) -> None:
    """讓全螢幕邊緣光芒覆蓋層完全穿透滑鼠點擊且不搶焦點。"""
    if not hwnd:
        return
    try:
        ex_style = win32gui.GetWindowLong(hwnd, GWL_EXSTYLE)
        ex_style |= WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
        win32gui.SetWindowLong(hwnd, GWL_EXSTYLE, ex_style)
    except Exception as e:
        print(f"[win32_bridge] 套用穿透樣式失敗: {e}")


def place_below_taskbar(hwnd: int) -> None:
    """將覆蓋層維持在所有一般視窗之上、但嚴格置於 Windows 工作列 (Shell_TrayWnd) 之下。"""
    if not hwnd:
        return
    try:
        tray = win32gui.FindWindow("Shell_TrayWnd", None)
        if not tray:
            return
        tray_ex = win32gui.GetWindowLong(tray, GWL_EXSTYLE)
        if not (tray_ex & win32con.WS_EX_TOPMOST):
            return
        flags = win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE
        user32.SetWindowPos(hwnd, tray, 0, 0, 0, 0, flags)
    except Exception:
        pass


def get_foreground_hwnd() -> int:
    try:
        return int(win32gui.GetForegroundWindow())
    except Exception:
        return 0


def get_window_title(hwnd: int) -> str:
    if not hwnd:
        return ""
    try:
        return win32gui.GetWindowText(hwnd) or ""
    except Exception:
        return ""


def get_window_pid(hwnd: int) -> int:
    if not hwnd:
        return 0
    try:
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        return int(pid)
    except Exception:
        return 0


def get_window_process_name(hwnd: int) -> str:
    """透過 QueryFullProcessImageNameW 取得視窗對應的執行檔名稱（例如 League of Legends.exe）。"""
    pid = get_window_pid(hwnd)
    if not pid:
        return ""
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(520)
        size = wintypes.DWORD(len(buf))
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            path = buf.value
            return path.rsplit("\\", 1)[-1] if "\\" in path else path
        return ""
    except Exception:
        return ""
    finally:
        kernel32.CloseHandle(handle)


def get_live_held_modifiers() -> set[str]:
    """透過 Windows GetAsyncKeyState 即時查詢實體修飾鍵按下狀態，防止掉 WM_KEYUP 卡鍵。"""
    held: set[str] = set()
    try:
        if (user32.GetAsyncKeyState(0x11) & 0x8000) or (user32.GetAsyncKeyState(0xA2) & 0x8000) or (user32.GetAsyncKeyState(0xA3) & 0x8000):
            held.add("ctrl")
        if (user32.GetAsyncKeyState(0x12) & 0x8000) or (user32.GetAsyncKeyState(0xA4) & 0x8000) or (user32.GetAsyncKeyState(0xA5) & 0x8000):
            held.add("alt")
        if (user32.GetAsyncKeyState(0x10) & 0x8000) or (user32.GetAsyncKeyState(0xA0) & 0x8000) or (user32.GetAsyncKeyState(0xA1) & 0x8000):
            held.add("shift")
        if (user32.GetAsyncKeyState(0x5B) & 0x8000) or (user32.GetAsyncKeyState(0x5C) & 0x8000):
            held.add("win")
    except Exception:
        pass
    return held


def is_valid_window(hwnd: int) -> bool:
    if not hwnd:
        return False
    try:
        return bool(win32gui.IsWindow(hwnd) and win32gui.IsWindowVisible(hwnd))
    except Exception:
        return False


def get_window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    """回傳視窗螢幕物理座標 (left, top, right, bottom)。"""
    if not is_valid_window(hwnd):
        return None
    try:
        if win32gui.IsIconic(hwnd):
            return None
        l, t, r, b = win32gui.GetWindowRect(hwnd)
        if r - l < 40 or b - t < 40:
            return None
        return (int(l), int(t), int(r), int(b))
    except Exception:
        return None


def get_window_dpi_scale(hwnd: int) -> float:
    """回傳視窗所在螢幕的 DPI 縮放比例（1.0 = 100%）。"""
    if not hwnd:
        return 1.0
    try:
        fn = getattr(user32, "GetDpiForWindow", None)
        if fn:
            dpi = int(fn(hwnd))
            if dpi > 0:
                return dpi / 96.0
    except Exception:
        pass
    return 1.0


def get_caret_screen_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    """方法一：透過 GetGUIThreadInfo 取得目標視窗的文字游標（Caret）物理螢幕座標。"""
    if not is_valid_window(hwnd):
        return None
    try:
        tid, _ = win32process.GetWindowThreadProcessId(hwnd)
        if not tid:
            return None
        info = GUITHREADINFO()
        info.cbSize = ctypes.sizeof(GUITHREADINFO)
        if not user32.GetGUIThreadInfo(tid, ctypes.byref(info)):
            return None
        caret_hwnd = int(info.hwndCaret or 0)
        if not caret_hwnd:
            return None
        rc = info.rcCaret
        h = int(rc.bottom) - int(rc.top)
        if h < 8 or h > 160:
            return None
        p1 = wintypes.POINT(int(rc.left), int(rc.top))
        p2 = wintypes.POINT(int(rc.right), int(rc.bottom))
        if not user32.ClientToScreen(caret_hwnd, ctypes.byref(p1)):
            return None
        if not user32.ClientToScreen(caret_hwnd, ctypes.byref(p2)):
            return None
        l, t, r, b = int(p1.x), int(p1.y), int(p2.x), int(p2.y)
        # 合理性檢查：游標必須落在目標視窗範圍內，過濾 Electron/自繪視窗的假 (0,0) 座標
        wr = get_window_rect(hwnd)
        if wr:
            wl, wt, wr_r, wb = wr
            if l < wl - 8 or l > wr_r + 8 or t < wt - 8 or b > wb + 8:
                return None
        if r < l:
            r = l + 2
        if r - l < 2:
            r = l + 2
        return (l, t, r, b)
    except Exception:
        return None


_UIA_CACHE: dict[str, object] = {}


def _get_uia():
    """延遲初始化並快取 IUIAutomation 實例，避免每次按鍵重複載入 COM 型別庫。"""
    if "uia" in _UIA_CACHE:
        return _UIA_CACHE.get("mod"), _UIA_CACHE.get("uia")
    try:
        import comtypes
        import comtypes.client

        try:
            comtypes.CoInitialize()
        except Exception:
            pass
        uia_mod = comtypes.client.GetModule("UIAutomationCore.dll")
        uia = comtypes.client.CreateObject(
            "{ff48dba4-60ef-4201-aa87-54103eef594e}",
            interface=uia_mod.IUIAutomation,
        )
        _UIA_CACHE["mod"] = uia_mod
        _UIA_CACHE["uia"] = uia
        return uia_mod, uia
    except Exception:
        _UIA_CACHE["mod"] = None
        _UIA_CACHE["uia"] = None
        return None, None


def get_uia_anchor_rect(hwnd: int) -> tuple[int, int, int, int, str] | None:
    """方法一加強版：透過 Windows UI Automation 取得 Electron/VS Code/Chrome 等現代視窗的游標或輸入框座標。

    回傳 (left, top, right, bottom, kind)，其中 kind 為 "caret" 或 "input_box"。
    """
    if not is_valid_window(hwnd):
        return None
    uia_mod, uia = _get_uia()
    if uia is None or uia_mod is None:
        return None
    target_pid = get_window_pid(hwnd)
    wr = get_window_rect(hwnd)

    def _inside_win(l: int, t: int, r: int, b: int) -> bool:
        if r < l or b - t < 8:
            return False
        if not wr:
            return True
        wl, wt, wr_r, wb = wr
        return l >= wl - 12 and r <= wr_r + 12 and t >= wt - 12 and b <= wb + 12

    try:
        el = uia.GetFocusedElement()
        if not el:
            return None
        # 若目標為 Chromium/Electron 尚未喚醒無障礙樹（回傳外層 View 50033），觸發一次輕量查樹再重取
        try:
            if int(el.CurrentControlType) == 50033 and not (el.CurrentName or "").strip():
                root = uia.ElementFromHandle(hwnd)
                if root:
                    cond = uia.CreatePropertyCondition(30003, 50004)
                    _ = root.FindFirst(4, cond)
                    el = uia.GetFocusedElement()
        except Exception:
            pass

        if target_pid and int(el.CurrentProcessId or 0) != target_pid:
            return None

        # 1) 優先嘗試 TextPattern2.GetCaretRange（最精準閃爍 | 座標）
        try:
            tp2_raw = el.GetCurrentPattern(10024)
            if tp2_raw:
                tp2 = tp2_raw.QueryInterface(uia_mod.IUIAutomationTextPattern2)
                is_active = wintypes.BOOL()
                rng = tp2.GetCaretRange(ctypes.byref(is_active))
                rects = rng.GetBoundingRectangles()
                if rects and len(rects) >= 4:
                    l, t, w, h = (int(round(rects[0])), int(round(rects[1])), int(round(rects[2])), int(round(rects[3])))
                    r, b = l + max(2, w), t + h
                    if _inside_win(l, t, r, b) and h <= 160:
                        return (l, t, r, b, "caret" if w <= 16 else "input_box")
        except Exception:
            pass

        # 2) 次優嘗試 TextPattern.GetSelection（VS Code / Antigravity / Chrome 編輯框通常回傳選取/輸入框精準範圍）
        has_text_pattern = False
        try:
            tp_raw = el.GetCurrentPattern(10014)
            if tp_raw:
                has_text_pattern = True
                tp = tp_raw.QueryInterface(uia_mod.IUIAutomationTextPattern)
                sels = tp.GetSelection()
                if sels and sels.Length > 0:
                    rects = sels.GetElement(0).GetBoundingRectangles()
                    if rects and len(rects) >= 4:
                        l, t, w, h = (int(round(rects[0])), int(round(rects[1])), int(round(rects[2])), int(round(rects[3])))
                        r, b = l + max(2, w), t + h
                        if _inside_win(l, t, r, b) and h <= 360:
                            return (l, t, r, b, "caret" if w <= 16 and h <= 120 else "input_box")
        except Exception:
            pass

        # 3) 若焦點元素本身為輸入控制項（Edit 50004 或具備 TextPattern），回傳該輸入框範圍
        ctype = int(el.CurrentControlType or 0)
        if ctype == 50004 or has_text_pattern:
            br = el.CurrentBoundingRectangle
            l, t, r, b = int(br.left), int(br.top), int(br.right), int(br.bottom)
            if _inside_win(l, t, r, b) and (r - l) >= 50 and 16 <= (b - t) <= 380:
                return (l, t, r, b, "input_box")
        return None
    except Exception:
        return None


def read_focused_input_text(hwnd: int, max_chars: int = 2000) -> tuple[str | None, str]:
    """透過 UI Automation 讀取目前焦點輸入框的文字內容（供實驗性靜默學習比對使用）。

    回傳：(文字或 None, 讀取來源或失敗原因)。
    """
    if not is_valid_window(hwnd):
        return None, "window_invalid"
    uia_mod, uia = _get_uia()
    if uia is None or uia_mod is None:
        return None, "uia_unavailable"
    target_pid = get_window_pid(hwnd)
    try:
        el = uia.GetFocusedElement()
        if not el:
            return None, "no_focused_el"
        if target_pid and int(el.CurrentProcessId or 0) != target_pid:
            return None, "pid_mismatch"

        # 1) ValuePattern（標準 <textarea> / <input> / 記事本 Edit）
        try:
            vp_raw = el.GetCurrentPattern(10002)  # UIA_ValuePatternId
            if vp_raw:
                vp = vp_raw.QueryInterface(uia_mod.IUIAutomationValuePattern)
                val = vp.CurrentValue
                if val is not None:
                    return str(val)[:max_chars], "ValuePattern"
        except Exception:
            pass

        # 2) TextPattern（Electron / Chromium contenteditable，如 VS Code、Antigravity、ChatGPT、Discord）
        try:
            tp_raw = el.GetCurrentPattern(10014)  # UIA_TextPatternId
            if tp_raw:
                tp = tp_raw.QueryInterface(uia_mod.IUIAutomationTextPattern)
                doc = tp.DocumentRange
                if doc:
                    txt = doc.GetText(max_chars)
                    if txt is not None:
                        return str(txt), "TextPattern"
        except Exception:
            pass

        return None, f"no_text_pattern(type={int(el.CurrentControlType or 0)})"
    except Exception as e:
        return None, f"err:{type(e).__name__}"


def focus_window(hwnd: int) -> bool:
    """盡可能安全地將焦點還原到目標輸入視窗。"""
    if not is_valid_window(hwnd):
        return False
    try:
        current_fg = win32gui.GetForegroundWindow()
        if current_fg == hwnd:
            return True

        fg_thread, _ = win32process.GetWindowThreadProcessId(current_fg) if current_fg else (0, 0)
        target_thread, _ = win32process.GetWindowThreadProcessId(hwnd)
        cur_thread = kernel32.GetCurrentThreadId()

        attached_fg = False
        attached_target = False
        try:
            if fg_thread and fg_thread != cur_thread:
                user32.AttachThreadInput(cur_thread, fg_thread, True)
                attached_fg = True
            if target_thread and target_thread != cur_thread:
                user32.AttachThreadInput(cur_thread, target_thread, True)
                attached_target = True

            if win32gui.IsIconic(hwnd):
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            win32gui.BringWindowToTop(hwnd)
            win32gui.SetForegroundWindow(hwnd)
        finally:
            if attached_fg:
                user32.AttachThreadInput(cur_thread, fg_thread, False)
            if attached_target:
                user32.AttachThreadInput(cur_thread, target_thread, False)

        return win32gui.GetForegroundWindow() == hwnd
    except Exception as e:
        print(f"[win32_bridge] 還原焦點失敗: {e}")
        return False


def get_clipboard_text(retries: int = 5) -> str:
    for _ in range(retries):
        try:
            win32clipboard.OpenClipboard()
            try:
                if win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
                    data = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
                    return str(data) if data is not None else ""
                return ""
            finally:
                win32clipboard.CloseClipboard()
        except Exception:
            time.sleep(0.03)
    return ""


def set_clipboard_text(text: str, retries: int = 6) -> bool:
    for _ in range(retries):
        try:
            win32clipboard.OpenClipboard()
            try:
                win32clipboard.EmptyClipboard()
                win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, text)
                return True
            finally:
                win32clipboard.CloseClipboard()
        except Exception:
            time.sleep(0.04)
    return False


def _send_key_events(events: list[tuple[int, int]]) -> None:
    arr = (INPUT * len(events))()
    for idx, (vk, flags) in enumerate(events):
        arr[idx].type = INPUT_KEYBOARD
        arr[idx].union.ki = KEYBDINPUT(wVk=vk, wScan=0, dwFlags=flags, time=0, dwExtraInfo=0)
    user32.SendInput(len(events), ctypes.byref(arr), ctypes.sizeof(INPUT))


def send_ctrl_v() -> None:
    _send_key_events(
        [
            (VK_CONTROL, 0),
            (VK_V, 0),
            (VK_V, KEYEVENTF_KEYUP),
            (VK_CONTROL, KEYEVENTF_KEYUP),
        ]
    )


def send_enter() -> None:
    _send_key_events(
        [
            (VK_RETURN, 0),
            (VK_RETURN, KEYEVENTF_KEYUP),
        ]
    )


def paste_text_to_window(
    text: str,
    target_hwnd: int = 0,
    delay_ms: int = 120,
    auto_send: bool = False,
) -> tuple[bool, str]:
    """將文字寫入剪貼簿，必要時切回目標視窗並送出 Ctrl+V（可選 Enter）。"""
    if not text:
        return False, "文字為空"

    if not set_clipboard_text(text):
        return False, "寫入剪貼簿失敗"

    if target_hwnd and is_valid_window(target_hwnd):
        focus_window(target_hwnd)

    if delay_ms > 0:
        time.sleep(delay_ms / 1000.0)

    try:
        send_ctrl_v()
        if auto_send:
            time.sleep(0.12)
            send_enter()
        return True, get_window_title(target_hwnd) if target_hwnd else "目前焦點視窗"
    except Exception as e:
        return False, f"送出貼上按鍵失敗: {e}"
