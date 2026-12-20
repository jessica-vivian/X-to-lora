"""基础工具函数：路径、哈希、JSON、日期与文件名清洗。"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Shanghai")
INVALID_WIN_CHARS = re.compile(r'[\\/:*?"<>|]+')
MULTISPACE = re.compile(r"\s+")


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def ensure_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def now_local() -> dt.datetime:
    return dt.datetime.now(TZ)


def now_stamp() -> str:
    return now_local().strftime("%Y%m%d_%H%M%S")


def parse_date(value: str | None, *, end_of_day: bool = False) -> dt.datetime | None:
    """解析 YYYY-MM-DD（也接受 YYYY/MM/DD）为 Asia/Shanghai 的起止时刻。"""
    if value in (None, "", "null", "None"):
        return None
    s = str(value).strip().replace("/", "-")
    try:
        d = dt.date.fromisoformat(s[:10])
    except ValueError as exc:
        raise ValueError(f"日期格式应为 YYYY-MM-DD，收到：{value!r}") from exc
    if end_of_day:
        return dt.datetime(d.year, d.month, d.day, 23, 59, 59, 999999, tzinfo=TZ)
    return dt.datetime(d.year, d.month, d.day, 0, 0, 0, tzinfo=TZ)


def ts_to_local(ts: int | float | None) -> dt.datetime | None:
    if ts is None:
        return None
    try:
        v = float(ts)
    except (TypeError, ValueError):
        return None
    # 兼容毫秒时间戳
    if v > 10_000_000_000:
        v /= 1000.0
    return dt.datetime.fromtimestamp(v, tz=TZ)


def iso_local(d: dt.datetime | None) -> str | None:
    return d.astimezone(TZ).isoformat(timespec="seconds") if d else None


def sanitize_filename(name: str, fallback: str = "item", max_len: int = 120) -> str:
    """清洗 Windows 非法文件名字符，去掉末尾空格/句点，并限制长度。"""
    s = (name or "").strip()
    s = INVALID_WIN_CHARS.sub("_", s)
    s = MULTISPACE.sub(" ", s).strip(" .")
    if not s:
        s = fallback
    if len(s) > max_len:
        s = s[:max_len].rstrip(" .")
    return s or fallback


def safe_key(name: str, fallback: str = "char") -> str:
    """生成 2-24 位小写字母数字的 character_key。"""
    s = re.sub(r"[^a-z0-9]", "", (name or "").lower())
    if len(s) < 2:
        s = re.sub(r"[^a-z0-9]", "", (fallback or "char").lower())
    if len(s) < 2:
        s = "char"
    s = s[:24]
    if not s[0].isalpha():
        s = "c" + s[:23]
    return s


def sha256_file(path: str | Path, chunk: int = 8 * 1024 * 1024) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def save_json(path: str | Path, data: Any) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, p)


def load_json(path: str | Path, default: Any = None) -> Any:
    p = Path(path)
    if not p.exists():
        return default
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)


def read_yaml(path: str | Path) -> dict[str, Any]:
    import yaml

    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def write_yaml(path: str | Path, data: dict[str, Any]) -> None:
    import yaml

    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False)


def rel_or_abs(path: str | Path, base: str | Path) -> str:
    p = Path(path).resolve()
    try:
        return str(p.relative_to(Path(base).resolve())).replace("\\", "/")
    except ValueError:
        return str(p)