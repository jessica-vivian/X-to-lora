"""v1.0 主流水线：解析 → 列表/时间过滤 → 采集 → 抽帧 → 聚类 → 筛选 → 报告 → 打标 → 落盘。"""
from __future__ import annotations

import random
import shutil
import time
from pathlib import Path
from typing import Any

from .caption import caption_selected
from .character import export_character, suggest_trigger
from .config import resolve_path
from .face import FaceEngine, cluster_embeddings, cosine
from .gpu import build_training_plan
from .manifest import StateDB
from .media import imread
from .report import build_report
from .select import ANGLE_GROUPS, SHOTS, dedupe, evaluate_frame, select_buckets
from .utils import (
    iso_local,
    load_json,
    now_local,
    now_stamp,
    parse_date,
    repo_root,
    save_json,
)
from ..adapters.douyin import DouyinAdapter


def get_adapter(url: str, cfg: dict[str, Any]):
    adapters = [DouyinAdapter(cfg)]
    for a in adapters:
        if a.detect(url):
            return a
    raise RuntimeError("暂不支持该链接平台；v1.0 目前只支持抖音链接。")


def make_work_dir(cfg: dict[str, Any], author: dict[str, Any]) -> Path:
    out_root = resolve_path(cfg, cfg.get("paths", {}).get("output_root", "outputs"))
    aid = author.get("author_id") or "unknown"
    wd = out_root / author.get("platform", "douyin") / aid / now_stamp()
    for d in ("raw", "frames", "selected", "report"):
        (wd / d).mkdir(parents=True, exist_ok=True)
    return wd


def resolve_link(url: str, cfg: dict[str, Any]) -> dict[str, Any]:
    adapter = get_adapter(url, cfg)
    try:
        author = adapter.resolve_author(url)
        return author.to_dict()
    finally:
        adapter.close()


