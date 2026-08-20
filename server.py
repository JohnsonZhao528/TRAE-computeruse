"""TRAE-computeruse：FastAPI 服务端。
暴露 7 个原子 API + /flow 编排：
  GET  /health                           健康检查 + 能力开关（HAS_MOUSE/KEYBOARD/OCR/FINDER/WINDOW）
  GET  /mouse/info                       屏幕尺寸 + 当前鼠标位置
  POST /mouse/click                      坐标 / 文字 / 模板图 三种点击模式
  POST /mouse/scroll,POST /mouse/drag    滚动 / 拖拽
  POST /keyboard/press,POST /keyboard/type
  POST /window/list,POST /window/activate,POST /window/move,POST /window/resize,...
  POST /screenshot                       截图并保存（可选裁剪区域）
  POST /ocr                              对最新截图或指定图 OCR（返回结构化 box）
  POST /find_image                       在屏幕里按模板图找按钮位置
  POST /flow/run                         按 JSON/YAML 步骤或指定流程文件自动执行

  Swagger: http://host:port/docs
"""
from __future__ import annotations

import argparse
import os
import time
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from core import mouse, keyboard, window, finder
from core import ocr_engine as ocr
from core.flow import run_flow, FlowRunResult, StepResult
from core.finder import MatchResult, ScreenshotResult


# ======================================================================
# 启动时：依赖自检（按可选依赖导入成功与否打上 HAS_XXX 开关）
# ======================================================================
CAPABILITIES: Dict[str, Any] = {}


def _refresh_caps() -> Dict[str, Any]:
    caps: Dict[str, Any] = {
        "HAS_MOUSE": False,
        "HAS_KEYBOARD": False,
        "HAS_WINDOW": False,
        "HAS_FINDER": False,
        "HAS_OCR": False,
        "MOUSE_IMPORT_ERR": None,
        "KEYBOARD_IMPORT_ERR": None,
        "WINDOW_IMPORT_ERR": None,
        "FINDER_IMPORT_ERR": None,
        "OCR_IMPORT_ERR": None,
    }
    try:
        from core.mouse import HAS_MOUSE, IMPORT_ERR
        caps["HAS_MOUSE"] = HAS_MOUSE
        caps["MOUSE_IMPORT_ERR"] = IMPORT_ERR
    except Exception as e:
        caps["MOUSE_IMPORT_ERR"] = f"{type(e).__name__}: {e}"
    try:
        from core.keyboard import HAS_KEYBOARD, IMPORT_ERR
        caps["HAS_KEYBOARD"] = HAS_KEYBOARD
        caps["KEYBOARD_IMPORT_ERR"] = IMPORT_ERR
    except Exception as e:
        caps["KEYBOARD_IMPORT_ERR"] = f"{type(e).__name__}: {e}"
    try:
        from core.window import HAS_PYWINAUTO, HAS_PYWIN, PYWINAUTO_ERR, PYWIN_ERR
        caps["HAS_WINDOW"] = bool(HAS_PYWINAUTO or HAS_PYWIN)
        caps["WINDOW_IMPORT_ERR"] = (
            None if caps["HAS_WINDOW"] else f"pywinauto_err={PYWINAUTO_ERR}; pygetwindow_err={PYWIN_ERR}"
        )
    except Exception as e:
        caps["WINDOW_IMPORT_ERR"] = f"{type(e).__name__}: {e}"
    try:
        from core.finder import HAS_FINDER, IMPORT_ERR
        caps["HAS_FINDER"] = HAS_FINDER
        caps["FINDER_IMPORT_ERR"] = IMPORT_ERR
    except Exception as e:
        caps["FINDER_IMPORT_ERR"] = f"{type(e).__name__}: {e}"
    try:
        from core.ocr_engine import _HAS_PADDLE, IMPORT_ERR
        caps["HAS_OCR"] = _HAS_PADDLE
        caps["OCR_IMPORT_ERR"] = IMPORT_ERR
    except Exception as e:
        caps["OCR_IMPORT_ERR"] = f"{type(e).__name__}: {e}"
    return caps


@asynccontextmanager
async def lifespan(app: FastAPI):
    global CAPABILITIES
    CAPABILITIES = _refresh_caps()
    yield


app = FastAPI(
    title="TRAE-computeruse API",
    description="Windows 桌面级 GUI 自动化：鼠标/键盘/OCR/图像找图/窗口管理/流程编排。",
    version="0.1.0",
    lifespan=lifespan,
)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


