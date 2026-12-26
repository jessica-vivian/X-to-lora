# X to Lora

面向获得明确授权的人物素材的本地 LoRA 数据集整理工具，提供质量筛选、标注和训练集导出。v1.0 支持抖音。

**Local LoRA dataset curation for authorized media**, with quality checks, captions and dataset export.

> 仅处理本人素材或已取得明确授权的素材。工具不会自动核验授权，运行前应确认照片使用与模型训练许可；不可用于未经同意的身份仿冒或人格侵害。 / Use only your own media or media explicitly authorized for this purpose, including model training.

## 流程演示 / Workflow preview

概念示意，使用虚构或授权素材，不代表实测结果。 / Illustrative workflow, not a measured result.

```mermaid
flowchart LR
  A[已授权或虚构素材 / Authorized or synthetic media] --> B[质量检查 / Quality checks]
  B --> C[标注 / Captions]
  C --> D[本地训练集 / Local dataset]
```

## 能做什么

- 输入作者主页 / 作品链接 / 短链，解析作者卡片（昵称、平台号、作品数、主页 URL）
- 询问是否用该账号的**主人物**做 LoRA；多人物账号可以先 `probe` 看候选簇
- 按**作品发布时间范围**筛选（如 `2025-01-01` 至今，Asia/Shanghai 闭区间）
- 原视频 / 图集原图优先；下载失败自动走**截图兜底**并裁掉抖音 UI（未登录二维码弹窗会被自动拦截）
- 抽帧 → 人脸检测/聚类 → 清晰度/亮度/人脸尺寸/多人干扰质量门槛 → pHash + 人脸向量去重
- 按 `3 角度 × 4 景别` 分桶轮询选图，目标 30–50 张，硬上限 80；不足目标时如实报告缺口
- 每次 `scan`/`export`/`plan` 自动检测本地显卡，附带训练计划：建议步数、正式/冒烟预计耗时、显存是否够用、推荐空闲训练时段，并在收尾汇报中一并报告
- 生成 `report.json`、`report.md`、`contact_sheet.html` 联系表
- 打标：优先本地 OpenAI 兼容 VLM，不可用自动模板兜底，保证每张入选图有 `.txt`
- 导出到人物资产目录：`<人物名>（<平台>_<平台号>）`，同时写 `meta.yaml`，更新 `_index.json` 和 `_registry.tsv`
- 可选生成 ai-toolkit Qwen-Image 2.1 训练配置、启动训练、按重名保护 promote 到 ComfyUI（默认不自动训练）

## 安装

需要 Python 3.10+（开发与实测环境为 Python 3.12）。

```bash
git clone <your-repo-url> x-to-lora
cd x-to-lora
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium
```

复制配置并按本机修改：

```bash
cp config.example.yaml config.yaml
```

`config.yaml` 已在 `.gitignore` 中忽略，不会进仓库。首次运行人脸模型会自动下载 OpenCV Zoo 的 YuNet + SFace 到 `assets/models/`（也在 `.gitignore` 中）。

## 快速开始

```bash
# 1) 抖音扫码登录（需要截图兜底时必做；能拿原视频的公开作品通常未登录也能跑）
python scripts/x2l.py login

# 2) 解析链接 → 作者卡片
python scripts/x2l.py resolve "https://www.douyin.com/user/<sec_uid>"

# 3) 轻量探测主人物候选簇（可选）
python scripts/x2l.py probe "https://www.douyin.com/user/<sec_uid>" --since 2025-01-01 --sample-works 3

# 4) 完整扫描，先看联系表（不写人物目录）
python scripts/x2l.py scan "https://www.douyin.com/user/<sec_uid>" --since 2025-01-01

# 5) 确认联系表后导出人物独立文件夹（离线复用工作目录，不重新联网）
python scripts/x2l.py export --work-dir "<上一步的 work_dir>" \
  --trigger linxia --folder "林夏（抖音_linxia123）" --key linxia

# 6) 查已有角色
python scripts/x2l.py who "林夏"

# 7) 生成训练配置（默认只写配置，不启动训练）
python scripts/x2l.py train-config "林夏（抖音_linxia123）"
```

作为 Agent Skill 使用时，`SKILL.md` 已写明交互顺序：解析作者 → 询问是否用主人物做 LoRA → 确认发布时间范围 → 扫描并展示联系表 → 用户确认后再导出。

## 命令一览

