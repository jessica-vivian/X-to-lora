"""打标：优先调用本地 OpenAI 兼容 VLM，失败时模板兜底。"""
from __future__ import annotations

import base64
import json
import time
from pathlib import Path
from typing import Any

import requests

from .media import imread
from .utils import repo_root

PROMPT = """You are building a character LoRA training caption for a single photo.
Write ONE concise English caption line for the main person in the image.
Format: "<trigger>, <stable appearance: gender/age impression, hair, makeup if obvious>, <framing and view angle>, <clothing>, <background and lighting>".
Rules:
- Start exactly with the trigger word.
- Do NOT mention Douyin, TikTok, UI, screenshot, subtitles, watermark, phone frame, or app icons.
- Do NOT invent details you cannot see.
- Keep under 45 words, comma-separated, no quotes, no markdown.
Trigger word: {trigger}
Framing hint: {shot}; angle hint: {angle}.
Output only the caption line."""


def _post_vlm(cfg: dict[str, Any], image_path: str, trigger: str, shot: str, angle: str) -> str | None:
    ccfg = cfg.get("caption", {})
    base = str(ccfg.get("base_url", "http://127.0.0.1:18080/v1")).rstrip("/")
    url = base + "/chat/completions"
    img = imread(image_path)
    if img is None:
        return None
    from .media import imwrite
    import tempfile

    with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tf:
        tmp = tf.name
    try:
        imwrite(tmp, img, quality=88)
        b64 = base64.b64encode(Path(tmp).read_bytes()).decode("ascii")
    finally:
        Path(tmp).unlink(missing_ok=True)
    prompt = PROMPT.format(trigger=trigger, shot=shot, angle=angle)
    payload = {
        "model": ccfg.get("model", "qwen4-35b-a3b-abliterated"),
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                ],
            }
        ],
        "temperature": 0.2,
        "max_tokens": 160,
    }
    headers = {"Content-Type": "application/json"}
    if ccfg.get("api_key"):
        headers["Authorization"] = f"Bearer {ccfg['api_key']}"
    try:
        r = requests.post(url, headers=headers, data=json.dumps(payload), timeout=int(ccfg.get("timeout_sec", 180)))
        if r.status_code != 200:
            return None
        data = r.json()
        content = data["choices"][0]["message"].get("content")
        if isinstance(content, list):
            content = " ".join(p.get("text", "") for p in content if isinstance(p, dict))
        line = " ".join(str(content or "").replace("\n", " ").split()).strip().strip('"\'` ')
        if line.lower().startswith("caption:"):
            line = line.split(":", 1)[1].strip()
        if not line:
            return None
        if not line.lower().startswith(trigger.lower()):
            line = f"{trigger}, {line}"
        return line
    except Exception:
        return None


def template_caption(trigger: str, shot: str, angle: str) -> str:
    shot_text = {
        "closeup": "close-up face portrait",
        "head_shoulders": "head and shoulders portrait",
        "half_body": "upper body shot",
        "full_body": "full body shot",
    }.get(shot, "portrait")
    angle_text = {
        "front": "front view",
        "three_quarter": "three-quarter view",
        "profile": "side profile view",
    }.get(angle, "front view")
    return f"{trigger}, a person, {shot_text}, {angle_text}, casual outfit, natural background, natural lighting"


def caption_selected(
    selected: list[dict[str, Any]],
    *,
    trigger: str,
    cfg: dict[str, Any],
) -> dict[str, Any]:
    ccfg = cfg.get("caption", {})
    backend = str(ccfg.get("backend", "auto")).lower()
    max_n = int(ccfg.get("max_images", 80))
    ok = 0
    vlm_used = 0
    tpl_used = 0
    note = ""
    for i, rec in enumerate(selected[:max_n]):
        shot, angle = rec.get("shot", "head_shoulders"), rec.get("angle_group", "front")
        line = None
        if backend in ("auto", "vlm"):
            line = _post_vlm(cfg, rec.get("selected_path") or rec["path"], trigger, shot, angle)
        if line:
            rec["caption"] = line
            rec["caption_source"] = "vlm"
            vlm_used += 1
            ok += 1
        elif backend in ("auto", "template"):
            rec["caption"] = template_caption(trigger, shot, angle)
            rec["caption_source"] = "template"
            tpl_used += 1
            ok += 1
        else:
            rec["caption"] = ""
            rec["caption_source"] = "failed"
    if backend == "vlm" and vlm_used == 0:
        note = "VLM 不可用且未允许模板兜底；caption 为空"
    elif backend == "auto" and tpl_used and vlm_used == 0:
        note = "本地 VLM 不可用，已使用模板 caption（不含服装/背景细节），建议启动 VLM 后重跑打标"
    elif vlm_used:
        note = f"VLM 生成 {vlm_used} 张，模板 {tpl_used} 张"
    # 落 txt 到 selected/ 旁
    for rec in selected:
        sp = rec.get("selected_path")
        if sp and rec.get("caption") is not None:
            Path(sp).with_suffix(".txt").write_text(rec["caption"] + "\n", encoding="utf-8")
    return {"backend": backend, "ok": ok, "total": len(selected[:max_n]), "vlm": vlm_used, "template": tpl_used, "note": note}