def _require(flag: str, err_key: str) -> None:
    if not CAPABILITIES.get(flag):
        raise HTTPException(status_code=503,
                            detail=f"能力 {flag} 不可用: {CAPABILITIES.get(err_key)}")


# ======================================================================
# Pydantic Schema
# ======================================================================
class ClickReq(BaseModel):
    mode: str = Field("point", description="point/text/image 三选一")
    # point 模式
    x: Optional[int] = None
    y: Optional[int] = None
    button: str = "left"  # left/right/middle
    clicks: int = 1
    interval: float = 0.05
    # text 模式：先 OCR 找文字再点中心
    text: Optional[str] = None
    timeout_sec: float = 10.0
    interval_sec: float = 0.5
    min_confidence: float = 0.5
    # image 模式：先截屏幕，按 template_path 找
    template_path: Optional[str] = None
    threshold: float = 0.8


class ScrollReq(BaseModel):
    amount: int
    x: Optional[int] = None
    y: Optional[int] = None


class DragReq(BaseModel):
    x: int
    y: int
    rel: bool = False      # True=dragRel, False=dragTo
    duration: float = 0.3
    button: str = "left"


class TypeReq(BaseModel):
    text: str
    mode: str = Field("smart", description="ascii/smart/paste")
    interval: float = 0.02
    hotkey: Optional[List[str]] = None


class PressReq(BaseModel):
    keys: Any = Field(..., description="字符串（enter）或列表（['ctrl','c']）")
    presses: int = 1


class WindowListReq(BaseModel):
    title_contains: Optional[str] = None
    limit: int = 200


class WindowActivateReq(BaseModel):
    handle: Optional[int] = None
    title_contains: Optional[str] = None


class WindowMoveReq(BaseModel):
    handle: int
    left: int
    top: int


class WindowResizeReq(BaseModel):
    handle: int
    width: int
    height: int


class ShotReq(BaseModel):
    monitor: int = -1
    region: Optional[List[int]] = Field(None, description="可选裁剪区 [x1,y1,w,h]，长度 4")
    save_path: Optional[str] = None


class OCRReq(BaseModel):
    image_path: Optional[str] = Field(None, description="为空=用当前屏幕截图，否则指定本地绝对路径")
    region: Optional[List[int]] = Field(None, description="选 [x1,y1,w,h] 先裁再识别")
    min_confidence: float = 0.5


class FindImageReq(BaseModel):
    template_path: str
    threshold: float = 0.8
    max_matches: int = 10
    nms_threshold: float = 0.4


class FlowRunReq(BaseModel):
    path: Optional[str] = Field(None, description="流程 YAML/JSON 路径，flows/xxx.yaml 或绝对路径")
    steps: Optional[List[Dict[str, Any]]] = Field(None, description="不传 path 时可直接传 steps 列表")
    variables: Optional[Dict[str, Any]] = None
    fail_fast: bool = True


# ======================================================================
# Helper
# ======================================================================
def _result_step_dict(s: StepResult) -> Dict[str, Any]:
    return {
        "idx": s.idx, "type": s.type, "ok": s.ok, "message": s.message,
        "data": s.data, "elapsed_ms": s.elapsed_ms,
    }


def _result_flow_dict(r: FlowRunResult) -> Dict[str, Any]:
    return {
        "flow_path": r.flow_path, "ok": r.ok,
        "steps": [_result_step_dict(s) for s in r.steps],
        "total_ms": r.total_ms, "error": r.error,
    }


# ======================================================================
# 路由
# ======================================================================
@app.get("/health")
def health():
    return {"status": "ok", "time": int(time.time() * 1000),
            "capabilities": CAPABILITIES}


# ---------- Mouse ----------
@app.get("/mouse/info")
def mouse_info():
    _require("HAS_MOUSE", "MOUSE_IMPORT_ERR")
    w, h = mouse.size()
    p = mouse.position()
    return {"screen_size": [w, h], "cursor": [p.x, p.y]}


