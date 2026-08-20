"""鼠标操作封装：基于 pyautogui。
可选依赖兜底：pyautogui 未装时 HAS_MOUSE=False，调用方返回 503。
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Optional, Tuple

try:
    import pyautogui
    pyautogui.FAILSAFE = True  # 鼠标甩到左上角可紧急中断
    pyautogui.PAUSE = 0.05
    HAS_MOUSE = True
    IMPORT_ERR = None
except Exception as e:
    pyautogui = None  # type: ignore[assignment]
    HAS_MOUSE = False
    IMPORT_ERR = f"pyautogui 未安装或不可用: {type(e).__name__}: {e}"


# ======================================================================
# Data models
# ======================================================================
@dataclass
class Point:
    x: int
    y: int


def size() -> Tuple[int, int]:
    if not HAS_MOUSE:
        raise RuntimeError(IMPORT_ERR)
    return pyautogui.size()


def position() -> Point:
    if not HAS_MOUSE:
        raise RuntimeError(IMPORT_ERR)
    x, y = pyautogui.position()
    return Point(x=int(x), y=int(y))


def move_to(x: int, y: int, duration: float = 0.15, tween=None) -> Point:
    if not HAS_MOUSE:
        raise RuntimeError(IMPORT_ERR)
    tween = tween or pyautogui.linear
    pyautogui.moveTo(int(x), int(y), duration=float(duration), tween=tween)
    return position()


def move_rel(dx: int, dy: int, duration: float = 0.1) -> Point:
    if not HAS_MOUSE:
        raise RuntimeError(IMPORT_ERR)
    pyautogui.moveRel(int(dx), int(dy), duration=float(duration))
    return position()


def click(
    x: Optional[int] = None,
    y: Optional[int] = None,
    button: str = "left",
    clicks: int = 1,
    interval: float = 0.05,
    duration: float = 0.05,
) -> Point:
    """点击：不传 x/y 点当前位置。"""
    if not HAS_MOUSE:
        raise RuntimeError(IMPORT_ERR)
    if x is None or y is None:
        pyautogui.click(button=button, clicks=int(clicks), interval=float(interval))
    else:
        pyautogui.click(
            x=int(x), y=int(y), button=button,
            clicks=int(clicks), interval=float(interval),
            duration=float(duration),
        )
    return position()


def right_click(x: Optional[int] = None, y: Optional[int] = None) -> Point:
    return click(x=x, y=y, button="right")


def double_click(x: Optional[int] = None, y: Optional[int] = None) -> Point:
    return click(x=x, y=y, button="left", clicks=2, interval=0.08)


def scroll(amount: int, x: Optional[int] = None, y: Optional[int] = None) -> Point:
    """正数向上滚，负数向下滚。每次格约 80-120 像素，按系统设置。"""
    if not HAS_MOUSE:
        raise RuntimeError(IMPORT_ERR)
    if x is not None and y is not None:
        move_to(x, y, duration=0.05)
    pyautogui.scroll(int(amount))
    return position()


def drag_to(
    x: int, y: int, duration: float = 0.3, button: str = "left"
) -> Point:
    if not HAS_MOUSE:
        raise RuntimeError(IMPORT_ERR)
    pyautogui.dragTo(int(x), int(y), duration=float(duration), button=button)
    return position()


def drag_rel(
    dx: int, dy: int, duration: float = 0.3, button: str = "left"
) -> Point:
    if not HAS_MOUSE:
        raise RuntimeError(IMPORT_ERR)
    pyautogui.dragRel(int(dx), int(dy), duration=float(duration), button=button)
    return position()


def sleep(sec: float) -> None:
    time.sleep(max(0.0, float(sec)))
