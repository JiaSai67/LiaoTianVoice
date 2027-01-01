"""呼叫系統預設 Google Chrome 啟動豆包／騰訊元寶（完整保留原本登入、麥克風權限與擴充功能）。"""

from __future__ import annotations

import os
import subprocess
import webbrowser

CHROME_CANDIDATES = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
)

# Windows STARTUPINFO: 以最小化不搶焦點方式啟動
_STARTF_USESHOWWINDOW = 0x00000001
_SW_SHOWMINNOACTIVE = 7


def find_chrome_exe() -> str | None:
    for path in CHROME_CANDIDATES:
        if path and os.path.isfile(path):
            return path
    return None


def open_in_default_chrome(url: str, background: bool = True) -> tuple[bool, str]:
    """
    使用使用者原本預設的 Google Chrome 設定檔開啟網址（不建立隔離 Profile）。
    - 保留全部已登入帳號、麥克風權限與已安裝的 Extension。
    - background=True 時透過 SW_SHOWMINNOACTIVE 盡量以最小化、不搶焦點方式開啟。
    """
    chrome_exe = find_chrome_exe()
    if not chrome_exe:
        webbrowser.open(url)
        return True, "已透過系統預設瀏覽器開啟"

    args = [
        chrome_exe,
        "--disable-background-timer-throttling",
        "--disable-renderer-backgrounding",
        "--disable-backgrounding-occluded-windows",
    ]
    if background:
        args.append("--start-minimized")
    args.append(url)

    try:
        startupinfo = None
        if background and os.name == "nt":
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= _STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = _SW_SHOWMINNOACTIVE

        subprocess.Popen(
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            startupinfo=startupinfo,
            close_fds=True,
        )
        mode_txt = "背景最小化" if background else "一般視窗"
        return True, f"已透過預設 Chrome（{mode_txt}）開啟"
    except Exception as e:
        return False, f"啟動預設 Chrome 失敗: {e}"
