"""OCR 引擎封装：PaddleOCR 轻量中文模型。
设计要点（来自项目 1436790 / 510917 经验）：
  - 可选依赖兜底：HAS_OCR=false 时不崩，server 返回 503。
  - 统一返回结构 {text, confidence, bbox:[x1,y1,x2,y2]}，上层不感知具体 OCR 引擎。
  - 轻量模型：use_angle_cls=False（不做方向分类省 50% 时间）+ Paddle 原生日志抑制。
  - 首启模型下载：默认放 ~/.paddleocr 不进仓库，install 可跳过。
"""
from __future__ import annotations

import logging
import os
from dataclasses import asdict, dataclass
from typing import List, Optional, Tuple

# Paddle 巨多 INFO 日志，启动前抑制
for _lname in ("paddle", "paddleocr", "ppocr"):
    try:
        logging.getLogger(_lname).setLevel(logging.WARN)
    except Exception:
        pass
os.environ.setdefault("GLOG_minloglevel", "2")
os.environ.setdefault("KMP_AFFINITY", "norespect")  # 避免多线程亲和性告警

HAS_OCR = False
IMPORT_ERR: Optional[str] = None
_READER = None  # 懒加载单例

try:
    from paddleocr import PaddleOCR  # type: ignore[import-not-found]
    import numpy as np
    _HAS_PADDLE = True
    IMPORT_ERR = None
except Exception as e:
    PaddleOCR = None  # type: ignore[assignment]
    np = None  # type: ignore[assignment]
    _HAS_PADDLE = False
    IMPORT_ERR = f"PaddleOCR / numpy 未安装: {type(e).__name__}: {e}"


@dataclass
class OCRBox:
    text: str
    confidence: float
    bbox: List[int]  # [x1, y1, x2, y2] 左上右下
    center: List[int]  # [cx, cy] 便于点击


def get_reader(lang: str = "ch"):
    """懒加载 PaddleOCR 单例：轻量模型 + 不做方向分类。"""
    global _READER, HAS_OCR
    if _READER is not None:
        return _READER
    if not _HAS_PADDLE:
        raise RuntimeError(IMPORT_ERR)
    try:
        # 轻量中文：默认下载 ch_PP-OCRv4_det / ch_PP-OCRv4_rec
        _READER = PaddleOCR(
            use_angle_cls=False,
            lang=lang,
            show_log=False,
            det_limit_side_len=1920,  # 1080p 友好，默认 960 太小会糊
        )
        HAS_OCR = True
    except Exception as e:
        raise RuntimeError(f"PaddleOCR 初始化失败: {type(e).__name__}: {e}") from e
    return _READER


def _bbox_x1y1x2y2(points: List[List[float]]) -> List[int]:
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return [int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys))]


def recognize(
    image_rgb: np.ndarray,
    lang: str = "ch",
    min_confidence: float = 0.5,
) -> List[OCRBox]:
    """主接口：输入 H×W×3 RGB，返回结构化 OCR 列表（含中心点便于 click）。"""
    if not _HAS_PADDLE:
        raise RuntimeError(IMPORT_ERR)
    reader = get_reader(lang=lang)
    # PaddleOCR 2.7.x 返回 list of (lines)，每行是 [[bbox4], [text, conf]]
    raw = reader.ocr(image_rgb, cls=False)
    boxes: List[OCRBox] = []
    if not raw:
        return boxes
    # PaddleOCR 某些版本套两层 list，拍扁
    first = raw[0] if isinstance(raw[0], list) else raw
    for line in first:
        try:
            pts, (text, conf) = line[0], line[1]
            if (conf or 0) < min_confidence:
                continue
            bb = _bbox_x1y1x2y2(pts)
            cx = (bb[0] + bb[2]) // 2
            cy = (bb[1] + bb[3]) // 2
            boxes.append(OCRBox(
                text=str(text),
                confidence=float(conf or 0),
                bbox=bb,
                center=[cx, cy],
            ))
        except Exception:
            continue
    return boxes


def find_text(
    boxes: List[OCRBox],
    target: str,
    case_sensitive: bool = False,
    fuzzy: bool = True,
) -> List[OCRBox]:
    """在 OCR 结果里按文本找（精确相等 / 包含 / 模糊包含）。"""
    out: List[OCRBox] = []
    key = target if case_sensitive else target.lower()
    for b in boxes:
        t = b.text if case_sensitive else b.text.lower()
        ok = (t == key) or (fuzzy and key in t)
        if ok:
            out.append(b)
    return out


def box_to_dict(b: OCRBox) -> dict:
    return asdict(b)
