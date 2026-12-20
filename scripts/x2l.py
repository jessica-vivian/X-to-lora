#!/usr/bin/env python3
"""X to Lora 统一命令行入口。

示例:
    python scripts/x2l.py login
    python scripts/x2l.py resolve "https://v.douyin.com/xxxx/"
    python scripts/x2l.py probe "https://www.douyin.com/user/xxx" --since 2025-01-01
    python scripts/x2l.py scan "https://www.douyin.com/user/xxx" --since 2025-01-01 --export
    python scripts/x2l.py who "林夏"
    python scripts/x2l.py train-config "林夏（抖音_linxia123）" --smoke
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.core.config import load_config, resolve_path
from scripts.core.utils import ensure_utf8_stdio, write_yaml

ensure_utf8_stdio()


def _print(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def _base_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="x2l", description="X to Lora — Self-Media to LoRA")
    ap.add_argument("--config", default=None, help="配置文件路径（默认 config.yaml / config.example.yaml）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("login", help="打开浏览器扫码登录抖音（持久化 profile）")
    p.add_argument("--config", default=argparse.SUPPRESS)

    p = sub.add_parser("resolve", help="解析链接到作者卡片")
    p.add_argument("url")
    p.add_argument("--config", default=argparse.SUPPRESS)

    p = sub.add_parser("probe", help="解析作者并抽几条作品，给主人物候选簇")
    p.add_argument("url")
    p.add_argument("--since", default=None)
    p.add_argument("--until", default=None)
    p.add_argument("--include-unknown-date", action="store_true")
    p.add_argument("--sample-works", type=int, default=3)
    p.add_argument("--config", default=argparse.SUPPRESS)

    p = sub.add_parser("scan", help="执行完整采集/抽帧/筛选/报告/可选打标与落盘")
    p.add_argument("url")
    p.add_argument("--since", default=None)
    p.add_argument("--until", default=None)
    p.add_argument("--include-unknown-date", action="store_true")
    p.add_argument("--max-works", type=int, default=None)
    p.add_argument("--cluster-index", type=int, default=0)
    p.add_argument("--trigger", default=None)
    p.add_argument("--folder", default=None, help="人物文件夹名，默认 <昵称>（抖音_<平台号>）")
    p.add_argument("--key", default=None, help="内部 character_key（2-24 位小写字母数字）")
    p.add_argument("--no-caption", action="store_true")
    p.add_argument("--export", action="store_true", help="写入 config.yaml 的 paths.characters_root 人物目录")
    p.add_argument("--work-dir", default=None, help="复用指定工作目录")
    p.add_argument("--fast", action="store_true", help="去掉随机下载延迟（调试用）")
    p.add_argument("--config", default=argparse.SUPPRESS)

    p = sub.add_parser("export", help="离线导出人物目录：复用已有 scan 工作目录，不重新联网")
    p.add_argument("--work-dir", required=True)
    p.add_argument("--trigger", default=None)
    p.add_argument("--folder", default=None)
    p.add_argument("--key", default=None)
    p.add_argument("--config", default=argparse.SUPPRESS)

    p = sub.add_parser("plan", help="检测本地显卡，估算训练步数/耗时并推荐空闲训练时段（不启动训练）")
    p.add_argument("character", nargs="?", default=None, help="人物名/别名/目录，用于读取 dataset/v1/train 图片数")
    p.add_argument("--dataset", type=int, default=None, help="不指定人物时，直接按图片张数估算")
    p.add_argument("--steps", type=int, default=None, help="覆盖自动推荐步数")
    p.add_argument("--config", default=argparse.SUPPRESS)

    p = sub.add_parser("who", help="按别名/平台号/文件夹名查人物资产")
    p.add_argument("query")
    p.add_argument("--config", default=argparse.SUPPRESS)

    p = sub.add_parser("train-config", help="为人物生成 ai-toolkit 训练配置（默认不运行训练）")
    p.add_argument("character")
    p.add_argument("--steps", type=int, default=None)
    p.add_argument("--smoke", action="store_true")
    p.add_argument("--run", action="store_true", help="真正启动训练（耗时且吃显存）")
    p.add_argument("--config", default=argparse.SUPPRESS)

    p = sub.add_parser("promote", help="把训练产出按重名保护拷进 ComfyUI 并留档")
    p.add_argument("character")
    p.add_argument("--version", default="v1")
    p.add_argument("--src", default=None)
    p.add_argument("--force", action="store_true")
    p.add_argument("--config", default=argparse.SUPPRESS)

    p = sub.add_parser("self-test", help="离线自测：日期过滤、文件夹命名、索引、联系表生成")
    p.add_argument("--config", default=argparse.SUPPRESS)

    return ap


def _apply_common(cfg: dict, args) -> dict:
    cfg = copy.deepcopy(cfg)
    if getattr(args, "since", None) is not None:
        cfg["scrape"]["since"] = args.since
    if getattr(args, "until", None) is not None:
        cfg["scrape"]["until"] = args.until
    if getattr(args, "include_unknown_date", False):
        cfg["scrape"]["include_unknown_date"] = True
    if getattr(args, "fast", False):
        cfg["scrape"]["delay_min"] = 0
        cfg["scrape"]["delay_max"] = 0
    return cfg


def _find_character(arg: str, cfg: dict):
    from scripts.core.character import lookup_character

    p = Path(arg)
    if p.is_dir():
        return p
    hits = lookup_character(arg, cfg)
    if hits:
        return Path(hits[0]["folder_path"])
    root = resolve_path(cfg, cfg.get("paths", {}).get("characters_root", "characters"))
    cand = root / arg
    if cand.is_dir():
        return cand
    return None


def main(argv: list[str] | None = None) -> int:
    ap = _base_parser()
    args = ap.parse_args(argv)
    cfg = load_config(args.config)
    try:
        if args.cmd == "login":
            from scripts.core.pipeline import get_adapter

            adapter = get_adapter("https://www.douyin.com/", cfg)
            try:
                ok = adapter.login()
                print(json.dumps({"logged_in": ok, "profile": str(resolve_path(cfg, cfg.get("paths", {}).get("secrets_dir", "secrets")) / "chrome_douyin")}, ensure_ascii=False))
            finally:
                adapter.close()
            return 0

        if args.cmd == "resolve":
            from scripts.core.pipeline import resolve_link

            _print(resolve_link(args.url, cfg))
            return 0

        if args.cmd == "probe":
            from scripts.core.pipeline import probe_clusters

            cfg = _apply_common(cfg, args)
            _print(probe_clusters(
                args.url, cfg, since=args.since, until=args.until,
                include_unknown_date=args.include_unknown_date, sample_works=args.sample_works,
            ))
            return 0

        if args.cmd == "scan":
            from scripts.core.pipeline import scan

            cfg = _apply_common(cfg, args)
            out = scan(
                args.url, cfg, since=args.since, until=args.until,
                include_unknown_date=args.include_unknown_date, max_works=args.max_works,
                cluster_index=args.cluster_index, trigger=args.trigger, folder_name=args.folder,
                character_key=args.key, do_caption=not args.no_caption,
                do_export=args.export, work_dir=args.work_dir, fast=args.fast,
            )
            _print(out)
            return 0

        if args.cmd == "export":
            from scripts.core.pipeline import export_from_work_dir

            out = export_from_work_dir(
                args.work_dir, cfg, trigger=args.trigger,
                folder_name=args.folder, character_key=args.key,
            )
            _print(out)
            return 0

        if args.cmd == "plan":
            from scripts.core.gpu import build_training_plan

            n = args.dataset
            cdir = None
            if args.character:
                cdir = _find_character(args.character, cfg)
                if not cdir:
                    raise RuntimeError(f"找不到人物目录：{args.character}")
                train_dir = Path(cdir) / "dataset/v1/train"
                n = len(list(train_dir.glob("*.jpg"))) + len(list(train_dir.glob("*.png")))
            if n is None:
                raise RuntimeError("请提供人物名/目录，或使用 --dataset N 指定图片张数")
            _print(build_training_plan(cfg, dataset_size=int(n), steps=args.steps))
            return 0

        if args.cmd == "who":
            from scripts.core.character import lookup_character

            _print(lookup_character(args.query, cfg))
            return 0

        if args.cmd == "train-config":
            from scripts.core.train import run_train, write_train_config

            cdir = _find_character(args.character, cfg)
            if not cdir:
                raise RuntimeError(f"找不到人物目录：{args.character}")
            out = write_train_config(cdir, cfg, steps=args.steps, smoke=args.smoke)
            print(f"[OK] 配置已写入：{out}")
            from scripts.core.gpu import build_training_plan

            train_dir = cdir / "dataset/v1/train"
            n_imgs = len(list(train_dir.glob("*.jpg"))) + len(list(train_dir.glob("*.png")))
            plan = build_training_plan(cfg, dataset_size=n_imgs, steps=(None if args.smoke else args.steps))
            print(f"[plan] {plan['summary']}")
            if args.run:
                return run_train(cfg, out)
            return 0

        if args.cmd == "promote":
            from scripts.core.train import promote

            cdir = _find_character(args.character, cfg)
            if not cdir:
                raise RuntimeError(f"找不到人物目录：{args.character}")
            _print(promote(cdir, cfg, version=args.version, src=args.src, force=args.force))
            return 0

        if args.cmd == "self-test":
            from tests.test_core import run_self_test

            res = run_self_test(cfg)
            _print(res)
            return 0

        ap.error("未知命令")
        return 2
    except Exception as exc:
        print(f"[错误] {type(exc).__name__}: {exc}", file=sys.stderr)
        if "--debug" in (argv or sys.argv):
            traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
