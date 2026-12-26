# AstrBot ComfyUI Bridge 配置说明

适用插件 v7.4.1。表中的工作流节点和参数以随包 API 图为基准。插件面板的全局配置、工作台里的工作流参数、QQ 会话设置是不同层级。在本机保存后以实际值为准。

Krea 2 的分支、模型、蒙版、分辨率与保存设置见 [Krea 2 使用说明](KREA2.md)。

MOSS 的参考图重绘、换字、布局框和加速模型见 [MOSS Image AusBoss 使用说明](MOSS_AUSBOSS.md)。

## AI Toolkit 自训 LoRA

默认扫描 `G:\ai-toolkit\output`。在 AstrBot 插件的「连接与权限」中可以修改训练输出目录，清空可关闭扫描。Krea 2（含 Moody）和 MOSS Image 根据权重记录的基础模型信息筛选项目。插件优先使用权重记录的真实训练步数，例如没有步数后缀的最终保存文件也可以显示为 6000 步。

1. 将 [AI Toolkit 模型路径配置](../comfyui/ai_toolkit_model_paths.yaml) 的三行追加到 `G:\ComfyUI\extra_model_paths.yaml`，然后重启 ComfyUI。也可在启动参数中追加 `--extra-model-paths-config "<绝对路径>/ai_toolkit_model_paths.yaml"`。若训练输出目录不同，同步修改 YAML 中的目录。注册后，ComfyUI 直接读取训练权重。
2. 在「管理 → LoRA 配置」选择 `krea2` 或 `MOSS`，点击自训项目，统一设置分类、默认权重、附带提示词、预览图和推荐版本。测试通过的步数可设为「推荐」，未设置时新加入的 LoRA 默认选可用的最高步数。
3. 在「新建任务 → LoRA」添加项目，选择本次训练步数。单次切换不会改变项目设置。任务草稿保留所选步数。带「未注册」标记的版本需先完成第 1 步。
4. 要长期固定某个步数，在对应工作流配置的 LoRA 列表展开「选择自训版本」，选项目和步数，点击「应用」，再保存配置。固定到工作流的版本按文件名保存。
5. 在「LoRA 配置」点开项目的「训练步数」，勾选要停用的版本，点击「移入垃圾堆」，再保存设置。垃圾堆只记录可选状态。模型文件和已保存的工作流配置可继续使用。恢复时勾选垃圾堆里的步数，点击「恢复选中」并保存。推荐版本在垃圾堆中时，新建任务默认用可用的最高步数。
6. 对比同一模型的不同训练步数时，在「新建任务 → LoRA」添加训练项目，将用法切换到「步数遍历」，选项目并勾选至少两个步数。同一批次的步数共用种子和提示词，其他已添加的 LoRA 固定叠加。任务数为步数数量 × 生成批次。

MOSS Image 文生图使用 `moss_image_base_bf16.safetensors`、`qwen3.5_9b_int8_convrot.safetensors`、`flux2-vae.safetensors` 和 rgthree 的 Power LoRA Loader。可以在工作流配置中调整模型、分辨率和采样参数。

## 动作迁移和视频转深度

在「新建任务 → 简易添加」选择工作流。视频可从「生成视频」「接续项目」选取，或上传 MP4、MOV、WebM、MKV、GIF。参考图可从图片图集选择，或上传 PNG、JPEG、WebP、GIF。点击已选素材可预览。

| 工作流 | 素材与处理方式 | 工作流参数 |
| --- | --- | --- |
| `h3-motion` · MiniMax H3 动作迁移 | RGB 原视频、对齐的深度视频、两张参考图及可选第三张参考图。两条视频应使用同一段素材和对齐的帧序。留空提示词时使用配置里的默认词。 | 一采及二采分辨率、四个阶段各自的种子、模型和 LoRA、采样及潜空间接续、音频与编码。可切换 SageAttention、自选 Attention、低显存、分块 FFN、采样预览及首段预览。 |
| `video-depth` · 视频转深度 | 一条源视频。默认 ReShot，可单次切换到 Video Depth Anything。 | 两种处理方式分别保存读取和输出参数，以及 ReShot 的质量、适配、反相、裁剪、Gamma 或 Video Depth Anything 的模型、批大小、分辨率、精度和色图。打开「显示旁路参数」可预先编辑另一条分支。 |

动作迁移使用随包画布所列的 MiniMax H3 扩散模型、文本编码器、视频和音频 VAE、Turbo LoRA 及 3D Latent 放大模型，依赖 ComfyUI-KJNodes、ComfyUI-Easy-Use、ComfyUI Essentials、ComfyMath 和 VideoHelperSuite。若 SageAttention 补丁无法加载，可在工作流参数里关闭该补丁，或切换工作流的 Attention 后端。深度转换需要 VideoHelperSuite 和所选的 ComfyUI-ReShot 或 ComfyUI-Video-Depth-Anything 及其深度权重。

动作迁移完整成片保留 RGB 原视频的音轨，首段一采和二采可各自预览。默认输出在 `output/videos/minimax_h3_motion_transfer/`。深度视频默认输出到 `output/videos/video_depth/`，结果可直接从视频库选入 H3 动作迁移。

从 v4.x 升级时，继续使用已保存的 JSON。内嵌工作台和独立工作台仍各用原有的登录方式。任务草稿、LoRA 触发词预设和图集设置会按原有账号和工作流读取。

## 1. 插件面板的全局配置

面板按「连接与权限」「默认工作流」「词库与提示词」「手机远程工作台」「任务队列与超时」「媒体回传与归档」「AI 绘图工具」「高级设置」分块。升级后，插件首次启用时会把旧版配置迁入对应区块。表中的配置键是区块内的字段名。

### 连接、权限与默认工作流

| 面板名称 | 配置键 | 默认值 | 含义 |
| --- | --- | --- | --- |
| 启用 ComfyUI 工作台 | `enabled` | 开 | 控制 QQ 指令、AI 工具和工作台提交任务。关闭后仍可登录工作台查看或编辑配置。 |
| ComfyUI 服务地址 | `comfyui_url` | `http://127.0.0.1:8188` | 插件访问 ComfyUI API 的基地址。用 HTTP 或 HTTPS，填写服务地址。账号密码、查询参数和 URL 片段不能写进地址。PixAI 和本地 WD14 反推要求主机名为 `127.0.0.1`、`localhost` 或 `::1`。 |
| 认证令牌 | `api_token` | 空 | 填写后通过 `Authorization: Bearer …` 发给 ComfyUI 或其反向代理。普通本机服务可留空。 |
| 默认工作流名称 | `default_workflow` | `Anima_T2I_AstrBot` | 没有显式指定、且当前用户在当前会话没有有效选择时使用。默认 Anima 无图走 T2I，有附图或引用图走 I2I AIO。名称使用 JSON 文件名主体。源码在配置键完全缺失时会回退到 `SDXL_Turbo_T2I_AstrBot`。 |
| Anima 画布所在的 ComfyUI 目录 | `anima_workspace` | `G:\ComfyUI` | AstrBot 所在机器可访问的 ComfyUI 目录。用于读取 Anima 画布并调用该目录的 Python 导出分支，也用于扫描 Anima LoRA、检查本地反推和增强模型。此路径与上面的 API 地址分别配置。 |
| ComfyUI input 目录 | `comfyui_input_directory` | 留空 | 同机 ComfyUI 默认使用工作目录下的 `input`。若启动时覆盖了输入目录，填写实际绝对路径。工作台用它浏览输入素材、预览图片和定位升级前的控制图。 |
| 旧版归档与视频收藏文件夹路径 | `favorites_directory` | 空 | 留空使用本机 ComfyUI 的 `output/Favorites/`，本机输出目录不可用时使用插件数据目录下的 `outputs/Favorites/`。填写 AstrBot 所在电脑的完整路径可覆盖默认值，重载后生效。 |
| 文生视频默认工作流 | `default_t2v_workflow` | `WAN22_T2V_AstrBot` | `/comfy gen --wf t2v` 没有指定工作流，且当前选择不是文生视频时使用。 |
| 图生视频默认工作流 | `default_i2v_workflow` | `WAN22_I2V_AstrBot` | `/comfy gen --wf i2v` 没有指定工作流，且当前选择不是图生视频时使用。随包工作流需要当前消息或引用消息的图片。 |
| 启用自然语言图片与视频工具 | `enable_llm_tools` | 开 | 允许当前聊天模型调用插件工具，包括生成、工作流查询、反推、任务查询和 Anima 会话设置。聊天模型需支持工具调用。关闭后仍可使用 QQ 指令和工作台。 |
| 仅限 AstrBot 管理员使用 | `admin_only` | 关 | 开启后，QQ 指令和 AI 工具按 AstrBot 的管理员身份检查。面板工作台用 AstrBot 登录，独立工作台用独立口令。 |
| 启用手机远程工作台 | `remote_studio_enabled` | 关 | 打开并设置口令后，重载插件启动独立网页。 |
| 远程工作台监听 IP | `remote_studio_host` | `0.0.0.0` | 监听本机各 IPv4 地址。也可填具体局域网或 VPN 地址以限制入口。 |
| 远程工作台端口 | `remote_studio_port` | `8790` | 取值 1024–65535。手机访问时使用电脑实际 IP 和本端口。 |
| 远程工作台独立口令 | `remote_studio_token` | 空 | 使用 6 位随机数字，或 24–128 位字母、数字、下划线或连字符。5 分钟内输错 5 次后，新的登录需等到最早一次错误满 5 分钟。 |

### 提示词

| 面板名称 | 配置键 | 默认值 | 含义 |
| --- | --- | --- | --- |
| 提示词词库路径 | `prompt_library_directory` | 空 | 留空查找插件同级的 `prompt_library/`。也可指定绝对路径或相对插件代码目录的路径。保存后重载插件。 |
| 指令描述自动整理成英文提示词 | `translate_command_prompt` | 开 | 生成类 QQ 指令会把当次描述整理成英文。已经保存的预设原样拼接，工作台直接提交原文。单次用 `--raw` 跳过整理，整理失败时提示并使用原文。 |
| 提示词整理模型 ID | `prompt_provider_id` | 空 | 填 AstrBot 已配置的提供商 ID。留空时使用当前会话的聊天模型，专用于上述指令整理。 |
| 全局正向提示词前缀 | `positive_prefix` | 空 | 追加到插件提交的图片和视频正向提示词前。工作流自己的前缀与插件补入的 LoRA 触发词还会继续叠加。 |
| 提示词整理超时 | `prompt_timeout` | 30 秒 | 等待整理模型返回的最长时间，范围 2–120 秒。 |

### 请求、队列与回传

整数配置超出表内范围时会被限制到边界，无法转为整数时采用默认值。改了服务地址、令牌、请求超时、并发或文件大小上限后，重载插件以重建连接和运行配置。

