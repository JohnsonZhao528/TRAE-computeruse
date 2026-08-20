"""截图（mss 高速）+ 模板匹配找按钮（OpenCV）。
无 OCR 时也能靠「先截一张按钮模板 → 再在屏幕里找位置点击」工作。
"""
from __future__ import annotations

import os
import time
from dataclasses import asdict, dataclass
from typing import List, Optional, Tuple

try:
    import mss
    import numpy as np
    import cv2
    from PIL import Image
    HAS_FINDER = True
    IMPORT_ERR = None
except Exception as e:
    mss = None  # type: ignore[assignment]
    np = None  # type: ignore[assignment]
    cv2 = None  # type: ignore[assignment]
    Image = None  # type: ignore[assignment]
    HAS_FINDER = False
    IMPORT_ERR = f"mss / numpy / opencv-python / Pillow 未安装: {type(e).__name__}: {e}"


DEFAULT_SCREENSHOTS_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "screenshots")
)
DEFAULT_TEMPLATES_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "templates")
)
os.makedirs(DEFAULT_SCREENSHOTS_DIR, exist_ok=True)
os.makedirs(DEFAULT_TEMPLATES_DIR, exist_ok=True)


@dataclass
class ScreenshotResult:
    path: str
    width: int
    height: int
    monitor: int
    elapsed_ms: int
    region: Optional[List[int]] = None  # [x1,y1,x2,y2] if cropped


@dataclass
class MatchResult:
    x: int          # 中心点 x
    y: int          # 中心点 y
    confidence: float  # TM_CCOEFF_NORMED ∈ [0,1]
    top_left: List[int]
    width: int
    height: int
    template_name: str


def _check() -> None:
    if not HAS_FINDER:
        raise RuntimeError(IMPORT_ERR)


# ======================================================================
# 截图
# ======================================================================
def screenshot(
    monitor: int = -1,  # -1: 全显示器拼接；0: 所有显示器逐张；1~n: 具体显示器
    region: Optional[Tuple[int, int, int, int]] = None,  # (x1, y1, w, h)
    save_path: Optional[str] = None,
    save_format: str = "png",
    return_np: bool = False,
) -> ScreenshotResult | Tuple[ScreenshotResult, np.ndarray]:
    """高速截图。默认保存到 screenshots/ 目录，文件名带时间戳。"""
    _check()
    t0 = time.time()
    with mss.mss() as sct:
        if region is not None:
            x, y, w, h = region
            shot = sct.grab({"left": int(x), "top": int(y), "width": int(w), "height": int(h)})
        else:
            mon = sct.monitors[int(monitor)]
            shot = sct.grab(mon)

        w, h = shot.width, shot.height
        arr = np.array(shot, dtype=np.uint8)  # BGRA H×W×4
        rgb = cv2.cvtColor(arr, cv2.COLOR_BGRA2RGB)

        if save_path is None:
            fname = time.strftime(f"shot_%Y%m%d_%H%M%S_{int(time.time()*1000)%1000:03d}.{save_format.lstrip('.')}")
            save_path = os.path.join(DEFAULT_SCREENSHOTS_DIR, fname)
        os.makedirs(os.path.dirname(save_path) or ".", exist_ok=True)
        Image.fromarray(rgb).save(save_path)

    res = ScreenshotResult(
        path=save_path, width=int(w), height=int(h),
        monitor=int(monitor),
        elapsed_ms=int((time.time() - t0) * 1000),
        region=None if region is None else [int(region[0]), int(region[1]),
                                            int(region[0]) + int(region[2]),
                                            int(region[1]) + int(region[3])],
    )
    if return_np:
        return res, rgb
    return res


def load_image_rgb(path: str) -> np.ndarray:
    _check()
    img = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise RuntimeError(f"无法读取图片 {path}")
    return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)


# ======================================================================
# 模板匹配 + NMS 去重
# ======================================================================
def _nms(boxes, confidences, score_threshold=0.7, nms_threshold=0.4):
    boxes_nms = [[b[0], b[1], b[2] - b[0], b[3] - b[1]] for b in boxes]  # xywh
    indices = cv2.dnn.NMSBoxes(boxes_nms, confidences, score_threshold, nms_threshold)
    if hasattr(indices, "flatten"):
        return indices.flatten().tolist()
    return list(indices)


def find_template(
    template_path: str,
    screen_rgb: Optional[np.ndarray] = None,
    threshold: float = 0.8,
    max_matches: int = 10,
    nms_threshold: float = 0.4,
) -> List[MatchResult]:
    """在屏幕里按模板图（按钮小截图）找位置。
    返回按 confidence 降序、NMS 去重后的前 max_matches 个中心点坐标。
    """
    _check()
    if screen_rgb is None:
        _, screen_rgb = screenshot(return_np=True)  # type: ignore[assignment]

    tmpl = load_image_rgb(template_path)
    th, tw = tmpl.shape[:2]
    sh, sw = screen_rgb.shape[:2]
    if th > sh or tw > sw:
        return []

    # OpenCV TM_CCOEFF_NORMED：亮度变化鲁棒，置信度 ∈ [-1,1]
    res = cv2.matchTemplate(screen_rgb, tmpl, cv2.TM_CCOEFF_NORMED)
    ys, xs = np.where(res >= float(threshold))

    if len(xs) == 0:
        return []

    boxes = []
    confs = []
    for x, y in zip(xs.tolist(), ys.tolist()):
        boxes.append([int(x), int(y), int(x + tw), int(y + th)])
        confs.append(float(res[y, x]))

    picks = _nms(boxes, confs, score_threshold=float(threshold), nms_threshold=float(nms_threshold))
    out: List[MatchResult] = []
    for i in picks:
        x1, y1, x2, y2 = boxes[i]
        conf = confs[i]
        out.append(MatchResult(
            x=(x1 + x2) // 2,
            y=(y1 + y2) // 2,
            confidence=float(conf),
            top_left=[int(x1), int(y1)],
            width=int(x2 - x1),
            height=int(y2 - y1),
            template_name=os.path.basename(template_path),
        ))
        if len(out) >= int(max_matches):
            break
    out.sort(key=lambda m: m.confidence, reverse=True)
    return out


def match_to_dict(m: MatchResult) -> dict:
    return asdict(m)
