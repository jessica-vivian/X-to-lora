"""人脸检测、特征提取、角度估计与按人物聚类。"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from .models import ensure_models


@dataclass
class FaceInfo:
    bbox: tuple[int, int, int, int]  # x, y, w, h
    score: float
    landmarks: np.ndarray  # 5x2
    embedding: np.ndarray | None = None
    angle: str = "unknown"
    yaw_score: float = 0.0
    pitch_score: float = 0.0
    area_ratio: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "bbox": list(self.bbox),
            "score": round(float(self.score), 4),
            "angle": self.angle,
            "yaw_score": round(float(self.yaw_score), 4),
            "pitch_score": round(float(self.pitch_score), 4),
            "area_ratio": round(float(self.area_ratio), 4),
        }


@dataclass
class FaceEngine:
    yunet_path: Path
    sface_path: Path
    score_thresh: float = 0.65

    def __post_init__(self) -> None:
        self._detector = None
        self._recognizer = None
        self._input_size: tuple[int, int] | None = None

    @classmethod
    def from_models_dir(cls, model_dir: str | Path, score_thresh: float = 0.65) -> "FaceEngine":
        paths = ensure_models(model_dir)
        return cls(paths["yunet"], paths["sface"], score_thresh=score_thresh)

    def _ensure(self, size: tuple[int, int]) -> None:
        w, h = size
        if self._detector is None:
            self._detector = cv2.FaceDetectorYN.create(
                str(self.yunet_path), "", (w, h), self.score_thresh, 0.3, 5000
            )
        if self._input_size != (w, h):
            self._detector.setInputSize((w, h))
            self._input_size = (w, h)
        if self._recognizer is None:
            self._recognizer = cv2.FaceRecognizerSF.create(str(self.sface_path), "")

    def detect(self, bgr: np.ndarray, with_embedding: bool = True) -> list[FaceInfo]:
        h, w = bgr.shape[:2]
        self._ensure((w, h))
        try:
            _, faces = self._detector.detect(bgr)
        except cv2.error:
            return []
        if faces is None:
            return []
        out: list[FaceInfo] = []
        for row in faces:
            x, y, bw, bh = [float(v) for v in row[:4]]
            x0 = max(0, int(round(x)))
            y0 = max(0, int(round(y)))
            x1 = min(w, int(round(x + bw)))
            y1 = min(h, int(round(y + bh)))
            if x1 <= x0 or y1 <= y0:
                continue
            score = float(row[14])
            landmarks = row[4:14].reshape(5, 2).astype(np.float32)
            info = FaceInfo(
                bbox=(x0, y0, x1 - x0, y1 - y0),
                score=score,
                landmarks=landmarks,
                area_ratio=(x1 - x0) * (y1 - y0) / float(w * h),
            )
            if with_embedding:
                info.embedding = self._embed(bgr, row.astype(np.float32))
            info.angle, info.yaw_score, info.pitch_score = estimate_pose(landmarks, info.bbox)
            out.append(info)
        out.sort(key=lambda f: f.bbox[2] * f.bbox[3], reverse=True)
        return out

    def _embed(self, bgr: np.ndarray, face_row: np.ndarray) -> np.ndarray | None:
        try:
            aligned = self._recognizer.alignCrop(bgr, face_row)
            feat = self._recognizer.feature(aligned).astype(np.float32).reshape(-1)
            n = float(np.linalg.norm(feat))
            if n > 1e-8:
                feat /= n
            return feat
        except cv2.error:
            return None


def cosine(a: np.ndarray | None, b: np.ndarray | None) -> float:
    if a is None or b is None:
        return -1.0
    return float(np.dot(a, b))


def estimate_pose(landmarks: np.ndarray, bbox: tuple[int, int, int, int]) -> tuple[str, float, float]:
    """用 5 点关键点粗估偏航/俯仰，输出角度桶名称。"""
    try:
        re, le, nose, rm, lm = landmarks[:5]
        eye_mid_x = (re[0] + le[0]) / 2.0
        eye_mid_y = (re[1] + le[1]) / 2.0
        eye_dist = float(np.linalg.norm(le - re))
        if eye_dist < 4.0:
            return "profile", 1.0, 0.0
        yaw = float((nose[0] - eye_mid_x) / eye_dist)
        mouth_mid_y = (rm[1] + lm[1]) / 2.0
        face_h = max(1.0, mouth_mid_y - eye_mid_y)
        pitch = float((nose[1] - eye_mid_y) / face_h - 0.45)
        ay = abs(yaw)
        if ay < 0.09:
            label = "front"
        elif ay < 0.26:
            label = "left_three_quarter" if yaw > 0 else "right_three_quarter"
        else:
            label = "left_profile" if yaw > 0 else "right_profile"
        return label, yaw, pitch
    except Exception:
        return "unknown", 0.0, 0.0


@dataclass
class Cluster:
    id: int
    centroid: np.ndarray
    faces: list[np.ndarray] = field(default_factory=list)
    frame_refs: list[str] = field(default_factory=list)

    @property
    def size(self) -> int:
        return len(self.faces)

    def to_dict(self, sample_frames: list[str] | None = None) -> dict[str, Any]:
        return {
            "cluster_id": self.id,
            "frame_count": self.size,
            "sample_frames": sample_frames or self.frame_refs[:6],
        }


def cluster_embeddings(items: list[tuple[str, np.ndarray]], sim_thresh: float = 0.42) -> list[Cluster]:
    """贪心聚类：按与质心的余弦相似度归簇。items = [(frame_path, embedding)]。"""
    clusters: list[Cluster] = []
    for fref, emb in items:
        if emb is None:
            continue
        best = None
        best_sim = -1.0
        for c in clusters:
            s = cosine(c.centroid, emb)
            if s > best_sim:
                best_sim = s
                best = c
        if best is not None and best_sim >= sim_thresh:
            best.faces.append(emb)
            n = len(best.faces)
            c = best.centroid * ((n - 1) / n) + emb * (1.0 / n)
            norm = float(np.linalg.norm(c))
            best.centroid = c / norm if norm > 1e-8 else c
            if fref not in best.frame_refs:
                best.frame_refs.append(fref)
        else:
            clusters.append(Cluster(id=len(clusters), centroid=emb.copy(), faces=[emb], frame_refs=[fref]))
    clusters.sort(key=lambda c: c.size, reverse=True)
    for i, c in enumerate(clusters):
        c.id = i
    return clusters