| 面板名称 | 配置键 | 默认值 / 范围 | 含义 |
| --- | --- | --- | --- |
| 单次网络请求超时 | `request_timeout` | 20 秒 / 2–120 | 单次访问 ComfyUI API 的时间上限，覆盖提交、上传、轮询或下载等请求。 |
| QQ 图片等待提醒 | `generation_timeout` | 500 秒 / 5–3600 | ComfyUI 接收生图任务后开始计时。到时发 QQ 提醒，后台继续生成及归档。反推另沿用此值作为等待上限。 |
| QQ 视频等待提醒 | `video_generation_timeout` | 1500 秒 / 5–7200 | ComfyUI 接收视频任务后开始计时。到时发 QQ 提醒，后台继续跟踪生成结果。 |
| 本地反推任务的队列等待上限 | `queue_timeout` | 120 秒 / 5–3600 | WD14 或 PixAI 反推等待插件执行位置的时间。已受理的普通生成任务在插件队列中等候空位。 |
| 并发执行任务数 | `max_concurrent` | 1 / 1–4 | 同时持有插件执行位置的任务数。生成与反推共享执行位置。 |
| 最多受理任务数 | `max_pending` | 16 / 1–128 | QQ 和工作台共享的生成队列容量，包含等待和运行中的生成任务。工作台一次提交的生成批次也受此值和剩余位置限制。 |
| 按工作流设置队列上限 | `workflow_queue_limits` | `{}` | 例如 `{"wai": 12, "lightning": 4}`。每个工作流和插件总队列都必须有空位。 |
| AI 按任务 ID 查询时的等待秒数 | `tool_wait_seconds` | 20 秒 / 1–45 | AI 工具带任务 ID 查询时，可在该时限内等待回传。查询最近任务会立即返回当前状态。 |
| 单任务最多回传图片数 | `max_images` | 4 / 1–16 | 每个任务最多下载并回传几张图片。工作流的 `batch_size` 控制实际生成数量。 |
| 单任务最多回传视频数 | `max_videos` | 1 / 1–4 | 每个任务最多下载并回传几个视频。 |
| 单个视频下载大小上限 | `max_video_mb` | 100 MiB / 1–1024 | 每个视频文件的下载上限，按 1024² 字节换算，视频会流式写入缓存。聊天平台可能有自己的上限。 |
| 单张下载图片大小上限 | `max_image_mb` | 20 MiB / 1–100 | 同时限制单张结果图片下载和单张参考图片上传。 |
| 本地回传图片缓存保留小时数 | `output_retention_hours` | 24 小时 / 1–720 | 清理插件在 `outputs/` 中写入的过期回传缓存。视频缓存保留在 `outputs/videos/`，可通过「管理 → 生成视频」删除。 |

### 节点映射

| 面板名称 | 配置键 | 默认值 | 含义 |
| --- | --- | --- | --- |
| 高级：按工作流名指定节点映射 | `node_mappings` | `{}` | JSON 对象，外层是工作流名称，内层指定插件要写入的节点字段。模板工作流已经预设映射或可自动识别。改了复杂文本链、种子源或参考图入口时才需要填写。保存后重载插件。 |

| 映射项 | 含义 |
| --- | --- |
| `positive` | 写入正向提示词的字符串字段。可有多个，例如正向条件分支共用同一提示词。 |
| `negative` | 写入负向提示词的字符串字段。省略本次负向词时保留工作流内容。正负映射须分开。 |
| `seed` | 写入本次统一种子的字段。WAN 两个采样阶段共享同一个种子值。 |
| `image` | 显式选中聊天参考图要替换的 `LoadImage.image`。普通自定义工作流一次选择一个替换入口。 |
| `optional_image` | 在没有普通 `image` 输入时，选取实际连接到输出的可替换参考节点。Anima T2I 用它定位 `21.image` 和 `129.image`，启用两个分支时可共享选中的图。实际是否必填由参考图来源和工作流决定。 |

数组项用 `节点ID.输入字段` 表示，例如 `{"SDXL_Turbo_T2I_AstrBot":{"positive":["29.string"],"negative":["7.text"],"seed":["13.noise_seed"]}}`。字段须出现在当前工作流连接到输出的路径上。普通工作流先自动追踪 CLIP 文本、`seed` / `noise_seed` 和 `LoadImage`。Anima T2I 的自定义映射按键覆盖内置映射，其他工作流的自定义映射以该工作流对应对象为准。

[全局配置定义](../_conf_schema.json) · [任务和队列实现](../bridge/service.py) · [API 请求与大小限制](../bridge/client.py) · [节点识别规则](../bridge/workflows/workflow.py)

## 2. 工作流清单

H3 双采接续与 PH3 图像编辑使用 ComfyUI 已安装的 Toolbox，工作台中的素材项目和片段状态来自该实例。使用步骤见 [H3 双采与 PH3](H3_TOOLBOX.md)。

AstrBot 画布和随包 API 使用相同的默认保存前缀。普通图片默认放在 `output/animes/unevaluate/SFW/`，Krea 2 和 MOSS Image 放在 `output/real/unevaluate/SFW/`，普通视频放在 `output/videos/<工作流>/`。ComfyUI 画布直接运行时由保存节点添加序号，插件提交的图片任务还会在文件名中加入任务 ID，并按本次设置选择归档分类。Advanced Gemma V40 由 #501 保存最终图，启用后置放大时保存放大结果。

下表的 `#数字` 是 ComfyUI API 节点 ID，可在工作台按编号搜索。正向词、参考图和种子等入口由插件在提交时按映射填写。

| 简称 | 工作流文件名主体 | 主要入口与输出 |
| --- | --- | --- |
| `t2i` | `Anima_T2I_AstrBot` | 正向 `504.text`，负向 `507.text`，种子 `50.seed`，可选参考 `21.image` / `129.image`，保存节点 #510。 |
| `i2i` | `Anima_I2I_AIO_AstrBot` | 正向 `1610.String`，负向 `1611.String`，种子 `118.seed`，参考图 `1608.image`，保存节点 #1649。 |
| `wai` | `WAI-Illustrious_T2I_AstrBot` | 正向 `98.text`，负向 `100.text`，主种子 `109.value`，保存节点 #37。 |
| `sdxl` | `SDXL_Turbo_T2I_AstrBot` | 正向 `29.string`，负向 `7.text`，种子 `13.noise_seed`，输出 #27。 |
| `wan-t2v` | `WAN22_T2V_AstrBot` | 正负 `4.text` / `5.text`，种子 `10.noise_seed` / `11.noise_seed`，空视频 latent #7，输出 #14。 |
| `wan-i2v` | `WAN22_I2V_AstrBot` | 正负和种子与普通 T2V 一致，图片入口 `15.image`，输出 #14。 |
| `svi` | `WAN22_SVI_I2V_AstrBot` | 正负 `901.value` / `902.value`，种子 `900.value`，QQ 图片入口 `62.image`，输出 #512。 |
| `lightning` | `WAN22_Lightning_Long_I2V_AstrBot` | 正负 `901.value` / `902.value`，种子 `900.value`，QQ 图片入口 `97.image`，输出 #1039。 |
| `reverse` | `Anima_Reverse_AstrBot` | `/comfy prompt` 调用。图片 `398.image` → PixAI #416 → 标签处理 #443，可加 TIPO #400 与拼接 #444，输出 #445。 |
| — | `templates/Anima_WD14_Caption_AstrBot.json` | `/comfy prompt wd14` 调用。#1 接收参考图，#2 运行 AstrBotLocalTagger，#3 输出文字。 |

在 QQ 用 `/comfy wf` 查看简称和编号，`/comfy wf wai --help` 查看对应工作流的输入、指令参数和示例。`/comfy gen --wf t2v` 和 `--wf i2v` 先尝试当前同类视频工作流，再用插件面板配置的对应默认值。指定 `wan-t2v` 或 `wan-i2v` 可直达随包的普通 WAN 2.2 流程。

插件从 AstrBot 数据目录的 `plugin_data/astrbot_plugin_comfyui_bridge/workflows/` 读取运行用的 API JSON。启动时只补齐缺失的随包文件。ComfyUI 中的画布 JSON 用于编辑，供插件运行时须导出为 API 格式。Anima T2I 优先使用 ZIP 导入的画布，其次读取 ComfyUI 工作流目录中的画布，最后使用随包画布。旧版重绘文件迁移至数据目录的 `workflow_backup/`。


## 3. 工作台的共用选项

| 选项 | 含义 |
| --- | --- |
| 正向提示词前缀 | 单个工作流的前缀，最多 4000 字符。实际拼接顺序为工作流前缀、适用的 LoRA 附带词、全局前缀、本次正向提示词。使用预设时，本次正向内容先由预设加补充组成。 |
| 使用面板里的固定种子 | 开启时，省略单次种子的任务使用工作流映射到的第一项种子。关闭时默认随机。QQ `--seed -1` 强制随机，`--seed 0` 有效。默认上限是 `9223372036854775807`，映射到 `Seed (rgthree)` 的工作流（如 H3 双采接续）上限是 `1125899906842624`。工作台一次提交多批任务时，各任务按对应范围随机取种子。 |
| 负向提示词 | 编辑工作流默认负向。QQ `--negative "…"` 覆盖本次，`--negative ""` 清空本次。工作台队列和 AI 工具的空负向会沿用预设或工作流。 |
| 图片来源（Anima T2I） | `qq` 只用本次附图或引用图。 `auto` 优先 QQ，缺图时读面板指定素材。 `local` 使用面板中的素材。QQ 优先取当前消息的附图，没有才看引用，`--image N` 从 1 开始。I2I AIO 重绘与 WAN I2V 有独立的 QQ 输入路径。 |
| 显示旁路分支的参数 | 在 Anima T2I 编辑器显示可识别的已旁路节点控件，便于预先配置，分支接入后才生效。 |
| 查找参数 | 按标题、字段或节点 ID 过滤本页列表。 |
| 分支与模型 / 检查全部分支 | 逐个尝试导出对应分支，检查节点和模型、素材是否可用。 |
| 工作流配置 | 选择命名配置后立即加载。「保存设置」会同时写入当前参数和所选配置。新建任务切换同一工作流的命名配置时，保留手动勾选和取消的功能，其余开关使用所选配置的默认值。Anima T2I 同时保留画布和旁路参数。配置可重命名，并在「管理 → 导入导出」下载或恢复。 |
| 命令简称 | 每个工作流可设置 1–32 个字符的简称，以英文字母开头。原有内置简称可继续使用。可在 `gen --wf`、`wf use`、`lora --wf` 和 `sweep lora --wf` 中指定。 |
| 保存设置 / 同步 ComfyUI 画布 | 保存更新的是插件数据目录里的 API 图和工作流配置。同步会重新从画布导出，再应用面板保存的分支与字段覆盖。 |

节点字段来自当前 ComfyUI 的 `/object_info` 和已保存的 API 图。下拉选项及数值范围由相应节点提供。已经连线的输入由上游节点控制，面板通常只显示原有的可编辑字面值。画布的便签、对比预览和浏览器专用控件按 ComfyUI 画布使用。

