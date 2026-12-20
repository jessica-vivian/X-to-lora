"""质量门槛、分桶与去重选图。"""
from __future__ import annotations

import shutil
from collections import defaultdict
from pathlib import Path
from typing import Any

import cv2
import imagehash
import numpy as np
from PIL import Image

from .face import FaceEngine, FaceInfo, cosine
from .media import imread, imwrite

ANGLE_GROUPS = ["front", "three_quarter", "profile"]
SHOTS = ["closeup", "head_shoulders", "half_body", "full_body"]


def angle_group(label: str) -> str:
    if label == "front":
        return "front"
    if label.endswith("three_quarter"):
        return "three_quarter"
    if label.endswith("profile"):
        return "profile"
    return "front"


def classify_shot(face_bbox: tuple[int, int, int, int], img_w: int, img_h: int) -> str:
    _, _, fw, fh = face_bbox
    r = fh / float(max(1, img_h))
    # 同时参考脸宽占画面宽度，避免全身远景被高估
    rw = fw / float(max(1, img_w))
    if r >= 0.34 or rw >= 0.34:
        return "closeup"
    if r >= 0.19 or rw >= 0.20:
        return "head_shoulders"
    if r >= 0.085 or rw >= 0.095:
        return "half_body"
    return "full_body"


def pick_target_face(faces: list[FaceInfo], centroid: np.ndarray, sim_thresh: float) -> tuple[FaceInfo | None, float]:
    best = None
    best_sim = -1.0
    for f in faces:
        if f.embedding is None:
            continue
        s = cosine(f.embedding, centroid)
        if s > best_sim:
            best_sim = s
            best = f
    if best is not None and best_sim >= sim_thresh:
        return best, best_sim
    return None, best_sim


def evaluate_frame(
    rec: dict[str, Any],
    faces: list[FaceInfo],
    centroid: np.ndarray,
    cfg: dict[str, Any],
) -> dict[str, Any]:
    scfg = cfg.get("select", {})
    out = dict(rec)
    img = imread(rec["path"])
    if img is None:
        out.update(passed=False, reject_reason="read_failed")
        return out
    h, w = img.shape[:2]
    out["width"], out["height"] = w, h
    target, sim = pick_target_face(faces, centroid, float(scfg.get("person_sim", 0.38)))
    out["person_sim"] = round(float(sim), 4)
    if target is None:
        out.update(
            passed=False,
            reject_reason="no_face" if not faces else "not_target_person",
            face=None,
        )
        return out
    out["face"] = target.to_dict()
    out["angle"] = target.angle
    out["angle_group"] = angle_group(target.angle)
    out["shot"] = classify_shot(target.bbox, w, h)
    x, y, bw, bh = target.bbox

    # 多人干扰：画面里另一张足够大的脸，且不属于目标人物
    for f in faces:
        if f is target or f.bbox == target.bbox:
            continue
        area = f.bbox[2] * f.bbox[3]
        if area >= float(scfg.get("multi_face_ratio", 0.6)) * (bw * bh):
            if cosine(f.embedding, centroid) < float(scfg.get("person_sim", 0.38)):
                out.update(passed=False, reject_reason="multi_person")
                return out

    if min(bw, bh) < int(scfg.get("min_face_px", 170)):
        out.update(passed=False, reject_reason="face_too_small")
        return out
    if min(w, h) < int(scfg.get("min_image_short_side", 480)):
        out.update(passed=False, reject_reason="image_too_small")
        return out
    if x <= 1 or y <= 1 or x + bw >= w - 1 or y + bh >= h - 1:
        out.update(passed=False, reject_reason="face_touches_edge")
        return out

    roi = img[y : y + bh, x : x + bw]
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    gray = cv2.resize(gray, (256, 256))
    blur = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    bright = float(gray.mean())
    out["blur"] = round(blur, 2)
    out["brightness"] = round(bright, 2)
    if blur < float(scfg.get("blur_min", 28)):
        out.update(passed=False, reject_reason="blurry")
        return out
    if bright < float(scfg.get("brightness_min", 35)):
        out.update(passed=False, reject_reason="too_dark")
        return out
    if bright > float(scfg.get("brightness_max", 235)):
        out.update(passed=False, reject_reason="too_bright")
        return out

    sharp_score = min(1.0, blur / 120.0)
    size_score = min(1.0, min(bw, bh) / 360.0)
    cx = (x + bw / 2.0) / w
    cy = (y + bh / 2.0) / h
    center_score = max(0.0, 1.0 - (abs(cx - 0.5) * 1.4 + abs(cy - 0.42) * 1.0))
    det_score = min(1.0, target.score)
    score = 0.42 * sharp_score + 0.26 * size_score + 0.16 * center_score + 0.16 * det_score
    out["quality_score"] = round(score * 100.0, 2)
    out.update(passed=True, reject_reason="")
    return out


