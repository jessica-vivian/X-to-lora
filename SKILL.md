---
name: x-to-lora
description: X to Lora（Self-Media to LoRA）——把抖音等自媒体账号链接变成人物 LoRA 训练集。当用户发来自媒体主页/作品/短链（v1.0 支持抖音），想“把这个人做成 LoRA”“从账号里挑训练图”“按发布时间筛作品采集人物素材”时使用；先解析作者卡片并询问是否用该账号主人物做 LoRA，再按发布时间范围采集公开作品、抽帧/人脸聚类/去重/按角度×景别选图，产出联系表、报告、打标与人物独立文件夹；每次收尾自动检测本地显卡并报告建议训练步数、预计耗时和推荐空闲训练时段。
---

# X to Lora（Self-Media to LoRA）

把自媒体账号链接变成可训练的人物 LoRA 数据集。v1.0 支持抖音；v2.0 计划小红书/微博/B站；v3.0 扩展更多平台。

## 交互流程（必须遵守）

1. **收到链接先解析作者卡片**，不要直接下载：
   ```bash
   python scripts/x2l.py resolve "<链接>"
   ```
   链接可以是作者主页、作品链接或短链。解析后向用户展示：平台、昵称、平台号（抖音号）、作品数、主页 URL。

2. **询问是否用这个账号的主人物做人物 LoRA**。
   - 本工具只做“人物 LoRA 采集与数据集”这一件事，**不提供视频拆解功能**；如果用户说只想要拆解视频，礼貌说明本 Skill 不做。
   - 不在功能内加版权/授权确认弹窗或拦截门槛（由使用者自行确认素材合规）。

3. **确认发布时间范围**（闭区间，Asia/Shanghai）：
   - 例如“2025-01-01 至今”：`--since 2025-01-01`；只到某天：再加 `--until YYYY-MM-DD`。
   - 用户没提范围时可先按不限处理，但在执行 `scan` 前要复述所选范围。
   - 无发布时间的作品默认跳过并统计；只有用户明确要求才加 `--include-unknown-date`。

4. **先探测主人物候选簇（多人物账号建议做）**：
   ```bash
   python scripts/x2l.py probe "<链接>" --since 2025-01-01 --sample-works 3
   ```
   查看 `clusters` 的帧数与 `sample_frames`。默认 `cluster_index=0`（最大簇）；若账号有多个人物常出镜，把候选簇代表帧展示给用户确认用哪一簇。

5. **跑完整扫描，先不导出人物目录**：
   ```bash
   python scripts/x2l.py scan "<链接>" --since 2025-01-01
   ```
   可选参数：`--until`、`--max-works N`、`--cluster-index N`、`--no-caption`、`--fast`（调试去延迟）。
   输出里重点看：
   - `work_stats`：发现/范围内/范围外/日期未知/实际采集数；
   - `selected_count` 和 `missing_buckets`：目标 30–50 张，硬上限 80；
   - `contact_sheet`：打开联系表 HTML 给用户看入选图、淘汰原因、角度×景别矩阵；
   - `training_plan`：本地显卡适配、建议步数、预计耗时与空闲时段（见第 7 步）；
   - `report_json`、`manifest`。

6. **等用户确认联系表后，再导出人物独立文件夹（推荐离线导出，不重新联网）**：
   ```bash
   python scripts/x2l.py export --work-dir "<上一步的 work_dir>" \
     --trigger "<触发词>" --folder "<文件夹名>" --key "<内部key>"
   ```
   也可沿用 `scan "<链接>" --since 2025-01-01 --export --work-dir "<work_dir>"`（会重新联网列作品，遇接口风控可能失败；失败时直接改用上面的 `export`）。
   默认文件夹名 `<昵称>（<平台>_<平台号>）`，例如 `林夏（抖音_linxia123）`；可用 `--folder` 指定，`--key` 指定 2–24 位小写字母数字内部 key，`--trigger` 指定 LoRA 触发词。
   导出位置：`config.yaml` 的 `paths.characters_root`。会生成 `dataset/v1/train`、`ref/定妆`、`report/`、`meta.yaml`，并更新 `_index.json`、`_registry.tsv`。

7. **收尾必须报告训练计划（每次发链接、采集/导出结束后都要报，不等用户问）**：
   - `scan` 和 `export` 输出 JSON 里已自动带 `training_plan`；没有的话单独查：
     ```bash
     python scripts/x2l.py plan "<人物名或key>"
     ```
   - 汇报给用户时至少包含：
     1. 本地显卡型号、总显存/当前可用显存（`training_plan.gpu`）；
     2. 显卡是否可直接开训（`compatibility.status`：`ready` / `needs_vram_free` / `low_vram` / `insufficient` / `no_gpu`）及显存建议；
     3. 推荐训练步数与依据（`steps_rule`，按图片数 ≤20/≤40/>40 → 1600/1800/2000 步）、正式训练预计耗时、200 步 smoke 预计耗时（`duration` / `smoke_duration`）；
     4. 推荐开训空闲时段（`idle_window.next.text`，按 `train.idle_windows` 与预计耗时自动挑完整窗口并给出预计结束时间）。
   - 若状态是 `needs_vram_free`，明确提醒先关掉 Qwen4/ComfyUI 等占显存服务，**不要自动杀进程或自动开训**。
   - 本 Skill 默认只交付数据集，**训练必须等用户明确说开始**。

