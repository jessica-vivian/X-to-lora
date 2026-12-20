# 排错

## 1. 停留在“验证码中间页”或提示安全验证

现象：打开抖音后标题是“验证码中间页”，或页面提示“点击完成验证/拖动滑块”。

处理：

```bash
python scripts/x2l.py login
```

浏览器打开后手动过验证/扫码登录，再回终端按 Enter。程序对跳转瞬间出现的验证码页会额外等几秒再判定，不会因为中间页误报。

## 2. 未捕获到作品列表接口（aweme/post）

原因：未登录、登录态失效或页面被风控。重新 `login`；仍失败时在浏览器里确认作者主页能否正常滚动出作品。

## 3. 截图兜底报“作品页弹出登录框/二维码”

这是自动保护：未登录时抖音作品页会盖一层“登录后免费畅享/扫码登录”弹窗，截下来全是二维码，不能当训练图。执行 `login` 后重试。能直接下载原视频的公开作品不受影响。

## 4. 加了 `--no-caption` / VLM 没启动

`caption.backend: auto` 会先尝试本地 VLM，失败自动模板打标，仍保证每张入选图有 `.txt`。模板格式是 `<trigger>, a person, portrait`，适合先跑通流程；要更细描述再把 VLM 服务（默认 `http://127.0.0.1:18080/v1`）启动起来重跑 `scan`（复用 `--work-dir`）。

## 5. 选图只有几张 / 主人物簇很小

先看 `probe` 的 `clusters` 和联系表：

- 账号本身不是以该人物为主（例如美食解说只偶尔露脸），这是合理结果，工具不会硬凑。
- 多人物账号：看 `sample_frames`，用 `--cluster-index` 选正确的人。
- 美颜/打光差异大：可把 `select.cluster_sim` 与 `select.person_sim` 每次调低 0.02–0.04，再重跑同 `--work-dir`（不重复下载），但必须人工检查联系表没有混入他人。
- 日期范围太窄：`--since` 往前放或加 `--max-works` 多采一些作品。

## 6. `scan --export` 找不到上次工作目录

`--work-dir` 要填 `scan` 输出 JSON 里的 `work_dir` 完整路径。不要手填 `outputs/` 简写。

## 7. 人物文件夹重名 / 想改内部 key

- 默认文件夹名：`<昵称>（抖音_<平台号>）`，中文可读，便于在资产目录里直接认人。
- `--folder` 可覆盖文件夹名；`--key` 是内部 `character_key`，仅允许 2–24 位小写字母数字，会用于文件名前缀、`train` 命名和 `meta.yaml`。
- 同名导出时备份/更新逻辑见 `scripts/core/character.py` 的 `export_character`；不会覆盖已有 `train/` 与 `ref/定妆` 的全部旧文件而不留备份。

## 8. 训练相关

- `train-config` 报“训练目录没有图片”：先完成 `scan --export`，确认 `<角色目录>/dataset/v1/train` 有 jpg/png。
- `--run` 失败先检查 `paths.python`、`paths.aitoolkit_dir`、`qwen_model`、`qwen_adapter` 是否写对，以及显卡显存是否被其他推理服务占用。
- `promote` 报“目标已存在且内容不同”：确认要覆盖再加 `--force`（会自动备份 `.bak_时间戳`）。

## 9. 离线自测

改代码后先跑：

```bash
python scripts/x2l.py self-test
```

它不访问网络、不写真实人物目录，覆盖日期闭区间、文件名清洗、触发词、人物文件夹命名、分桶选择、联系表、导出与别名查询。