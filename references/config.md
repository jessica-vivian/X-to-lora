# 配置参考（config.yaml）

从 `config.example.yaml` 复制为 `config.yaml` 后修改。`config.yaml` 在 `.gitignore` 中，不会提交到 GitHub。相对路径按项目根目录解析。

## paths

| 字段 | 说明 |
|---|---|
| `output_root` | 采集工作目录根，默认 `outputs` |
| `characters_root` | 人物资产根目录；每个账号导出为独立可读文件夹 |
| `character_index` | `_index.json` 路径，记录 key/别名/平台号/目录 |
| `registry` | `_registry.tsv` 兼容登记表路径 |
| `secrets_dir` | 浏览器登录 profile 目录，默认 `secrets`，绝不提交 |
| `aitoolkit_dir` | 本地 ai-toolkit 根目录（`run.py` 所在），仅训练时需要 |
| `python` | 跑训练的 Python 解释器（通常是 ai-toolkit 的 venv） |
| `new_character_script` / `promote_script` | 与本机旧角色脚本对接的占位；x-to-lora 自身导出不依赖它们 |
| `comfy_lora_root` | ComfyUI LoRA 目录，promote 目标 |
| `qwen_model` / `qwen_adapter` | Qwen-Image 2.1 Turbo int8 底座与训练适配器路径 |

## browser

| 字段 | 默认 | 说明 |
|---|---|---|
| `chrome_path` | `null` | 本机 Chrome 路径；`null` 用 Playwright 内置 Chromium |
| `headless` | `false` | 建议有界面，遇到验证码/扫码登录可人工处理 |
| `viewport.width/height` | 1280×900 | 桌面视口 |
| `device_scale_factor` | 2 | 高分屏截图更清晰；截图兜底会临时切到 430×932 |
| `slow_mo_ms` | 60 | 放慢操作，降低触发风控概率 |
| `nav_timeout_ms` | 60000 | 页面导航超时 |
| `idle_wait_ms` | 5000 | 打开页面后等待接口返回的基准时间 |

## scrape

| 字段 | 默认 | 说明 |
|---|---|---|
| `max_works` | 200 | 单次最多保留多少条范围内作品 |
| `since` / `until` | `null` | 全局发布时间范围（YYYY-MM-DD，Asia/Shanghai 闭区间）；命令行参数优先 |
| `include_unknown_date` | `false` | 无发布时间作品是否放行 |
| `delay_min` / `delay_max` | 1.2 / 2.4 | 作品下载之间的随机延迟（秒）；`--fast` 归零 |
| `retries` | 2 | 下载/截图重试占位 |
| `screenshot_fallback` | `true` | 原视频/原图失败时是否截图兜底 |
| `screenshot_times` | `[0.5, 1.5, 3.0, 5.0]` | 截图兜底尝试的视频时间点（秒） |
| `max_frames_per_work` | 10 | 每条视频最多抽多少帧 |
| `frame_fps` | 1.5 | 抽帧采样率（约每秒 1.5 帧） |
| `scene_diff_threshold` | 0.38 | 场景切换灵敏度 |

## select

| 字段 | 默认 | 说明 |
|---|---|---|
| `target_min` / `target_max` | 30 / 50 | 目标张数区间；不足时报缺口不硬凑 |
| `hard_max` | 80 | 无论如何不超过 80 张 |
| `min_face_px` | 80 | 人脸框短边最小像素（放宽后小脸/远景也可入，原 170） |
| `min_image_short_side` | 480 | 图片短边最小像素 |
| `blur_min` | 15 | 人脸区域 Laplacian 方差下限（越低越糊；放宽后柔光/视频帧可用，原 28） |
| `brightness_min` / `brightness_max` | 35 / 235 | 人脸区域灰度均值上下限 |
| `phash_hamming` | 7 | pHash 汉明距离 ≤ 此值判重 |
| `face_sim_dupe` | 0.93 | 人脸向量 cosine ≥ 此值判重 |
| `cluster_sim` | 0.36 | 聚类同一人的 SFace cosine 阈值 |
| `person_sim` | 0.32 | 帧内目标人脸与主簇质心的最低相似度 |
| `multi_face_ratio` | 0.6 | 非目标大脸面积达到目标脸此比例则淘汰 |
| `ref_count` | 8 | 导出到 `ref/定妆` 的参考图上限 |

不同账号的打光/美颜差异会显著影响 SFace 相似度。先看 `probe` 簇大小和联系表；主人物簇过小可适度调低 `cluster_sim` / `person_sim`（每次 0.02–0.04），但必须人工看联系表确认没有混入他人。

## caption

| 字段 | 默认 | 说明 |
|---|---|---|
| `backend` | `auto` | `auto` 优先 VLM，失败模板兜底；`vlm` 只用 VLM；`template` 只用模板 |
| `base_url` | `http://127.0.0.1:18080/v1` | OpenAI 兼容服务地址（如本地 Qwen4 VLM 代理） |
| `model` | `qwen4-35b-a3b-abliterated` | 模型名 |
| `api_key` | `EMPTY` | 本地代理占位 |
| `timeout_sec` | 180 | 单张请求超时 |
| `max_images` | 80 | 最多调用 VLM 打标多少张 |
| `detail` | `low` | 视觉细节档位 |

模板兜底格式：`<trigger>, a person, portrait`，并按角度/景别追加标签。

## train

| 字段 | 默认 | 说明 |
|---|---|---|
| `enabled` | `false` | 保留开关；即使 false，`train-config --run` 仍会执行（显式命令优先） |
| `base` | `qwen21` | 产物命名 `<key>_qwen21_v1` |
| `repeats` | 2 | 数据集重复次数 |
| `resolution` | `[768, 1024]` | 训练分辨率 |
| `rank` / `alpha` | 32 / 32 | LoRA 网络维度 |
| `lr` | 0.0001 | 学习率 |
| `steps_small/medium/large` | 1600/1800/2000 | 按图片数 ≤20 / ≤40 / >40 选择步数 |
| `smoke_steps` | 200 | `--smoke` 步数 |
| `sample_seed` | 42 | 生成样例图种子 |
| `idle_windows` | `["23:00-08:00", "12:30-14:30"]` | 建议空闲训练时段（每天，支持跨午夜）；`plan`/`scan`/`export` 用来自动选完整窗口 |
| `idle_buffer_min` | 15 | 在预计训练耗时之外预留的缓冲分钟数 |