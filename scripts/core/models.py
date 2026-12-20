"""模型下载与缓存：OpenCV YuNet 人脸检测 + SFace 人脸特征。

使用 OpenCV Zoo 的轻量 ONNX 模型，避免依赖 insightface/onnxruntime 额外环境。
"""
from __future__ import annotations

import urllib.request
from pathlib import Path

MODELS = {
    "yunet": {
        "file": "face_detection_yunet_2023mar.onnx",
        "url": "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx",
    },
    "sface": {
        "file": "face_recognition_sface_2021dec.onnx",
        "url": "https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx",
    },
}


def ensure_models(model_dir: str | Path) -> dict[str, Path]:
    d = Path(model_dir)
    d.mkdir(parents=True, exist_ok=True)
    out: dict[str, Path] = {}
    for key, meta in MODELS.items():
        p = d / meta["file"]
        if not p.exists() or p.stat().st_size < 10_000:
            print(f"[models] 下载 {key}: {meta['url']}")
            req = urllib.request.Request(meta["url"], headers={"User-Agent": "Mozilla/5.0"})
            tmp = p.with_suffix(p.suffix + ".part")
            with urllib.request.urlopen(req, timeout=120) as r, open(tmp, "wb") as f:
                while True:
                    b = r.read(1024 * 1024)
                    if not b:
                        break
                    f.write(b)
            tmp.replace(p)
        out[key] = p
    return out