## 4. Anima T2I

随包主采样为 **1024 × 1536、批量 1、30 步、CFG 4、`er_sde`、`simple`、降噪 1.0**。随包模型是 `anima-aesthetic-v1.1.safetensors`、`qwen_3_06b_base.safetensors` 和 `qwen_image_vae.safetensors`。分支以工作台已保存的设置为准。

### 基础与采样参数

| 节点或字段 | 含义 |
| --- | --- |
| #22 `unet_name` / `weight_dtype` | 扩散模型与加载精度。 `default` 使用 ComfyUI 对该模型的默认策略。 |
| #40 `clip_name` / `type` / `device` | 文本编码器权重、加载类型与设备策略。 |
| #48 `vae_name` | 在图像和 latent 之间编码、解码的权重。 |
| #67、#74、#77 的 `value` | 分别是生成宽度、高度和单任务的图像批量。 |
| #50 `seed` / `steps` / `cfg` | 噪声种子、主采样步数、文本引导强度。 |
| #50 `sampler` / `scheduler` / `denoise` | 采样算法、噪声时间表、采样从哪个噪声水平开始。无参考图的默认降噪是 1.0。小于 1 会跳过开头的高噪声阶段，和用参考图重绘的效果不同。 |
| #51 `steps` / `denoise` | 启用二次采样后的额外步数和重绘幅度。 |
| #52 `strength` | Differential Diffusion 强度，用于工作流里接入该模型路径的遮罩细化。 |
| #507 `text`、#504/#507 `multiline_mode` | 默认负向词，以及通配词节点的多行模式。正向 #504 的文字由当次任务写入。 |
| #26 `loras`、#65 `toggle_trigger_words` | 沿用画布时，分别是画布 LoRA 列表和触发词列表。列表行的 `name`、`active`、`strength`、可选 `clipStrength` 表示模型、启用状态和权重强度。 `group_mode`、`default_active`、`allow_strength_adjustment` 控制画布触发词节点的分组、默认选中与强度调整。 |
| #78 `delimiter` 与 #82 `regex_pattern` / `replace` / `case_insensitive` / `multiline` / `dotall` / `count` | 文本拼接的分隔符，以及拼接结果的正则清理。字段依次是匹配式、替换文本、忽略大小写、按行匹配、让点号匹配换行、替换次数（0 表示全部）。 |
| #510 `filename_prefix` | ComfyUI 保存图片的文件名前缀。插件提交图片任务时会按归档规则调整目录部分。 |

### 分支开关

| 分类 | 编号与效果 |
| --- | --- |
| 参考与构图 | **3 图生图参考图**，读图、缩放、VAE 编码后从参考 latent 开始。**119 分区提示词**，给指定遮罩区域单独附加提示词。**120 ControlNet LLLite**，用参考图或预处理结果约束构图，可与文生图一起用。 |
| 局部修复 | **5 修手**、**7 NSFW 修复**、**8 修脸**、**9 修眼**、**123 修脚**，由各自的检测器定位再局部采样。修脚默认旁路，检测模型为 `models/ultralytics/bbox/foot_anime_yolo11m_v3.pt`。**10 细化使用 SAM**，为细化提供 SAM 分割。**12 整图细化**，用整图遮罩细化。**100 遮罩细化**，使用已有遮罩生成修复区域。**118 SAM 3.1 细化**，由 SAM 3.1 分割结果生成局部修复区域。 |
| 采样与放大 | **13 细化前放大**、**14 细化后放大**，分别在局部处理之前或之后放大。**15 二次采样**，对首次结果再采样。**19 Ultimate SD 放大**，放大后分块扩散细化。**99 CFGZeroStar**，切换到该引导补丁。**121 CLIP NegPip**，启用该节点的提示词权重处理。**122 RTX 超分**，使用 NVIDIA RTX VSR。 |
| 色彩与滤镜 | **21 颜色匹配**，把结果的色彩统计向参考图靠拢。**102 Image Levels** 调黑白场与 Gamma，**103 ImageMorphology** 做形态学处理，**104 Edge-Preserving Blur** 保边模糊，**105 ImageQuantize** 减少颜色，**106 Chromatic Aberration** 色差，**107 ImageSharpen** 锐化，**108 Film Grain** 胶片颗粒。**109 VHS TV**、**110 Pixelation**、**111 Digital Glitch**、**112 Night Vision**、**113 Blueprint**、**114 Frosted Glass**、**115 Gameboy** 分别是对应的着色器滤镜。**117 Contrast** 调对比度。 |
| 输出 | **4 保存 ComfyUI 原图**，启用插件用来读取结果的 #510 输出。**16 签名**，合成带遮罩的签名图。**17 去背景**，按去背景模型处理图像。 |

### 分支节点细项

| 节点或字段 | 含义 |
| --- | --- |
| #21、#129 `image` | 分别为重绘、ControlNet 的画布参考素材。若来源为 QQ，则由插件上传图片后填写。 |
| #57、#11/#15/#16、#133 的尺寸参数 | `width` / `height` 设置目标尺寸，`upscale_method` 是插值方式，`keep_proportion` 决定保持比例、裁切或补边，`pad_color` 是补边颜色，`crop_position` 是裁切位置，`divisible_by` 将尺寸对齐到指定倍数，`device` 决定缩放设备。接线的宽高由上游控制。 |
| #0–#2、#12–#14、#10、#6–#9、#3–#5、#17–#20 | 分区素材图、取遮罩的颜色通道、背景遮罩值、各区 `strength`、各区 `wildcard_text` / `populated_text` / `mode`、区域编码及 Attention Couple 合成。 `populated_text` 是展开后的词，`mode` 控制使用通配词或已有文本。 |
| #138 `name`<br>#130 `preprocessor` / `resolution`<br>#131 `strength` / `start_percent` / `end_percent` | LLLite 模型补丁、参考图预处理器及其分辨率、控制强度和生效的采样进度区间。 |
| #28、#31–#34 `model_name` 与 #29 `model_name` / `device_mode` | 局部修复的检测权重，以及 SAM 权重和运行设备。 |
| #53–#56、#46/#47/#63 的细化采样 | `steps`、`denoise` 是每块重采样设置，`cycle` 为重复轮数，`wildcard` 为该区域附加提示词。 `guide_size_for` 决定以检测框还是裁剪区域为引导尺寸，`force_inpaint` 强制执行细化，`inpaint_model` 启用 inpaint 模型用法。 |
| #66、#62、#71、#76 的 `value` | 依次是局部细化引导尺寸、最大尺寸、检测框裁剪倍率和是否使用分块 VAE 编解码。 |
| #53–#56 的检测框和 SAM 参数 | `bbox_threshold` 是检测置信度阈值，`bbox_dilation` 扩大检测框，`drop_size` 丢弃太小的区域。 `sam_detection_hint` 选择 SAM 提示点模式，`sam_dilation` 扩大 SAM 遮罩，`sam_threshold` 过滤 SAM 候选，`sam_bbox_expansion` 扩大传给 SAM 的框。 `sam_mask_hint_threshold`、`sam_mask_hint_use_negative` 控制遮罩提示筛选与负提示。 `refiner_ratio` 分配给已接入 refiner 的采样比例。 |
| 细化遮罩、#43/#45/#61 和 #60 | `feather` 平滑贴回边缘，`noise_mask` 限制加噪范围，`noise_mask_feather` 平滑加噪遮罩边缘。MaskToSEGS 的 `combined` 合并连通区域，`crop_factor` 放大裁剪，`bbox_fill` 填满检测框，`drop_size` 过滤小区域，`contour_fill` 填充轮廓。GrowMask 的 `expand` 扩张或收缩，`tapered_corners` 控制转角形状。 |
| #44 `value`、#30 `ckpt_name`、#42 `text`、#49 `threshold` / `refine_iterations` / `individual_masks` | 整图遮罩值、SAM 3.1 权重、分割目标描述、检测阈值、细化迭代数与是否分别输出各遮罩。 |
| #36–#39、#41 `wildcard` | 各局部修复分支的词，以及共享 Detailer Pipe 的默认词。 |
| #93/#94 放大 | `model_name` 为放大模型。 `rescale_after_model`、`rescale_method`、`rescale`、`percent`、`width`、`height`、`longer_side` 控制模型输出后的缩放方式和尺寸，`crop` 控制裁切。 `image_output`、`link_id`、`save_prefix` 是节点的输出模式、发送关联 ID 和保存前缀。 |
| #90/#91、#100/#118 | 放大模型与 Ultimate SD 采样设置。分块、遮罩与接缝字段见下文 AIO 的 Ultimate SD 条目。两个 `expression` 根据图像尺寸计算并限制瓦片宽高。 |
| #115、#116、#127、#135、#125/#126/#128、#121 | 签名素材、签名宽度的除数、横纵位置、计算位置的表达式和是否缩放合成源图。 |
| #124 去背景 | `rem_mode` 选算法，`image_output` 和 `save_prefix` 控制输出模式和前缀，`torchscript_jit` 选择节点的编译模式，`add_background` 设置附加背景，`refine_foreground` 细化前景边缘。 |
| #123 颜色匹配 | `method` 选算法，`strength` 设混合强度，`multithread` 启用并行处理。 |
| #96、#97、#98、#101 的滤镜子图 | 色阶的 `choice` 为 RGB 或单通道，五个 `value` 依次为输入黑点、输入白点、Gamma、输出黑点、输出白点。保边模糊三项数值依次为半径、边缘阈值、步长。胶片颗粒四项数值依次为强度、尺寸、彩色量、暗部偏重，`choice` 为噪声模式。色差的 `choice` 和 `value` 分别是模式和量。 |
| #99、#109、#110、#95 | 形态学 `operation` / `kernel_size` 控制算法与核大小。量化 `colors` / `dither` 控制色数与抖动。锐化 `sharpen_radius` / `sigma` / `alpha` 控制锐化范围与强度。对比度 `factor` 是对比度倍率。 |
| #102/#103/#112–#114/#119/#120 与 #122 | GLSL 滤镜的 `fragment_shader` 是效果代码，`size_mode` 选输出尺寸策略。RTX 超分的 `resize_type`、`resize_type.scale`、`quality`、`strength`、`image_encoding` 分别选择缩放方式、倍率、画质档、效果强度和输入编码处理。 |

### Anima Role Ref KV

在「新建任务」选择 **Anima T2I**，勾选「Anima Role Ref KV」，然后分别启用角色参考和姿态参考。可从图集选图或上传本地图片，只提交已启用且选有图片的参考项。两项均未提供图片时沿用原采样链路。参考强度对当前任务生效，两个参考共用该强度。

在 Anima T2I 的工作流配置中设置模型、注入方式、参考图像素上限、Sigma 映射和默认强度。姿态参考需要支持姿态输入的适配器，默认使用本机 LoRA 目录中的 `anima-role-ref-kv-v3.1.safetensors`。已有配置可继续应用，新增参数使用分支默认值。

