"""本地显卡检测、训练耗时预估与空闲时段建议。

只做只读检测和估算，不会启动训练、不会结束任何进程。
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import re
import shutil
import subprocess
from typing import Any

# 本机/同级显卡的 Qwen-Image 2.1 Turbo int8（768×1024, batch 1, grad checkpoint, 仅 UNet）参考。
# 只有 RTX 4080 16GB 是本机历史日志实测；其余型号为估算值，输出里会明确标注 measured=False。
GPU_PROFILES: list[dict[str, Any]] = [
    {"match": "RTX 4080", "label": "RTX 4080 16GB", "low_s": 3.67, "high_s": 3.84,
     "peak_vram_gb": 15.3, "min_free_vram_gb": 13.8, "measured": True,
     "note": "本机实测：vivian_qwen21_v3/v3_1 2800 步用时约 2 小时 51 分–2 小时 59 分"},
    {"match": "RTX 5070 TI", "label": "RTX 5070 Ti 16GB", "low_s": 3.4, "high_s": 3.8,
     "peak_vram_gb": 15.3, "min_free_vram_gb": 13.8, "measured": False, "note": "同级 16GB 显卡估算，未在本机实测"},
    {"match": "RTX 4090", "label": "RTX 4090 24GB", "low_s": 2.8, "high_s": 3.2,
     "peak_vram_gb": 15.3, "min_free_vram_gb": 13.8, "measured": False, "note": "按算力估算，未在本机实测"},
    {"match": "RTX 5090", "label": "RTX 5090 32GB", "low_s": 2.0, "high_s": 2.5,
     "peak_vram_gb": 15.3, "min_free_vram_gb": 13.8, "measured": False, "note": "按算力估算，未在本机实测"},
    {"match": "RTX 3090", "label": "RTX 3090 24GB", "low_s": 4.7, "high_s": 5.4,
     "peak_vram_gb": 15.3, "measured": False, "note": "按上代算力估算，未在本机实测"},
    {"match": "RTX 4070 TI SUPER", "label": "RTX 4070 Ti SUPER 16GB", "low_s": 4.3, "high_s": 4.9,
     "peak_vram_gb": 15.3, "min_free_vram_gb": 13.8, "measured": False, "note": "按算力估算，未在本机实测"},
    {"match": "RTX 4060 TI", "label": "RTX 4060 Ti 16GB", "low_s": 5.6, "high_s": 6.4,
     "peak_vram_gb": 15.3, "min_free_vram_gb": 13.8, "measured": False, "note": "按算力估算，未在本机实测"},
]

DEFAULT_IDLE_WINDOWS = ["23:00-08:00", "12:30-14:30"]
DEFAULT_IDLE_BUFFER_MIN = 15
STARTUP_LOW_SEC = 60
STARTUP_HIGH_SEC = 90
SMOKE_EXTRA_HIGH_SEC = 120


def _as_float(v: Any) -> float | None:
    try:
        return float(str(v).strip())
    except Exception:
        return None


def _gpu_from_nvidia_smi(cmd: str = "nvidia-smi") -> dict[str, Any]:
    exe = cmd if re.search(r"[\\/]", cmd) else (shutil.which(cmd) or cmd)
    fields = "index,name,memory.total,memory.used,memory.free,utilization.gpu,temperature.gpu,driver_version"
    try:
        out = subprocess.run(
            [exe, f"--query-gpu={fields}", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=8, encoding="utf-8", errors="ignore",
        )
    except Exception as exc:
        return {"available": False, "gpus": [], "error": f"{type(exc).__name__}: {exc}", "source": "nvidia-smi"}
    if out.returncode != 0:
        msg = (out.stderr or out.stdout or "").strip()[:300]
        return {"available": False, "gpus": [], "error": msg or f"nvidia-smi exit {out.returncode}", "source": "nvidia-smi"}
    gpus: list[dict[str, Any]] = []
    for row in csv.reader(io.StringIO(out.stdout)):
        row = [c.strip() for c in row if c.strip() != ""]
        if len(row) < 8:
            continue
        total_mb, used_mb, free_mb = _as_float(row[2]), _as_float(row[3]), _as_float(row[4])
        gpus.append({
            "index": int(_as_float(row[0]) or len(gpus)),
            "name": row[1],
            "vram_total_gb": round((total_mb or 0) / 1024.0, 2),
            "vram_used_gb": round((used_mb or 0) / 1024.0, 2),
            "vram_free_gb": round((free_mb or 0) / 1024.0, 2),
            "utilization_gpu": _as_float(row[5]),
            "temperature_c": _as_float(row[6]),
            "driver_version": row[7],
        })
    if not gpus:
        return {"available": False, "gpus": [], "error": "nvidia-smi 返回为空", "source": "nvidia-smi"}
    return {"available": True, "gpus": gpus, "error": "", "source": "nvidia-smi"}


def query_local_gpus(nvidia_smi: str | None = None) -> dict[str, Any]:
    """只读查询本机 NVIDIA 显卡；没有 nvidia-smi 或非 N 卡时返回 available=False。"""
    info = _gpu_from_nvidia_smi(nvidia_smi or "nvidia-smi")
    info["detected_at"] = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    return info


def match_gpu_profile(name: str) -> dict[str, Any]:
    upper = (name or "").upper()
    for p in GPU_PROFILES:
        if p["match"].upper() in upper:
            return dict(p)
    # 未收录型号：按 4080 保守放慢 15% 估算
    return {
        "match": "", "label": name or "未知 NVIDIA 显卡",
        "low_s": round(3.67 * 1.15, 2), "high_s": round(3.84 * 1.15, 2),
        "peak_vram_gb": 15.3, "min_free_vram_gb": 13.8, "measured": False,
        "note": "未收录型号，按 RTX 4080 实测基准保守放慢 15% 估算",
    }


def recommend_steps(dataset_size: int, cfg: dict[str, Any]) -> tuple[int, str]:
    """按图片张数选正式训练步数（与 train.build_config 保持同一规则）。"""
    tcfg = cfg.get("train", {}) or {}
    n = int(dataset_size or 0)
    if n <= 20:
        return int(tcfg.get("steps_small", 1600)), f"{n} 张 ≤20 张档 → {int(tcfg.get('steps_small', 1600))} 步"
    if n <= 40:
        return int(tcfg.get("steps_medium", 1800)), f"{n} 张 21–40 张档 → {int(tcfg.get('steps_medium', 1800))} 步"
    return int(tcfg.get("steps_large", 2000)), f"{n} 张 >40 张档 → {int(tcfg.get('steps_large', 2000))} 步"


def _fmt_minutes(minutes: float) -> str:
    m = int(round(minutes))
    h, mm = divmod(m, 60)
    if h and mm:
        return f"{h} 小时 {mm} 分"
    if h:
        return f"{h} 小时"
    return f"{mm} 分钟"


def _duration_text(low_min: float, high_min: float) -> str:
    if abs(high_min - low_min) <= 2:
        return f"约 {_fmt_minutes((low_min + high_min) / 2)}（{low_min:.0f}–{high_min:.0f} 分钟）"
    return f"{_fmt_minutes(low_min)} – {_fmt_minutes(high_min)}（约 {low_min:.0f}–{high_min:.0f} 分钟）"


def estimate_duration(steps: int, profile: dict[str, Any], *, smoke: bool = False) -> dict[str, Any]:
    """按每步耗时段估算总耗时（含启动/保存/采样摊销）。"""
    steps = max(1, int(steps))
    if smoke:
        low_s = STARTUP_HIGH_SEC + steps * profile["low_s"] * 1.05
        high_s = SMOKE_EXTRA_HIGH_SEC + steps * profile["high_s"] * 1.12
    else:
        low_s = STARTUP_LOW_SEC + steps * profile["low_s"]
        high_s = STARTUP_HIGH_SEC + steps * profile["high_s"]
    low_min, high_min = low_s / 60.0, high_s / 60.0
    return {
        "steps": steps,
        "low_minutes": round(low_min, 1),
        "high_minutes": round(high_min, 1),
        "low_seconds": int(round(low_s)),
        "high_seconds": int(round(high_s)),
        "text": _duration_text(low_min, high_min),
    }


def _parse_hhmm(s: str) -> tuple[int, int]:
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", s or "")
    if not m:
        raise ValueError(f"时间段格式应为 HH:MM，收到：{s!r}")
    h, mi = int(m.group(1)), int(m.group(2))
    if not (0 <= h <= 23 and 0 <= mi <= 59):
        raise ValueError(f"时间超出范围：{s!r}")
    return h, mi


def _parse_windows(windows: list[str] | None) -> list[tuple[str, int, int, int, int]]:
    out: list[tuple[str, int, int, int, int]] = []
    for w in (windows or DEFAULT_IDLE_WINDOWS):
        if "-" not in w:
            continue
        a, b = w.split("-", 1)
        ah, am = _parse_hhmm(a)
        bh, bm = _parse_hhmm(b)
        if (ah, am) == (bh, bm):
            continue
        out.append((w.strip(), ah, am, bh, bm))
    return out


def _day_label(d: dt.date, today: dt.date) -> str:
    delta = (d - today).days
    if delta == 0:
        return "今天"
    if delta == 1:
        return "明天"
    if delta == 2:
        return "后天"
    return d.strftime("%m-%d")


def _format_window(
    start: dt.datetime, end: dt.datetime, now: dt.datetime, immediate: bool, raw: str, duration_minutes: float
) -> dict[str, Any]:
    eff_start = now if immediate else start
    finish = eff_start + dt.timedelta(minutes=float(duration_minutes))
    if immediate:
        text = (
            f"现在就可以开始，预计 {finish.strftime('%H:%M')} 完成"
            f"（当前窗口至 {end.strftime('%H:%M')}，剩余 {_fmt_minutes((end - now).total_seconds() / 60)}）"
        )
    else:
        text = (
            f"{_day_label(start.date(), now.date())} {start.strftime('%H:%M')} 开始，"
            f"预计{_day_label(finish.date(), now.date())} {finish.strftime('%H:%M')} 结束"
            f"（空闲窗口 {raw}）"
        )
    return {
        "raw": raw,
        "start": start.isoformat(timespec="minutes"),
        "window_end": end.isoformat(timespec="minutes"),
        "est_finish": finish.isoformat(timespec="minutes"),
        "immediate": immediate,
        "text": text,
    }


def recommend_idle_window(
    duration_minutes: float,
    *,
    now: dt.datetime,
    idle_windows: list[str] | None = None,
    buffer_minutes: int = DEFAULT_IDLE_BUFFER_MIN,
) -> dict[str, Any]:
    """在接下来 24 小时内挑出能完整容纳训练 + 缓冲的空闲窗口；支持跨午夜时间段。"""
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc).astimezone()
    parsed = _parse_windows(idle_windows)
    need = float(duration_minutes) + float(buffer_minutes)
    candidates: list[tuple[dt.datetime, dt.datetime, str, bool]] = []
    for raw, ah, am, bh, bm in parsed:
        for offset in (-1, 0, 1, 2):
            base = now.date() + dt.timedelta(days=offset)
            start = dt.datetime(base.year, base.month, base.day, ah, am, tzinfo=now.tzinfo)
            end_base = base + (dt.timedelta(days=1) if (bh, bm) <= (ah, am) else dt.timedelta(days=0))
            end = dt.datetime(end_base.year, end_base.month, end_base.day, bh, bm, tzinfo=now.tzinfo)
            if end <= now + dt.timedelta(minutes=1):
                continue
            immediate = start <= now < end
            eff_start = now if immediate else start
            if (end - eff_start).total_seconds() / 60.0 >= need:
                candidates.append((eff_start, end, raw, immediate))
    # 去重 + 按开始时间排序；立即能用的优先
    seen: set[tuple[str, str]] = set()
    uniq: list[tuple[dt.datetime, dt.datetime, str, bool]] = []
    for c in sorted(candidates, key=lambda x: (not x[3], x[0])):
        key = (c[0].isoformat(timespec="minutes"), c[1].isoformat(timespec="minutes"))
        if key in seen:
            continue
        seen.add(key)
        uniq.append(c)
    if not uniq:
        return {
            "ok": False,
            "windows": list(idle_windows or DEFAULT_IDLE_WINDOWS),
            "buffer_minutes": buffer_minutes,
            "suggestions": [],
            "text": f"当前配置的空闲时段没有能容纳 {_fmt_minutes(need)}（含 {buffer_minutes} 分钟缓冲）的连续窗口，请调整 train.idle_windows 或分两次训练",
        }
    suggestions = [
        _format_window(s, e, now, imm, raw, duration_minutes)
        for s, e, raw, imm in uniq[:3]
    ]
    return {
        "ok": True,
        "windows": [p[0] for p in parsed],
        "buffer_minutes": buffer_minutes,
        "next": suggestions[0],
        "suggestions": suggestions,
        "text": suggestions[0]["text"],
    }


def assess_compatibility(gpu: dict[str, Any] | None, profile: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    """按显卡总显存和当前空闲显存判断能否直接开训，并给可执行建议。"""
    tcfg = cfg.get("train", {}) or {}
    res = tcfg.get("resolution", [768, 1024])
    peak = float(profile.get("peak_vram_gb", 15.3))
    min_free = float(profile.get("min_free_vram_gb", round(peak * 0.9, 1)))
    if not gpu:
        return {
            "status": "no_gpu",
            "vram_total_gb": None, "vram_used_gb": None, "vram_free_gb": None,
            "est_peak_vram_gb": peak,
            "advice": ["未检测到 NVIDIA 显卡；可改用云 GPU，或确认 nvidia-smi 在 PATH 中"],
            "summary": "未检测到可用 NVIDIA 显卡，需改用云 GPU 训练",
        }
    total = float(gpu.get("vram_total_gb") or 0)
    used = float(gpu.get("vram_used_gb") or 0)
    free = float(gpu.get("vram_free_gb") or max(0.0, total - used))
    if total + 0.2 < peak:
        if total >= 11.0:
            advice = [
                f"当前显卡总显存 {total:.1f} GB，低于默认 {res[0]}×{res[1]} 峰值约 {peak:.1f} GB",
                "可尝试把 config.yaml 的 train.resolution 降为 [576, 768] 并保持 batch_size=1、gradient_checkpointing=true，先跑 200 步 smoke 验证显存",
                "若仍 OOM，改用 24GB+ 显卡或云 GPU",
            ]
            return {
                "status": "low_vram",
                "vram_total_gb": total, "vram_used_gb": used, "vram_free_gb": free,
                "est_peak_vram_gb": peak, "advice": advice,
                "summary": f"显存偏小（{total:.1f} GB < 默认所需约 {peak:.1f} GB），建议降分辨率到 576×768 或改用云 GPU",
            }
        advice = ["显卡显存低于 11 GB，默认 Qwen-Image 2.1 训练不可行", "改用云 GPU 或更大显存显卡"]
        return {
            "status": "insufficient",
            "vram_total_gb": total, "vram_used_gb": used, "vram_free_gb": free,
            "est_peak_vram_gb": peak, "advice": advice,
            "summary": f"显存不足（{total:.1f} GB），默认训练不可行，需换卡或上云",
        }
    if free < min_free:
        need_free = max(0.0, min_free - free)
        advice = [
            f"先释放显存：当前已用 {used:.1f}/{total:.1f} GB，仅剩 {free:.1f} GB；至少再腾出 {need_free:.1f} GB（或等空闲服务自动卸载）",
            "常见占显存：Qwen4/VLM 推理（18080/18081 代理）、ComfyUI、其他本地模型；训练期间不要同时跑",
            "释放后先跑 200 步 smoke 验证显存峰值，再跑正式训练",
        ]
        return {
            "status": "needs_vram_free",
            "vram_total_gb": total, "vram_used_gb": used, "vram_free_gb": free,
            "est_peak_vram_gb": peak, "min_free_vram_gb": min_free, "advice": advice,
            "summary": f"显卡够用但当前显存被占用（{used:.1f}/{total:.1f} GB 已用，仅剩 {free:.1f} GB）；开训需至少 {min_free:.1f} GB 空闲（训练峰值约 {peak:.1f} GB），先释放 Qwen4/ComfyUI 等占显存服务",
        }
    return {
        "status": "ready",
        "vram_total_gb": total, "vram_used_gb": used, "vram_free_gb": free,
        "est_peak_vram_gb": peak, "min_free_vram_gb": min_free,
        "advice": ["先跑 200 步 smoke 验证显存峰值与出图，再跑正式训练", "训练期间不要同时开 Qwen4/ComfyUI 等占显存服务"],
        "summary": f"显存充足（当前可用 {free:.1f} GB，满足开训最低约 {min_free:.1f} GB 空闲；训练峰值约 {peak:.1f} GB），满足开训条件",
    }


def pick_primary_gpu(gpu_info: dict[str, Any] | None) -> dict[str, Any] | None:
    if not gpu_info or not gpu_info.get("available"):
        return None
    gpus = gpu_info.get("gpus") or []
    fine = [g for g in gpus if isinstance(g, dict) and g.get("name")]
    return fine[0] if fine else None


def build_training_plan(
    cfg: dict[str, Any],
    *,
    dataset_size: int,
    steps: int | None = None,
    smoke_steps: int | None = None,
    now: dt.datetime | None = None,
    gpu_info: dict[str, Any] | None = None,
    nvidia_smi: str | None = None,
) -> dict[str, Any]:
    """生成一份可直接写进扫描/导出报告的训练计划（只读检测，不启动训练）。"""
    tcfg = cfg.get("train", {}) or {}
    now = now or dt.datetime.now().astimezone()
    info = gpu_info if gpu_info is not None else query_local_gpus(nvidia_smi)
    gpu = pick_primary_gpu(info)
    profile = match_gpu_profile(gpu["name"] if gpu else "")
    rec_steps, steps_rule = recommend_steps(dataset_size, cfg)
    chosen_steps = int(steps or rec_steps)
    chosen_smoke = int(smoke_steps or tcfg.get("smoke_steps", 200))
    if not gpu:
        chosen_steps = int(chosen_steps)
    full = estimate_duration(chosen_steps, profile, smoke=False)
    smoke = estimate_duration(chosen_smoke, profile, smoke=True)
    compat = assess_compatibility(gpu, profile, cfg)
    windows = tcfg.get("idle_windows") or DEFAULT_IDLE_WINDOWS
    buffer_min = int(tcfg.get("idle_buffer_min", DEFAULT_IDLE_BUFFER_MIN))
    idle = recommend_idle_window(full["high_minutes"], now=now, idle_windows=windows, buffer_minutes=buffer_min)
    repeats = int(tcfg.get("repeats", 2))
    epochs = round(chosen_steps / max(1, int(dataset_size) * repeats), 1) if dataset_size else None
    measured_note = "实测基准" if profile.get("measured") else "估算基准"
    gpu_name = gpu["name"] if gpu else "未检测到 NVIDIA 显卡"
    vram_txt = f"{gpu['vram_total_gb']:.1f}GB 显存，当前可用 {gpu['vram_free_gb']:.1f}GB" if gpu else "无显存信息"
    summary = (
        f"本地显卡 {gpu_name}（{vram_txt}，{measured_note}约 {profile['low_s']:.2f}–{profile['high_s']:.2f} 秒/步）；"
        f"{steps_rule}，预计正式训练 {full['text']}，200 步 smoke {smoke['text']}；"
        f"{compat['summary']}；建议空闲时段：{idle['text']}"
    )
    return {
        "generated_at": now.isoformat(timespec="seconds"),
        "training_started": False,
        "gpu": {
            "name": gpu_name,
            "vram_total_gb": gpu.get("vram_total_gb") if gpu else None,
            "vram_used_gb": gpu.get("vram_used_gb") if gpu else None,
            "vram_free_gb": gpu.get("vram_free_gb") if gpu else None,
            "utilization_gpu": gpu.get("utilization_gpu") if gpu else None,
            "temperature_c": gpu.get("temperature_c") if gpu else None,
        },
        "gpu_query": info,
        "profile": {
            "label": profile.get("label", gpu_name),
            "measured": bool(profile.get("measured")),
            "sec_per_step_low": profile["low_s"],
            "sec_per_step_high": profile["high_s"],
            "peak_vram_gb": profile.get("peak_vram_gb", 15.3),
            "min_free_vram_gb": profile.get("min_free_vram_gb", 13.8),
            "note": profile.get("note", ""),
        },
        "compatibility": compat,
        "dataset_images": int(dataset_size),
        "repeats": repeats,
        "epochs": epochs,
        "resolution": tcfg.get("resolution", [768, 1024]),
        "steps_recommended": rec_steps,
        "steps_rule": steps_rule,
        "steps": chosen_steps,
        "smoke_steps": chosen_smoke,
        "duration": full,
        "smoke_duration": smoke,
        "idle_window": idle,
        "summary": summary,
    }