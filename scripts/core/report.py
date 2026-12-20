"""报告与联系表生成。"""
from __future__ import annotations

import html
import json
from collections import Counter
from pathlib import Path
from typing import Any

from .media import imread, imwrite
from .select import ANGLE_GROUPS, SHOTS
from .utils import iso_local, now_local, save_json


def _thumb(src: str | Path, dst: str | Path, size: int = 360) -> bool:
    import cv2

    img = imread(src)
    if img is None:
        return False
    h, w = img.shape[:2]
    scale = min(1.0, size / float(max(h, w)))
    if scale < 1.0:
        img = cv2.resize(img, (max(1, int(w * scale)), max(1, int(h * scale))), interpolation=cv2.INTER_AREA)
    return imwrite(dst, img, quality=84)


def build_report(
    work_dir: str | Path,
    *,
    author: dict[str, Any],
    requested: dict[str, Any],
    work_stats: dict[str, Any],
    records: list[dict[str, Any]],
    selected: list[dict[str, Any]],
    refs: list[dict[str, Any]],
    missing_buckets: list[str],
    clusters: list[dict[str, Any]],
    caption_info: dict[str, Any] | None = None,
) -> dict[str, Any]:
    work_dir = Path(work_dir)
    report_dir = work_dir / "report"
    thumbs = report_dir / "thumbs"
    # 重跑同一工作目录时清掉上一轮的缩略图，避免旧文件名残留进导出报告
    if thumbs.exists():
        import shutil
        shutil.rmtree(thumbs, ignore_errors=True)
    thumbs.mkdir(parents=True, exist_ok=True)

    reasons = Counter(r.get("reject_reason") or "selected" for r in records if not r.get("passed"))
    source_selected = Counter(r.get("source_type", "unknown") for r in selected)
    source_all = Counter(r.get("source_type", "unknown") for r in records)
    matrix = {a: {s: 0 for s in SHOTS} for a in ANGLE_GROUPS}
    for r in selected:
        a, s = r.get("angle_group", "front"), r.get("shot", "head_shoulders")
        matrix.setdefault(a, {x: 0 for x in SHOTS})
        matrix[a][s] = matrix[a].get(s, 0) + 1

    report = {
        "generated_at": iso_local(now_local()),
        "author": author,
        "requested": requested,
        "work_stats": work_stats,
        "frames_total": len(records),
        "selected_count": len(selected),
        "target_min": requested.get("target_min", 30),
        "target_max": requested.get("target_max", 50),
        "shortfall": max(0, int(requested.get("target_min", 30)) - len(selected)),
        "source_mix_selected": dict(source_selected),
        "source_mix_all_frames": dict(source_all),
        "rejection_reasons": dict(reasons.most_common()),
        "bucket_matrix": matrix,
        "missing_buckets": missing_buckets,
        "clusters": clusters,
        "caption": caption_info or {},
        "selected": selected,
        "refs": [r.get("selected_name") for r in refs],
    }
    save_json(report_dir / "report.json", report)

    lines = [
        f"# X to Lora 报告 — {author.get('nickname','')}",
        "",
        f"- 平台：{author.get('platform_name','抖音')}",
        f"- 昵称：{author.get('nickname','')}",
        f"- 平台号：{author.get('platform_id','')}",
        f"- 主页：{author.get('profile_url','')}",
        f"- 发布时间范围：{requested.get('since') or '不限'} ~ {requested.get('until') or '至今'}",
        f"- 作品统计：发现 {work_stats.get('discovered',0)}，范围内 {work_stats.get('in_range',0)}，"
        f"范围外跳过 {work_stats.get('out_of_range',0)}，日期未知 {work_stats.get('unknown_date',0)}，实际采集 {work_stats.get('fetched', work_stats.get('returned', 0))}",
        f"- 来源分布（入选）：{dict(source_selected)}",
        f"- 候选帧：{len(records)}，入选：{len(selected)}（目标 {report['target_min']}–{report['target_max']}）",
        f"- 日期未知处理：{'放行' if requested.get('include_unknown_date') else '跳过'}",
        "",
        "## 角度 × 景别矩阵",
        "",
        "| 角度 | " + " | ".join(SHOTS) + " |",
        "|---|" + "|".join(["---"] * len(SHOTS)) + "|",
    ]
    for a in ANGLE_GROUPS:
        row = matrix.get(a, {})
        lines.append("| " + a + " | " + " | ".join(str(row.get(s, 0)) for s in SHOTS) + " |")
    lines += ["", f"缺失桶：{', '.join(missing_buckets) if missing_buckets else '无'}", "", "## 淘汰原因 Top", ""]
    for k, v in reasons.most_common(12):
        lines.append(f"- {k}: {v}")
    if caption_info:
        lines += ["", f"## 打标\n\n- 后端：{caption_info.get('backend','')}\n- 成功：{caption_info.get('ok',0)}/{caption_info.get('total',0)}\n- 说明：{caption_info.get('note','')}"]
    (report_dir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # 联系表：入选全部 + 最多 60 张淘汰候选
    rejected = sorted(
        [r for r in records if not r.get("passed")],
        key=lambda r: r.get("quality_score", 0),
        reverse=True,
    )[:60]
    cards: list[str] = []
    for r in selected:
        name = r.get("selected_name", "selected")
        src = r.get("selected_path") or r.get("path")
        t = thumbs / f"sel_{name}.jpg"
        _thumb(src, t, 420)
        cap = (r.get("caption") or "").strip()
        cards.append(
            f"""<div class="card ok">
<div class="thumb"><img src="thumbs/{html.escape(t.name)}" loading="lazy"></div>
<div class="meta"><b>#{r.get('selected_index','')} {html.escape(name)}</b>
<span class="tag">{html.escape(r.get('angle_group',''))} / {html.escape(r.get('shot',''))}</span>
<span class="tag">{html.escape(r.get('source_type',''))}</span>
<div>分数 {r.get('quality_score','')} · 清晰 {r.get('blur','')}</div>
<div>作品 <a href="{html.escape(r.get('work_url',''))}" target="_blank">{html.escape(str(r.get('work_id','')))}</a> · 发布 {html.escape(str(r.get('publish_time','')))}</div>
<div>抽帧 {r.get('time','')}s · 人脸相似度 {r.get('person_sim','')}</div>
<div class="cap">{html.escape(cap)}</div></div></div>"""
        )
    for i, r in enumerate(rejected):
        t = thumbs / f"rej_{i:03d}.jpg"
        _thumb(r.get("path", ""), t, 300)
        cards.append(
            f"""<div class="card rej">
<div class="thumb"><img src="thumbs/{html.escape(t.name)}" loading="lazy"></div>
<div class="meta"><b>{html.escape(Path(r.get('path','')).name)}</b>
<span class="tag bad">{html.escape(r.get('reject_reason',''))}</span>
<div>分数 {r.get('quality_score','-')} · 作品 {html.escape(str(r.get('work_id','')))}</div>
<div>发布 {html.escape(str(r.get('publish_time','')))} · {html.escape(r.get('source_type',''))}</div></div></div>"""
        )
    doc = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>X to Lora 联系表 — {html.escape(author.get('nickname',''))}</title>
<style>
body{{font-family:-apple-system,Segoe UI,Microsoft YaHei,sans-serif;margin:24px;background:#f6f6f7;color:#1f2328}}
h1{{font-size:22px}} h2{{font-size:18px;margin-top:28px}}
.summary{{background:#fff;padding:14px 18px;border-radius:10px;line-height:1.8;box-shadow:0 1px 3px #0001}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:14px}}
.card{{background:#fff;border-radius:10px;overflow:hidden;box-shadow:0 1px 3px #0001;border:2px solid transparent}}
.card.ok{{border-color:#2da44e}} .card.rej{{opacity:.72}}
.thumb{{background:#111;display:flex;align-items:center;justify-content:center;height:260px}}
.thumb img{{max-width:100%;max-height:100%;object-fit:contain}}
.meta{{padding:8px 10px;font-size:12px;line-height:1.55;word-break:break-word}}
.tag{{display:inline-block;background:#ddf4ff;color:#0969da;border-radius:4px;padding:0 5px;margin:1px 2px 1px 0}}
.tag.bad{{background:#ffebe9;color:#cf222e}}
.cap{{color:#57606a;margin-top:4px}}
</style></head><body>
<h1>X to Lora 联系表 — {html.escape(author.get('nickname',''))}（{html.escape(author.get('platform_id',''))}）</h1>
<div class="summary">
<div>主页：<a href="{html.escape(author.get('profile_url',''))}" target="_blank">{html.escape(author.get('profile_url',''))}</a></div>
<div>发布时间范围：{html.escape(str(requested.get('since') or '不限'))} ~ {html.escape(str(requested.get('until') or '至今'))}（无发布时间作品：{'放行' if requested.get('include_unknown_date') else '跳过'}）</div>
<div>作品：发现 {work_stats.get('discovered',0)} · 范围内 {work_stats.get('in_range',0)} · 范围外跳过 {work_stats.get('out_of_range',0)} · 日期未知 {work_stats.get('unknown_date',0)} · 实际采集 {work_stats.get('fetched', 0)}</div>
<div>候选帧 {len(records)} · 入选 <b>{len(selected)}</b>（目标 {report['target_min']}–{report['target_max']}）· 来源：{html.escape(str(dict(source_selected)))}</div>
<div>缺失桶：{html.escape(', '.join(missing_buckets) if missing_buckets else '无')}</div>
<div>入选图见下方绿色边框；红色边框为高分淘汰候选。</div>
</div>
<h2>入选（{len(selected)}）</h2>
<div class="grid">{''.join(c for c in cards[:len(selected)])}</div>
<h2>高分淘汰候选（{len(rejected)}）</h2>
<div class="grid">{''.join(cards[len(selected):])}</div>
</body></html>"""
    (report_dir / "contact_sheet.html").write_text(doc, encoding="utf-8")
    return report