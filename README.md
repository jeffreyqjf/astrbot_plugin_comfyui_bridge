# ComfyUI 工作台

AstrBot 插件，支持 QQ（aiocqhttp / OneBot V11）文生图、附图重绘、WAN 2.2 和 H3 视频、手机工作台和自动回传。适用于 AstrBot 4.29.0+、Python 3.10+。当前版本 **v7.5.0**。可从 v4.x、v5.x 和 v6.x 直接升级。

### v7.5.0 短时记忆与长期偏好

在插件配置的「媒体回传与归档」中可调整「工作台页码短时记忆（分钟）」，默认 30 分钟，范围 1–1440 分钟。图集、素材选择器、视频、反推历史、活动队列分别记住页码。过期后再次打开对应位置时从第 1 页开始。没有时间戳的旧页码不再恢复。

图集选择、排序、预设分组、新建任务设置和草稿不随页码到期。新归档的图片在后台逐张预生成缩略图。LoRA 文件头和按需计算的摘要缓存在 `lora_index.sqlite3`，模型文件版本变化后重新读取。

### 图集索引

首次浏览图集时，插件在数据目录按需创建 `gallery_index.sqlite3`。原有 JSON 和图片继续使用，无需手动导入。数据库不可用时会直接读取原文件。需要清理索引时，停止插件后仅删除该数据库，重新启动并浏览图集即可重建。备份时可以跳过索引，请保留原始 JSON 和图片。

手机工作台支持 LoRA 配置、可恢复的训练步数垃圾堆以及同种子步数遍历。图集在窄屏按组展开，分类名称保持一行。

新增 MOSS Image AusBoss 工作流，支持文生图、参考图重绘、局部换字、布局框、自动提示词、快采样和 SeedVR2 放大。[AusBoss 使用说明](user%20docs/MOSS_AUSBOSS.md)