### LoRA 编号、单次参数与会话设置

- 在工作台「LoRA 配置」按模型目录管理编号、分类、默认权重和附带提示词。Anima 和 WAI 各自按人物 C、风格 S、其他 O 编号。将兼容的 `.safetensors` 放在模型目录下的 `characters/`、`styles/`、`other/` 可自动分组，也可在编号页为单个文件调整分类。
- `/comfy gen --wf t2i 描述 --lora 2:0.8,5:0.6` 用英文逗号分隔，本次使用该组合。 `/comfy lora anima use 2:0.8 5:0.6` 用空格分隔，预约下一次适用的 T2I。编号可换成目录 ID，省略强度时使用「LoRA 配置」的默认权重，初始值为 1。 `--lora off` 单次关闭，`/comfy lora anima off` 预约关闭，`/comfy lora anima clear` 清除待用选择。
- Anima T2I 的 LoRA 优先级为本次指定、待用预约、会话设置、画布。待用项在实际采用它的任务受理后消耗。
- 分支和降噪按本次覆盖、会话覆盖、面板值解析。 `--hands`、`--face`、`--eyes`、`--feet`、`--nsfw-repair` 可用 `on` 或 `off` 切换本次的修手、修脸、修眼、修脚、NSFW 修复。NSFW 修复指令仅管理员私聊可用。 `/comfy set` 查看生效来源，`/comfy set show all` 展开分支，`/comfy set 修脚=on` 为当前用户在当前会话开启修脚。 `/comfy set 修脚=default` 恢复该分支的面板值，`/comfy set reset` 恢复整套面板设置并清除待用 LoRA。
- T2I 会话如果仍保存旧的 `denoise=0.7`，空 latent 文生图会按 0.7 起步，可能导致画面整体偏暗。可用 `--denoise 1` 单次验证，再按上条清除会话覆盖。

[T2I API 图](../workflows/Anima_T2I_AstrBot.json) · [T2I 画布与旁路分支](../templates/Anima_T2I_AstrBot.json) · [分支和 LoRA 实现](../bridge/workflows/anima_settings.py)

## 5. Anima I2I AIO

随包主采样为 **21 步、CFG 4.4、`euler`、`simple`、重绘降噪 0.55**。三组权重和 T2I 随包值相同。带图重绘用参考图编码后的 latent，工作台无图生成时用空 latent 并强制降噪为 1.0。QQ `/comfy gen --wf i2i 描述 --denoise 0.55` 可临时指定重绘幅度。

| 工作台选项 | 随包默认值 | 含义 |
| --- | --- | --- |
| 扩散模型加载器 `aio.loader` | 原生 | 原生用 #1758 `unet_name`、`weight_dtype`。Booster 用 #1077 `model_name`，可配置 `sage_attention` 和 `torch_compile`。 |
| QQ 图片重绘方式 `aio.latent` | 整图重绘 | 整图重绘走 #1426。遮罩重绘用 #1424 的图和遮罩编码，`grow_mask_by` 默认扩张 22 像素。遮罩来自 #1608 读图输出。 |
| 文生图尺寸模式 `aio.size` | 手动宽高 | 只用于无图。手动尺寸由 #1427 的 `width`、`height`、`batch_size` 决定，默认为 1024 × 1024、批量 1。比例模式用 #1425 的 `aspect_ratio`、`megapixels`、`multiple` 算宽高，默认 9:16、1 MP、对齐到 8，批量取 #1428。 |
| WD14 标签置信度 `aio.threshold` | 0.35 | `/comfy prompt wd14` 的标签过滤阈值，范围 0–1，越高通常保留的标签越少。 |
| LLLite 控制 `aio.control` | 关闭 | 参考图 LLLite 直接用原图，深度 LLLite 用 #1370 生成深度图，Inpaint LLLite 要配合遮罩重绘。只在有图时接入。深度模式需要本地 Depth Anything V2 权重。 |
| LoRA 槽 `aio.1846` / `1850` / `1849` / `1847` / `1848` | 全关 | 分别为人物、画风质量、动漫、写实、杂项槽，按该顺序串联。槽名用于组织，可选择匹配的 LoRA 文件。每槽有 `lora_name`、`strength_model`、`strength_clip`，模型与文本编码器强度分别生效，随包预填 0.8 和 0.8。 |
| TeaCache `aio.teacache` | 关 | 接入 #1076，在采样期间按差异阈值复用部分模型计算。 |
| SageAttention `aio.sage` | 关 | 接入 #1687，可配置注意力实现和 `allow_compile`。 |
| 画师混合 `aio.artists` | 关 | 接入 #1690 画师串与 #1691 Adapter Mixer。高级参数来自 #1689。 |
| 放大方式 `aio.upscale` | 关闭 | 选 Ultimate SD Upscale、RTX VSR 或 VOSR2，分别接入对应输出分支。RTX VSR 依赖支持的 NVIDIA 环境，VOSR2 需要安装对应本地模型包。 |
| 生成后清理显存 `aio.cleanup` | 关 | 让结果经过 #1011。 `offload_model` 控制卸载模型，`offload_cache` 控制清理缓存。 |

| 节点或字段 | 含义 |
| --- | --- |
| #1073、#1074、#1611 | 分别是文本编码器、VAE 和默认负向词。字段含义与 T2I 对应。 |
| #1038/#1039 `lllite_name` / `strength` / `start_percent` / `end_percent` / `preserve_wrapper` | LLLite 权重、控制强度、生效采样区间和是否保留已有的模型包装。深度预处理器由流程固定为 Depth Anything V2，#1370 可改 `resolution`。 |
| #118 `seed` / `steps` / `cfg` / `sampler_name` / `scheduler` / `denoise` | 主采样种子、步数、引导、算法、时间表与降噪。 `denoise` 在有图时取面板或当次覆盖值。 |
| #1076 TeaCache | `threshold` 控制复用判断，`teacache_version` 选实现，`adaptive_mode` 启用分阶段调整。 `early_steps_factor`、`late_steps_factor` 是早期和后期调整因子，`start_percent`、`end_percent` 是生效区间，`cache_device` 选缓存位置。 |
| #1690 `artist_chain` 与 #1691 `enabled` / `strength` / `normalize_weights` / `alignment_mode` | 画师链文本、Mixer 自身启用、整体强度、权重归一化、对齐模式。 `apply_to_uncond`、`uncond_strength` 对应无条件分支的开关和强度，实际支持取决于本机 Mixer 节点版本。 |
| #1689 的 Anchor-Q 设置 | `artist_anchor_q` 开启跨种子风格稳定。 `anchor_seed_list` 是逗号分隔的固定锚点种子，留空时使用 `anchor_seeds_count` 个随机锚点。 `anchor_user_blend` 控制锚点与任务噪声的混合，`anchor_deep_layer_threshold` 是切换到任务噪声的层阈值，`stabilizer_end_percent` 决定停止位置。 |
| #1689 的缓存和通用画师选项 | `anchor_refresh_mode` 选择一次快照或预热缓存，`anchor_cache_points` 是预热保留的关键帧数，`anchor_keyframe_mode` 选取帧策略。 `start_block`、`end_block`、`layer_filter` 控制层范围，`start_percent`、`end_percent` 控制步区间，`normalize_weights` 为归一化。 `artist_ema_alpha` 是跨步平滑，`lowrank_k` 是低秩阶数，`artist_static_capture`、`static_capture_k` 控制前几步捕获后冻结。层范围、EMA、低秩和静态捕获是该节点给 Cross-Attn 路径的通用字段，随包的 Adapter Mixer 路径主要使用 Anchor-Q 系列。 |
| #279 与 #1665 Ultimate SD Upscale | `model_name` 选放大权重，`upscale_by` 选放大倍数。 `steps`、`cfg`、`sampler_name`、`scheduler`、`denoise` 控制分块重采样。 `mode_type` 选瓦片处理顺序，`tile_width`、`tile_height` 是瓦片尺寸，`tile_padding` 增加周边上下文，`mask_blur` 平滑贴回边缘，`force_uniform_tiles` 使用统一瓦片尺寸。 |
| #1665 的接缝与解码 | `seam_fix_mode`、`seam_fix_denoise`、`seam_fix_width`、`seam_fix_mask_blur`、`seam_fix_padding` 分别控制接缝算法、重绘幅度、修复带宽度、遮罩模糊和周边上下文。 `tiled_decode` 用分块 VAE 解码，`batch_size` 是此节点的批量参数。 |
| #1818 RTX VSR | `resize_type` 选缩放方式，`resize_type.scale` 是倍率，`quality` 为质量档。随包为 2 倍、ULTRA。 |
| #1825/#1824 VOSR2 | `model` 是 `models/vosr2/` 下的模型包，`dtype` 是精度。 `upscale` 是倍率，`color_alignment` 是颜色校正方式，`tile_size` / `tile_overlap` 是模型的瓦片尺寸和重叠，`vae_tile_size` / `vae_tile_overlap` 是 VAE 分块设置。 |
| #1649 `filename_prefix` | 输出文件名前缀，目录部分由归档规则决定。 |

I2I AIO 的增强和多 LoRA 槽由工作台配置。QQ 单次重绘支持覆盖 `denoise`。放大节点 #1665 与 #1824 的种子在 AIO 面板中隐藏，主种子由 #118 的映射处理。

[AIO API 图](../workflows/Anima_I2I_AIO_AstrBot.json) · [分支接线](../bridge/workflows/anima_aio.py) · [面板字段与模型检查](../bridge/studio/studio_settings.py)

## 6. PixAI 反推、TIPO 扩写和 WD14

`/comfy prompt [图片序号]` 使用反推流，`/comfy prompt wd14 [图片序号]` 使用独立的本机 WD14 模板，省略序号时取第一张。反推不需要填写生成提示词。TIPO 随包默认关闭，可在工作台启用。