@app.post("/mouse/click")
def mouse_click(req: ClickReq):
    _require("HAS_MOUSE", "MOUSE_IMPORT_ERR")
    mode = req.mode.lower()
    try:
        if mode == "point":
            if req.x is None or req.y is None:
                raise HTTPException(status_code=400, detail="point 模式必须传 x/y")
            p = mouse.click(req.x, req.y, button=req.button, clicks=req.clicks, interval=req.interval)
            return {"mode": mode, "cursor": [p.x, p.y]}
        if mode == "text":
            _require("HAS_OCR", "OCR_IMPORT_ERR")
            if not req.text:
                raise HTTPException(status_code=400, detail="text 模式必须传 text")
            from core.flow import _wait_text
            hits = _wait_text(req.text, timeout=req.timeout_sec, interval=req.interval_sec,
                              min_confidence=req.min_confidence)
            box = hits[0]
            cx, cy = box.center
            p = mouse.click(cx, cy, button=req.button, clicks=req.clicks, interval=req.interval)
            return {"mode": mode, "matched": ocr.box_to_dict(box), "cursor": [p.x, p.y]}
        if mode == "image":
            _require("HAS_FINDER", "FINDER_IMPORT_ERR")
            if not req.template_path:
                raise HTTPException(status_code=400, detail="image 模式必须传 template_path")
            from core.flow import _wait_image
            hits = _wait_image(req.template_path, timeout=req.timeout_sec,
                               interval=req.interval_sec, threshold=req.threshold)
            m = hits[0]
            p = mouse.click(m.x, m.y, button=req.button, clicks=req.clicks, interval=req.interval)
            return {"mode": mode, "matched": finder.match_to_dict(m), "cursor": [p.x, p.y]}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"{type(e).__name__}: {e}")
    raise HTTPException(status_code=400, detail=f"未知 mode: {req.mode}")


@app.post("/mouse/scroll")
def mouse_scroll(req: ScrollReq):
    _require("HAS_MOUSE", "MOUSE_IMPORT_ERR")
    p = mouse.scroll(req.amount, x=req.x, y=req.y)
    return {"cursor": [p.x, p.y], "amount": req.amount}


@app.post("/mouse/drag")
def mouse_drag(req: DragReq):
    _require("HAS_MOUSE", "MOUSE_IMPORT_ERR")
    if req.rel:
        p = mouse.drag_rel(req.x, req.y, duration=req.duration, button=req.button)
    else:
        p = mouse.drag_to(req.x, req.y, duration=req.duration, button=req.button)
    return {"cursor": [p.x, p.y], "rel": req.rel}


# ---------- Keyboard ----------
@app.post("/keyboard/press")
def kb_press(req: PressReq):
    _require("HAS_KEYBOARD", "KEYBOARD_IMPORT_ERR")
    try:
        keyboard.press(req.keys, presses=req.presses)
        return {"ok": True}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"{type(e).__name__}: {e}")


@app.post("/keyboard/type")
def kb_type(req: TypeReq):
    _require("HAS_KEYBOARD", "KEYBOARD_IMPORT_ERR")
    try:
        m = req.mode.lower()
        if m == "ascii":
            keyboard.type_ascii(req.text, interval=req.interval)
        elif m == "paste":
            keyboard.type_text(req.text, paste_hotkey=list(req.hotkey) if req.hotkey else None)
        else:
            keyboard.write(req.text, interval=req.interval)
        return {"ok": True, "chars": len(req.text), "mode": m}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"{type(e).__name__}: {e}")


# ---------- Window ----------
@app.post("/window/list")
def win_list(req: WindowListReq):
    _require("HAS_WINDOW", "WINDOW_IMPORT_ERR")
    try:
        wins = window.list_windows(title_contains=req.title_contains, limit=req.limit)
        return {"count": len(wins), "items": [window.window_to_dict(w) for w in wins]}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"{type(e).__name__}: {e}")


@app.post("/window/activate")
def win_activate(req: WindowActivateReq):
    _require("HAS_WINDOW", "WINDOW_IMPORT_ERR")
    try:
        w = window.activate(handle=req.handle, title_contains=req.title_contains)
        return window.window_to_dict(w)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"{type(e).__name__}: {e}")


@app.post("/window/move")
def win_move(req: WindowMoveReq):
    _require("HAS_WINDOW", "WINDOW_IMPORT_ERR")
    try:
        w = window.move(req.handle, req.left, req.top)
        return window.window_to_dict(w)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"{type(e).__name__}: {e}")


@app.post("/window/resize")
def win_resize(req: WindowResizeReq):
    _require("HAS_WINDOW", "WINDOW_IMPORT_ERR")
    try:
        w = window.resize(req.handle, req.width, req.height)
        return window.window_to_dict(w)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"{type(e).__name__}: {e}")


