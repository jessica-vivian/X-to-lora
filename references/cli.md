# CLI 参考

统一入口：`python scripts/x2l.py <command> [args]`。`--config <path>` 可放在子命令前或后；默认读取项目根目录的 `config.yaml`，不存在时回退 `config.example.yaml`。

## login

打开有界面 Chrome 到抖音首页，用户在浏览器中扫码并完成验证码后，回终端按 Enter。登录态写入 `paths.secrets_dir/chrome_douyin/`。

```bash
python scripts/x2l.py login
```

输出包含 `logged_in`（检测到 sessionid 为 true）与 profile 路径。

## resolve

解析主页、作品链接或短链为作者卡片，不下载媒体。

```bash
python scripts/x2l.py resolve "<url>"
```

返回字段：`platform`、`platform_name`、`author_id`（抖音 sec_uid）、`platform_id`（抖音号）、`nickname`、`profile_url`、`avatar_url`、`bio`、`work_count`。

## probe

解析作者后取前 `--sample-works` 条范围内作品抽帧，返回主人物候选簇 `clusters`（`cluster_id`、`frame_count`、`sample_frames`、`estimated_share`）。适合多人物账号确定 `--cluster-index`。

```bash
python scripts/x2l.py probe "<url>" --since 2025-01-01 --until 2025-12-31 --sample-works 3
```

参数：`--since`、`--until`、`--include-unknown-date`、`--sample-works`（默认 3）。

## scan

完整流程：解析作者 → 列作品并按发布时间过滤 → 下载原视频/原图或截图兜底 → 抽帧 → 人脸聚类 → 质量门槛 → 去重 → 分桶选图 → 打标 → 报告/联系表/manifest → 可选导出人物目录。

```bash
python scripts/x2l.py scan "<url>" \
  --since 2025-01-01 --until 2025-12-31 \
  --max-works 120 --cluster-index 0 \
  --trigger linxia --folder "林夏（抖音_linxia123）" --key linxia \
  --export --work-dir "<已有工作目录>"
```

参数：

| 参数 | 说明 |
|---|---|
| `--since YYYY-MM-DD` | 起始发布日期（含当天 00:00，Asia/Shanghai） |
| `--until YYYY-MM-DD` | 结束发布日期（含当天 23:59:59） |
| `--include-unknown-date` | 无发布时间作品放行（默认跳过并计入 `unknown_date`） |
| `--max-works N` | 列表阶段最多保留多少条范围内作品（默认取配置 `scrape.max_works`） |
| `--cluster-index N` | 选第 N 个人脸簇作为主人物（默认 0，最大簇） |
| `--trigger` | LoRA 触发词，默认由昵称/平台号生成 ASCII 拼音 |
| `--folder` | 人物文件夹名，默认 `<昵称>（抖音_<平台号>）` |
| `--key` | 内部 character_key，2–24 位小写字母数字 |
| `--no-caption` | 跳过打标（只用于调试，正式导出建议保留模板/VLM 打标） |
| `--export` | 写入 `paths.characters_root` 人物目录并更新索引/registry |
| `--work-dir` | 复用已有工作目录（缓存命中 `state.db` 则不重复下载） |
| `--fast` | 去掉下载间随机延迟，仅调试用 |

`scan` 输出 JSON 包含：`work_dir`、`author`、`work_stats`、`selected_count`、`missing_buckets`、`contact_sheet`、`report_json`、`manifest`、`selected`、`training_plan`（本地显卡适配/步数/耗时/空闲时段）；加 `--export` 时多 `character`。

### 工作目录复用

同一链接/账号/日期范围重跑时带 `--work-dir "<上次 work_dir>"`，已成功下载的作品直接复用缓存；重跑仍会重新抽帧、聚类、选图和生成报告，选图结果和文件名可随参数变化。

## export

从已有 `scan` 工作目录离线导出人物独立文件夹：读取 `author.json` 与 `report/report.json`（含入选图、refs、打标），复制到 `characters_root` 并更新 `_index.json`、`_registry.tsv`，**不会重新联网或重跑人脸聚类**。适合联系表确认后导出，或 `scan --export` 遇到列表接口风控失败时兜底。

```bash
python scripts/x2l.py export --work-dir "<work_dir>" \
  --trigger linxia --folder "林夏（抖音_linxia123）" --key linxia
```

`--trigger`/`--folder`/`--key` 省略时沿用工作目录里 `report.json` 的 `requested` 字段（默认由昵称/平台号推导）。导出时若 `--trigger` 与 scan 时的旧触发词不同，会把图注开头的旧触发词自动替换成新触发词，保证与 `train.trigger_word` 一致。

## plan

只读检测本地显卡（`nvidia-smi`），按数据集张数预估训练步数、正式/冒烟耗时，并推荐可用的空闲训练时段；不会结束进程或启动训练。

```bash
python scripts/x2l.py plan "林夏"          # 读取该人物 dataset/v1/train 图片数
python scripts/x2l.py plan --dataset 30    # 直接按 30 张估
python scripts/x2l.py plan "林夏" --steps 1800
```

核心字段：`gpu`、`profile`、`compatibility.status`（`ready` / `needs_vram_free` / `low_vram` / `insufficient` / `no_gpu`）、`steps` + `steps_rule`、`duration`、`smoke_duration`、`idle_window.next.text`、`summary`。`scan` 与 `export` 输出也自动附带同样的 `training_plan`。

## who

按中文名、别名、平台号、内部 key 查询 `_index.json`：

```bash
python scripts/x2l.py who "林夏"
python scripts/x2l.py who "linxia123"
```

## train-config

为人物目录生成 ai-toolkit 训练配置，默认只写 `train/v1/config.yaml`，不启动训练：

```bash
python scripts/x2l.py train-config "林夏（抖音_linxia123）"
python scripts/x2l.py train-config "林夏" --smoke        # 写 config_smoke.yaml，200 步
python scripts/x2l.py train-config "林夏" --steps 1800
python scripts/x2l.py train-config "林夏" --run           # 真正调 ai-toolkit/run.py，耗时吃显存
```

`<character>` 可以是目录路径、内部 key、中文名或别名。

## promote

把训练产出复制到 ComfyUI LoRA 目录（按 `<comfy_lora_root>/<key>/<key>_<base>_<version>.safetensors`），同时归档到角色目录 `lora/<version>/` 并追加 `output/promote.log`。目标已存在且哈希不同会报错，除非加 `--force`（先备份 `.bak_时间戳`）。

```bash
python scripts/x2l.py promote "林夏" --version v1
python scripts/x2l.py promote "林夏" --version v1 --src "D:/path/to/model.safetensors" --force
```

## self-test

离线自测：日期范围闭区间、文件名清洗、触发词拼音、人物文件夹命名、分桶选择、联系表、人物导出、别名查询。不会写真实人物目录。

```bash
python scripts/x2l.py self-test
```