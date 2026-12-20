# 平台适配与新平台接入

## 版本路线

- **v1.0**：抖音（已实现）
- **v2.0**：小红书、微博、B 站
- **v3.0**：扩展更多自媒体平台

核心流程不依赖具体平台：时间过滤、媒体下载/截图兜底、抽帧、人脸聚类、质量门槛、去重、分桶、报告、人物导出都在 `scripts/core/`。平台差异集中在 `scripts/adapters/`。

## BaseAdapter 接口

所有适配器继承 `scripts/adapters/base.py` 的 `BaseAdapter`：

```python
class MyPlatformAdapter(BaseAdapter):
    platform = "xiaohongshu"
    platform_name = "小红书"

    def detect(self, url: str) -> bool: ...
    def resolve_author(self, url: str) -> AuthorCard: ...
    def list_works(self, author, *, limit, since=None, until=None,
                   include_unknown_date=False, max_works=None) -> tuple[list[Work], dict]: ...
    def fetch_media(self, work, out_dir, **kwargs) -> MediaResult: ...
    def close(self) -> None: ...
```

### 数据对象

- `AuthorCard(platform, platform_name, author_id, platform_id, nickname, profile_url, avatar_url, bio, work_count, extra)`
  - `author_id`：平台内部稳定 ID（抖音为 sec_uid）
  - `platform_id`：对外展示的平台号（抖音号/小红书号等）
- `Work(work_id, url, desc, create_time, publish_time, kind, image_urls, video_urls, cover_urls, raw)`
  - `kind`：`video` / `image` / `unknown`
- `MediaResult(source_type, files, errors, meta)`
  - `source_type`：`original`（原视频/原图）或 `screenshot`（截图兜底）或 `failed`

## 必须实现的语义

1. `resolve_author` 支持作者主页、单条作品链接、短链；短链可让浏览器跟随跳转后解析。
2. `list_works` 返回的 `stats` 至少包含：
   `discovered`、`in_range`、`out_of_range`、`unknown_date`、`returned`、`scan_stopped_early`。
3. 发布时间比较必须用 Asia/Shanghai 本地时间；`since` 含当天 00:00，`until` 含当天 23:59:59.999999（`scripts/core/utils.py` 的 `parse_date`）。
4. 列表按时间倒序，最老一条早于 `since` 时可提前停止翻页；范围外作品不下载。
5. `fetch_media` 优先原视频/原图；失败且 `scrape.screenshot_fallback` 为 true 时截图兜底，并裁掉平台 UI。
6. 截图兜底要检测登录墙/二维码弹窗，返回 `failed` 并给出明确错误，绝不把登录二维码当素材。
7. `close()` 必须释放浏览器/连接。

## 注册适配器

在 `scripts/core/pipeline.py` 的 `get_adapter(url, cfg)` 中按优先级实例化新适配器：

```python
from ..adapters.xiaohongshu import XiaohongshuAdapter
...
for cls in (DouyinAdapter, XiaohongshuAdapter, WeiboAdapter, BilibiliAdapter):
    a = cls(cfg)
    if a.detect(url):
        return a
raise RuntimeError("暂不支持该链接……")
```

## 截图 UI 裁剪

`scripts/core/media.py` 的 `crop_screenshot_ui(img, platform=...)` 目前含抖音移动端模板（上 7%、下 20%、右 14%）。新平台按实际移动网页布局增加模板，原则：

- 只裁固定 UI 边栏/按钮区，不裁主体；
- UI 遮住主体、脸触边、二维码登录弹窗的帧交给筛选阶段淘汰或直接判失败；
- 不做 inpaint、不做放大，避免生成虚假细节。

## 验收清单（每加一个平台）

- [ ] `resolve` 能用主页、作品、短链三种输入拿到作者卡片
- [ ] `--since/--until` 闭区间过滤统计正确，未知日期默认跳过
- [ ] 公开账号原视频/原图下载成功，失败时截图兜底有裁 UI 结果
- [ ] 未登录/登录墙时明确报错，不产出二维码或空白图
- [ ] `scan` 产出联系表、报告、manifest
- [ ] `--export` 人物文件夹名符合 `<昵称>（<平台>_<平台号>）`，`meta.yaml`/`_index.json` 指向正确
- [ ] `self-test` 仍通过