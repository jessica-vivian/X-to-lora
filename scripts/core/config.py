"""配置加载：config.example.yaml + 本机 config.yaml，支持命令行覆盖。"""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from .utils import read_yaml, repo_root


def _deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config(path: str | Path | None = None) -> dict[str, Any]:
    root = repo_root()
    example = root / "config.example.yaml"
    local = root / "config.yaml"
    cfg = read_yaml(example)
    if local.exists() and (path is None or Path(path).resolve() == local.resolve()):
        cfg = _deep_merge(cfg, read_yaml(local))
    if path:
        p = Path(path)
        if not p.is_absolute():
            p = root / p
        if not p.exists():
            raise FileNotFoundError(f"配置文件不存在：{p}")
        cfg = _deep_merge(cfg, read_yaml(p))
    cfg["_repo_root"] = str(root)
    return cfg


def resolve_path(cfg: dict[str, Any], value: str | Path) -> Path:
    p = Path(value)
    if p.is_absolute():
        return p
    return Path(cfg.get("_repo_root", repo_root())) / p


def merge_cli(cfg: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
    """把 CLI 传入的非 None 值写到点分路径，例如 scrape.since。"""
    out = copy.deepcopy(cfg)
    for dotted, val in kwargs.items():
        if val is None:
            continue
        keys = dotted.split("__")
        cur = out
        for k in keys[:-1]:
            cur = cur.setdefault(k, {})
        cur[keys[-1]] = val
    return out