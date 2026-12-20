"""人物资产目录：可读文件夹名、meta.yaml、别名索引与数据集落盘。"""
from __future__ import annotations

import datetime as dt
import shutil
from pathlib import Path
from typing import Any

from .config import resolve_path
from .utils import (
    load_json,
    now_local,
    now_stamp,
    read_yaml,
    safe_key,
    sanitize_filename,
    save_json,
    write_yaml,
)


def suggest_trigger(nickname: str, platform_id: str = "") -> str:
    """从昵称/平台号生成 2-24 位 ASCII 触发词建议。"""
    base = (platform_id or "").strip()
    ascii_ok = "".join(ch for ch in base.lower() if ch.isalnum())
    if len(ascii_ok) >= 2:
        return safe_key(ascii_ok)
    try:
        from pypinyin import lazy_pinyin

        py = "".join(lazy_pinyin(nickname or ""))
        cand = "".join(ch for ch in py.lower() if ch.isalnum())
        if len(cand) >= 2:
            return safe_key(cand)
    except Exception:
        pass
    return safe_key("", fallback="char")


def default_folder_name(nickname: str, platform: str = "douyin", platform_id: str = "") -> str:
    platform_cn = {"douyin": "抖音", "xiaohongshu": "小红书", "weibo": "微博", "bilibili": "B站"}.get(platform, platform)
    who = (nickname or platform_id or "人物").strip()
    pid = (platform_id or "unknown").strip()
    name = f"{who}（{platform_cn}_{pid}）"
    return sanitize_filename(name, fallback="人物", max_len=90)


def _index_path(cfg: dict[str, Any]) -> Path:
    return resolve_path(cfg, cfg.get("paths", {}).get("character_index", "characters/_index.json"))


def load_index(cfg: dict[str, Any]) -> dict[str, Any]:
    data = load_json(_index_path(cfg), None)
    if not isinstance(data, dict) or "characters" not in data:
        data = {"version": 1, "characters": {}}
    return data


def lookup_character(query: str, cfg: dict[str, Any]) -> list[dict[str, Any]]:
    idx = load_index(cfg)
    q = (query or "").strip().casefold()
    if not q:
        return []
    hits: list[dict[str, Any]] = []
    for key, ent in (idx.get("characters") or {}).items():
        fields = [key, ent.get("folder_name", ""), ent.get("display_name", ""), ent.get("trigger", "")]
        fields += list(ent.get("aliases") or [])
        for p in ent.get("platforms") or []:
            fields += [str(p.get("platform", "")), str(p.get("platform_id", "")), str(p.get("author_id", ""))]
        blob = " ".join(str(x) for x in fields).casefold()
        if q in blob:
            hits.append(ent)
    return hits


def _ensure_dirs(cdir: Path) -> None:
    dirs = [
        "dataset/v1/train",
        "dataset/v1/reg",
        "dataset/v1/raw",
        "lora/v1",
        "train/v1",
        "train/logs",
        "ref/定妆",
        "ref/表情",
        "ref/素材",
        "output",
        "report",
    ]
    for d in dirs:
        (cdir / d).mkdir(parents=True, exist_ok=True)


def _backup_if_nonempty(d: Path, stamp: str) -> None:
    if d.exists() and any(d.iterdir()):
        bak = d.with_name(d.name + f".bak_{stamp}")
        shutil.move(str(d), str(bak))
        d.mkdir(parents=True, exist_ok=True)


