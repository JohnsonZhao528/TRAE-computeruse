"""流程编排：按步骤 JSON/YAML 自动执行，支持重试/超时/条件点击/屏幕等待文本出现。
步骤 step.type 可选：
  - screenshot           {}
  - click                {mode: 'point'|'text'|'image', x,y/text/template_path, button/clicks}
  - type                 {text, mode: 'ascii'|'smart'|'paste', hotkey?}
  - press                {keys: str|list[str]}
  - wait                 {secs}
  - wait_text            {text, timeout_sec, interval_sec, min_confidence?}
  - wait_image           {template_path, threshold?=0.8, timeout_sec, interval_sec}
  - window_list          {title_contains?} → 写入 context['windows']
  - window_activate      {handle?|title_contains?} → context['active']
  - ocr                  {region? [x1,y1,w,h]} → context['ocr_boxes']
  - flow                 {path: 'flows/xxx.yaml', vars?} 子流程
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import yaml
from tenacity import retry, stop_after_delay, wait_fixed, retry_if_result

from . import mouse, keyboard, window, finder
from . import ocr_engine as ocr  # 避免 import 循环


FLOWS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "flows"))


@dataclass
class StepResult:
    idx: int
    type: str
    ok: bool
    message: str = ""
    data: Any = None
    elapsed_ms: int = 0


@dataclass
class FlowRunResult:
    flow_path: str
    ok: bool
    steps: List[StepResult] = field(default_factory=list)
    total_ms: int = 0
    error: Optional[str] = None


# ======================================================================
# 基础等待 + 条件等待（用 tenacity 实现 retry）
# ======================================================================
def _wait_text(
    target: str, timeout: float, interval: float = 0.5,
    region: Optional[List[int]] = None, min_confidence: float = 0.5,
) -> List[ocr.OCRBox]:
    """等待屏幕出现指定文本，超时抛 RuntimeError。"""
    @retry(
        reraise=True,
        stop=stop_after_delay(timeout),
        wait=wait_fixed(interval),
        retry=retry_if_result(lambda x: x is None),
    )
    def _poll():
        if region is None:
            _, rgb = finder.screenshot(return_np=True)  # type: ignore[assignment, misc]
        else:
            x1, y1, w, h = region
            _, rgb = finder.screenshot(region=(x1, y1, w, h), return_np=True)  # type: ignore[assignment, misc]
        boxes = ocr.recognize(rgb, min_confidence=min_confidence)
        hits = ocr.find_text(boxes, target)
        return hits if hits else None

    return _poll()  # type: ignore[return-value]


def _wait_image(
    template_path: str, timeout: float, interval: float = 0.5,
    threshold: float = 0.8,
) -> List[finder.MatchResult]:
    @retry(
        reraise=True,
        stop=stop_after_delay(timeout),
        wait=wait_fixed(interval),
        retry=retry_if_result(lambda x: x is None),
    )
    def _poll():
        _, rgb = finder.screenshot(return_np=True)  # type: ignore[assignment, misc]
        hits = finder.find_template(template_path, screen_rgb=rgb, threshold=threshold)
        return hits if hits else None

    return _poll()  # type: ignore[return-value]


# ======================================================================
# 单步执行
# ======================================================================
def _run_step(idx: int, step: Dict[str, Any], ctx: Dict[str, Any]) -> StepResult:
    t0 = time.time()
    typ = str(step.get("type", "")).lower()
    try:
        if typ == "screenshot":
            save_path = step.get("save_path")
            region = step.get("region")  # [x1,y1,w,h] optional
            region_t = tuple(region) if region else None
            shot = finder.screenshot(region=region_t, save_path=save_path)
            return StepResult(idx, typ, True, data={"path": shot.path, "w": shot.width, "h": shot.height},
                              elapsed_ms=int((time.time() - t0) * 1000))

        if typ == "click":
            mode = str(step.get("mode", "point")).lower()
            if mode == "point":
                x, y = int(step["x"]), int(step["y"])
                mouse.click(x, y,
                            button=step.get("button", "left"),
                            clicks=int(step.get("clicks", 1)),
                            interval=float(step.get("interval", 0.05)))
                return StepResult(idx, typ, True, f"clicked ({x},{y})",
                                  elapsed_ms=int((time.time() - t0) * 1000))
            if mode == "text":
                text = step["text"]
                timeout = float(step.get("timeout_sec", 10.0))
                hits = _wait_text(text, timeout=timeout,
                                  interval=float(step.get("interval_sec", 0.5)),
                                  min_confidence=float(step.get("min_confidence", 0.5)))
                target_box = hits[0]
                cx, cy = target_box.center
                mouse.click(cx, cy,
                            button=step.get("button", "left"),
                            clicks=int(step.get("clicks", 1)))
                return StepResult(idx, typ, True,
                                  f"按文字点击 {text!r} 于 ({cx},{cy}) conf={target_box.confidence:.3f}",
                                  data=ocr.box_to_dict(target_box),
                                  elapsed_ms=int((time.time() - t0) * 1000))
            if mode == "image":
                tpath = step["template_path"]
                threshold = float(step.get("threshold", 0.8))
                timeout = float(step.get("timeout_sec", 15.0))
                hits = _wait_image(tpath, timeout=timeout,
                                   interval=float(step.get("interval_sec", 0.5)),
                                   threshold=threshold)
                m = hits[0]
                mouse.click(m.x, m.y,
                            button=step.get("button", "left"),
                            clicks=int(step.get("clicks", 1)))
                return StepResult(idx, typ, True,
                                  f"按模板点击 {os.path.basename(tpath)} 于 ({m.x},{m.y}) conf={m.confidence:.3f}",
                                  data=finder.match_to_dict(m),
                                  elapsed_ms=int((time.time() - t0) * 1000))
            raise ValueError(f"未知 click.mode: {mode}")

        if typ == "type":
            mode = str(step.get("mode", "smart")).lower()
            text = str(step["text"])
            if mode == "ascii":
                keyboard.type_ascii(text, interval=float(step.get("interval", 0.0)))
            elif mode == "paste":
                hk = step.get("hotkey")  # ["ctrl","shift","v"] 这类
                keyboard.type_text(text, paste_hotkey=list(hk) if hk else None)
            else:
                keyboard.write(text, interval=float(step.get("interval", 0.02)))
            return StepResult(idx, typ, True, f"输入 {len(text)} chars",
                              elapsed_ms=int((time.time() - t0) * 1000))

        if typ == "press":
            keys = step.get("keys")
            presses = int(step.get("presses", 1))
            if isinstance(keys, list):
                keyboard.press([str(k) for k in keys], presses=presses)
            else:
                keyboard.press(str(keys), presses=presses)
            return StepResult(idx, typ, True, elapsed_ms=int((time.time() - t0) * 1000))

        if typ == "wait":
            sec = float(step.get("secs", 0.5))
            mouse.sleep(sec)
            return StepResult(idx, typ, True, f"sleep {sec}s",
                              elapsed_ms=int((time.time() - t0) * 1000))

        if typ == "wait_text":
            text = step["text"]
            hits = _wait_text(text,
                              timeout=float(step.get("timeout_sec", 15.0)),
                              interval=float(step.get("interval_sec", 0.5)),
                              region=step.get("region"),
                              min_confidence=float(step.get("min_confidence", 0.5)))
            ctx["last_ocr_boxes"] = [ocr.box_to_dict(x) for x in hits]
            return StepResult(idx, typ, True, f"等到 {text!r} 命中 {len(hits)} 条",
                              data=ctx["last_ocr_boxes"][:5],
                              elapsed_ms=int((time.time() - t0) * 1000))

        if typ == "wait_image":
            hits = _wait_image(step["template_path"],
                               timeout=float(step.get("timeout_sec", 20.0)),
                               interval=float(step.get("interval_sec", 0.5)),
                               threshold=float(step.get("threshold", 0.8)))
            ctx["last_matches"] = [finder.match_to_dict(x) for x in hits]
            return StepResult(idx, typ, True,
                              f"等到模板 {os.path.basename(step['template_path'])} 命中 {len(hits)} 条",
                              data=ctx["last_matches"][:3],
                              elapsed_ms=int((time.time() - t0) * 1000))

        if typ == "window_list":
            wins = window.list_windows(title_contains=step.get("title_contains"),
                                       limit=int(step.get("limit", 200)))
            ctx["windows"] = [window.window_to_dict(w) for w in wins]
            return StepResult(idx, typ, True, f"找到 {len(wins)} 窗口",
                              data=ctx["windows"][:20],
                              elapsed_ms=int((time.time() - t0) * 1000))

        if typ == "window_activate":
            w = window.activate(handle=step.get("handle"),
                                title_contains=step.get("title_contains"))
            ctx["active_window"] = window.window_to_dict(w)
            return StepResult(idx, typ, True,
                              f"激活窗口 {w.title!r} handle={w.handle}",
                              data=ctx["active_window"],
                              elapsed_ms=int((time.time() - t0) * 1000))

        if typ == "ocr":
            region = step.get("region")  # [x1,y1,w,h]
            region_t = tuple(region) if region else None
            _, rgb = finder.screenshot(region=region_t, return_np=True)  # type: ignore[assignment, misc]
            boxes = ocr.recognize(rgb, min_confidence=float(step.get("min_confidence", 0.5)))
            ctx["ocr_boxes"] = [ocr.box_to_dict(b) for b in boxes]
            return StepResult(idx, typ, True, f"OCR {len(boxes)} 条",
                              data=ctx["ocr_boxes"][:50],
                              elapsed_ms=int((time.time() - t0) * 1000))

        if typ == "flow":
            sub = run_flow(path=step["path"], variables=step.get("variables"), _parent_ctx=ctx)
            return StepResult(idx, typ, sub.ok,
                              message=sub.error or f"子流程 {len(sub.steps)} 步",
                              data={"steps": [{"idx": s.idx, "type": s.type, "ok": s.ok} for s in sub.steps],
                                    "total_ms": sub.total_ms},
                              elapsed_ms=sub.total_ms)

        raise ValueError(f"未知 step.type: {typ}")

    except Exception as e:
        return StepResult(idx, typ, False, f"{type(e).__name__}: {e}",
                          elapsed_ms=int((time.time() - t0) * 1000))


# ======================================================================
# 流程加载与执行
# ======================================================================
def _load_steps(path: str) -> List[Dict[str, Any]]:
    if not os.path.isabs(path):
        p1 = os.path.join(FLOWS_DIR, path)
        p2 = os.path.abspath(path)
        path = p1 if os.path.exists(p1) else p2
    with open(path, "r", encoding="utf-8") as f:
        doc = yaml.safe_load(f) or {}
    steps = doc.get("steps") or doc
    if not isinstance(steps, list):
        raise ValueError(f"流程文件 {path} 必须是 list(steps) 或 {{steps:[...]}}")
    return steps


def run_flow(
    path: str,
    variables: Optional[Dict[str, Any]] = None,
    _parent_ctx: Optional[Dict[str, Any]] = None,
    fail_fast: bool = True,
) -> FlowRunResult:
    t0 = time.time()
    ctx: Dict[str, Any] = {"vars": dict(variables or {})}
    if _parent_ctx is not None:
        ctx.update(_parent_ctx)
    try:
        steps_cfg = _load_steps(path)
    except Exception as e:
        return FlowRunResult(flow_path=path, ok=False, error=f"加载流程失败: {type(e).__name__}: {e}",
                             total_ms=int((time.time() - t0) * 1000))

    results: List[StepResult] = []
    for i, s in enumerate(steps_cfg):
        r = _run_step(i, s, ctx)
        results.append(r)
        if not r.ok and fail_fast:
            total = int((time.time() - t0) * 1000)
            return FlowRunResult(flow_path=path, ok=False,
                                 error=f"第 {i} 步({r.type}) 失败: {r.message}",
                                 steps=results, total_ms=total)
    return FlowRunResult(flow_path=path, ok=True, steps=results,
                         total_ms=int((time.time() - t0) * 1000))