def _clean_record(rec: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for k, v in rec.items():
        if k.startswith("_"):
            continue
        if isinstance(v, Path):
            out[k] = str(v)
        else:
            out[k] = v
    return out


def _frame_records_from_media(
    work: dict[str, Any],
    files: list[str],
    source_type: str,
    work_dir: Path,
    cfg: dict[str, Any],
) -> list[dict[str, Any]]:
    scfg = cfg.get("scrape", {})
    records: list[dict[str, Any]] = []
    wid = work["work_id"]
    for f in files:
        p = Path(f)
        if source_type == "original" and work.get("kind") == "video" and p.suffix.lower() in (".mp4", ".mov", ".mkv", ".webm"):
            frames = extract_video_frames_safe(
                p, work_dir / "frames" / wid, work_id=wid,
                fps=float(scfg.get("frame_fps", 1.5)),
                max_frames=int(scfg.get("max_frames_per_work", 10)),
                scene_thresh=float(scfg.get("scene_diff_threshold", 0.38)),
            )
            for fr in frames:
                records.append({
                    "work_id": wid,
                    "work_url": work["url"],
                    "publish_time": work.get("publish_time"),
                    "source_type": source_type,
                    "media_file": str(p),
                    "path": fr["path"],
                    "time": fr["time"],
                })
        else:
            records.append({
                "work_id": wid,
                "work_url": work["url"],
                "publish_time": work.get("publish_time"),
                "source_type": source_type,
                "media_file": str(p),
                "path": str(p),
                "time": None,
            })
    return records


def extract_video_frames_safe(video_path: Path, out_dir: Path, **kwargs) -> list[dict[str, Any]]:
    from .media import extract_video_frames

    return extract_video_frames(video_path, out_dir, **kwargs)


def probe_clusters(url: str, cfg: dict[str, Any], *, since: str | None = None, until: str | None = None,
                   include_unknown_date: bool = False, sample_works: int = 3) -> dict[str, Any]:
    """轻量探测：解析作者 + 拉取前几条作品抽帧，给出主人物候选簇。"""
    adapter = get_adapter(url, cfg)
    try:
        author = adapter.resolve_author(url)
        ad = author.to_dict()
        since_dt = parse_date(since or cfg.get("scrape", {}).get("since"), end_of_day=False)
        until_dt = parse_date(until or cfg.get("scrape", {}).get("until"), end_of_day=True)
        works, wstats = adapter.list_works(
            author, limit=max(sample_works, 10), since=since_dt, until=until_dt,
            include_unknown_date=include_unknown_date, max_works=max(sample_works, 10),
        )
        wd = make_work_dir(cfg, ad)
        save_json(wd / "author.json", ad)
        subset = works[:sample_works]
        db = StateDB(wd / "state.db")
        frames: list[dict[str, Any]] = []
        try:
            for w in subset:
                mr = adapter.fetch_media(w, wd)
                db.put(w.work_id, status="ok" if mr.files else "failed", source_type=mr.source_type,
                       files=mr.files, errors=mr.errors)
                frames += _frame_records_from_media(w.to_manifest(), mr.files, mr.source_type, wd, cfg)
        finally:
            db.close()
        engine = _get_face_engine(cfg)
        faces_by_path, clusters_raw, clusters_out = _analyze_and_cluster(frames, engine, cfg)
        # 为每个簇挑 4 张代表帧
        for c, co in zip(clusters_raw, clusters_out):
            co["sample_frames"] = c.frame_refs[:5]
            co["estimated_share"] = round(c.size / max(1, sum(x.size for x in clusters_raw)), 3)
        clusters_path = wd / "clusters.json"
        save_json(clusters_path, {"author": ad, "work_stats": wstats, "works_sampled": len(subset), "clusters": clusters_out})
        return {
            "author": ad,
            "work_dir": str(wd),
            "work_stats": wstats,
            "works_sampled": len(subset),
            "clusters": clusters_out,
            "clusters_json": str(clusters_path),
        }
    finally:
        adapter.close()


def _get_face_engine(cfg: dict[str, Any]) -> FaceEngine:
    model_dir = resolve_path(cfg, cfg.get("paths", {}).get("model_dir", "assets/models"))
    return FaceEngine.from_models_dir(model_dir)


def _analyze_and_cluster(frames: list[dict[str, Any]], engine: FaceEngine, cfg: dict[str, Any]):
    faces_by_path: dict[str, list] = {}
    cluster_items: list[tuple[str, Any]] = []
    for rec in frames:
        img = imread(rec["path"])
        if img is None:
            faces_by_path[rec["path"]] = []
            continue
        faces = engine.detect(img)
        faces_by_path[rec["path"]] = faces
        if faces:
            # 每帧取最大人脸参与主人物聚类，避免合影/背景路人稀释
            main = max(faces, key=lambda f: f.bbox[2] * f.bbox[3])
            if main.embedding is not None:
                cluster_items.append((rec["path"], main.embedding))
    scfg = cfg.get("select", {})
    clusters = cluster_embeddings(cluster_items, sim_thresh=float(scfg.get("cluster_sim", 0.42)))
    clusters_out = []
    for c in clusters:
        clusters_out.append({
            "cluster_id": c.id,
            "frame_count": c.size,
            "sample_frames": c.frame_refs[:5],
            "estimated_share": round(c.size / max(1, len(cluster_items)), 3),
        })
    return faces_by_path, clusters, clusters_out


def scan(
    url: str,
    cfg: dict[str, Any],
    *,
    since: str | None = None,
    until: str | None = None,
    include_unknown_date: bool = False,
    max_works: int | None = None,
    cluster_index: int = 0,
    trigger: str | None = None,
    folder_name: str | None = None,
    character_key: str | None = None,
    do_caption: bool = True,
    do_export: bool = False,
    work_dir: str | None = None,
    fast: bool = False,
) -> dict[str, Any]:
    adapter = get_adapter(url, cfg)
    try:
        author = adapter.resolve_author(url)
        ad = author.to_dict()
        since_s = since if since is not None else cfg.get("scrape", {}).get("since")
        until_s = until if until is not None else cfg.get("scrape", {}).get("until")
        since_dt = parse_date(since_s, end_of_day=False)
        until_dt = parse_date(until_s, end_of_day=True)
        wd = Path(work_dir) if work_dir else make_work_dir(cfg, ad)
        for d in ("raw", "frames", "selected", "report"):
            (wd / d).mkdir(parents=True, exist_ok=True)
        save_json(wd / "author.json", ad)

        cap = int(max_works or cfg.get("scrape", {}).get("max_works", 200))
        works_all, wstats = adapter.list_works(
            author, limit=cap, since=since_dt, until=until_dt,
            include_unknown_date=include_unknown_date, max_works=cap,
        )
        save_json(wd / "works_in_range.json", [w.to_manifest() for w in works_all])
        print(f"[list] 发现 {wstats['discovered']}，范围内 {wstats['in_range']}，范围外跳过 {wstats['out_of_range']}，"
              f"日期未知 {wstats['unknown_date']}")

        db = StateDB(wd / "state.db")
        frames: list[dict[str, Any]] = []
        fetched = 0
        failed = 0
        source_counts: dict[str, int] = {}
        try:
            for i, w in enumerate(works_all, 1):
                cached = db.get(w.work_id)
                if cached and cached.get("status") == "ok" and all(Path(p).exists() for p in cached.get("files", [])):
                    mr_files, mr_src = cached["files"], cached["source_type"]
                    print(f"[fetch {i}/{len(works_all)}] 复用缓存 {w.work_id} ({mr_src})")
                else:
                    res = adapter.fetch_media(w, wd)
                    db.put(w.work_id, status="ok" if res.files else "failed", source_type=res.source_type,
                           files=res.files, errors=res.errors, payload=w.to_manifest())
                    mr_files, mr_src = res.files, res.source_type
                    if res.files:
                        print(f"[fetch {i}/{len(works_all)}] {w.work_id} {mr_src} ×{len(res.files)}"
                              + (f" errors={len(res.errors)}" if res.errors else ""))
                    else:
                        print(f"[fetch {i}/{len(works_all)}] 失败 {w.work_id}: {res.errors[:1]}")
                    if not fast:
                        time.sleep(random.uniform(float(cfg.get("scrape", {}).get("delay_min", 1.2)),
                                                  float(cfg.get("scrape", {}).get("delay_max", 2.4))))
                if mr_files:
                    fetched += 1
                    source_counts[mr_src] = source_counts.get(mr_src, 0) + 1
                    frames += _frame_records_from_media(w.to_manifest(), mr_files, mr_src, wd, cfg)
                else:
                    failed += 1
        finally:
            db.close()
        wstats.update(fetched=fetched, failed=failed, source_counts=source_counts)
        print(f"[frames] 候选帧 {len(frames)}，来源作品 {source_counts}")

        if not frames:
            raise RuntimeError("没有采集到任何可用帧（全部下载/截图失败）。可先运行 login 再重试。")

        engine = _get_face_engine(cfg)
        faces_by_path, clusters, clusters_out = _analyze_and_cluster(frames, engine, cfg)
        print(f"[cluster] 人脸簇 {len(clusters_out)}: " + ", ".join(str(c["frame_count"]) for c in clusters_out))
        clusters_save = {"author": ad, "clusters": clusters_out}
        save_json(wd / "clusters.json", clusters_save)
        if not clusters:
            raise RuntimeError("所有帧都没检测到人脸。可换账号/检查截图兜底，或改选作品。")
        if cluster_index < 0 or cluster_index >= len(clusters):
            raise RuntimeError(f"cluster_index={cluster_index} 超出范围（共 {len(clusters)} 簇）")
        target = clusters[cluster_index]
        clusters_save["chosen_cluster"] = cluster_index
        save_json(wd / "clusters.json", clusters_save)
        print(f"[cluster] 选定主人物簇 #{target.id}，帧数 {target.size}")

        # 逐帧评估
        records: list[dict[str, Any]] = []
        for i, rec in enumerate(frames, 1):
            faces = faces_by_path.get(rec["path"]) or []
            ev = evaluate_frame(rec, faces, target.centroid, cfg)
            ev["id"] = i
            records.append(ev)
        dedupe(records, cfg, faces_by_path)
        passed = sum(1 for r in records if r.get("passed"))
        print(f"[select] 通过质量门槛 {passed}/{len(records)}")

        trig = trigger or suggest_trigger(author.nickname, author.platform_id)
        key = character_key or trig
        selected, refs, missing = select_buckets(records, cfg, prefix=key, out_dir=wd / "selected")
        print(f"[select] 入选 {len(selected)} 张；缺失桶 {missing or '无'}")

        caption_info: dict[str, Any] | None = None
        if do_caption and selected:
            caption_info = caption_selected(selected, trigger=trig, cfg=cfg)
            print(f"[caption] {caption_info}")
        elif selected:
            for r in selected:
                r.setdefault("caption", "")
                r.setdefault("caption_source", "skipped")

        requested = {
            "since": since_s,
            "until": until_s,
            "include_unknown_date": include_unknown_date,
            "max_works": cap,
            "target_min": int(cfg.get("select", {}).get("target_min", 30)),
            "target_max": int(cfg.get("select", {}).get("target_max", 50)),
            "trigger": trig,
            "character_key": key,
            "folder_name": folder_name,
        }
        report = build_report(
            wd, author=ad, requested=requested, work_stats=wstats, records=records,
            selected=selected, refs=refs, missing_buckets=missing, clusters=clusters_out,
            caption_info=caption_info,
        )
        manifest = {
            "generated_at": iso_local(now_local()),
            "author": ad,
            "requested": requested,
            "work_stats": wstats,
            "clusters": clusters_out,
            "chosen_cluster": cluster_index,
            "records": [_clean_record(r) for r in records],
        }
        save_json(wd / "manifest.json", manifest)

        out: dict[str, Any] = {
            "work_dir": str(wd),
            "author": ad,
            "work_stats": wstats,
            "selected_count": len(selected),
            "missing_buckets": missing,
            "caption_info": caption_info,
            "contact_sheet": str(wd / "report" / "contact_sheet.html"),
            "report_json": str(wd / "report" / "report.json"),
            "manifest": str(wd / "manifest.json"),
            "selected": [r.get("selected_name") for r in selected],
        }
        if do_export:
            exp = export_character(
                wd, author=ad, selected=selected, refs=refs, cfg=cfg,
                trigger=trig, folder_name=folder_name, character_key=key,
                since=since_s, until=until_s, report_info=report,
            )
            out["character"] = exp
        # 每次扫描/导出后自动附带本地显卡适配、步数/耗时预估与空闲时段建议（只读检测，不启动训练）
        out["training_plan"] = build_training_plan(cfg, dataset_size=len(selected))
        return out
    finally:
        adapter.close()

def export_from_work_dir(
    work_dir: str | Path,
    cfg: dict[str, Any],
    *,
    trigger: str | None = None,
    folder_name: str | None = None,
    character_key: str | None = None,
) -> dict[str, Any]:
    """离线导出：复用已生成的工作目录（report.json + selected 文件），不再联网/重新抽帧。"""
    wd = Path(work_dir)
    author = load_json(wd / "author.json", None)
    report = load_json(wd / "report" / "report.json", None)
    if not author:
        raise RuntimeError(f"工作目录缺少 author.json：{wd}")
    if not report or not report.get("selected"):
        raise RuntimeError(f"工作目录缺少 report.json/入选结果，请先完成一次不带 --no-caption 的 scan：{wd}")
    req = report.get("requested") or {}
    trig = trigger or req.get("trigger") or suggest_trigger(author.get("nickname", ""), author.get("platform_id", ""))
    key = character_key or req.get("character_key") or trig
    selected = report.get("selected") or []
    # build_report 把 refs 序列化成了 selected_name 字符串，这里映射回 selected 记录
    by_name = {r.get("selected_name"): r for r in selected if r.get("selected_name")}
    refs: list[dict[str, Any]] = []
    for x in report.get("refs") or []:
        if isinstance(x, dict):
            refs.append(x)
        elif isinstance(x, str):
            if x in by_name:
                refs.append(by_name[x])
            elif (wd / "selected" / x).exists():
                refs.append({"selected_path": str(wd / "selected" / x), "selected_name": x})
            elif Path(x).exists():
                refs.append({"selected_path": x})
    exp = export_character(
        wd, author=author, selected=selected, refs=refs,
        cfg=cfg, trigger=trig, folder_name=folder_name or req.get("folder_name"), character_key=key,
        since=req.get("since"), until=req.get("until"), report_info=report,
        source_trigger=req.get("trigger"),
    )
    plan = build_training_plan(cfg, dataset_size=int(exp.get("dataset_images", len(selected))))
    return {"work_dir": str(wd), "author": author, "character": exp, "training_plan": plan}
