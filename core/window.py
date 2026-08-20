"""窗口管理：优先 pywinauto（Win32/UIA，可操作控件），失败降级 pygetwindow。
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import List, Optional

# --- 可选依赖开关 -----------------------------------------------------
try:
    from pywinauto import Application  # type: ignore[import-not-found]
    from pywinauto.findwindows import find_elements  # type: ignore[import-not-found]
    HAS_PYWINAUTO = True
    PYWINAUTO_ERR = None
except Exception as e:
    Application = None  # type: ignore[assignment]
    find_elements = None  # type: ignore[assignment]
    HAS_PYWINAUTO = False
    PYWINAUTO_ERR = f"pywinauto 未安装: {type(e).__name__}: {e}"

try:
    import pygetwindow as gw  # type: ignore[import-not-found]
    HAS_PYWIN = True
    PYWIN_ERR = None
except Exception as e:
    gw = None  # type: ignore[assignment]
    HAS_PYWIN = False
    PYWIN_ERR = f"pygetwindow 未安装: {type(e).__name__}: {e}"


@dataclass
class WindowInfo:
    title: str
    handle: int
    left: int
    top: int
    width: int
    height: int
    is_minimized: bool = False
    is_maximized: bool = False
    backend: str = "pygetwindow"


def _ensure_any() -> None:
    if not HAS_PYWINAUTO and not HAS_PYWIN:
        raise RuntimeError(f"窗口依赖不可用: {PYWINAUTO_ERR} | {PYWIN_ERR}")


def list_windows(title_contains: Optional[str] = None, limit: int = 200) -> List[WindowInfo]:
    _ensure_any()
    out: List[WindowInfo] = []
    # 优先 pygetwindow（返回稳定的 visible window list）
    if HAS_PYWIN:
        try:
            for w in gw.getAllWindows():
                try:
                    title = w.title or ""
                    if title_contains and title_contains.lower() not in title.lower():
                        continue
                    info = WindowInfo(
                        title=title,
                        handle=int(w._hWnd),
                        left=int(w.left), top=int(w.top),
                        width=int(w.width), height=int(w.height),
                        is_minimized=bool(w.isMinimized),
                        is_maximized=bool(w.isMaximized),
                        backend="pygetwindow",
                    )
                    out.append(info)
                    if len(out) >= limit:
                        break
                except Exception:
                    continue
            return out
        except Exception:
            pass
    # 降级 pywinauto
    if HAS_PYWINAUTO:
        for el in find_elements(enabled_only=False, visible_only=True):
            try:
                if not hasattr(el, "title") or not el.title:
                    continue
                if title_contains and title_contains.lower() not in (el.title or "").lower():
                    continue
                info = WindowInfo(
                    title=el.title or "",
                    handle=int(el.handle),
                    left=int(getattr(el, "rect_left", 0)),
                    top=int(getattr(el, "rect_top", 0)),
                    width=int(getattr(el, "rect_right", 0) - getattr(el, "rect_left", 0)),
                    height=int(getattr(el, "rect_bottom", 0) - getattr(el, "rect_top", 0)),
                    backend="pywinauto",
                )
                out.append(info)
                if len(out) >= limit:
                    break
            except Exception:
                continue
    return out


def _gw_by_handle(handle: int):
    for w in gw.getAllWindows():
        try:
            if int(w._hWnd) == int(handle):
                return w
        except Exception:
            continue
    return None


def activate(handle: Optional[int] = None, title_contains: Optional[str] = None) -> WindowInfo:
    """激活指定窗口（置顶/前台）。优先级：handle > title_contains。"""
    _ensure_any()
    if handle is None and title_contains is None:
        raise ValueError("activate 需要 handle 或 title_contains 其一")

    if handle is None and title_contains:
        wins = list_windows(title_contains=title_contains, limit=1)
        if not wins:
            raise RuntimeError(f"找不到 title_contains={title_contains!r} 的窗口")
        handle = wins[0].handle

    if HAS_PYWIN:
        w = _gw_by_handle(int(handle))
        if w is None:
            raise RuntimeError(f"窗口 handle={handle} 不存在")
        try:
            if w.isMinimized:
                w.restore()
            w.activate()
        except Exception:
            pass
        return WindowInfo(
            title=w.title or "", handle=int(w._hWnd),
            left=int(w.left), top=int(w.top),
            width=int(w.width), height=int(w.height),
            is_minimized=bool(w.isMinimized), is_maximized=bool(w.isMaximized),
        )
    # pywinauto fallback
    app = Application(backend="uia").connect(handle=int(handle), timeout=5)
    win = app.window(handle=int(handle))
    win.set_focus()
    r = win.rectangle()
    return WindowInfo(
        title=win.window_text(), handle=int(handle),
        left=int(r.left), top=int(r.top),
        width=int(r.width()), height=int(r.height()),
        backend="pywinauto",
    )


def move(handle: int, left: int, top: int) -> WindowInfo:
    _ensure_any()
    if HAS_PYWIN:
        w = _gw_by_handle(int(handle))
        if w is None:
            raise RuntimeError(f"窗口 handle={handle} 不存在")
        w.moveTo(int(left), int(top))
        return activate(handle=int(w._hWnd))
    raise RuntimeError("pygetwindow 未装，move 暂不支持")


def resize(handle: int, width: int, height: int) -> WindowInfo:
    _ensure_any()
    if HAS_PYWIN:
        w = _gw_by_handle(int(handle))
        if w is None:
            raise RuntimeError(f"窗口 handle={handle} 不存在")
        w.resizeTo(int(width), int(height))
        return activate(handle=int(w._hWnd))
    raise RuntimeError("pygetwindow 未装，resize 暂不支持")


def minimize(handle: int) -> WindowInfo:
    _ensure_any()
    if HAS_PYWIN:
        w = _gw_by_handle(int(handle))
        if w is None:
            raise RuntimeError(f"窗口 handle={handle} 不存在")
        w.minimize()
        return WindowInfo(
            title=w.title or "", handle=int(w._hWnd),
            left=int(w.left), top=int(w.top),
            width=int(w.width), height=int(w.height),
            is_minimized=True,
        )
    raise RuntimeError("pygetwindow 未装")


def maximize(handle: int) -> WindowInfo:
    _ensure_any()
    if HAS_PYWIN:
        w = _gw_by_handle(int(handle))
        if w is None:
            raise RuntimeError(f"窗口 handle={handle} 不存在")
        w.maximize()
        return WindowInfo(
            title=w.title or "", handle=int(w._hWnd),
            left=int(w.left), top=int(w.top),
            width=int(w.width), height=int(w.height),
            is_maximized=True,
        )
    raise RuntimeError("pygetwindow 未装")


def window_to_dict(w: WindowInfo) -> dict:
    return asdict(w)
