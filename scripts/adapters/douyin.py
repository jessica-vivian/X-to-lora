"""抖音平台适配器（v1.0）。

策略：
- Playwright + 本机 Chrome 持久登录 profile 打开主页/作品页；
- 监听页面自身发出的 aweme/post 等 JSON 响应获取作品列表与元数据（不自己算签名）；
- 媒体下载优先走 play_addr / 图集原图；失败时用播放页截图并裁掉 UI；
- 列表阶段先按发布时间过滤，范围外作品不下载。
"""
from __future__ import annotations

import json
import random
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import cv2

from .base import AuthorCard, BaseAdapter, MediaResult, Work
from ..core.config import resolve_path
from ..core.media import UA, crop_screenshot_ui, download_file, imread, imwrite
from ..core.utils import iso_local, now_local, parse_date, ts_to_local

MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1"
)


class DouyinAdapter(BaseAdapter):
    platform = "douyin"
    platform_name = "抖音"

    def __init__(self, cfg: dict[str, Any]):
        self.cfg = cfg
        self.bcfg = cfg.get("browser", {})
        self.scfg = cfg.get("scrape", {})
        self._pw = None
        self._context = None
        self._page = None
        self._post_payloads: list[dict] = []
        self._detail_payloads: list[dict] = []
        self._user_payloads: list[dict] = []
        self._seen_response_ids: set[str] = set()

    # ---------- browser lifecycle ----------
    def detect(self, url: str) -> bool:
        host = urlparse(url).netloc.lower()
        return any(h in host for h in ("douyin.com", "iesdouyin.com"))

    def _profile_dir(self) -> Path:
        d = resolve_path(self.cfg, self.cfg.get("paths", {}).get("secrets_dir", "secrets")) / "chrome_douyin"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def start(self, headless: bool | None = None) -> None:
        if self._context is not None:
            return
        from playwright.sync_api import sync_playwright

        self._pw = sync_playwright().start()
        chrome = self.bcfg.get("chrome_path") or None
        vp = self.bcfg.get("viewport") or {"width": 1280, "height": 900}
        use_headless = bool(self.bcfg.get("headless", False)) if headless is None else headless
        launch_kwargs: dict[str, Any] = {
            "user_data_dir": str(self._profile_dir()),
            "headless": use_headless,
            "viewport": {"width": int(vp["width"]), "height": int(vp["height"])},
            "device_scale_factor": float(self.bcfg.get("device_scale_factor", 2)),
            "locale": "zh-CN",
            "slow_mo": int(self.bcfg.get("slow_mo_ms", 60)),
            "accept_downloads": True,
            "args": [
                "--disable-blink-features=AutomationControlled",
                "--lang=zh-CN",
                "--start-maximized",
            ],
        }
        if chrome and Path(chrome).exists():
            launch_kwargs["executable_path"] = chrome
            launch_kwargs["args"] = ["--disable-blink-features=AutomationControlled", "--lang=zh-CN"]
        self._context = self._pw.chromium.launch_persistent_context(**launch_kwargs)
        self._context.set_default_timeout(int(self.bcfg.get("nav_timeout_ms", 60000)))
        self._page = self._context.pages[0] if self._context.pages else self._context.new_page()
        self._page.on("response", self._on_response)

    def close(self) -> None:
        try:
            if self._context is not None:
                self._context.close()
        except Exception:
            pass
        try:
            if self._pw is not None:
                self._pw.stop()
        except Exception:
            pass
        self._context = None
        self._page = None
        self._pw = None

    def _on_response(self, response) -> None:
        try:
            url = response.url
            rid = f"{response.request.method}:{url}:{id(response)}"
            if rid in self._seen_response_ids:
                return
            if "aweme/v1/web/aweme/post" in url or "aweme/v1/web/aweme/favorite" in url:
                data = response.json()
                if isinstance(data, dict):
                    self._post_payloads.append(data)
                    self._seen_response_ids.add(rid)
            elif "aweme/v1/web/aweme/detail" in url:
                data = response.json()
                if isinstance(data, dict):
                    self._detail_payloads.append(data)
                    self._seen_response_ids.add(rid)
            elif "aweme/v1/web/user/profile" in url or "aweme/v1/web/user/" in url:
                data = response.json()
                if isinstance(data, dict):
                    self._user_payloads.append(data)
                    self._seen_response_ids.add(rid)
        except Exception:
            pass

    def _goto(self, url: str, wait_ms: int | None = None) -> None:
        self.start()
        try:
            self._page.goto(url, wait_until="domcontentloaded", timeout=int(self.bcfg.get("nav_timeout_ms", 60000)))
        except Exception:
            pass
        self._page.wait_for_timeout(int(wait_ms if wait_ms is not None else self.bcfg.get("idle_wait_ms", 5000)))
        self._check_blocked()

    def _check_blocked(self) -> None:
        """验证码中间页可能只是跳转瞬间出现，先给它几秒自行跳走再判定。"""
        for attempt in range(4):
            try:
                title = (self._page.title() or "").strip()
            except Exception:
                return
            if "验证码" not in title and "安全验证" not in title:
                break
            if attempt < 3:
                self._page.wait_for_timeout(2500)
            else:
                raise RuntimeError(
                    "抖音停留在验证码/安全验证页。请先执行 `python scripts/x2l.py login` 打开浏览器扫码登录并手动通过验证后重试。"
                )
        try:
            body = self._page.locator("body").inner_text(timeout=2000)
        except Exception:
            return
        if self._post_payloads and len(self._post_payloads) > 0:
            return
        if any(k in body for k in ("点击完成验证", "拖动滑块", "请完成验证", "访问过于频繁")):
            raise RuntimeError(
                "抖音触发了安全验证/验证码。请先执行 `python scripts/x2l.py login` 打开浏览器扫码登录并手动通过验证后重试。"
            )
        if "扫码登录" in body and "手机号登录" in body and len(self._post_payloads) == 0:
            raise RuntimeError(
                "抖音当前未登录或登录态失效。请先执行 `python scripts/x2l.py login` 扫码登录后重试。"
            )

    # ---------- URL / author ----------
    def _extract_sec_uid(self, html_or_url: str) -> str | None:
        m = re.search(r"/user/([A-Za-z0-9_\-]+)", html_or_url)
        if m:
            return m.group(1)
        for pat in (r'"sec_uid":"([^"]+)"', r'"secUid":"([^"]+)"', r'sec_uid=([A-Za-z0-9_\-]+)'):
            m = re.search(pat, html_or_url)
            if m:
                return m.group(1)
        return None

    def _collect_user_objects(self, obj: Any, out: list[dict]) -> None:
        if isinstance(obj, dict):
            if "sec_uid" in obj and ("nickname" in obj or "unique_id" in obj):
                out.append(obj)
            for v in obj.values():
                self._collect_user_objects(v, out)
        elif isinstance(obj, list):
            for v in obj:
                self._collect_user_objects(v, out)

    def resolve_author(self, url: str) -> AuthorCard:
        self.start()
        html = ""
        self._goto(url, wait_ms=6000)
        final_url = self._page.url
        html = self._page.content()

        if "/video/" in final_url or "/note/" in final_url or "/slides/" in final_url:
            # 从作品页提取作者主页链接
            anchors = []
            try:
                anchors = self._page.eval_on_selector_all(
                    'a[href*="/user/"]',
                    "els => els.map(e => [e.getAttribute('href') || '', (e.innerText || '').trim()])",
                )
            except Exception:
                pass
            sec_uid = None
            candidates: list[tuple[int, str]] = []
            for h, txt in anchors:
                m = re.search(r"/user/([A-Za-z0-9_\-]+)", h or "")
                if not m:
                    continue
                uid = m.group(1)
                # /user/self 是导航/个人面板占位，不是作者主页
                if uid.lower() == "self":
                    continue
                score = 0
                if "作者" in (txt or ""):
                    score += 10
                if uid.startswith("MS4wLjAB"):
                    score += 2
                if (txt or "").strip():
                    score += 1
                candidates.append((score, uid))
            if candidates:
                candidates.sort(key=lambda x: x[0], reverse=True)
                sec_uid = candidates[0][1]
            if not sec_uid:
                sec_uid = self._extract_sec_uid(final_url) or self._extract_sec_uid(html)
            if not sec_uid:
                # 再等一会儿让详情 API 返回
                self._page.wait_for_timeout(4000)
                self._collect_user_objects(self._detail_payloads, self._user_payloads)
                html = self._page.content()
                sec_uid = self._extract_sec_uid(html)
            if not sec_uid:
                raise RuntimeError(
                    "已打开作品链接，但未能解析到作者主页 sec_uid。可能是登录态失效或页面结构变化。"
                )
            profile_url = f"https://www.douyin.com/user/{sec_uid}"
            self._goto(profile_url, wait_ms=7000)
            final_url = self._page.url
            html = self._page.content()

        sec_uid = self._extract_sec_uid(final_url) or self._extract_sec_uid(html)
        if not sec_uid:
            raise RuntimeError("链接不是抖音作者主页或作品页：未能解析 sec_uid。")

        # 触发作品接口并收集作者信息
        try:
            self._page.wait_for_timeout(2500)
        except Exception:
            pass
        user_objs: list[dict] = []
        self._collect_user_objects(self._post_payloads, user_objs)
        self._collect_user_objects(self._detail_payloads, user_objs)
        self._collect_user_objects(self._user_payloads, user_objs)
        user = {}
        for u in user_objs:
            if u.get("sec_uid") == sec_uid:
                user = u
                break
        if not user and user_objs:
            user = user_objs[0]

        nickname = str(user.get("nickname") or "").strip()
        unique_id = str(user.get("unique_id") or user.get("short_id") or "").strip()
        bio = str(user.get("signature") or "").strip()
        work_count = user.get("aweme_count")
        avatar = ""
        av = user.get("avatar_larger") or user.get("avatar_medium") or user.get("avatar_thumb") or {}
        if isinstance(av, dict):
            urls = av.get("url_list") or []
            avatar = urls[0] if urls else ""

        if not nickname:
            # DOM / title 兜底
            try:
                meta_title = self._page.locator('meta[property="og:title"]').first.get_attribute("content")
            except Exception:
                meta_title = None
            title = meta_title or self._page.title() or ""
            nickname = re.sub(r"的抖音.*$| - 抖音$", "", title).strip() or sec_uid[:12]
        if not unique_id:
            m = re.search(r"抖音号[:：\s]*([A-Za-z0-9_\-.]+)", self._page.locator("body").inner_text()[:5000])
            unique_id = m.group(1) if m else sec_uid[-12:]
        if not work_count:
            try:
                body = self._page.locator("body").inner_text()[:5000]
                m = re.search(r"作品\s*(\d+)", body)
                work_count = int(m.group(1)) if m else None
            except Exception:
                pass

        return AuthorCard(
            platform=self.platform,
            platform_name=self.platform_name,
            author_id=sec_uid,
            platform_id=unique_id,
            nickname=nickname,
            profile_url=f"https://www.douyin.com/user/{sec_uid}",
            avatar_url=avatar,
            bio=bio,
            work_count=work_count,
            extra={"raw_keys": sorted(user.keys())[:12]},
        )

    # ---------- work list ----------
    @staticmethod
    def _best_urls(obj: Any) -> list[str]:
        urls: list[str] = []
        if not isinstance(obj, dict):
            return urls
        for key in ("url_list", "download_url_list"):
            for u in obj.get(key) or []:
                if isinstance(u, str) and u.startswith("http") and u not in urls:
                    urls.append(u)
        return urls

    def _parse_aweme(self, item: dict) -> Work | None:
        wid = str(item.get("aweme_id") or item.get("awemeId") or "").strip()
        if not wid:
            return None
        ct = item.get("create_time")
        try:
            ct_int = int(ct) if ct is not None else None
        except (TypeError, ValueError):
            ct_int = None
        pt = ts_to_local(ct_int)
        desc = str(item.get("desc") or "").strip()
        images = item.get("images") or []
        image_urls: list[str] = []
        if images:
            for im in images:
                if not isinstance(im, dict):
                    continue
                cand = self._best_urls(im)
                if not cand and isinstance(im.get("display_image"), dict):
                    cand = self._best_urls(im["display_image"])
                if cand:
                    image_urls.append(cand[0])
        video = item.get("video") or {}
        video_urls: list[str] = []
        if isinstance(video, dict):
            for br in video.get("bit_rate") or []:
                if isinstance(br, dict):
                    pa = br.get("play_addr") or {}
                    for u in self._best_urls(pa):
                        if u not in video_urls:
                            video_urls.append(u)
            for key in ("play_addr", "play_addr_h264", "download_addr"):
                for u in self._best_urls(video.get(key) or {}):
                    if u not in video_urls:
                        video_urls.append(u)
        cover_urls = self._best_urls(video.get("cover") or {}) if isinstance(video, dict) else []
        kind = "image" if image_urls else ("video" if video_urls else "unknown")
        return Work(
            work_id=wid,
            url=f"https://www.douyin.com/video/{wid}",
            desc=desc,
            create_time=ct_int,
            publish_time=iso_local(pt),
            kind=kind,
            image_urls=image_urls,
            video_urls=video_urls,
            cover_urls=cover_urls,
            raw={"aweme_type": item.get("aweme_type"), "create_time": ct_int},
        )

    def _collect_works_from_payloads(self) -> list[Work]:
        works: list[Work] = []
        seen: set[str] = set()
        for payload in self._post_payloads:
            for item in payload.get("aweme_list") or []:
                if not isinstance(item, dict):
                    continue
                w = self._parse_aweme(item)
                if w and w.work_id not in seen:
                    seen.add(w.work_id)
                    works.append(w)
        works.sort(key=lambda w: w.create_time or 0, reverse=True)
        return works

    def list_works(
        self,
        author: AuthorCard,
        *,
        limit: int = 200,
        since=None,
        until=None,
        include_unknown_date: bool = False,
        max_works: int | None = None,
    ) -> tuple[list[Work], dict[str, Any]]:
        self.start()
        self._post_payloads = []
        self._seen_response_ids = set()
        self._goto(author.profile_url, wait_ms=6000)
        cap = int(max_works or self.cfg.get("scrape", {}).get("max_works", limit) or limit)
        all_works: list[Work] = []
        stale_rounds = 0
        max_scrolls = max(6, min(40, cap // 12 + 6))
        for rnd in range(max_scrolls):
            batch = self._collect_works_from_payloads()
            new_count = len(batch) - len(all_works)
            all_works = batch
            # 列表按时间倒序：如果最老一条已经早于 since，可以提前停止翻页
            if since and all_works and all_works[-1].create_time:
                oldest = ts_to_local(all_works[-1].create_time)
                if oldest and oldest < since and len(all_works) >= 8:
                    break
            if len(all_works) >= cap:
                break
            if new_count == 0:
                stale_rounds += 1
            else:
                stale_rounds = 0
            if stale_rounds >= 3:
                break
            try:
                self._page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                self._page.mouse.wheel(0, 2200)
            except Exception:
                pass
            self._page.wait_for_timeout(1800 + int(random.random() * 800))

        discovered = len(all_works)
        in_range: list[Work] = []
        out_of_range = 0
        unknown = 0
        for w in all_works:
            if w.create_time is None:
                unknown += 1
                if include_unknown_date:
                    in_range.append(w)
                continue
            wt = ts_to_local(w.create_time)
            if wt is None:
                unknown += 1
                if include_unknown_date:
                    in_range.append(w)
                continue
            if since and wt < since:
                out_of_range += 1
                continue
            if until and wt > until:
                out_of_range += 1
                continue
            in_range.append(w)
            if len(in_range) >= cap:
                break
        stats = {
            "discovered": discovered,
            "in_range": len(in_range),
            "out_of_range": out_of_range,
            "unknown_date": unknown,
            "returned": len(in_range),
            "scan_stopped_early": bool(since and all_works and all_works[-1].create_time and ts_to_local(all_works[-1].create_time) < since),
        }
        if discovered == 0:
            raise RuntimeError(
                "未捕获到作品列表接口（aweme/post）。通常是未登录、登录态失效或页面结构变化；"
                "请运行 `python scripts/x2l.py login` 扫码登录后重试。"
            )
        return in_range, stats

    # ---------- media fetch ----------
    def _cookie_header(self) -> str:
        try:
            cookies = self._context.cookies("https://www.douyin.com")
            return "; ".join(f"{c['name']}={c['value']}" for c in cookies)
        except Exception:
            return ""

    def fetch_media(self, work: Work, out_dir: str | Path, **kwargs: Any) -> MediaResult:
        self.start()
        out_dir = Path(out_dir) / work.work_id
        out_dir.mkdir(parents=True, exist_ok=True)
        headers = {"Cookie": self._cookie_header(), "Referer": "https://www.douyin.com/"}
        errors: list[str] = []

        if work.kind == "image" and work.image_urls:
            files: list[str] = []
            for i, url in enumerate(work.image_urls, 1):
                dst = out_dir / f"img_{i:02d}.jpg"
                ok, err = download_file(url, dst, headers=headers, min_bytes=5000)
                if ok and imread(dst) is not None:
                    files.append(str(dst))
                else:
                    errors.append(f"image {i}: {err}")
                    dst.unlink(missing_ok=True)
            if files:
                return MediaResult("original", files, errors, {"media_kind": "image"})

        if work.kind == "video" and work.video_urls:
            dst = out_dir / f"{work.work_id}.mp4"
            for i, url in enumerate(work.video_urls[:6]):
                ok, err = download_file(url, dst, headers=headers, min_bytes=50_000, timeout=120)
                if ok:
                    cap = cv2.VideoCapture(str(dst))
                    opened = cap.isOpened()
                    cap.release()
                    if opened:
                        return MediaResult("original", [str(dst)], errors, {"media_kind": "video"})
                    err = "视频无法解码"
                    dst.unlink(missing_ok=True)
                errors.append(f"video {i + 1}: {err}")

        if self.cfg.get("scrape", {}).get("screenshot_fallback", True):
            sres = self.screenshot_work(work, out_dir)
            sres.errors = errors + sres.errors
            if sres.files:
                return sres
            return sres
        return MediaResult("failed", [], errors or ["没有可下载的媒体地址"], {})

    def screenshot_work(self, work: Work, out_dir: str | Path) -> MediaResult:
        self.start()
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        page = self._context.new_page()
        files: list[str] = []
        errors: list[str] = []
        try:
            page.set_viewport_size({"width": 430, "height": 932})
            page.goto(work.url, wait_until="domcontentloaded", timeout=int(self.bcfg.get("nav_timeout_ms", 60000)))
            page.wait_for_timeout(4500)
            has_video = False
            try:
                has_video = bool(page.evaluate(
                    "() => Array.from(document.querySelectorAll('video')).some(v => v.videoWidth > 0)"
                ))
            except Exception:
                pass
            try:
                body_text = page.locator("body").inner_text(timeout=2000)
            except Exception:
                body_text = ""
            # 未登录时作品页会弹二维码登录框，截下来全是登录弹窗，绝不能当训练图。
            if "登录后免费畅享" in body_text or ("扫码登录" in body_text and "登录后" in body_text):
                return MediaResult(
                    "failed", [],
                    errors + ["作品页弹出登录框/二维码，无法截图兜底；请先执行 `python scripts/x2l.py login` 扫码登录后重试。"],
                    {"ui_crop": "douyin_mobile_template", "login_wall": True},
                )
            times = list(self.cfg.get("scrape", {}).get("screenshot_times") or [0.5, 1.5, 3.0, 5.0])
            if not has_video:
                times = [0.0]
            for ti, t in enumerate(times):
                if has_video:
                    try:
                        page.evaluate(
                            """async (t) => {
                                const vids = Array.from(document.querySelectorAll('video'))
                                  .filter(v => v.videoWidth > 0);
                                if (!vids.length) return false;
                                const v = vids.sort((a,b) => (b.clientWidth*b.clientHeight)-(a.clientWidth*a.clientHeight))[0];
                                v.muted = true;
                                v.pause();
                                const dur = isFinite(v.duration) && v.duration > 0 ? v.duration : 15;
                                const target = Math.max(0, Math.min(t, dur - 0.2));
                                await new Promise((resolve) => {
                                    let done = false;
                                    const finish = () => { if (!done) { done = true; resolve(true); } };
                                    v.addEventListener('seeked', finish, {once: true});
                                    v.currentTime = target;
                                    setTimeout(finish, 1800);
                                });
                                return true;
                            }""",
                            float(t),
                        )
                        page.wait_for_timeout(900)
                    except Exception as exc:
                        errors.append(f"seek {t}: {exc}")
                raw = out_dir / f"shot_{ti + 1:02d}_raw.png"
                page.screenshot(path=str(raw), full_page=False)
                img = imread(raw)
                if img is None:
                    errors.append(f"shot {ti + 1}: 读取截图失败")
                    continue
                crop, _ = crop_screenshot_ui(img, platform="douyin")
                dst = out_dir / f"shot_{ti + 1:02d}.jpg"
                if imwrite(dst, crop, quality=95):
                    files.append(str(dst))
        except Exception as exc:
            errors.append(f"{type(exc).__name__}: {exc}")
        finally:
            try:
                page.close()
            except Exception:
                pass
        return MediaResult("screenshot" if files else "failed", files, errors, {"ui_crop": "douyin_mobile_template"})

    # ---------- login ----------
    def login(self) -> bool:
        self.start(headless=False)
        self._page.goto("https://www.douyin.com/", wait_until="domcontentloaded", timeout=60000)
        print("已打开抖音。请在浏览器中完成扫码登录（如有验证码也一并完成）。")
        print("登录完成后回到本终端按 Enter 继续……")
        try:
            input()
        except EOFError:
            time.sleep(60)
        cookies = self._context.cookies("https://www.douyin.com")
        logged = any(c["name"] in ("sessionid", "sessionid_ss") and c.get("value") for c in cookies)
        print("[OK] 已检测到登录 Cookie" if logged else "[提醒] 未检测到 sessionid，可能尚未登录成功")
        return logged