8. **训练是可选项，默认不自动训练**。用户明确要求时才：
   ```bash
   python scripts/x2l.py train-config "<人物名或key>"
   ```
   只生成 `train/v1/config.yaml` 并打印 `[plan]` 摘要；真正启动加 `--run`（先 `--smoke` 跑 200 步验证显存与产出，再跑完整步数）。训练完成用 `promote` 按重名保护拷进 ComfyUI。

9. **查询已有角色**：
   ```bash
   python scripts/x2l.py who "林夏"
   ```
   支持按中文名、别名、平台号、内部 key 查。

## 环境与登录

- 首次使用先安装依赖：
  ```bash
  pip install -r requirements.txt
  python -m playwright install chromium
  ```
  以及首次启动时自动下载 OpenCV Zoo 的 YuNet + SFace 模型到 `assets/models/`（不提交 GitHub）。
- 抖音建议扫码登录一次（截图兜底必须登录；能下原视频的公开作品通常未登录也能跑）：
  ```bash
  python scripts/x2l.py login
  ```
  浏览器会打开抖音，用户扫码通过验证码后回到终端按 Enter。登录态保存在 `secrets/chrome_douyin/`，绝不外传。
- 若页面停在验证码中间页：先等它自动跳转（程序会重试几秒）；仍被拦截就重新 `login` 手动过一次验证。

## 采集与选图规则摘要

- **原视频/原图优先**；下载失败或拿不到原图时走**截图兜底**：临时 430×932 视口打开作品页，尝试跳转时间点截 4 帧并裁掉抖音 UI（上 7%、下 20%、右 14%）。带 UI 的截图允许，但 UI 遮住主体/脸触边的帧会被淘汰；不做 inpaint、不做放大。
- **未登录二维码弹窗自动拦截**：如果作品页弹出“登录后免费畅享/扫码登录”，截图兜底直接判失败并提示先 `login`，不会把二维码当训练图。
- **作品列表先按发布时间过滤**，范围外不下载；列表倒序且最老一条早于 `since` 时提前停止翻页。
- **抽帧**：视频按约 1.5 fps + 场景切点抽最多 10 帧；图集每张原图直接作为候选帧。
- **人脸聚类**：OpenCV YuNet 检测 + SFace 128 维特征，取每帧最大人脸聚类出主人物簇。
- **质量门槛**：人脸短边 ≥80px、图片短边 ≥480px、人脸区域清晰度（blur≥15）、亮度 35–235、不贴边、非多人干扰；带妆/浓妆不设门槛，不做“去妆”筛选。
- **去重**：pHash 汉明距离 ≤7 或人脸相似度 ≥0.93 视为重复。
- **分桶轮询**：3 个角度组（正脸/侧 3-4/侧脸）× 4 个景别（特写/头肩/半身/全身），目标 30–50 张，硬上限 80；不足目标时报告缺口不硬凑。
- **打标**：`caption.backend: auto` 优先调本地 OpenAI 兼容 VLM（默认 `http://127.0.0.1:18080/v1`），不可用时模板兜底，保证每张入选图都有 `.txt`。
- **本地显卡适配**：`plan` / `scan` / `export` 只读调用 `nvidia-smi` 检测显卡型号、总显存与当前可用显存，对照 Qwen-Image 2.1 Turbo int8 768×1024 的显存门槛给出开训判断（`ready` / `needs_vram_free` / `low_vram` / `insufficient` / `no_gpu`），不会结束进程或启动训练。RTX 4080 使用本机历史实测约 3.67–3.84 秒/步；未实测显卡会标注“估算基准”。
- **训练空闲时段**：`train.idle_windows` 默认 `23:00-08:00`、`12:30-14:30`（可跨午夜），自动在接下来 24 小时里找能完整放下预计耗时 + `idle_buffer_min`（默认 15 分钟）的窗口，并给出预计结束时间；用户可改成自己的作息。

## 输出目录

```
outputs/<platform>/<author_id>/<timestamp>/
  author.json
  works_in_range.json
  raw/<work_id>/...
  frames/<work_id>/*.jpg
  selected/<key>_01.jpg + .txt
  report/report.json / report.md / contact_sheet.html / thumbs/
  clusters.json
  manifest.json
  state.db
```

导出到人物根目录后：

```
<characters_root>/<昵称>（<平台>_<平台号>）/
  meta.yaml
  dataset/v1/train/<key>_01.jpg + .txt
  ref/定妆/<key>_ref_01.jpg
  report/contact_sheet.html / report.json / report.md / thumbs/
  train/v1/config.yaml      # 仅 train-config 后出现
  lora/ output/ train/logs/  # 预留
```

## 边界

- v1.0 只实现抖音；小红书/微博/B站放到 v2.0，通过 `scripts/adapters/` 新适配器接入（见 `references/platforms.md`）。
- 不提供视频拆解/文案拆解功能。
- 不提供版权确认弹窗或授权拦截；不把“已授权”当默认事实，也不替用户做法律判断。
- 不要把 `config.yaml`、`secrets/`、`outputs/`、`assets/models/`、训练权重提交到 GitHub；`.gitignore` 已覆盖。

更细的命令参数见 `references/cli.md`，配置见 `references/config.md`，训练接入见 `references/training.md`，排错见 `references/troubleshooting.md`。