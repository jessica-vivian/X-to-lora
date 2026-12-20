# 训练接入（可选）

默认只交付数据集，**不自动训练**。训练适配器面向本地 **ai-toolkit + Qwen-Image 2.1 Turbo int8**，显存/时间成本高，仅在用户明确要求时执行。

## 前置条件

在 `config.yaml` 的 `paths` 填好本机真实路径：

- `aitoolkit_dir`：ai-toolkit 根目录，内含 `run.py`
- `python`：运行 ai-toolkit 的虚拟环境解释器
- `qwen_model`：Qwen-Image 2.1 Turbo int8 底座 safetensors
- `qwen_adapter`：Qwen-Image 2 Turbo training adapter safetensors
- `comfy_lora_root`：ComfyUI LoRA 目录（只 promote 时用）

## 生成配置

```bash
python scripts/x2l.py train-config "林夏（抖音_linxia123）"
```

- 输出：`<角色目录>/train/v1/config.yaml`
- 自动读 `meta.yaml` 的 `character_key` 与 `trigger`
- 按 `dataset/v1/train` 图片数自动选步数：≤20 → 1600 步，≤40 → 1800 步，>40 → 2000 步（与 `scripts/core/gpu.py` 的 `recommend_steps` 共用同一规则）
- 结构：`sd_trainer`、LoRA linear/alpha 32/32、`qwen_image_2` 架构、int8 convrot 量化、`low_vram: true`、`flowmatch`、`adamw`、lr 1e-4、batch 1、保存间隔 200，样例图 4 条（`<trigger>, portrait...` 等）
- 想改步数：`--steps 1800`；冒烟配置：`--smoke`（写 `train/v1/config_smoke.yaml`，200 步）

## 本地显卡适配、耗时预估与空闲时段（自动）

`scan`、`export` 的结果 JSON 已自动附带 `training_plan`；也可以单独查询：

```bash
python scripts/x2l.py plan "林夏"
# 或直接按图片张数估（不需要人物目录）
python scripts/x2l.py plan --dataset 30
```

`training_plan` 包含：

- `gpu`：通过只读 `nvidia-smi` 读到的型号、总显存、已用/可用显存、利用率、温度；
- `profile`：Qwen-Image 2.1 Turbo int8 768×1024 batch 1 的每步耗时基准；RTX 4080 16GB 为本机历史实测（`vivian_qwen21_v3/v3_1` 2800 步约 2 小时 51 分–2 小时 59 分，即 3.67–3.84 秒/步），其余已收录显卡为估算并标 `measured: false`，未知型号按 4080 保守放慢 15% 估；
- `compatibility`：`ready` 可直接开训；`needs_vram_free` 显卡够但当前显存被占（例如 Qwen4/ComfyUI 还开着），需要先释放；`low_vram` 总显存低于默认峰值，建议降分辨率或上云；`insufficient` / `no_gpu` 默认训练不可行；
- `steps` / `steps_rule`：按图片数选 1600/1800/2000 步，`duration` 为正式训练预计耗时，`smoke_duration` 为 200 步冒烟预计耗时；
- `idle_window`：从 `train.idle_windows` 里自动挑能容纳「预计耗时 + `train.idle_buffer_min`」的下一个完整空闲窗口，给出开始/预计结束时间；若当前正处在空闲窗口内且剩余时间够，会提示“现在就可以开始”。

`training_plan.training_started` 恒为 `false`：这里只做检测和估算，不会结束任何进程，也不会自动启动训练。显卡被占时由用户确认后再释放显存。

## 运行训练

```bash
# 先冒烟，确认环境、显存与产出正常
python scripts/x2l.py train-config "林夏" --smoke --run

# 冒烟没问题再跑正式配置
python scripts/x2l.py train-config "林夏" --run
```

实际命令为：`<paths.python> <paths.aitoolkit_dir>/run.py <config_path>`，工作目录是 ai-toolkit 根目录。

训练产出默认在 `<角色目录>/output/<key>_qwen21_v1/<key>_qwen21_v1.safetensors`。

## promote 到 ComfyUI

```bash
python scripts/x2l.py promote "林夏" --version v1
```

行为：

- 目标路径：`<comfy_lora_root>/<key>/<key>_<base>_<version>.safetensors`
- 同时归档到 `<角色目录>/lora/<version>/`
- 追加日志到 `<角色目录>/output/promote.log`
- 重名保护：目标存在且 SHA256 前 8 位与大小一致则跳过；内容不同默认报错，加 `--force` 会先备份为 `.bak_YYYYMMDD_HHMMSS` 再覆盖
- `--src` 可显式指定任意训练产出 safetensors

## 当前验证状态

- `train-config` 已在临时导出角色上生成配置并检查字段（路径、触发词、数据集目录、步数）。
- 真实训练与 `promote` 未在公开测试账号上运行；首次使用请先 `--smoke`，并注意先停掉占显存的本地推理服务。
- 训练前建议人工看联系表，确认主人物没有混入他人、角度和景别覆盖合理，再开跑。