| 节点或选项 | 随包默认值 | 含义 |
| --- | --- | --- |
| #416 `model` / `device` / `config_override` | PixAI v1.0 / auto / auto | 反推模型、设备和模型配置。PixAI v1.0 本机需有 `models/pixai_tagger/pixai-tagger-v1.0/` 下的 `model.safetensors` 和 `config.json`。 |
| #416 `threshold_mode` | custom | `custom` 使用六类自定义阈值，`optimal_calibrated` 使用模型自带的逐标签阈值。 |
| #416 `general_threshold` / `character_threshold` / `copyright_threshold` | 0.17 / 0.27 / 0.24 | 通用内容、角色、作品标签的置信度门槛，范围 0–1。 |
| #416 `style_threshold` / `meta_threshold` / `rating_threshold` | 0.15 / 0.17 / 0.41 | 画风、元标签、分级标签的置信度门槛，范围 0–1。 |
| #416 `include_style` / `include_meta` / `include_rating` | 开 / 关 / 关 | 是否把三类标签加入文本结果。 |
| #416 `sort_by_confidence` / `character_first` / `replace_underscore` / `exclude_tags` | 开 / 关 / 开 / 空 | 是否按置信度排序、优先列角色和作品、把下划线转为空格，以及从结果排除的标签。 |
| 启用 TIPO 扩写 `expand_caption` | 关 | 开启后从 #444 输出扩写结果，关闭时输出处理后的 PixAI 标签。工作台只列出能在本机定位的 TIPO 模型文件，放在 `models/kgen/`。 |
| #400 `tipo_model` / `device` / `seed` | TIPO v2.1 1B f16 / cuda / 1367 | 扩写权重、运行设备和图里保存的种子。实际是否随机由固定种子开关决定。 |
| #400 `width` / `height` / `format` / `nl_prompt` / `ban_tags` | 1024 × 1024 / `<\|extended\|>` / 空 / 空 | 给 TIPO 的目标尺寸信息、输出模板、扩写参考描述和禁止生成的标签。尺寸用于扩写条件。 |
| #400 `tag_length` / `nl_length` | long / long | 目标标签量和自然语言描述长度档。 |
| #400 `temperature` / `top_p` / `min_p` / `top_k` | 0.5 / 0.95 / 0.05 / 80 | 分别控制抽样随机度、累计概率截断、相对最低概率筛选和最多保留的候选数。 |
| #444 `delimiter` | 换行 | 拼接标签与扩写内容的分隔符。 |
| WD14 #2 `threshold` | 0.35 | 从 I2I AIO 的 WD14 标签置信度读取。依赖 AstrBotLocalTagger 和本机 WD14 权重及标签表。 |

[PixAI / TIPO API 图](../workflows/Anima_Reverse_AstrBot.json) · [WD14 模板](../templates/Anima_WD14_Caption_AstrBot.json)

## 7. WAI-Illustrious T2I

使用 `WAI-Nsfw-Illustrious-17.safetensors`，默认沿用 checkpoint 内的 VAE。基础画布 **832 × 1216、批量 1**，主采样 **30 步、CFG 10、Euler ancestral / normal**。随包启用模型放大、放大后重采样、重采样 ControlNet 和修眼。修脸、外部 VAE 和 Detail Daemon 默认关闭。

| 节点或选项 | 含义 |
| --- | --- |
| #88 `ckpt_name`、#91 `vae_name`、#126 `sampling` / `zsnr` | 选择 checkpoint、可选外部 VAE（随包 `taesdxl`）和扩散采样参数。 |
| #107 `width` / `height` / `batch_size` | 基础宽高和批量。 |
| #245/#244/#247 的采样字段 | 主采样三段默认从 0→10、10→20、20→末步。步数、切换点、CFG、采样器和调度器可以编辑。 |
| #218/#219、#98/#100 | 正负提示词的 smZ 编码模式，以及写入文字的节点。 |
| #120/#24 | 放大模型 `RealESRGAN_x4plus.pth` 与目标尺寸 **1248 × 1824**。 |
| #128/#129/#146 | ControlNet 权重 `diffusion_pytorch_model.safetensors`、Union 类型（默认 `canny/lineart/anime_lineart/mlsd`）和强度（默认 0.3）。需开启「放大后重采样」及「重采样 ControlNet」。 |
| #228/#229/#238/#231 | 重采样算法、步数和降噪（默认 8、0.5）、两组 CFG 和可选 Detail Daemon。 |
| #213/#211、#125/#174 | 脸和眼检测器及各自的修复采样设置。随包检测权重为 `bbox/face_yolov9c.pt` 和 `bbox/Eyeful_v2-Paired.pt`。 |

`/comfy gen --wf wai 描述 --face on --eyes off --controlnet-type depth` 可覆盖当次设置。ControlNet 类型选项以本机节点为准，`canny` 等组内简称也可用。WAI LoRA 从 `models/loras/illustrious/` 管理，可在工作台「LoRA 配置」管理。没有指定或预约 LoRA 时，WAI 直接使用基模。QQ `/comfy lora wai` 查独立编号，`--lora 2:0.8,5:0.6` 覆盖本次。

WAI 默认线稿型 Union ControlNet 的输入先做 Canny 边缘检测。选中本机 `pixel-Illustrious` LoRA 时使用像素画路径，直接保留主采样结果，支持与人物 LoRA 叠加。QQ 显式开启修复或 ControlNet 时按本次指令处理。

[WAI API 图](../workflows/WAI-Illustrious_T2I_AstrBot.json) · [分支与参数应用](../bridge/workflows/illustrious.py)

## 8. WAN 2.2 文生视频与图生视频

在「管理 → 新建任务 → 简易添加」选择视频工作流，填入「视频时长（秒）」即可为本次任务指定目标播放时长。留空沿用工作流默认值。WAN 按当前帧率换算并对齐到 `4n+1` 帧。SVI 和 Lightning 沿用已选段数与顺序，并将目标时长换算为每段帧数；SVI 的重叠帧和启用的插帧会计入换算。

两条随包工作流都使用 **512 × 288、49 帧、16 FPS、批量 1、总步数 20**。T2V 从空视频 latent 开始，I2V 从 QQ 参考图初始化。两条图都使用对应任务类型的 WAN 2.2 A14B 高、低噪声模型，加文本编码器 `umt5_xxl_fp8_e4m3fn_scaled.safetensors` 和 VAE `wan_2.1_vae.safetensors`。

| 节点或字段 | 含义 |
| --- | --- |
| #1 / #2 `unet_name`、`weight_dtype` | 高噪声和低噪声阶段的权重及加载精度。 |
| #3 `clip_name` / `type` / `device` 与 #6 `vae_name` | 文本编码器及加载配置，和视频 VAE。编码器类型随包为 `wan`。 |
| #5 `text` | 默认负向视频提示词。 |
| #7 `width` / `height` / `length` / `batch_size` | 视频尺寸、总帧数、同时生成的 latent 批量。大致片长可用帧数除以 FPS 估算。 |
| #8/#9 `shift` | 两阶段各自的采样时间偏移，随包都为 5。 |
| #10/#11 `noise_seed` / `steps` / `cfg` / `sampler_name` / `scheduler` | 两段共享本次种子，总步数默认 20。各段的 CFG、算法和调度器随包为 3.5、`euler`、`simple`。 |
| #10/#11 `start_at_step` / `end_at_step` | 高噪声默认 0→10，低噪声默认 10→20。面板编辑时，原本相等的总步数和衔接点会联动。低噪声阶段原本跑到总步数末尾时，修改总步数会同步其末步。 |
| #10/#11 `add_noise` / `return_with_leftover_noise` | 高噪声阶段默认加噪并传出剩余噪声，低噪声阶段接着降噪，默认不再加噪且输出最终去噪结果。 |
| #12 `tile_size` / `overlap` / `temporal_size` / `temporal_overlap` | 视频 VAE 解码的空间分块、空间重叠、时间分块和时间重叠，默认 256 / 64 / 16 / 4。 |
| #13 `fps` / `bit_depth` / `color_space` / `chroma_subsampling` / `codec` | 拼成视频时的帧率、位深、色彩空间、色度采样和节点的编码选项。随包为 16 / 8 / sRGB / 4:2:0 / none。 |
| #14 `filename_prefix` / `format` / `format.codec` / `format.codec.encoding` / `codec` | 文件名前缀、容器、编码器、编码方式和兼容字段。随包使用 MP4 / H.264，编码方式为自动。具体面板可选项由本机 SaveVideo 节点提供。 |
| #15 `image`（I2V） | QQ 图片入口，由插件替换成上传后的文件。 |

[WAN T2V API 图](../workflows/WAN22_T2V_AstrBot.json) · [WAN I2V API 图](../workflows/WAN22_I2V_AstrBot.json)

### WAN 2.2 SVI 分段图生视频

工作台中的「WAN 2.2 SVI · 分段图生视频」使用 `WAN22_SVI_I2V_AstrBot`。默认启用首段、三阶段采样、GGUF、81 帧、16 FPS。首段从 QQ 参考图开始，续写段继承上一段动作并混合重叠帧。段数包含首段，最多 12 段。每段可附加正向和负向提示词，帧数使用 4n+1。

「默认段号顺序」可填如 `3,1,7`，留空时使用前 N 段。每段的「附加 LoRA」可保存多项，并选择高噪声、低噪声或两者。QQ 的 `--lora "3=high:文件名:0.8"` 按段覆盖这些附加项。可重复指定多段，同段用逗号叠加。`--lora "3=off"` 清空本次该段，`--lora off` 清空本次所有附加项。全局 SVI 和 Lightning LoRA 在工作台的模型区配置。

面板可选 GGUF 或 FP8 高低噪声模型，并设置 UMT5、VAE、SVI 和 Lightning LoRA 的文件及强度。三阶段随包为总 7 步，在第 1 和 4 步切换（#193–#195）。两阶段为总 6 步，第 3 步切换（#564/#566）。默认 CFG 4（#314）。切换步必须递增并小于总步数。参考图按原比例调整到目标尺寸范围。输出使用 H.264 MP4。

放大和插帧默认关闭。插帧使用本机 Fill Nodes 的 RIFE，需预先在 `custom_nodes/comfyui_fill-nodes/nodes/cache/rife_models/` 放入选定的 `rife47.pth` 或 `rife49.pth`。启用后按插帧倍数同步提高输出帧率。模型放大默认选择本机的 `RealESRGAN_x4plus_anime_6B.pth`。

[SVI 插件 API 配置](../workflows/WAN22_SVI_I2V_AstrBot.json)

### WAN 2.2 Lightning 长视频

工作流 `WAN22_Lightning_Long_I2V_AstrBot` 通过 #97 接收 QQ 图片，首段使用 PainterI2VAdvanced，续写使用 PainterLongVideo。默认用上一段的末帧和原参考图继续生成。支持 1–4 段与自定义段号顺序，每段可设置帧数、附加提示词及高低噪声 LoRA。

默认 GGUF Lightning V2、两阶段共 4 步、81 帧、16 FPS。选择 FP8 时会加载高、低噪声 Lightning LoRA。参考图尺寸、采样切换点、色彩保护、参考帧索引和 MP4 画质可在工作台保存。放大、插帧默认关闭，RIFE 插帧使用与 SVI 相同的本地权重目录。QQ 逐段 LoRA 用法与 SVI 相同，使用 high、low 或 both。先用 `/comfy lora video` 查看本机文件。

输出前用解码后的首帧做逐帧亮度和色彩校正，并对后续帧做自适应细节增强，再放大、插帧或编码。工作台「视频输出」中的「首帧亮度校正」默认 0.8，「后续帧细节增强」默认 0.32，两项可独立设为 0 关闭。

[Lightning 插件 API 配置](../workflows/WAN22_Lightning_Long_I2V_AstrBot.json)

## 9. SDXL Turbo