def _phash(path: str) -> imagehash.ImageHash | None:
    try:
        img = Image.open(path).convert("RGB")
        return imagehash.phash(img, hash_size=8)
    except Exception:
        return None


def dedupe(records: list[dict[str, Any]], cfg: dict[str, Any], faces_by_path: dict[str, list[FaceInfo]]) -> None:
    """按分数从高到低去重，丢弃近重复帧（pHash 或人脸向量）。"""
    scfg = cfg.get("select", {})
    passed = [r for r in records if r.get("passed")]
    passed.sort(key=lambda r: r.get("quality_score", 0), reverse=True)
    kept: list[dict[str, Any]] = []
    max_hamming = int(scfg.get("phash_hamming", 7))
    face_dupe = float(scfg.get("face_sim_dupe", 0.93))
    for rec in passed:
        ph = _phash(rec["path"])
        rec["_phash"] = ph
        dup_of = None
        for k in kept:
            if ph is not None and k.get("_phash") is not None:
                if (ph - k["_phash"]) <= max_hamming:
                    dup_of = k
                    break
            t1 = _target_embedding(rec, faces_by_path)
            t2 = _target_embedding(k, faces_by_path)
            if t1 is not None and t2 is not None and cosine(t1, t2) >= face_dupe:
                dup_of = k
                break
        if dup_of is not None:
            rec.update(passed=False, reject_reason="duplicate", duplicate_of=dup_of.get("id"))
        else:
            kept.append(rec)
    # imagehash 对象不能直接 JSON 序列化，去重结束即清理
    for rec in records:
        rec.pop("_phash", None)


def _target_embedding(rec: dict[str, Any], faces_by_path: dict[str, list[FaceInfo]]) -> np.ndarray | None:
    # 只用于同帧/跨帧去重，按 bbox 找对应人脸
    faces = faces_by_path.get(rec["path"]) or []
    fb = (rec.get("face") or {}).get("bbox")
    if not fb:
        return None
    for f in faces:
        if list(f.bbox) == list(fb):
            return f.embedding
    return faces[0].embedding if faces else None


def select_buckets(
    records: list[dict[str, Any]],
    cfg: dict[str, Any],
    *,
    prefix: str,
    out_dir: str | Path,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """按角度×景别分桶轮询选图，落盘到 selected/。返回 (selected, refs, missing_buckets)。"""
    scfg = cfg.get("select", {})
    target_max = min(int(scfg.get("hard_max", 80)), int(scfg.get("target_max", 50)))
    buckets: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in records:
        if r.get("passed"):
            buckets[(r.get("angle_group", "front"), r.get("shot", "head_shoulders"))].append(r)
    for k in buckets:
        buckets[k].sort(key=lambda r: r.get("quality_score", 0), reverse=True)

    order = [(a, s) for a in ANGLE_GROUPS for s in SHOTS]
    selected: list[dict[str, Any]] = []
    idxs = {k: 0 for k in order}
    while len(selected) < target_max:
        added = False
        for k in order:
            lst = buckets.get(k) or []
            i = idxs[k]
            if i < len(lst):
                selected.append(lst[i])
                idxs[k] = i + 1
                added = True
                if len(selected) >= target_max:
                    break
        if not added:
            break

    missing = [f"{a}/{s}" for a in ANGLE_GROUPS for s in SHOTS if not buckets.get((a, s))]
    out_dir = Path(out_dir)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for n, rec in enumerate(selected, 1):
        src = Path(rec["path"])
        dst = out_dir / f"{prefix}_{n:02d}.jpg"
        if imwrite(dst, imread(src) if src.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp") else None or imread(src)):
            rec["selected_path"] = str(dst)
            rec["selected_name"] = dst.name
            rec["selected_index"] = n
        else:
            shutil.copy2(src, dst)
            rec["selected_path"] = str(dst)
            rec["selected_name"] = dst.name
            rec["selected_index"] = n

    # 身份参考图：优先正脸/3/4 的清晰图
    ref_candidates = [r for r in selected if r.get("angle_group") in ("front", "three_quarter")]
    ref_candidates.sort(key=lambda r: r.get("quality_score", 0), reverse=True)
    refs = ref_candidates[: int(scfg.get("ref_count", 8))]
    return selected, refs, missing