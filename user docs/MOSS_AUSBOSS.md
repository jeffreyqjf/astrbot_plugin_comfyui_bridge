# MOSS Image AusBoss

工作台名称为 **MOSS Image AusBoss · 生成与换字**，标准文件名为 `MOSS_Image_AusBoss_AstrBot.json`，QQ 简称为 `moss-ausboss`。

## 新建任务

| 模式 | 用法 |
| --- | --- |
| 文生图 | 输入提示词。可开启「自动扩写」或用「布局框」指定文字、物体、位置和颜色。 |
| 参考图重绘 | 从图集或本地选一张图。可补充想调整的内容。工作流会先生成图像描述，再以参考图的潜空间为起点采样。 |
| 局部换字 | 从图集或本地选图，在原文字上画框，类型设为「文字」并填入要写的内容。工作流会对区域做软边遮罩、局部采样并合成到原图。 |

布局框支持拖画、移动、调整大小和角度。工作台会记住当前工作流的布局和参考图。采样档为 50、8、4 步，可按任务切换。可开启 SeedVR2 放大和参考图对照。任务详情展示实际送入 MOSS 的提示词和对照图。

工作流配置可调整模型、正负提示词链的写作指令、尺寸、批量、参考图裁剪和填充、布局、采样参数、局部合成、放大分块和原版保存选项。支持普通 MOSS LoRA 与 AI Toolkit 自训步数；自训 LoRA 只作用于 MOSS，不进入 SeedVR2。工作流配置里可用「显示旁路参数」查看暂未启用的分支。

## 输出与模型

工作台默认归档到 Real 待评价。选中 NSFW 后使用对应子目录。文件名包含任务 ID。直接运行 ComfyUI 画布时，可以在保存节点自定义目录与名字。关闭自动保存时，工作台任务详情可预览及保存本地。选择 JXL 时原生文件仍按 JXL 保存，工作台使用 PNG 预览和归档副本。原生 JXL 需要 ComfyUI 安装可选的 Pillow JXL 支持。

| 用途 | 默认文件 |
| --- | --- |
| 扩散模型 | `kromoss_bf16.safetensors` |
| 文本编码器 | `qwen3.5_9b_int8_convrot.safetensors` |
| VAE | `flux2-vae.safetensors` |
| 8 步加速 | `8-steps-dmd2-lora.safetensors`，权重 1 |
| 4 步加速 | `MOSS-Image-SFT-4-steps.safetensors`，权重 1 |
| SeedVR2 | `seedvr2_3b_int8_convrot.safetensors` 和 `seedvr2_ema_vae_fp16.safetensors` |

4 步 LoRA 在原作者提供的仓库中名为 `lora.safetensors`。安装到 `models/loras` 后可改名为表中的文件名，或在参数页选择实际文件。SeedVR2 的扩散模型与 VAE 分别放到 `models/diffusion_models` 和 `models/vae`。[4 步 LoRA](https://huggingface.co/akhaliq/MOSS-Image-SFT-4-steps) · [SeedVR2 模型](https://huggingface.co/Comfy-Org/SeedVR2)

需要 ComfyUI 的 MOSS 和 SeedVR2 原生节点、AusBoss Nodes，以及工作台 LoRA 使用的 rgthree。画布在安装包的 `templates/`，独立 API 示例在 `comfyui/workflows/api/`，插件自动加载 `workflows/` 下的可配版本。