| 节点或字段 | 随包默认值 | 含义 |
| --- | --- | --- |
| #20 `ckpt_name` | `sd_xl_turbo_1.0_fp16.safetensors` | 加载包含扩散模型、CLIP 与 VAE 的 checkpoint。 |
| #5 `width` / `height` / `batch_size` | 512 × 512 / 1 | 空 latent 的尺寸和批量。 |
| #7 `text` | 工作流内置文本 | 默认负向提示词。正向由插件写入 #29。 |
| #13 `add_noise` / `noise_seed` / `cfg` | 开 / 0 / 1 | 是否加噪、种子和提示词引导。默认随机模式下插件会替换图里的种子。 |
| #14 `sampler_name` | `euler_ancestral` | 采样算法。 |
| #22 `steps` / `denoise` | 1 / 1.0 | SDTurbo 调度器的步数和降噪。 |
| #27 `filename_prefix` | 工作流内置前缀 | 保存的文件名前缀，目录按归档规则处理。 |

[SDXL Turbo API 图](../workflows/SDXL_Turbo_T2I_AstrBot.json)

## 10. 工作台管理

在图集的「排序」选「自定义排序」后，可用鼠标拖动图片调整位置，拖到上一页或下一页按钮可跨页。顺序及选中的排序方式按图集保存，同一 AstrBot 实例的所有设备共用。升级时每个图集会沿用旧版最近保存的有效自定义顺序。新加入的图片排在已有自定义顺序之后。切回最早优先或最新优先仍会保留自定义顺序。

图片图集、控制图集和选图窗口用灰白棋盘格显示图片中的透明区域。缩略图、详情和放大预览均适用，下载原图时保留图片原有的透明像素。

「拼图」支持从图集和本地混合选图，可调整排序、横向／纵向／宫格、尺寸、间距和背景，导出 PNG 或 JPG。保存时选择 SFW 或 NSFW。从已有 NSFW 图集中选入图片时，保存分级会切到 NSFW。成图保存到「视频资源图集 → 人物四视图」，受单张图片大小上限限制。最长边和总像素分别限制为 16384 像素和 4000 万像素，超出时按比例缩小。

| 页面与选项 | 含义 |
| --- | --- |
| 图片归档 → 默认文件夹 | 无匹配标签时使用。随包默认 `SFW`。 |
| 图片归档 → 标签、目标文件夹 | 默认保存到 SFW。自定义标签可指定 SFW 下的单层目录，标签匹配不区分大小写，可写 `[标签]`。旧的 NSFW 标签规则会忽略，NSFW 分类由新建图片任务的「存入 NSFW 图集」开关决定。 |
| 待评价图片与收藏图集 | 原图直接写入 `output/unevaluate/{SFW 或 NSFW}/`，后续按状态移到 `favourite/`、`pass/`、`hd/` 或 `repair/` 下的对应分类。文件名格式为 `工作流英文名__完整任务ID_图序号.扩展名`。远程 ComfyUI 的插件归档使用 `outputs/`。索引位于插件数据目录 `image_reviews/`，缩略图位于输出根下的 `.astrbot-thumbnails/`。 |
| 待修复图集 | 从图片卡片的「移动…」或批量移动选择「待修复」。可在「图集列表 → 待修复图集」查看，也可在新建任务中从该图集选参考图。分级和生成记录随原图一起保留。 |
| 图片生成元数据 | 新生成的 PNG、JPEG 和 WebP 原图自动写入正负提示词、种子、采样器、步数、调度器、CFG、降噪、模型和 LoRA。Civitai 可读取主采样参数，本机能唯一匹配到的 checkpoint 和 LoRA 文件附带哈希。插件详情另保留多段采样、LoRA 模型与 CLIP 强度、工作流和配置、提示词预设及可选功能等。 |
| 补写旧图元数据 | 任一图片图集的工具栏打开「维护 → 补写旧图元数据」，确认后后台扫描全部图片图集（含待评价）。从已有任务记录或图片内的 AstrBot 生成记录补写 PNG、JPEG 和 WebP。保留原有压缩图像数据及 Civitai 参数。已写入的文件直接略过，界面显示写入、已有、跳过和失败数。 |
| 检查图片存储 | 图片图集的「维护 → 检查图片存储」先显示预计可释放容量。归并使用同盘硬链接并保留旧文件名，旧 Detailer 快照会改为引用校验通过的共享素材。清理前会重新核对图集、草稿、执行与继承记录、ComfyUI 工作流和队列，以及最近 24 小时的素材使用记录。 |
| 从图片恢复图集详情 | 把带元数据的原图放回任一图集的 SFW 或 NSFW 目录并刷新，图集会从文件恢复生成时间、提示词、采样与模型等详情，并可按工作流、预设及 LoRA 筛选。原图还会保存已继承各轮的提示词、种子、采样、模型、LoRA 和可公开的节点参数。完整复现仍使用 AstrBot 保存的任务执行记录和参考素材。 |
| 网页同时显示的待评价任务数 | `review_task_limit` 默认 5，范围 1–50。一个任务的图片全部评价后，下一项补位。 |

升级到 v4.2.0 后，插件首次初始化时会就地平铺旧任务 ID 目录中的归档照片，保留 SFW／NSFW、评价状态、任务 ID、生成记录和细化关联。有索引的旧图按新规则重命名。无索引的旧图以 `legacy_` 开头，平铺后作为手动图片显示。遇到同名内容冲突、源文件内容与索引不一致或文件被占用时保留旧文件，之后初始化可重试。旧任务目录若还有其他文件会保留。
| 批量管理图片 | 在待评价、收藏、Pass、高清、视频资源或控制图集点击「批量选择」。可逐张勾选或全选本页，翻页保留选择，每次最多 100 张。选择一个目标批量移动，或确认批量删除。完成后保留当前页和滚动位置，失败的图片可单独重试。 |
| 图集筛选 | 图集可按提示词预设、工作流和 LoRA 组合筛选，包含未使用或无记录的选项。各选项使用独立圆角标签，选中为紫色；预设不显示所属用户，同名项附短编号，历史同名项标记「历史」。生成记录仍使用完整预设 ID，旧任务若只有历史名称，则按历史名称显示。主图集与选图弹窗一致。 |
| 视频资源图集 | 在缩略卡或原图预览点「移入视频资源」，选择人物、环境或其他。原图移到对应的 `video_resources/` 子目录并保留 SFW／NSFW 分类。可从同名图集查看，也可在选图弹窗中使用。 |
| 绘图人格 → 绘图提示词 | 通过本轮临时用户内容传给聊天模型，用于指导工具调用、参数、回执和反推，不覆盖系统提示词或写入长期历史。最多 16000 字符。保存后下次 AI 请求读取新版。「载入默认提示词」先填入编辑器，再保存生效。 |
| LoRA 配置 → 拖动、上移、下移、刷新 | Anima 与 Illustrious 分开调整 QQ 编号并即时保存。新模型在各自已保存的顺序后追加。视频逐段 LoRA 在 SVI 或 Lightning 工作流中选文件。 |
| LoRA 配置 → 触发词预设 | 点击 LoRA 名称可新增具名预设。编辑后选中想设为默认的预设，再点「保存设置」。新建任务添加该 LoRA 后，可临时选择其他预设。基础触发词来自当前自定义词、内置角色映射或模型的 `modelspec.trigger_phrase`。「恢复默认」使用模型自带触发词并保留已保存的具名预设。沿用 T2I 画布时，画布触发词节点按自身设置处理。 |
| 管理 → 导入导出 → LoRA 附带词 | 对应关系按整个模型文件的 SHA-256 保存。导入时同哈希以导入词为准，本机缺少模型的记录会保留。导出内容是自定义词与停用项。可识别的旧名称映射会在读取目录时迁移。 |
| 提示词预设 → 用户、平台实例 ID、用户 ID | 按平台实例和用户隔离预设。QQ 私聊 `/comfy prompt preset` 可取得账号标识。旧版共享预设在后台作为独立库管理。 |
| 提示词预设 → 名称、正向、负向、顺序 | 名称 1–64 字符且同库内唯一。正向必填，负向可空，每项至多 8000 字符。顺序决定 QQ 中的编号。在「管理 → 导入导出」选择账号，可导入或导出整库，导入时可逐项处理同名冲突。 |
| 提示词预设 → 管理分组、分组 | 可新增、改名或删除分组，再为每条预设指定一个分组。删除分组后，组内预设移到「未分组」。分组筛选保留 QQ 编号，查看全部分组可调整编号。 |
| 提示词预设 → 添加建议配置 | 点击后选择工作流和该工作流下已保存的配置。每个工作流可添加一条建议，列表只显示已添加的项，可逐项修改或移除。保存预设后生效。导入到另一实例时，需要该实例也保存有对应的同名配置。 |
| 提示词预设 → 次预设 | 在用户预设库中直接新建、编辑或移除服装等次预设。名称在该库内唯一，正向补充和负向至少填写一项。预设库导入导出包含次预设。 |
| 生成队列 → 工作流 | 选可直接在工作台提交的工作流。需要聊天附图的重绘和图生视频走 QQ。工作台选 AIO 时使用无图路径。 |
| 新建任务 → 工作流 | 下拉列表沿用左侧导航的拖拽顺序，只列出简易添加支持的工作流。 |
| 新建任务 → 预设所属用户、提示词预设 | 使用通用正向提示词的图片和视频工作流可按分组选择。长按或按住空格可预览预设效果图。编辑框里的正向提示词作为本次补充。反推和使用专用提示词面板的工作流继续使用各自的入口。 |
| 新建任务 → 次预设 | 可搭配该用户库内任意主预设，也可单独使用。「追加」在选取次预设时把词接到正向补充和负向两栏的末尾，并移除上一条次预设仍位于末尾的原词。「替换」用次预设覆盖两栏，次预设中为空的一栏会清空。默认使用「替换」。可继续编辑两栏，模式、选择和文本随草稿恢复。提交时正向补充接在主预设正向后，非空负向覆盖主预设负向。 |
| 新建任务 → 建议配置 | 选中有建议配置的提示词预设后显示已添加的工作流和配置。点击某一项的「使用」会检查配置是否存在，按需切换工作流并应用该配置，同时保留所选提示词预设。也可以直接使用预设的提示词和当前配置入队。 |
| 生成队列 → 正向、负向、生成批次 | 正向词按原文提交，负向为空时沿用预设或工作流。批次表示多个独立任务，和单个工作流的 `batch_size` 分开。多批各用随机种子，可以逐个取消。 |
| 生成队列 → QQ 任务等待提醒 | 选择工作流并保存提醒时间。留空使用插件的全局设置，初始值为图片 500 秒、视频 1500 秒。支持范围分别为 5–3600 秒、5–7200 秒。该设置保存在 `qq_generation_timeout.json`。 |
| 生成队列 → 状态、种子、结果、取消 | 显示近期任务及错误、实际种子和缓存结果。可取消单项或全部插件任务。运行中的任务按任务 ID 请求 ComfyUI 取消，面板显示未确认取消的任务。聊天里的「已完成」和「已发送」是不同状态。 |
| 任务队列 → 查看配置 | 点击任务卡片或「查看配置」，查看本次任务的提示词、预设名、种子、模型、各输出使用的 LoRA 及模型／CLIP 强度。QQ 任务显示等待提醒时间，反推任务显示等待上限。节点参数可逐项展开。记录来自受理时的独立执行图，待上传图片的名称会在上传成功后更新。仅保留队列现有的近期任务，过期或插件重载后不可查询，凭据字段隐藏。 |
| 新建任务 → LoRA → 人物遍历＋固定叠加 | 先添加想叠加的 S 类风格 LoRA（O 类也固定保留），分别设置强度；C 类人物逐个生成，未选 C 类时使用目录中的全部人物。选定 C1、C2 和 S1、S2，将生成「S1＋S2＋C1」「S1＋S2＋C2」，不会生成独立的 S1 或 S2 任务。同批次共用一个种子，任务数为人物数量 × 生成批次；普通「叠加」仍把所有所选 LoRA 用于同一任务。分类可在「LoRA 配置」管理。 |
| Detailer V40 → 新建任务 → LoRA | 默认使用 Illustrious LoRA 目录。支持通用叠加、人物遍历、强度和触发词预设。所选 LoRA 接在共享模型与 CLIP 上，应用于使用该模型的重绘和采样分支。 |
| 新建任务 → 命令添加 → 预设所属用户 | 进入命令添加即加载用户列表，可先选账号再输入命令；切换工作流或识别命令后保留所选账号。`--preset` 等命令按该账号查找预设。此账号不受简易添加或 H3 模板的显示状态影响。 |

