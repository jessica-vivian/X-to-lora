# 示例对话与调用

## 示例 1：用户只发了一个抖音链接

用户：

> https://www.douyin.com/user/MS4wLjABAAAA...

Agent 先运行 `resolve`，展示作者卡片，然后问：

> 已解析到抖音作者「林夏」（抖音号 linxia123，作品 86 条）。要我把这个账号的主人物做成人物 LoRA 吗？如果要，请告诉我作品发布时间范围（例如 2025-01-01 至今）。

## 示例 2：用户确认并给时间范围

用户：

> 对，只做 2025-01-01 之后的，用这个账号的主人物。

Agent：

1. 必要时 `probe --since 2025-01-01 --sample-works 3` 展示候选簇；
2. `scan ... --since 2025-01-01`（先不 `--export`）；
3. 把联系表 HTML 与统计发给用户，说明入选张数、缺失桶、来源分布；
4. 用户确认后运行 `export --work-dir <work_dir> --trigger linxia --folder "林夏（抖音_linxia123）" --key linxia`，离线导出到 `characters/林夏（抖音_linxia123）/`（不重新联网）。
5. 收尾时读取输出里的 `training_plan`（或运行 `plan "林夏"`），向用户一并报告：本地显卡型号/可用显存、是否可直接开训、建议步数、正式与 200 步 smoke 预计耗时、推荐空闲训练时段；默认不自动开训。

## 示例 3：用户要求查已有角色

用户：

> 把林夏的形象拿来做成图片

Agent 先查索引：

```bash
python scripts/x2l.py who "林夏"
```

返回角色目录、别名、平台号、trigger，后续生图/训练直接引用该目录的 `ref/定妆` 或已 promote 的 LoRA。

## 示例 4：用户只要拆解视频

用户：

> 帮我把这个视频拆一下

Agent：

> X to Lora 只做人物 LoRA 采集与数据集，不提供视频拆解功能。如果你是想把视频里这个人做成 LoRA，我可以先解析作者并帮你选图。

## 示例 5：最小命令串

```bash
python scripts/x2l.py login
python scripts/x2l.py resolve "https://www.douyin.com/user/<sec_uid>"
python scripts/x2l.py probe "https://www.douyin.com/user/<sec_uid>" --since 2025-01-01 --sample-works 3
python scripts/x2l.py scan "https://www.douyin.com/user/<sec_uid>" --since 2025-01-01
python scripts/x2l.py export --work-dir "<work_dir>" \
  --trigger linxia --folder "林夏（抖音_linxia123）" --key linxia
python scripts/x2l.py who "林夏"
python scripts/x2l.py train-config "林夏"          # 可选；只写配置
python scripts/x2l.py promote "林夏" --version v1  # 可选；训练完成后
```