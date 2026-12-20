"""Qwen-Image 2.1 + ai-toolkit 训练适配器（默认关闭，只在显式 --train-run 时执行）。"""
from __future__ import annotations

import datetime as dt
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .config import resolve_path
from .gpu import recommend_steps
from .utils import now_local, read_yaml, sha256_file, write_yaml


def build_config(
    char_dir: str | Path,
    *,
    character_key: str,
    trigger: str,
    dataset_size: int,
    cfg: dict[str, Any],
    steps: int | None = None,
    smoke: bool = False,
) -> dict[str, Any]:
    tcfg = cfg.get("train", {})
    paths = cfg.get("paths", {})
    char_dir = Path(char_dir)
    if steps is None:
        if smoke:
            steps = int(tcfg.get("smoke_steps", 200))
        else:
            steps, _ = recommend_steps(dataset_size, cfg)
    run_name = f"{character_key}_qwen21_v1" + ("_smoke" if smoke else "")
    sample_every = max(50, min(steps, 400)) if not smoke else max(50, steps)
    sample_prompts = [
        f"{trigger}, portrait, head and shoulders, front view looking at camera, natural expression, plain grey background, soft studio light",
        f"{trigger}, upper body, three-quarter view, casual outfit, indoor room, natural daylight",
        f"{trigger}, close-up face, front view, natural makeup, outdoor street, daylight",
        f"{trigger}, full body shot, standing, casual outfit, outdoor scene, natural light",
    ]
    return {
        "job": "extension",
        "config": {
            "name": run_name,
            "process": [
                {
                    "type": "sd_trainer",
                    "training_folder": str(char_dir / "output"),
                    "device": "cuda:0",
                    "trigger_word": trigger,
                    "network": {
                        "type": "lora",
                        "linear": int(tcfg.get("rank", 32)),
                        "linear_alpha": int(tcfg.get("alpha", 32)),
                    },
                    "save": {
                        "dtype": "bf16",
                        "save_every": 200 if not smoke else max(100, steps // 2),
                        "max_step_saves_to_keep": 8,
                    },
                    "datasets": [
                        {
                            "folder_path": str(char_dir / "dataset/v1/train"),
                            "caption_ext": "txt",
                            "caption_dropout_rate": 0.05,
                            "shuffle_tokens": False,
                            "cache_latents_to_disk": True,
                            "cache_text_embeddings": True,
                            "num_repeats": int(tcfg.get("repeats", 2)),
                            "resolution": tcfg.get("resolution", [768, 1024]),
                        }
                    ],
                    "train": {
                        "batch_size": 1,
                        "steps": int(steps),
                        "gradient_accumulation": 1,
                        "train_unet": True,
                        "train_text_encoder": False,
                        "gradient_checkpointing": True,
                        "noise_scheduler": "flowmatch",
                        "optimizer": "adamw",
                        "lr": float(tcfg.get("lr", 0.0001)),
                        "dtype": "bf16",
                        "cache_text_embeddings": True,
                        "disable_sampling": False,
                    },
                    "model": {
                        "name_or_path": paths.get("qwen_model", ""),
                        "arch": "qwen_image_2",
                        "assistant_lora_path": paths.get("qwen_adapter", ""),
                        "quantize": True,
                        "qtype": "convrot8",
                        "quantize_te": True,
                        "qtype_te": "convrot8",
                        "low_vram": True,
                        "model_kwargs": {"turbo": True, "rgba": False},
                    },
                    "sample": {
                        "sampler": "flowmatch",
                        "sample_every": sample_every,
                        "sample_start_step": sample_every if not smoke else max(50, sample_every // 2),
                        "width": 768,
                        "height": 1152,
                        "guidance_scale": 1,
                        "sample_steps": 8,
                        "seed": int(tcfg.get("sample_seed", 42)),
                        "walk_seed": True,
                        "prompts": sample_prompts,
                    },
                }
            ],
        },
        "meta": {"name": run_name, "version": "1"},
    }


def write_train_config(
    char_dir: str | Path,
    cfg: dict[str, Any],
    *,
    steps: int | None = None,
    smoke: bool = False,
) -> Path:
    char_dir = Path(char_dir)
    meta = read_yaml(char_dir / "meta.yaml")
    key = str(meta.get("character_key") or meta.get("name") or char_dir.name)
    trigger = str(meta.get("trigger") or key)
    train_dir = char_dir / "dataset/v1/train"
    n = len(list(train_dir.glob("*.jpg"))) + len(list(train_dir.glob("*.png")))
    if n == 0:
        raise RuntimeError(f"训练目录没有图片：{train_dir}")
    data = build_config(char_dir, character_key=key, trigger=trigger, dataset_size=n, cfg=cfg, steps=steps, smoke=smoke)
    out = char_dir / ("train/v1/config_smoke.yaml" if smoke else "train/v1/config.yaml")
    write_yaml(out, data)
    return out


def train_command(cfg: dict[str, Any], config_path: Path) -> list[str]:
    paths = cfg.get("paths", {})
    python = str(resolve_path(cfg, paths.get("python", "python")))
    aitk = resolve_path(cfg, paths.get("aitoolkit_dir", "."))
    return [python, str(aitk / "run.py"), str(config_path)]


def promote(
    char_dir: str | Path,
    cfg: dict[str, Any],
    *,
    version: str = "v1",
    src: str | Path | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """按重名保护把训练产出的 LoRA 放进 ComfyUI，并在角色目录留档。"""
    char_dir = Path(char_dir)
    meta = read_yaml(char_dir / "meta.yaml")
    key = str(meta.get("character_key") or meta.get("name") or char_dir.name)
    base = str(meta.get("base") or cfg.get("train", {}).get("base", "qwen21"))
    run_name = f"{key}_{base}_{version}"
    src = Path(src) if src else char_dir / "output" / run_name / f"{run_name}.safetensors"
    if not src.exists():
        raise FileNotFoundError(f"训练产出不存在：{src}")
    dst_dir = resolve_path(cfg, cfg.get("paths", {}).get("comfy_lora_root", "comfyui/models/loras")) / key
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / f"{run_name}.safetensors"
    src_hash = sha256_file(src)[:8]
    action = "copy"
    if dst.exists():
        if sha256_file(dst)[:8] == src_hash and dst.stat().st_size == src.stat().st_size:
            action = "skip"
        elif force:
            bak = dst.with_name(dst.name + f".bak_{now_local().strftime('%Y%m%d_%H%M%S')}")
            shutil.copy2(dst, bak)
            action = "backup+copy"
        else:
            raise RuntimeError(f"目标已存在且内容不同：{dst}；确认覆盖请加 --force")
    if action != "skip":
        shutil.copy2(src, dst)
    arc = char_dir / "lora" / version / dst.name
    arc.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, arc)
    log = char_dir / "output" / "promote.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a", encoding="utf-8") as f:
        f.write(f"{now_local().isoformat(timespec='seconds')}\t{action}\t{src}\t{dst}\t{src_hash}\n")
    return {"action": action, "src": str(src), "comfy_path": str(dst), "archive_path": str(arc), "sha256_head": src_hash, "ref": f"{key}\\{dst.name}"}


def run_train(cfg: dict[str, Any], config_path: Path, timeout: int | None = None) -> int:
    cmd = train_command(cfg, config_path)
    print("[train] " + " ".join(cmd))
    return subprocess.call(cmd, cwd=str(Path(cmd[1]).parent), timeout=timeout)