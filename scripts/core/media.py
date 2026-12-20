"""媒体处理：图片读写、截图 UI 裁剪、视频抽帧、下载。"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import requests

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def imread(path: str | Path, flags: int = cv2.IMREAD_COLOR) -> np.ndarray | None:
    p = Path(path)
    if not p.exists():
        return None
    data = np.fromfile(str(p), dtype=np.uint8)
    if data.size == 0:
        return None
    return cv2.imdecode(data, flags)


def imwrite(path: str | Path, img: np.ndarray, quality: int = 95) -> bool:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    ext = p.suffix.lower() or ".jpg"
    params = [int(cv2.IMWRITE_JPEG_QUALITY), quality] if ext in (".jpg", ".jpeg") else []
    ok, buf = cv2.imencode(ext, img, params)
    if not ok:
        return False
    buf.tofile(str(p))
    return True


def crop_screenshot_ui(bgr: np.ndarray, platform: str = "douyin") -> tuple[np.ndarray, dict[str, float]]:
    """裁掉手机竖屏截图里的状态栏/底部文案/右侧按钮列。

    返回 (裁剪图, 区域比例)。只做固定模板裁剪，不做 inpaint。
    """
    h, w = bgr.shape[:2]
    if platform == "douyin" and h > w * 1.35:
        # 竖屏手机截图：顶部 7%，底部 20%，右侧 14%
        y0, y1 = int(h * 0.07), int(h * 0.80)
        x0, x1 = 0, int(w * 0.86)
        box = {"top": 0.07, "bottom": 0.20, "right": 0.14, "left": 0.0}
    elif h > w:
        y0, y1 = int(h * 0.06), int(h * 0.82)
        x0, x1 = 0, int(w * 0.88)
        box = {"top": 0.06, "bottom": 0.18, "right": 0.12, "left": 0.0}
    else:
        # 横屏/桌面页：保守裁掉底部和右侧
        y0, y1 = 0, int(h * 0.86)
        x0, x1 = int(w * 0.04), int(w * 0.84)
        box = {"top": 0.0, "bottom": 0.14, "right": 0.16, "left": 0.04}
    crop = bgr[y0:y1, x0:x1]
    return crop, box


def _hist_diff(a: np.ndarray, b: np.ndarray) -> float:
    ha = cv2.calcHist([cv2.cvtColor(a, cv2.COLOR_BGR2HSV)], [0, 1], None, [24, 24], [0, 180, 0, 256])
    hb = cv2.calcHist([cv2.cvtColor(b, cv2.COLOR_BGR2HSV)], [0, 1], None, [24, 24], [0, 180, 0, 256])
    cv2.normalize(ha, ha)
    cv2.normalize(hb, hb)
    return float(cv2.compareHist(ha, hb, cv2.HISTCMP_BHATTACHARYYA))


def extract_video_frames(
    video_path: str | Path,
    out_dir: str | Path,
    *,
    work_id: str,
    fps: float = 1.5,
    max_frames: int = 10,
    scene_thresh: float = 0.38,
) -> list[dict[str, Any]]:
    """过采样抽帧 + 场景切点补抽，按上限保留。"""
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return []
    vfps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    step = max(1, int(round(vfps / max(0.1, fps))))
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    samples: list[dict[str, Any]] = []
    prev_small = None
    idx = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        if idx % step == 0:
            t = idx / vfps
            small = cv2.resize(frame, (96, 96))
            diff = 1.0 if prev_small is None else _hist_diff(prev_small, small)
            prev_small = small
            samples.append({"idx": idx, "t": t, "frame": frame, "diff": diff})
        idx += 1
    cap.release()
    if not samples:
        return []
    # 优先场景切点，再均匀补齐
    scenes = sorted(range(len(samples)), key=lambda i: samples[i]["diff"], reverse=True)
    picked = [i for i in scenes if samples[i]["diff"] >= scene_thresh][: max(1, max_frames - 2)]
    remaining = [i for i in range(len(samples)) if i not in picked]
    need = max_frames - len(picked)
    if need > 0 and remaining:
        if need >= len(remaining):
            picked.extend(remaining)
        else:
            step_u = len(remaining) / need
            picked.extend(remaining[int(round(k * step_u))] for k in range(need))
    picked = sorted(set(picked))[:max_frames]
    result = []
    for i in picked:
        s = samples[i]
        p = out_dir / f"{work_id}_t{s['t']:.2f}.jpg"
        if imwrite(p, s["frame"]):
            result.append({"path": str(p), "time": round(float(s["t"]), 2), "frame_index": s["idx"]})
    return result


def download_file(
    url: str,
    dst: str | Path,
    *,
    headers: dict[str, str] | None = None,
    timeout: int = 60,
    min_bytes: int = 20_000,
    retries: int = 2,
) -> tuple[bool, str]:
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    h = {"User-Agent": UA, "Referer": "https://www.douyin.com/"}
    if headers:
        h.update(headers)
    last = ""
    for attempt in range(retries + 1):
        try:
            with requests.get(url, headers=h, stream=True, timeout=timeout) as r:
                if r.status_code not in (200, 206):
                    last = f"HTTP {r.status_code}"
                    continue
                tmp = dst.with_suffix(dst.suffix + ".part")
                n = 0
                with open(tmp, "wb") as f:
                    for chunk in r.iter_content(1024 * 256):
                        if chunk:
                            f.write(chunk)
                            n += len(chunk)
                if n < min_bytes:
                    last = f"文件过小 {n} bytes"
                    tmp.unlink(missing_ok=True)
                    continue
                tmp.replace(dst)
                return True, ""
        except Exception as exc:
            last = f"{type(exc).__name__}: {exc}"
        time.sleep(0.8 * (attempt + 1))
    return False, last