工作流、归档、绘图人格、LoRA 和提示词预设的保存内容位于插件数据目录。对应文件是 `workflows/*.json`、`image_archive.json`、`drawing_persona.txt`、`lora_order.json`、`prompt_presets/`。QQ 工作流选择和 Anima 会话覆盖分别保存在 `selections.json` 和 `anima_state.json`。近期任务与待用 LoRA 保存在内存里，重载后会重新开始。保存或校验失败时，工作台会在页面浮出错误提示。

[工作台表单](../views/workbench/index.html) · [工作台代码](../views/workbench/app.js) · [设置存取](../bridge/studio/studio_settings.py)

## ControlNet 预设

在「管理 → ControlNet 配置」选择 Advanced Gemma V40 的 OpenPose、Any 或 Anima T2I 的 LLLite 分支。填写预设名称和类型代码，从 ComfyUI 提供的列表选择与工作流模型兼容的权重，再填写预处理、分辨率、强度和开始／结束比例。预处理器留空时仅提供「直接使用已处理图片」。同类型的不同模型可共用类型代码，控制图集按这个代码匹配。

在「新建任务」勾选对应 ControlNet 分支即可填写本次强度、开始比例和结束比例。开始和结束比例使用 0 到 1，开始值不得大于结束值。留空沿用所选预设或工作流。已应用的工作流配置里有控制图时，可沿用原图并单独修改这三个参数。

首次保存会在插件数据目录生成 `controlnet_profiles.json`，实际路径显示在配置页下方。简易添加和命令添加都会读取它。已配置的分支使用保存的类型，同一类型有多条时默认选第一条。删除该分支的最后一条预设后，分支回到内置配置。手动编辑文件后重新打开工作台即可重载类型和预设。

```json
{
  "version": 1,
  "profiles": [
    {
      "id": "illustrious-canny",
      "workflow": "Advanced_Gemma_V40_AstrBot",
      "branch": "any",
      "type": "canny",
      "label": "Illustrious Canny",
      "model": "Illustrious_ControlNet/illustriousXLv1.1_canny_fp16.safetensors",
      "preprocessor": "CannyEdgePreprocessor",
      "resolution": 1536,
      "strength": 1.25,
      "start_percent": 0,
      "end_percent": 0.5
    }
  ]
}
```

手动填写时，每条预设的 `id` 须唯一。`id` 和 `type` 使用小写英文字母、数字、下划线或连字符。模型路径相对 ComfyUI 对应的模型目录，预处理器使用下拉列表中的节点名称。当前预设适用于已有分支和输入连线。需要额外遮罩、专用参数或额外节点的模型须先适配工作流。

生成任务的完整提交图和执行追溯记录保存在插件数据目录的 `generation_metadata/<完整任务ID>.json`，包含实际提示词、种子、模型、LoRA、参考图校验值和 ComfyUI 输出信息。支持嵌入的输出格式还会写入任务信息。QQ 转发压缩可能剥离内嵌字段，本机 JSON 可继续追溯。

[快速上手](../README.md) · [QQ 指令集](COMMANDS.md)

### 控制图与新建任务参考图

进入「管理 → 图集」，展开「图集列表」可看到「图片」和「视频」两组。待评价、收藏、Pass、高清和控制图集位于「图片」组。「视频」组下可展开「视频资源图集」，浏览人物、环境和其他参考图片，也可单独进入「生成视频」。窄屏上选择后列表会自动收起，并显示当前图集。

图集和从图集选图时，标为 NSFW 的图片默认模糊。点图片中央的「显示」查看单张，点右上角「模糊」恢复遮盖。图集标题旁或选图工具栏中的「显示全部 NSFW」「模糊全部 NSFW」切换整套图集的预览。切换图集和翻页会保留当前选择，刷新页面后恢复默认模糊。

同一工作台登录身份会分别记住参考图、ControlNet、H3 素材、区域绘制、LoRA 效果图和预设效果图入口上次选择的图集，以及控制图集的状态。重新打开时会恢复可用的选择并读取其上次页码。

控制图集打开原图后，可填写「控制图名称」并重命名实际文件，或点击删除并确认移除原图。重命名保留关联 ID；同名文件不覆盖，删除不影响已生成结果。

新建任务中的「从图集选图」支持收藏、Pass、待评价和控制图集。控制图使用重命名后的文件名。预览页右上角可返回原列表，回到列表后可关闭弹窗。选定后读取原图作为本次参考图，点击已选缩略图可放大，点击右上角的 × 可移除本次选择。LoRA 下拉列表仅读取模型文件头以加快显示，正式提交仍进行完整校验。

### 工作流基础配置

工作流页面的命令简称、提示词前缀与种子、LoRA 扫图目录及参考图来源集中在「基础配置」，默认收起。点击标题展开后修改，保存方式沿用原有按钮；折叠不会清空草稿。不适用的选项仍按各工作流隐藏。

工作流分支勾选项沿用原版英文名称，不显示 Enable 前缀，例如 Hand ADetailer、Hires PreDetailer、Seperate VAE、2ndSampler。分类与说明保留中文；仅调整显示，开关保存和分支 ID 不变。

### 提示词预设效果图

预设管理点击「从图集选图」，可切换收藏、Pass 和待评价图集。点击筛选按钮展开工作流、提示词预设和 LoRA 等现有图集筛选项；先预览图片，再点击「使用此图」，最后保存预设。预设列表缩略图、大图及新建任务长按预览复用该图片，旧收藏关联继续有效。

### 旧工作流配置

选择配置仍会尝试加载。失败后保留所选项，可点击「应用配置」重试，或直接重命名、删除；保存设置只更新已成功应用的配置。Anima 配置允许画布布局、连线记录顺序和未连接控件的兼容变化，按字段名恢复参数并保留当前布局。节点类型或真实连接变化时继续报错，避免错误接图；可先导出旧配置备份再处理。

### LoRA 效果预览

在「LoRA 配置」选择目录，再点击一个 LoRA 名称，使用「从图集选图」关联效果图，最后「保存设置」。支持人物、风格、其他分类，图集可筛选。管理列表显示缩略图，设置窗口可打开大图或移除关联。新建任务选中 LoRA 后可点「查看效果」，已添加的 LoRA 也能点击缩略图查看。

预览关联按目录内 LoRA ID 保存在对应 `lora_order*.json` 的 `previews` 中。排序、分类、默认权重及触发词更新会保留它，清除不删除原图；模型目录／文件名变化导致 ID 变化时需重新选择。效果图被删除时可重新关联。附带词 JSON 的导入导出范围保持不变，不包含效果图。

### 新建任务的工作流配置

在「新建任务 → 简易添加」选择工作流后，可从「工作流配置」选择该工作流已保存的配置。选择即应用，并按工作流记住最后成功选择；下次打开或切换回来自动沿用，直到更换。记忆保存在当前浏览器，手机和电脑分别记忆；清理浏览器站点数据会清除选择。

选用配置会更新工作流后续使用的默认参数，与参数页应用配置相同。支持的工作流会显示「本次可选功能」，开关初始状态沿用所选配置，调整只作用于本次任务。可在同一表单填写本次提示词、参考图、LoRA 和批次。

Advanced Gemma V40 的「本次可选功能」提供两个独立的 IP-Adapter 开关。Style & Composition 可选风格图和构图图，分别调整两种权重。Advanced 可选一张参考图并调整权重。两组都可调整开始与结束比例。模型、权重类型、扩展风格及嵌入合并和缩放在工作流对应分支的配置中设置。留空的图片沿用工作流保存的输入。

在「本次可选功能」选择启用 ControlNet、区域提示词、Hires、重采样、放大等已适配分支。工作流设置页提供这些分支的模型、倍率、采样与修复参数。已在配置里启用的 ControlNet 可在本次换图，区域提示词可选择改用本次绘制的区域。配置失效或应用失败时，请重新选择有效配置。

### 新建任务记忆

普通生成任务受理后会立即在队列显示。多图按选取顺序逐张提交，首张受理即可看到任务，后续提交继续进行。图集中的参考图由服务端直接读取，在图片移走或内容变化时提示重新选择。

新建任务会记住最后选择的工作流和简易／命令添加方式，以及提示词、预设、批次、LoRA 强度和触发词预设。草稿还会恢复可选功能、ControlNet 参数和控制图、参考图与遮罩、区域提示词及 H3 素材选择。重新打开同一工作流配置时沿用本次开关，切换到另一套配置时以新配置的开关为初值。独立工作台在当前浏览器保存图片草稿。AstrBot 内嵌面板的浏览器存储受限，图片草稿按登录账号保存在 AstrBot 主机上。移除新建任务中的参考图、控制图或遮罩后，自动保存会更新相应草稿。

「待评价图片」的详情会显示本次任务关联的控制图。使用多张控制图时，可在控制图区域用「上一张／下一张」切换，生成图保持在原位置。

图集和待评价图片的详情页有两种新建方式。点「返回原图」可回到来源图片，继续翻页。有未提交的改动时，点击返回会先询问。普通新建任务草稿保持不变。

两种模式都能切换种子方式，随机时隐藏手动种子，切回后保留已填的值。展开「查看实际提交的提示词」可核对第一组正负向全文。「加入队列」打开队列，「加入队列并返回原图」在受理成功后回到原图，失败时留在表单。