新增 AI Toolkit 自训 LoRA 项目和 MOSS Image 文生图。Krea 2 和 MOSS 可在新建任务选择训练步数，也可将指定版本保存为工作流配置。[使用说明](user%20docs/CONFIGURATION.md#ai-toolkit-自训-lora)

新增 Krea 2 文生图与图像反推，以及 Krea 2 Moody 4K 高清。新建任务可从图集选图、本地选图及绘制 Moody 局部重绘遮罩。原版分支和参数可在工作流配置中调整。[Krea 2 使用说明](user%20docs/KREA2.md)

Detailer V40 可在新建任务中选取和叠加 LoRA。用户预设库可独立管理服装等次预设，在新建任务里可自由搭配主预设或单独使用。

可将要重绘或细化的图片移入「待修复图集」。新建任务选择次预设时，可用「追加 / 替换」决定如何填入正向补充和负向两栏。

新生成的 PNG、JPEG 和 WebP 会自动嵌入 Civitai 可读取的参数与 AstrBot 图集详情。图集工具栏「维护 → 补写旧图元数据」可一次处理全部图片图集。点击「继承」时，各轮生成详情也会写入原图，单独导入原图即可查看。

参考图按文件 SHA-256 复用。本地 ComfyUI 可通过「维护 → 检查图片存储」预览重复上传、旧参考图快照和可清理素材，再确认归并或清理。QQ 回传直接使用本机已归档的结果，图片移至其他图集后仍可按任务定位。

| 想找什么 | 文档 |
| --- | --- |
| QQ 指令、选项和旧别名 | [QQ 指令集](user%20docs/COMMANDS.md) |
| 插件配置、工作流参数和依赖 | [模型与参数说明](user%20docs/CONFIGURATION.md) |
| 模型来源和安装目录 | [模型配置指南](user%20docs/MODEL_GUIDE.md) |
| 图片、视频和归档目录 | [工作流输出手册](user%20docs/AstrBot-ComfyUI-Workflow-Output-Guide.md) |

## 安装和上手

1. 在 AstrBot 插件管理中安装或更新 `astrbot_plugin_comfyui_bridge.zip`。
2. 在插件配置填写 ComfyUI 服务地址，同机默认 `http://127.0.0.1:8188`。ComfyUI 工作目录用于 Anima 画布、LoRA 和本机反推资源定位。
3. 保存并重载插件。打开插件详情中的创作工作台查看可用工作流和参数。
4. 在 QQ 发送 `/comfy help` 查看入口，或用 `/comfy wf check` 检查当前工作流。

```text
/comfy gen 一只窗边的猫
/comfy gen --wf i2i 改成水彩 --denoise 0.55
/comfy gen --wf lightning 镜头缓慢推进 --segments 2
/comfy prompt
```

重绘、图生视频和反推需要附图或回复图片。当前消息附图优先，默认第一张。生成选图用 `--image 2`，反推选图用 `/comfy prompt 2`。

## QQ 指令入口

| 指令 | 用法 |
| --- | --- |
| `/comfy gen` | 生成图片或视频，可用 `--wf` 指定工作流 |
| `/comfy prompt` | 反推，或用 `prompt preset` 管理个人预设 |
| `/comfy wf` | 列表、`use` 切换、`check` 检查、`reload` 重读 |
| `/comfy lora` | 随当前工作流查看 LoRA，可显式指定 `anima`、`wai`、`video` |
| `/comfy set` | 查看和修改 Anima T2I 当前会话设置 |
| `/comfy job` | 队列、取消、结果查询和补发 |
| `/comfy archive` | 图片归档和媒体收藏 |
| `/comfy help` | 总览，任意子指令加 `--help` 查看用法 |

各层指令都可加 `--help`，例如 `/comfy lora wai use --help`。查看单个工作流用 `/comfy gen --wf wai --help`，也可用 `/comfy wf wai --help`。`wai` 可换成简称、完整名称或 `/comfy wf` 里的编号。原有指令仍可用，完整示例见 [QQ 指令集](user%20docs/COMMANDS.md)。

## 内置工作流

`h3-dual` 提供 H3 双采接续、草稿补采、视频裁切和拼接，`ph3` 提供 PH3 图像编辑与生成。在「新建任务 → 简易添加」可以从图集选取多张原图，直接导入 H3 双采和 PH3 的图片素材墙。详见 [H3 双采与 PH3 使用说明](user%20docs/H3_TOOLBOX.md)。

Anima Detailer 已独立接入，支持图集参考图、遮罩、新建任务可选功能和 Anima LoRA。详见 [使用说明](user%20docs/ANIMA_DETAILER.md)。

MiniMax H3 的 `h3-v3` 是独立的 Seed Hunter v3 完整版，可在工作台配置原版采样、模型和生成分支。`h3` 和 `h3-final` 继续提供搜种与放大定稿。详见 [Seed Hunter 使用教程](user%20docs/MINIMAX_H3_SEED_HUNTER.md)。

| 简称 | 工作流 | 随包用途 |
| --- | --- | --- |
| `t2i` | Anima T2I | 文生图，支持修手、修脚、修脸、修眼及会话参数 |
| `i2i` | Anima I2I AIO | QQ 重绘、透明 PNG 遮罩和工作台增强分支 |
| `v40` | Advanced Gemma V40 | Illustrious 文生图、Gemma 提示词扩写、局部修复和后处理 |
| `anima-detailer` | Anima Detailer | Anima 参考图遮罩细化、手脸眼修复、Hires、In/Outpaint 和放大 |
| `detailer` | Detailer V40 | 参考图局部重绘、面部细化、可选修脚和网页遮罩编辑 |
| `wai` | WAI-Illustrious T2I | 文生图、独立 LoRA、放大重采样和 Union ControlNet |
| `sdxl` | SDXL Turbo | 单步文生图 |
| `wan-t2v` | WAN 2.2 T2V | 普通文生视频 |
| `wan-i2v` | WAN 2.2 I2V | 普通图生视频 |
| `svi` | WAN 2.2 SVI | 1–12 段图生视频，支持两或三阶段采样 |
| `lightning` | WAN 2.2 Lightning | 1–4 段图生视频，支持 GGUF 或 FP8 |
| `h3-motion` | MiniMax H3 动作迁移 | 使用 RGB 视频、深度视频和参考图做双采样动作迁移 |
| `video-depth` | 视频转深度 | 使用 ReShot 或 Video Depth Anything 将视频转为深度图序列并合成 |
| `reverse` | Anima 反推流 | 用 `prompt` 调用 PixAI，可启用 TIPO 扩写 |

动作迁移和视频转深度从工作台「新建任务 → 简易添加」提交，素材可从图集、视频库或本地文件选择。参数、模型及依赖见 [模型与参数说明](user%20docs/CONFIGURATION.md#动作迁移和视频转深度)。

默认 Anima 自动按有无参考图选择 T2I 或 I2I AIO。`--wf t2i` 可明确只做文生图。`--wf t2v` 和 `--wf i2v` 先匹配当前选择，再用插件对应的视频默认值。工作台显示每个工作流实际保存的参数。模型权重及自定义节点需安装在 ComfyUI，详见 [模型与参数说明](user%20docs/CONFIGURATION.md)。

## LoRA 怎么选

- `/comfy lora anima` 和 `/comfy lora wai` 各按人物 C、风格 S、其他 O 编号，对应 `models/loras/anima/` 和 `models/loras/illustrious/`。在工作台「LoRA 配置」可从列表上方切换显示分类，点模型名称可调整归属分类、默认权重和附带提示词，也可在组内调整顺序。
- Anima T2I 或 WAI 可以用 `lora … use C1:0.85` 预约下一次，或用 `gen … --lora C1:0.85` 指定本次。Anima I2I AIO 在工作台配置 LoRA 槽位。
- `/comfy lora video` 查看 SVI 和 Lightning 的视频 LoRA，使用文件名。`--lora "3=high:文件名:0.8"` 给第 3 段附加高噪声 LoRA，`--stages 3,1` 按原段号顺序执行。省略时沿用工作台的逐段配置。

## 创作工作台与数据

工作台按工作流独立保存模型、节点参数、分支和固定种子设置。保存失败会在当前视口显示错误。尝试切换工作流时，右下角会列出未保存的改动并定位第一项，可点击其他项跳转，也可在弹窗中保存或放弃修改。任务队列可查看近期结果、提交无需 QQ 参考图的任务并按工作流设置 QQ 等待超时。

可用鼠标上下拖动「工作流」和「管理」里的按钮。松手后自动保存显示顺序，AstrBot 面板和远程工作台共用。

任务队列点「查看配置」可查看本次提示词、模型、LoRA 模型／CLIP 强度和节点参数。管理栏的「反推记录」保存成功反推的提示词及图片，支持分页、复制、查看原图和手动删除。

### V40 工作流与遮罩

在工作台选择 Advanced Gemma V40 或 Detailer V40，通过「分支开关」启用功能，再按分类调整参数。开启「显示旁路参数」可预先设置关闭中的分支。V40 简易添加也支持 [RGB 区域遮罩和区域提示词预设](user%20docs/REGIONAL_PROMPT.md)。Advanced Gemma V40 默认文生图，Gemma 扩写需要本地 Gemma 4 权重。QQ 可用 `/comfy gen --wf v40 --feet on 1girl, full body --raw`。

在「管理 → 新建任务 → 简易添加」选 Detailer V40，从本地上传或从收藏选图。点击「编辑遮罩」，把要局部重绘的位置涂绿，应用遮罩后加入队列。支持画笔、橡皮、强度、硬度、撤销重做、反选、清空和缩放移动。遮罩按原图像素保存，可在提交前重复编辑。

QQ 可附图或回复图片并发送 `/comfy gen --wf detailer detailed face --raw`。默认执行遮罩重绘，再做面部细化。普通不透明图片的手绘遮罩为空，保留自动面部细化。两段采样参数可在工作台的 Detailer V40 参数页调整。

Detailer V40 和 Anima Detailer 的新任务保存输入原图与结果的关联。在新建任务从图集选图，修复完成后将满意的结果「移入高清」，所选原图也会从原图集移走，与结果在高清图集中成组展示。打开结果可对照修复前后、分别下载；本地上传或 QQ 附图也保存输入副本，仅在唯一匹配本会话图集原图时联动移动。旧结果不追溯补关联。

视频生成等选图窗口切换到「高清图集」后，可同时选择高清结果和标记「修复前原图」的低分辨率版本。打开结果，在输入原图下点击「解除关联」并确认，两张图即可独立整理；高清图集卡片支持单独删除结果，原图保留。批量结果逐张解除，不影响其他结果；上传输入或原文件已丢失时，解除前先保留输入快照。

两条 V40 的修脚均默认关闭。可在工作流的「局部修复 → 修脚」启用，也可在 QQ 指令加 `--feet on` 临时开启。使用 Impact Subpack 的 `models/ultralytics/bbox/foot_anime_yolo11m_v3.pt` 检测脚部，再以当前模型重绘检测区域。

### 手机访问

在「管理 → 新建任务 → 简易添加」选择视频工作流后，可以直接输入「视频时长（秒）」。留空使用工作流默认值。选图窗口和控制图集会分别恢复上次选择的图集或状态。

1. 在 AstrBot 插件配置的「手机远程工作台」中开启功能，设置 6 位随机数字或长口令，保存后重载插件。默认监听 `0.0.0.0:8790`。
2. 手机与电脑连接同一局域网或 VPN。在手机浏览器打开 `http://电脑实际IP:8790/`，输入工作台口令。若 Windows 防火墙拦截，只对受信任的局域网或 VPN 放行该 TCP 端口。
3. 在「管理 → 新建任务」选择「命令添加」或「简易添加」。命令添加可粘贴 `/comfy gen --wf wai watercolor landscape`，图生图或图生视频可从收藏缩略图选参考图，也可上传本地图片。工作台持续跟踪生成进度，完成后自动归档。
4. 在「提示词预设」选择 QQ 用户，打开「提示词词库」，按中文、英文或分类查找标签。长按词条或加词按钮查看缩略图，也可点词名预览。用「＋正向」「＋负向」加入后，点击「保存预设」。保存后同一个 QQ 账号可直接用 `--preset` 调用。

独立工作台口令拥有参数、队列和各用户预设的管理权限。请通过受信任的局域网或加密 VPN 访问，避免将 HTTP 端口直接转发到公网。

在「简易添加」选择支持 LoRA 的工作流后，展开「LoRA」即可添加多个模型。每项强度可拖动滑条或输入数值。「叠加」会在同一张图上使用所选 LoRA。「逐个遍历」每张图使用一个 LoRA，留空会遍历目录内全部人物 LoRA，同一批次使用相同种子。「人物遍历＋固定叠加」每次搭配一个 C 类人物和选定的 S／O 类 LoRA，人物留空时遍历全部 C 类。

在「管理 → 导入导出」统一备份和恢复工作流 JSON 或 ZIP、指定用户的提示词预设、已保存的常用命令和 LoRA 附带词。工作流文件包含已保存的参数，ZIP 还包含 Anima T2I 画布。工作流和常用命令默认跳过同名项，可勾选覆盖。预设同名时逐项确认，LoRA 附带词按模型哈希合并。

「管理 → 导入导出 → 图集」可按状态分别下载生成图和控制图的整份原图 ZIP。生成图保留图集内的目录结构，导出范围为所选状态的全部原图。

每个工作流的「工作流配置」可将已保存的参数另存为「快速出图」「精细修复」等命名配置。选中即加载，「保存设置」同步更新所选配置。在「管理 → 导入导出 → 工作流配置」可备份和恢复配置。

在工作流的「命令简称」设置自己的 `--wf` 值。具备可接入采样模型的自定义文生图工作流，选择 LoRA 目录后即可用该简称查询、预约和扫图。提示词预设列表每页显示 12 条，翻页沿用全局编号，页间可用上下箭头移动预设。可从收藏选择效果图，列表显示小图，点开预览可查看原图。

工作流参数页会按可用宽度并排显示简短参数组，长文本和复杂选项各占一行。「调整参数布局」可拖拽分类和字段顺序，或用上下箭头调整后保存。新导入的自定义工作流按节点依赖生成初始顺序，后续同名导入和命名配置切换保留已保存的布局。

### 拼图与人物四视图

在「管理 → 拼图」从图集多选，或一次上传多张本地图片。拖动缩略图或使用箭头调整顺序。可设横向、纵向或宫格布局，调整尺寸、间距和背景。点击「保存到人物四视图」后，可在「图集 → 视频资源图集 → 人物四视图」找到成图，也可继续选用或下载。

已选图片放大后点「详情」，可查看已记录的提示词、工作流、种子、LoRA 和可选功能。本地无生成记录的图片显示文件信息。图集和选图窗口使用独立筛选弹窗，可用右上角 × 关闭。切换筛选时保留当前列表，待结果就绪后更新。

在图集的「排序」选择「自定义排序」，直接拖动图片到另一张的左侧或右侧即可调整顺序。拖到「上一页」或「下一页」可跨页移动。同一 AstrBot 实例的独立工作台、内嵌页和选图窗口共用每个图集的排序方式和图片顺序。其他设备已打开的图集会自动更新。待评价图片在自定义排序下按单张展示，时间排序仍按任务分组。拼图可直接拖动现有缩略图调整顺序。

### ControlNet 选图与评价

在「管理 → ControlNet 配置」选择工作流和分支，可为不同控制类型保存模型文件、预处理器、分辨率、强度和生效区间。同一类型可保存多个预设。模型和预处理选项从 ComfyUI 读取，保存后在「新建任务」选类型与预设即可使用。文件格式和手动编辑方法见 [ControlNet 预设](user%20docs/CONFIGURATION.md#controlnet-预设)。

未配置预设的分支继续使用内置类型，包含 Advanced Gemma V40 的 OpenPose、Any（Canny 或 Depth），以及 Anima T2I 的深度 LLLite。命令添加根据解析出的工作流显示控制分支，例如 `/comfy gen --wf v40 全身像`。用 `sweep lora` 或 `sweep presets` 时，整批任务使用表单中同一组 ControlNet 设置。

- 电脑的 AstrBot 插件内嵌工作台显示「浏览 ComfyUI input」，在 Windows 主机上打开系统文件选择窗口，初始位置是 ComfyUI 的 input。非 Windows 主机使用网页选图。
- 手机和远程工作台显示「网页浏览」，在当前设备按原目录查看缩略图和选图。
- 「上传本地图片」打开当前设备的文件选择器，手机从手机选图。也可复用控制图集的图。重绘参考与遮罩使用各自的入口。
- 「从图集选图」可浏览收藏、Pass 和待评价的生成图，沿用各图集支持的分类、预设、工作流和 LoRA 筛选，以及 LoRA 全部匹配。点开缩略图预览后确认使用。直接使用模式也可选择匹配当前类型的控制图。选好后，参考图和控制图会在各自表单中按原比例显示小预览。

新产生的控制图保存到 `input/my_input/unevaluated`。对应生成图在待评价列表标出新控制图，打开预览可分别评价生成图与控制图。控制图集可在待评价、收藏和通过之间切换，也可选为后续任务的已处理图。同机 ComfyUI 默认读取工作目录的 `input`，自定义输入根可在插件设置填写实际绝对路径。

进入「管理 → 图集」，展开「图集列表」即可在「图片」和「视频」两组之间切换。「视频资源图集」下的人物、环境和其他是可复用的参考图片，「生成视频」是独立的播放入口。窄屏上列表位于内容右上方，收起后会显示当前图集。

「图集 → 生成视频」提供「普通视频」和「接续项目库」两个视图。普通视频按工作流保存到 `output/videos/<工作流>/`，H3 拼接成片在 `output/h3_long/<项目>/`。视频图集兼容旧输出目录及回传缓存。「接续项目库」按项目、镜头和采样阶段展示 `output/amiaomiao-h3-clips/<项目>/<片段ID>/` 中的 H3 双采原片，片段维护在「接续控制台」进行。

| 位置 | 内容 |
| --- | --- |
| [workflows/](workflows/) | 随包 API 工作流及其默认配置 |
| [templates/](templates/) | Anima T2I 同步画布、I2I AIO 参考画布、本机 WD14 辅助 API |
| 插件同级的 `prompt_library/` | 独立词库目录，存放 Prompt_Lib、旧词库和中文标签补全表 |
| AstrBot 的 `data/plugin_data/astrbot_plugin_comfyui_bridge/` | 实际使用的 API 图、面板设置、预设、会话选择和回传缓存 |
| ComfyUI 的 `user/default/workflows/` | 可编辑画布和手动导出的 API 图 |

升级时补齐缺失的随包工作流，日常设置保存在 AstrBot 数据目录。旧版内置工作流名称会按当前名称迁移，旧重绘图保存在 `workflow_backup/`。复制 ComfyUI 画布用于 QQ 时，先准备对应的 API 格式工作流。

### 提示词词库

词库独立于插件保存。在 AstrBot 插件配置的「词库与提示词」中填写「提示词词库路径」，保存并重载插件。可以填写包含 `Prompt_Lib/`、`builtin.json` 和中文补全表的上层目录，也可以直接填写含有 `dict/`、`dictnsfw/`、`preview/` 的 Prompt_Lib 目录。相对路径以插件代码目录为起点。

路径留空时先找插件同级的 `prompt_library/`，同级目录缺失时兼容旧版插件内的词库。工作台会显示实际使用的主词库路径。词库文件有改动时，点「重新读取词库」即可刷新。

把补充词库复制到网页显示的「补充词库目录」（AstrBot 的 `data/plugin_data/astrbot_plugin_comfyui_bridge/prompt_library/`），再点「重新读取词库」。文件保存在插件数据目录，更新插件不会覆盖。支持：

- 魔导书文件夹或 ZIP：根目录下放 `dict/*.txt`，可另放 `dictnsfw/*.txt` 和 `preview/`。词条格式为 `中文=英文`；示例图以英文标签命名，支持 JPG、PNG、WebP。ZIP 内可以有一层外包装目录。RAR 先解压再复制文件夹。
- 中文补全 CSV：每行四列，依次为英文标签、分类、使用量、中文。也支持 `builtin.json` 格式的分组词库。

词库文本使用 UTF-8。网页仅在查看预览时读取示例图。

## 预设、归档与回传

- 预设支持长按预览效果图。命令添加可独立选择预设所属用户。
- 私聊用 `/comfy prompt preset` 管理个人预设。工作台用户预设库可导入 JSON，同名预设可选择保留哪一份。生成时用 `--preset`，并可追加本次描述。
- 生成图直接存入 `unevaluate/SFW` 或 `unevaluate/NSFW`，文件名包含工作流英文名、完整任务 ID 和图序号。新建图片任务勾选「存入 NSFW 图集」才使用 NSFW 分类。工作台继续按任务分组，收藏或跳过后移入 `favourite` 或 `pass`。升级后会迁移旧任务目录中的图片并保留评价和细化关联。
- PH3 与其他图片工作流共用待评价归档。图片可移入「视频资源图集」的人物、环境或其他，并在工作台的选图弹窗中复用。
- 手动放入 `unevaluate` 的 PNG、JPEG、WebP 和 GIF 也可在工作台评价。放在 `NSFW` 子目录的图片归为 NSFW，其余默认 SFW。
- 「收藏图集」和「Pass 图集」按分类分页显示 WebP 缩略图。点开原图可在两个图集之间移动图片。生成图和控制图预览右上方的向下箭头可下载原图。「生成缺失缩略图」会扫描当前生成图集，包括手动放入的图片，并跳过已有缩略图。在 QQ 回复生成图并发送 `/comfy archive fav`，会收藏该图，并跳过同一用户在本会话中排在它前面的待评价图片。
- 「待评价图片」「收藏图集」和「Pass 图集」共用筛选入口。预设、工作流和 LoRA 可多选，跨类取交集。提示词预设按生成记录里的名称合并筛选，同名历史记录也会匹配。图片详情保留预设 ID 和提交时的完整正负提示词；点击可用的预设名可打开当前版本。勾选「匹配所有已选 LoRA」可要求同一张图含全部所选 LoRA。原图预览提供前后箭头和页码跳转。
- 图集支持跨页批量选择，可移动或删除选中的生成图和控制图。处理后保留当前页和滚动位置，失败项可重试。NSFW 预览默认模糊，可临时显示单图。
- 「新建任务」的命令表单内置扫图、LoRA 选择和生成模板。保存的模板由同一 AstrBot 实例的工作台共享，可编辑或删除。
- 「任务队列」可取消全部插件任务。运行中的任务逐项向 ComfyUI 确认取消。
- 固定一组 LoRA 遍历预设用 `/comfy sweep presets --wf wai --lora "C1:0.85,S1"`。让多个预设分别遍历人物 LoRA 用 `/comfy sweep lora --wf v40 --preset 1,2 雨夜街头`。可把 `v40` 换成已配置人物 LoRA 目录的工作流简称。任务追溯记录写到 `generation_metadata/`。
- 生成请求先返回短任务 ID。任务完成后自动回传图片或视频，用 `/comfy job result` 查询或重试失败回传。
- 图片与视频分别有 QQ 等待提醒时间和下载上限。AstrBot 会按保留期限清理回传缓存，ComfyUI 原始输出由 ComfyUI 管理。

## 自然语言与扩展

启用支持工具调用的聊天模型后，可用自然语言绘图、重绘、做视频、反推和查结果。插件提供 `comfyui_list_workflows`、`comfyui_execute`、`comfyui_query_wait`、`comfyui_reverse_prompt` 和 `comfyui_anima_state`。可在工作台编辑绘图人格，详见 [参数与权限](user%20docs/CONFIGURATION.md)。

自定义 API 工作流放入插件数据目录的 `workflows/`，然后用 `/comfy wf reload` 重新读取。通常可自动识别正负提示词、种子和参考图。复杂图可在高级配置中显式填 `node_mappings`。

## 常见问题

- 工作流缺少节点或模型时，先用 `/comfy wf check wai`（将 `wai` 换成目标工作流），再到工作台核对节点和模型文件名。
- PixAI 反推需要本机 ComfyUI 提供 PixAITaggerPlus。开启 TIPO 扩写时，还要确认本机已加载 TIPO 节点，且 GGUF 模型位于 `models/kgen/`。也可关闭工作台里的「启用 TIPO 扩写」继续用 PixAI 标签。
- QQ 在等待时间到达后先发送提醒。后台继续跟踪任务，并在生成完成后归档和回传。可在工作台「生成队列 → QQ 任务等待提醒」按工作流调整提醒时间。回传失败可用 `/comfy job result 短ID` 补发。重载插件会结束当前后台回传，旧任务 ID 随之失效。

## 开发与验证

插件入口为 `main.py`。内部代码在 [bridge/](bridge/)，其中 `workflows/` 管理工作流，`qq/` 处理 QQ 指令和消息，`studio/` 提供网页工作台。使用文档在 [user docs/](user%20docs/)，页面资源在 [views/workbench/](views/workbench/)。

- 每次交付都在插件根目录运行 `python build_zip.py`。生成的 `astrbot_plugin_comfyui_bridge.zip` 与插件文件夹并列，当前位于 `D:\QQbot\插件\`。
- 在 AstrBot 的 Python 环境中运行回归测试 `python -m unittest discover -s tests`。
- 隔离安装验证先用 `python build_zip.py --output <ZIP 路径>` 打包，再在 AstrBot 的 Python 环境运行 `python tests/check_astrbot_runtime.py --astrbot-core <AstrBot core 路径> --archive <ZIP 路径>`。

[项目地图](docs/project_map.md) · [开发规则](docs/development_rules.md) · [开发状态](docs/development_status.md)
