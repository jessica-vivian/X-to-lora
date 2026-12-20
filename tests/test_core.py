"""离线自测：不依赖抖音网络，验证日期、命名、索引、报告与导出。"""
from __future__ import annotations

import copy
import datetime as dt
import tempfile
from pathlib import Path

import numpy as np

from scripts.core.caption import template_caption
from scripts.core.character import (
    default_folder_name,
    export_character,
    lookup_character,
    suggest_trigger,
)
from scripts.core.gpu import build_training_plan, recommend_steps
from scripts.core.media import imwrite
from scripts.core.report import build_report
from scripts.core.select import select_buckets
from scripts.core.utils import parse_date, sanitize_filename, ts_to_local


def run_self_test(cfg: dict) -> dict:
    # 1) 日期闭区间
    since = parse_date("2025-01-01")
    until = parse_date("2025-01-01", end_of_day=True)
    assert since and since.hour == 0 and since.minute == 0
    assert until and until.hour == 23 and until.second == 59
    assert ts_to_local(1735660800) is not None  # 2025-01-01 00:00 UTC+8

    # 2) 文件名与触发词
    assert sanitize_filename('林夏:抖音/测试*?') == "林夏_抖音_测试_"
    trig = suggest_trigger("林夏", "")
    assert 2 <= len(trig) <= 24 and trig.isalnum() and trig.islower()
    folder = default_folder_name("林夏", "douyin", "linxia123")
    assert folder == "林夏（抖音_linxia123）", folder

    tmp = Path(tempfile.mkdtemp(prefix="x2l_selftest_"))
    # 3) 造 12 张假图，验证分桶选图 + 联系表
    recs = []
    buckets = [("front", "closeup"), ("front", "head_shoulders"), ("three_quarter", "head_shoulders"),
               ("profile", "half_body"), ("front", "full_body")]
    for i in range(12):
        p = tmp / "src" / f"img_{i:02d}.jpg"
        img = np.zeros((640, 480, 3), dtype=np.uint8)
        img[:, :, 0] = (i * 20) % 255
        img[100:350, 100:380] = (230, 210, 190)
        imwrite(p, img)
        a, s = buckets[i % len(buckets)]
        recs.append({
            "id": i + 1, "path": str(p), "work_id": f"w{i}", "work_url": "https://example.com/w",
            "publish_time": "2025-06-01T12:00:00+08:00", "source_type": "original",
            "time": 1.0, "passed": True, "quality_score": 90 - i,
            "angle": a, "angle_group": a, "shot": s, "caption": template_caption(trig, s, a),
        })
    selected, refs, missing = select_buckets(recs, cfg, prefix=trig, out_dir=tmp / "selected")
    assert len(selected) == 12, len(selected)
    assert len(refs) >= 3
    for r in selected[:3]:
        r["caption"] = template_caption(trig, r["shot"], r["angle_group"])
    rep = build_report(
        tmp / "work", author={"platform": "douyin", "platform_name": "抖音", "nickname": "林夏",
                              "platform_id": "linxia123", "profile_url": "https://www.douyin.com/user/x",
                              "author_id": "x"},
        requested={"since": "2025-01-01", "until": None, "target_min": 30, "target_max": 50,
                   "include_unknown_date": False},
        work_stats={"discovered": 20, "in_range": 15, "out_of_range": 4, "unknown_date": 1,
                    "returned": 15, "fetched": 12},
        records=recs, selected=selected, refs=refs, missing_buckets=missing, clusters=[],
        caption_info={"backend": "template", "ok": 10, "total": 10, "note": "selftest"},
    )
    assert rep["selected_count"] == 12
    assert (tmp / "work" / "report" / "contact_sheet.html").exists()

    # 4) 导出到临时人物根目录并查索引
    tcfg = copy.deepcopy(cfg)
    chars = tmp / "characters"
    tcfg["paths"]["characters_root"] = str(chars)
    tcfg["paths"]["character_index"] = str(chars / "_index.json")
    tcfg["paths"]["registry"] = str(chars / "_registry.tsv")
    exp = export_character(
        tmp / "work", author={"platform": "douyin", "platform_name": "抖音", "nickname": "林夏",
                              "platform_id": "linxia123", "author_id": "x",
                              "profile_url": "https://www.douyin.com/user/x"},
        selected=selected, refs=refs, cfg=tcfg, trigger=trig,
        folder_name=folder, character_key=trig, since="2025-01-01", until=None,
        report_info=rep,
    )
    assert Path(exp["folder_path"]).name == "林夏（抖音_linxia123）"
    assert exp["dataset_images"] == 12
    assert (Path(exp["folder_path"]) / "dataset/v1/train" / f"{trig}_01.txt").exists()
    hits = lookup_character("linxia123", tcfg)
    assert len(hits) == 1 and hits[0]["trigger"] == trig
    hits2 = lookup_character("林夏", tcfg)
    assert len(hits2) == 1
    meta = (Path(exp["folder_path"]) / "meta.yaml").read_text(encoding="utf-8")
    assert "managed_by: x-to-lora" in meta and "folder_name:" in meta

    # 5) 本地显卡训练计划（注入假 GPU + 固定时间，不依赖本机显卡）
    tz8 = dt.timezone(dt.timedelta(hours=8))
    steps30, _ = recommend_steps(30, tcfg)
    steps15, _ = recommend_steps(15, tcfg)
    steps60, _ = recommend_steps(60, tcfg)
    assert (steps15, steps30, steps60) == (1600, 1800, 2000), (steps15, steps30, steps60)
    now_f = dt.datetime(2026, 12, 20, 10, 0, tzinfo=tz8)
    gpu_ready = {"available": True, "error": "", "source": "selftest", "gpus": [{
        "index": 0, "name": "NVIDIA GeForce RTX 4080", "vram_total_gb": 15.99,
        "vram_used_gb": 0.8, "vram_free_gb": 15.19, "utilization_gpu": 3.0, "temperature_c": 35.0,
    }]}
    plan = build_training_plan(tcfg, dataset_size=30, now=now_f, gpu_info=gpu_ready)
    assert plan["compatibility"]["status"] == "ready"
    assert plan["steps"] == 1800 and plan["profile"]["measured"] is True
    assert 110 <= plan["duration"]["low_minutes"] <= 112
    assert 115 <= plan["duration"]["high_minutes"] <= 118
    assert plan["smoke_steps"] == 200 and 13 <= plan["smoke_duration"]["low_minutes"] <= 16
    assert plan["idle_window"]["next"]["start"].startswith("2026-12-20T23:00")
    # 显存被占：应提示先释放显存
    gpu_busy = copy.deepcopy(gpu_ready)
    gpu_busy["gpus"][0].update(vram_used_gb=14.4, vram_free_gb=1.59)
    plan_busy = build_training_plan(tcfg, dataset_size=30, now=now_f, gpu_info=gpu_busy)
    assert plan_busy["compatibility"]["status"] == "needs_vram_free"
    # 小显存：应提示低显存方案/换卡
    gpu_low = copy.deepcopy(gpu_ready)
    gpu_low["gpus"][0].update(name="NVIDIA GeForce RTX 3060", vram_total_gb=8.0, vram_used_gb=1.0, vram_free_gb=7.0)
    plan_low = build_training_plan(tcfg, dataset_size=30, now=now_f, gpu_info=gpu_low)
    assert plan_low["compatibility"]["status"] == "insufficient"
    # 深夜已在空闲窗口内：应立即开训
    now_night = dt.datetime(2026, 12, 20, 23, 30, tzinfo=tz8)
    plan_night = build_training_plan(tcfg, dataset_size=30, now=now_night, gpu_info=gpu_ready)
    assert plan_night["idle_window"]["next"]["immediate"] is True

    return {
        "ok": True,
        "checks": ["date_range_inclusive", "filename_sanitize", "trigger_pinyin", "folder_name",
                   "bucket_select", "contact_sheet", "character_export", "alias_lookup",
                   "gpu_training_plan"],
        "selected": len(selected),
        "folder": exp["folder_path"],
        "trigger": trig,
    }