- 强复制 · 复现保留各阶段种子和实际执行的完整提示词。原预设名称仅作来源提示。
- 弱复制 · 微调在提交时随机换种，无可写种子时沿用原图参数。能够核对原预设时，正向栏只显示附加词。负向栏显示实际生效的内容。
- 预设已变更、已删除或无法辨认时，保留完整原文。旧图没有预设内容摘要，只有可核对的提示词完全匹配才自动关联。切换预设时，无法分离附加词会先询问。解除关联会把预设正文合回输入框。

两种方式都从原执行记录载入基础参数、模型与 LoRA、参考与控制。步数、采样、降噪、放大及局部修复等高级参数默认折叠。比如保持种子，换人物 LoRA，再调 Depth 强度。人物提示词和触发词也可以在正向词里编辑。需要时可预览原输入、上传替换图或从图集选图，并对支持的参考图编辑遮罩。

提交前在「本次改动」查看差异。修改仅作用于这次任务，生成的新图记录实际参数。可编辑范围取决于原执行图中已有的输入与 ComfyUI 节点支持的参数。启用当时未执行的分支可在普通新建任务中完成。

图集的图片详情可点「复现」，选择「使用原种子」「随机新种子」或「输入指定种子」，再点「加入队列」。使用原种子会保留每个采样阶段的种子。改用新种子时，会更新原执行图中可写的种子字段，其他参数继续沿用原任务。只执行当前图片对应的输出分支，分支中的原批次仍会完整生成。原输入文件仍须可读取，已有摘要的输入会校验内容。手动导入图片和缺少执行记录的旧图无法从这里复现。

图集的图片详情可展开「本次可选功能」，查看实际参与该图生成的分支。OpenPose、Any ControlNet 和 Anima LLLite 各自显示生效的强度、开始与结束比例，以及可读取的模型和预处理设置。历史图片在保留的执行记录能确认时，也会显示 ControlNet 信息。

记忆按登录账号保存在插件数据目录，内嵌网页禁用浏览器存储时仍可使用；同一账号在不同设备打开会读取最近已保存内容。配置依旧按原接口应用，不修改保存的预设；失效配置继续提示重新选择，失效 LoRA 会提示。旧浏览器记住的配置可在成功应用后转入账号记忆。读取／保存失败会提示，当页仍保留现有输入。文本编辑有短暂合并写入，关闭页面前请稍等保存。

新建任务的自动保存用于恢复草稿。工作流的默认配置在工作流参数页保存。

### 高清成品图集

v3.23.0 起，修复前原图的工作流、工作流配置预设、提示词预设、多 LoRA 强度和种子会在关联时保存快照，对照预览左右两侧以相同格式显示。后续修改原图记录不改写新任务已保存的快照；手动导入／上传图片没有生成记录时明确标为未记录。旧关联没有快照时尽量读取原生成记录，不根据文件名或相似度补填。

大图预览的下载按钮旁有一个小「溯源」按钮，点击查看当前图片的来源、共享同一原图的多个结果以及后续连续修复。关联链以「图 1 → 图 2」展示，各图片可展开生成信息，当前图默认展开。一张原图可被多张结果引用，高清结果也可继续作为下一次修复来源；解除只影响当前结果的联动，溯源中仍保留「历史关系（已解除）」。图片文件删除不级联删除既有元数据和历史关系。大量记录时最多扫描 5000 份记录、展示 500 个关联节点，超限会提示只展示部分信息。

关联结果的详情底部可点「继承」，把首轮、后续修复和本次生成的执行参数按时间顺序保存到该结果。每一轮可展开查看提示词、可选功能和全部节点参数。图集筛选可使用任一轮记录中的工作流、配置、提示词预设和 LoRA，参考原图删除后仍可使用。

点「复现」可选择生成轮次。选「第 1 轮」会用最早一轮记录的参数重新生成，种子可沿用、随机或手填。所选轮次仍需可用的模型与其执行图依赖的外部输入。旧图缺少执行记录时，该轮可保留已有的概要信息。

新建任务的简易添加支持反推工作流。v3.22.0 起，选图提交后立即受理并转到任务队列，后台进行节点校验、排队、反推和保存，创建页不再等待或显示结果。队列支持查看状态／取消，完成后在「查看配置」的任务详情中查看反推文字，也可在「管理 → 反推记录」查看永久记录。校验或模型错误显示为队列失败任务，不自动重试。

简易添加的参考图可从本地多选，或在图集窗口点击多张图片（高亮表示已选，重复点击取消），点击右上角、关闭旁边的「确认」按钮；跨页／切换图集保留本次选择，关闭重开则重新选择。每批最多 32 张。高清图集按关联组显示一张结果卡片，点击后再在同一组内选择「高清结果」或「修复前原图」，两个版本分别标注实际宽高；选择后返回列表并显示所选版本，最终点击右上角确认。同一组只能选择一个版本，再选另一个会替换，再点已选版本可取消。已解除关联的图片独立显示，不凭名称或相似度推断成组。原图已丢失或不可读时不提供错误的低分辨率选项。输入后显示多张缩略图并可逐张移除。

多图生成每张图片一个任务，批次数按 1 处理，叠加 LoRA 等参数共用，图集来源逐张保留。多图不叠加人物 LoRA 遍历，也不共用单图绘制遮罩，请改用叠加模式或逐张编辑。任务按序提交，首项受理后进入队列，后续提交进度也在队列显示。中途失败会提示失败序号和已受理张数；先移除已受理图片再重试，避免重复生成。多图反推逐张入队并后台执行、保存文字。命令添加保持原有单图行为，H3 多媒体槽仍沿用专属界面。

首次使用 LoRA 时，任务只计算本次选中模型的哈希，人物遍历才额外核对相应人物模型，保留旧附带词与模型检查；模型管理仍可完整校验目录。部分上传、首次节点查询及画布导出仍需要准备时间，界面受理不代表模型已经加载完成。

在图集打开大图后，再点击生成图／细化原图即可悬浮放大查看；点击「关闭 ×」、外围空白或 Esc 返回，保留原先页码和评价窗口。

v3.20.0 起，应用工作流配置后新建的图片任务会记录「工作流配置预设」，图集卡片和大图详情可查看，与提示词预设分开。任务受理时固定名称，排队期间切换配置、之后改名或删除预设不影响历史图片；单次调参表示基于该配置，并非所有参数都与保存配置完全相同。旧图片缺少记录显示「未使用 / 无记录」，不猜测补填；升级后重新应用一次所需配置以开始记录。

高清图集用于手动归档最终满意的成品。收藏或 Pass 图集的卡片点击「移入高清」；待评价图片可先打开大图，再点击「移入高清」。高清图集的大图支持「移到收藏」或「移到 Pass」，可继续整理。生成结果仍默认进入待评价，不自动判定成品。

新建视频等任务的「从图集选图」窗口选择「高清图集」时，同时列出高清结果和标记「修复前原图」的低分辨率版本，支持预览、筛选并使用原尺寸输入。主高清图集仍以结果卡片为主，避免重复占位。

需要独立保留原图时，打开修复结果，在「输入原图 · 修复前」下点击「解除关联」并确认，再关闭大图。原图与结果成为独立图片，可直接点击高清结果卡片上的「删除」并确认；只删除当前图片，不删除输入原图或其他结果。上传输入或原文件已丢失时，会先从已存快照保留原图；位置内容冲突或保存失败时不解除。同一批多张结果逐张解除，若仍有其他关联高清结果，原图继续在其对照预览及选图窗口中可见，全部解除后显示独立卡片。

图片以原尺寸、原画质移动到当前归档根目录的 `hd/SFW` 或 `hd/NSFW`，保留生成记录、提示词和 LoRA 信息；不会自动放大。支持现有筛选、分页、原图下载、缩略图生成和管理页面的图集 ZIP 导出，也可从选图窗口取作参考图或预览图。控制图评价独立，移动生成图不改变控制图状态。

Detailer V40／Anima Detailer 新任务保存输入原图和结果的关联。从图集选择输入后，将结果移入高清会同步移走原图，原图不再单独占用卡片，打开结果可对照并分别下载。高清 ZIP 同时包含输入副本和成品。本地／QQ 输入仅对同会话唯一匹配的图集原图联动；无法确认来源时只保留输入副本，不猜测移动。旧任务不追溯补关联。将结果移出高清后，原图仍留在高清，且无其他关联结果时显示为独立卡片。

### 反推记录

在「管理 → 反推记录」查看更新后成功反推的提示词与对应图片。QQ 普通反推、WD14 和 AI 反推工具共用记录入口。记录长期保存，不设保留数量上限，也没有自动清理或保留数量选项；插件重载后仍保留。每页显示 12 条，可翻页、刷新、复制文字并点击缩略图查看保存的原图。

点击「删除」并确认后，删除该提示词及记录中保存的图片副本，不影响 QQ 附图或图集原始图片。记录存放在插件数据目录 `reverse_history/`，备份时保留整个目录。此前未保存的历史反推无法自动补回；反推模型失败或没有文字结果时不新增记录。存储失败会记录 AstrBot 日志，原反推文字仍正常返回。管理页按现有工作台登录权限访问本插件记录。

### 模型配置指南

管理侧边栏的「模型配置指南」按工作流列出模型、必需／可选情况、存放目录、用途和核对过的发布链接。支持查找和筛选，点击加载节点可查看对应位置。目录相对于 ComfyUI，模型下载后在参数页选择实际文件名。清单会检查本机模型目录、子文件夹和额外模型路径；已存在时提示避免重复下载。主要使用打开发布页，精确直链文件可确认后下载，查看进度并取消；来源待核实的文件不提供猜测的直链。详细来源索引见 [MODEL_GUIDE.md](MODEL_GUIDE.md)。

模型卡片可编辑多个发布／下载网页链接，首个用于发布页按钮，备用链接可在编辑窗口打开。管理的导入导出页可按工作流迁移这些配置。AstrBot 内嵌页无法开弹窗时，使用插件电脑默认浏览器打开；独立网页在当前设备打开。详见 MODEL_GUIDE.md 的编辑链接说明。

模型卡片「编辑模型信息」可同时维护简介和多个链接；管理里的工作流模型信息导入导出同时包含简介。简介按工作流保存，旧版不含简介的链接配置不会清空当前简介。

### 工作台短时记忆与长期偏好（v7.5.0）

在「媒体回传与归档」中调整 `page_memory_minutes`，默认 30 分钟，可设为 1–1440 分钟。页码按登录账号和浏览位置独立保存。图集与选图窗口、不同评级或筛选、输入目录、视频、反推历史和活动队列各自记忆。短时间内重新打开可回到原页，过期后再次打开从第 1 页开始。停留在当前页面不会被强制跳转。后台轮询不会延长活动队列的记忆。

图集选择、共享排序、预设分组和新建任务设置、图片草稿继续沿用原来的长期保存方式。旧版无时间戳的页码在升级后失效。其他偏好不受影响。