@app.post("/window/minimize")
def win_min(req: WindowActivateReq):
    _require("HAS_WINDOW", "WINDOW_IMPORT_ERR")
    try:
        w = window.minimize(req.handle) if req.handle else window.minimize(
            window.activate(title_contains=req.title_contains).handle
        )
        return window.window_to_dict(w)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"{type(e).__name__}: {e}")


@app.post("/window/maximize")
def win_max(req: WindowActivateReq):
    _require("HAS_WINDOW", "WINDOW_IMPORT_ERR")
    try:
        w = window.maximize(req.handle) if req.handle else window.maximize(
            window.activate(title_contains=req.title_contains).handle
        )
        return window.window_to_dict(w)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"{type(e).__name__}: {e}")


# ---------- Screenshot / OCR / FindImage ----------
@app.post("/screenshot")
def shot(req: ShotReq):
    _require("HAS_FINDER", "FINDER_IMPORT_ERR")
    if req.region and len(req.region) != 4:
        raise HTTPException(status_code=400, detail="region 必须 4 项 [x1,y1,w,h]")
    try:
        region_t = tuple(req.region) if req.region else None
        r: ScreenshotResult = finder.screenshot(
            monitor=req.monitor, region=region_t, save_path=req.save_path
        )
        return {
            "path": r.path, "size": [r.width, r.height],
            "monitor": r.monitor, "elapsed_ms": r.elapsed_ms,
            "region": r.region,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"{type(e).__name__}: {e}")


@app.post("/ocr")
def do_ocr(req: OCRReq):
    _require("HAS_OCR", "OCR_IMPORT_ERR")
    _require("HAS_FINDER", "FINDER_IMPORT_ERR")
    if req.region and len(req.region) != 4:
        raise HTTPException(status_code=400, detail="region 必须 4 项 [x1,y1,w,h]")
    try:
        if req.image_path:
            rgb = finder.load_image_rgb(req.image_path)
        else:
            region_t = tuple(req.region) if req.region else None
            _, rgb = finder.screenshot(region=region_t, return_np=True)
        boxes = ocr.recognize(rgb, min_confidence=req.min_confidence)
        return {"count": len(boxes), "items": [ocr.box_to_dict(b) for b in boxes]}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"{type(e).__name__}: {e}")


@app.post("/find_image")
def find(req: FindImageReq):
    _require("HAS_FINDER", "FINDER_IMPORT_ERR")
    try:
        hits: List[MatchResult] = finder.find_template(
            template_path=req.template_path,
            threshold=req.threshold,
            max_matches=req.max_matches,
            nms_threshold=req.nms_threshold,
        )
        return {"count": len(hits), "items": [finder.match_to_dict(m) for m in hits]}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"{type(e).__name__}: {e}")


# ---------- Flow ----------
@app.post("/flow/run")
def flow_run(req: FlowRunReq):
    if not req.path and not req.steps:
        raise HTTPException(status_code=400, detail="path 或 steps 必须传一个")
    # steps 直接传时，写到临时 yaml 文件调 run_flow
    flow_path: str = req.path or ""
    try:
        if req.path:
            r = run_flow(req.path, variables=req.variables, fail_fast=req.fail_fast)
            return _result_flow_dict(r)
        import tempfile, yaml
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False, encoding="utf-8") as f:
            yaml.safe_dump({"steps": req.steps}, f, allow_unicode=True)
            flow_path = f.name
        r = run_flow(flow_path, variables=req.variables, fail_fast=req.fail_fast)
        return _result_flow_dict(r)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"{type(e).__name__}: {e}")
    finally:
        if flow_path and flow_path.startswith(tempfile.gettempdir()) and os.path.exists(flow_path):
            try:
                os.remove(flow_path)
            except Exception:
                pass


# ======================================================================
# CLI 入口
# ======================================================================
def main() -> None:
    import uvicorn
    parser = argparse.ArgumentParser(description="TRAE-computeruse server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18765)
    parser.add_argument("--reload", action="store_true")
    args = parser.parse_args()
    print(f"[TRAE-computeruse] serving at http://{args.host}:{args.port}  (Swagger /docs)")
    uvicorn.run("server:app", host=args.host, port=int(args.port), reload=bool(args.reload))


if __name__ == "__main__":
    main()