def export_character(
    work_dir: str | Path,
    *,
    author: dict[str, Any],
    selected: list[dict[str, Any]],
    refs: list[dict[str, Any]],
    cfg: dict[str, Any],
    trigger: str,
    folder_name: str | None = None,
    character_key: str | None = None,
    since: str | None = None,
    until: str | None = None,
    report_info: dict[str, Any] | None = None,
    source_trigger: str | None = None,
) -> dict[str, Any]:
    root = resolve_path(cfg, cfg.get("paths", {}).get("characters_root", "characters"))
    root.mkdir(parents=True, exist_ok=True)
    platform = author.get("platform", "douyin")
    nickname = author.get("nickname", "")
    platform_id = author.get("platform_id", "")
    key = safe_key(character_key or trigger, fallback=suggest_trigger(nickname, platform_id))
    if key in ("v1", "v2", "test", "new", "model", "lora", "char", "tmp"):
        key = key + "x"
    folder = sanitize_filename(folder_name or default_folder_name(nickname, platform, platform_id), fallback=key, max_len=90)
    cdir = root / folder
    stamp = now_stamp()
    if cdir.exists():
        meta_path = cdir / "meta.yaml"
        old_meta = read_yaml(meta_path) if meta_path.exists() else {}
        if old_meta.get("managed_by") != "x-to-lora":
            raise RuntimeError(f"人物文件夹已存在且不是 X to Lora 管理：{cdir}。请换一个文件夹名或手动处理。")
    _ensure_dirs(cdir)
    train_dir = cdir / "dataset/v1/train"
    _backup_if_nonempty(train_dir, stamp)
    ref_dir = cdir / "ref/定妆"
    _backup_if_nonempty(ref_dir, stamp)

    copied = 0
    for rec in selected:
        sp = rec.get("selected_path")
        if not sp or not Path(sp).exists():
            continue
        n = int(rec.get("selected_index") or copied + 1)
        dst = train_dir / f"{key}_{n:02d}.jpg"
        shutil.copy2(sp, dst)
        cap_path = Path(sp).with_suffix(".txt")
        txt = rec.get("caption") or (cap_path.read_text(encoding="utf-8").strip() if cap_path.exists() else "")
        if not txt:
            txt = f"{trigger}, a person, portrait"
        # 离线导出时用户可能改了触发词：把图注开头的旧触发词替换成新触发词，保证与 train.trigger_word 一致
        if source_trigger and source_trigger != trigger and txt.startswith(source_trigger):
            rest = txt[len(source_trigger):].lstrip(" ,，")
            txt = f"{trigger}, {rest}" if rest else trigger
        (train_dir / f"{key}_{n:02d}.txt").write_text(txt + "\n", encoding="utf-8")
        rec["dataset_file"] = str(dst)
        copied += 1
    ref_copied = 0
    for rec in refs:
        sp = rec.get("selected_path") or rec.get("path")
        if not sp or not Path(sp).exists():
            continue
        ref_copied += 1
        shutil.copy2(sp, ref_dir / f"{key}_ref_{ref_copied:02d}.jpg")

    # 复制报告
    rep_src = Path(work_dir) / "report"
    rep_dst = cdir / "report"
    if rep_src.exists():
        for item in rep_src.iterdir():
            target = rep_dst / item.name
            if item.is_dir():
                if target.exists():
                    shutil.rmtree(target)
                shutil.copytree(item, target)
            else:
                shutil.copy2(item, target)

    today = dt.date.today().isoformat()
    aliases = [nickname, platform_id, key]
    aliases = [a for i, a in enumerate(aliases) if a and a not in aliases[:i]]
    platforms = [{
        "platform": platform,
        "platform_name": author.get("platform_name", platform),
        "platform_id": platform_id,
        "author_id": author.get("author_id", ""),
        "profile_url": author.get("profile_url", ""),
    }]
    meta = {
        "name": key,
        "character_key": key,
        "display_name": nickname or key,
        "folder_name": folder,
        "managed_by": "x-to-lora",
        "trigger": trigger,
        "aliases": aliases,
        "platforms": platforms,
        "base": cfg.get("train", {}).get("base", "qwen21"),
        "status": "数据集就绪",
        "current_version": "v1",
        "created": today,
        "relation": "",
        "note": f"由 X to Lora 生成；来源 {author.get('profile_url','')}",
        "versions": [{
            "version": "v1",
            "lora": "",
            "steps": 0,
            "dataset_size": copied,
            "seed": 0,
            "settled": False,
            "date": today,
            "note": "数据集已生成，尚未训练",
        }],
        "datasets": [{
            "version": "v1",
            "path": "dataset/v1",
            "train_images": copied,
            "source_url": author.get("profile_url", ""),
            "since": since,
            "until": until,
            "exported_at": now_local().isoformat(timespec="seconds"),
        }],
        "x2l": {
            "source_url": author.get("profile_url", ""),
            "work_dir": str(Path(work_dir).resolve()),
            "since": since,
            "until": until,
            "exported_at": now_local().isoformat(timespec="seconds"),
            "source_mix": (report_info or {}).get("source_mix_selected", {}),
            "report": str((rep_dst / "contact_sheet.html").resolve()),
        },
    }
    write_yaml(cdir / "meta.yaml", meta)

    # _index.json
    idx = load_index(cfg)
    idx.setdefault("characters", {})[key] = {
        "character_key": key,
        "folder_name": folder,
        "folder_path": str(cdir),
        "display_name": meta["display_name"],
        "aliases": aliases,
        "platforms": platforms,
        "trigger": trigger,
        "lora": "",
        "status": "数据集就绪",
        "managed_by": "x-to-lora",
        "updated_at": now_local().isoformat(timespec="seconds"),
    }
    save_json(_index_path(cfg), idx)

    # _registry.tsv 追加（已有 key 不重复追加）
    reg = resolve_path(cfg, cfg.get("paths", {}).get("registry", "characters/_registry.tsv"))
    reg.parent.mkdir(parents=True, exist_ok=True)
    existing = reg.read_text(encoding="utf-8").splitlines() if reg.exists() else []
    has_header = bool(existing and existing[0].startswith("name\t"))
    has_key = any(line.split("\t", 1)[0] == key for line in existing[1:] if line.strip())
    if not has_header:
        with open(reg, "a", encoding="utf-8") as f:
            f.write("name\tdisplay\ttrigger\tbase\tcurrent_version\tstatus\tcreated\tpath\n")
    if not has_key:
        with open(reg, "a", encoding="utf-8") as f:
            f.write(
                f"{key}\t{meta['display_name']}\t{trigger}\t{meta['base']}\tv1\t数据集就绪\t{today}\t{cdir}\n"
            )

    return {
        "character_key": key,
        "folder_name": folder,
        "folder_path": str(cdir),
        "train_dir": str(train_dir),
        "ref_dir": str(ref_dir),
        "dataset_images": copied,
        "ref_images": ref_copied,
        "meta_path": str(cdir / "meta.yaml"),
        "report": str(rep_dst / "contact_sheet.html"),
    }