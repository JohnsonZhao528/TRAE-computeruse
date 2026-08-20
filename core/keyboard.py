"""键盘操作封装：pyautogui + pyperclip（支持中文输入 via 剪贴板 paste）。
"""
from __future__ import annotations

import time
from typing import Iterable, List

try:
    import pyautogui
    import pyperclip
    HAS_KEYBOARD = True
    IMPORT_ERR = None
except Exception as e:
    pyautogui = None  # type: ignore[assignment]
    pyperclip = None  # type: ignore[assignment]
    HAS_KEYBOARD = False
    IMPORT_ERR = f"pyautogui / pyperclip 未安装: {type(e).__name__}: {e}"


def _check() -> None:
    if not HAS_KEYBOARD:
        raise RuntimeError(IMPORT_ERR)


def press(keys: str | Iterable[str], presses: int = 1, interval: float = 0.05) -> None:
    """单个或多个功能键。例：press('enter') / press(['ctrl','c'])."""
    _check()
    if isinstance(keys, str):
        pyautogui.press(keys, presses=int(presses), interval=float(interval))
        return
    # 组合键：先一起 down 再一起 up
    ks = list(keys)
    for k in ks:
        pyautogui.keyDown(k)
    try:
        time.sleep(float(interval))
    finally:
        for k in reversed(ks):
            try:
                pyautogui.keyUp(k)
            except Exception:
                pass


def hotkey(*keys: str) -> None:
    """例：hotkey('ctrl','shift','esc')"""
    _check()
    pyautogui.hotkey(*keys, interval=0.05)


def type_ascii(text: str, interval: float = 0.0) -> None:
    """仅 ASCII 字符（英文、数字、标点）。中文请用 type_text。"""
    _check()
    pyautogui.typewrite(text, interval=float(interval))


def type_text(text: str, paste_hotkey: List[str] | None = None) -> None:
    """全字符输入（含中文）：先写剪贴板再 Ctrl+V 粘贴。
    Windows 默认 Ctrl+V，某些软件用 Ctrl+Shift+V（纯文本）时可自定义。
    """
    _check()
    pyperclip.copy(text)
    time.sleep(0.05)
    if paste_hotkey is None:
        paste_hotkey = ["ctrl", "v"]
    hotkey(*paste_hotkey)
    time.sleep(0.05)


def write(text: str, interval: float = 0.02, force_paste_for_non_ascii: bool = True) -> None:
    """智能分发：ASCII 直接打，中文走剪贴板粘贴。"""
    if all(ord(c) < 128 for c in text) and not force_paste_for_non_ascii:
        type_ascii(text, interval=interval)
    else:
        type_text(text)


def key_down(key: str) -> None:
    _check()
    pyautogui.keyDown(key)


def key_up(key: str) -> None:
    _check()
    pyautogui.keyUp(key)