| 命令 | 作用 |
|---|---|
| `login` | 打开有界面浏览器扫码登录抖音，持久化 profile 到 `secrets/` |
| `resolve <url>` | 解析主页/作品/短链为作者卡片 JSON |
| `probe <url>` | 解析作者 + 抽样几条作品抽帧，返回主人物候选簇 |
| `scan <url>` | 完整采集/过滤/抽帧/聚类/选图/报告/可选打标与导出 |
| `export --work-dir <dir>` | 离线导出人物目录：复用已有 scan 结果，不重新联网 |
| `plan <character>` | 检测本地显卡，给出建议步数、预计训练耗时与推荐空闲训练时段（不启动训练） |
| `who <query>` | 按中文名/别名/平台号/内部 key 查人物资产 |
| `train-config <character>` | 生成 ai-toolkit 训练配置；加 `--run` 才启动训练 |
| `promote <character>` | 按重名保护把训练产出拷进 ComfyUI 并留档 |
| `self-test` | 离线自测：日期、命名、分桶、联系表、导出、索引 |

完整参数见 [`references/cli.md`](references/cli.md)。

## 输出结构

工作目录（中间产物）：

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

导出后的人物目录（`paths.characters_root` 下，每个账号一个可读文件夹）：

```
<人物名>（<平台>_<平台号>）/
  meta.yaml
  dataset/v1/train/<key>_01.jpg + .txt
  ref/定妆/<key>_ref_01.jpg
  report/contact_sheet.html / report.json / report.md / thumbs/
  train/v1/config.yaml      # 运行 train-config 后出现
  lora/ output/ train/logs/  # 预留
```

`meta.yaml` 与 `_index.json` 记录昵称、平台号、别名、来源链接、采集时间范围和触发词，之后可以直接按“人物名/别名/平台号”找到目录。

## 目录结构

```
x-to-lora/
  SKILL.md                  # Agent Skill 说明（交互流程与边界）
  README.md
  LICENSE                   # MIT
  config.example.yaml
  requirements.txt
  scripts/
    x2l.py                  # 统一 CLI
    core/                   # 配置、人脸、媒体、选图、报告、打标、人物导出、训练适配
    adapters/
      base.py               # 平台适配器接口
      douyin.py             # 抖音适配器（v1.0）
  tests/test_core.py        # 离线自测
  references/               # CLI / 配置 / 训练 / 新平台 / 排错
  examples/                 # 调用示例
```

## 扩展到更多平台

平台差异被隔离在 `scripts/adapters/<platform>.py` 中，核心流程（时间过滤、抽帧、人脸、筛选、报告、导出）共用。接小红书/微博/B站时：

1. 新建 `scripts/adapters/<platform>.py`，继承 `BaseAdapter`，实现 `detect / resolve_author / list_works / fetch_media`（必须返回 `AuthorCard`、`Work`、`MediaResult`）。
2. 在 `scripts/core/pipeline.py` 的 `get_adapter` 注册。
3. 复用现有的失败截图兜底、UI 裁剪与登录弹窗拦截思路。
4. 用 `self-test` 和一条真实公开链接回归。

详见 [`references/platforms.md`](references/platforms.md)。

## 发布到 GitHub

仓库内没有个人绝对路径、Cookie、素材、模型权重和 `config.yaml`。`git` 需在本机安装（当前开发机未装 git，所以未初始化 `.git`，但文件已按可发布状态整理）。

```bash
cd x-to-lora
git init
git add .
git status        # 检查暂存区
git diff --cached --name-only  # 确认没有 config.yaml / secrets / outputs / characters / assets/models / 视频/权重
git commit -m "feat: X to Lora v1.0 (Douyin)"
git branch -M main
git remote add origin git@github.com:<your-name>/x-to-lora.git
git push -u origin main
```

发布前使用 `git diff --cached --name-only` 检查暂存清单，不要提交 `secrets/`、调试截图、`outputs/` 或 `characters/` 下的图片、标注和报告。默认项目根目录的 `characters/` 已纳入忽略规则；自定义导出目录应置于仓库之外或单独忽略。忽略规则不会自动移除已暂存或已跟踪的文件。

## 已知限制

- v1.0 仅支持抖音；其它平台会提示暂未支持。
- 抖音页面结构/风控会变；遇到验证码先在 `login` 里手动过一次。
- 截图兜底需要登录态，否则作品页会弹二维码登录框（程序会拦截并提示登录，不会产出错误训练图）。
- 联系人账号如果常出镜的人物不固定（例如美食解说号只偶尔露脸），主人物簇可能很小、选图不足目标；这时应换以人物为主的账号，或放宽阈值后人工看联系表。
- 训练适配器与 `promote` 已按本机 Qwen-Image 2.1 + ai-toolkit 结构写好，但真实训练耗时吃显存，默认关闭，未在公开测试账号上跑完整训练。

## License

MIT，见 [`LICENSE`](LICENSE)。