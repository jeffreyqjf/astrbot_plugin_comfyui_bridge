# AstrBot × ComfyUI 工作流输出与 QQ 命令手册

适用于 AstrBot ComfyUI Bridge **v7.4.1**。本文的 `output/` 指本机 ComfyUI 输出根目录 **`G:\ComfyUI\output\`**。插件数据目录下的 `outputs/` 用于短期回传缓存和远程归档。

动作迁移成片保存到 `output/videos/minimax_h3_motion_transfer/`，默认将首段一采、二采输出作为临时预览。视频转深度保存到 `output/videos/video_depth/`，两种深度处理方式各有文件名前缀。

通过插件提交普通视频时，按工作流写入 `output/videos/<工作流>/`。旧运行图会在提交时转换保存前缀，图集也能查看旧目录下的视频。直接在 ComfyUI 运行时，使用画布或 API 图自己保存的前缀。

H3 双采的正式成片仍进入接续项目库，`h3_long/` 继续存放拼接成片。本机直接运行双采 AstrBot 画布或 API 时，`#45`、`#46` 的永久保存开关仍开启，额外视频可写入 `output/videos/h3_dual/pass_1/` 或 `pass_2/`。通过 AstrBot 插件提交会关闭这两个节点的永久保存，由 `#50` 保存项目片段。

## 1. 先去哪里找结果

| 想找什么 | 目录 |
| --- | --- |
| 普通生成图、重绘图、细化图 | 默认进入 `output/animes/unevaluate/{SFW,NSFW}/`。同级有 `favourite`、`pass` 和 `hd`。待修复图在 `output/repair/` |
| Krea 2 与 MOSS 的生成图 | `output/real/unevaluate/{SFW,NSFW}/`。同级有 `favourite`、`pass` 和 `hd` |
| 控制图 | `output/controlnet/unevaluated/`、`favourite/` 或 `pass/` |
| PH3 生成图和编辑结果 | 与普通图片共用待评价目录，文件名以 `ph3_image_edit__` 开头 |
| 已整理的视频参考图片 | `output/video_resources/characters/`、`environments/` 或 `other/`，各分类下有 `SFW/` 和 `NSFW/` |
| 人物四视图拼图 | `output/video_resources/character_sheets/SFW/` 或同级 `NSFW/`，本机输出不可用时使用插件的 `outputs/` 根目录 |
| WAN、SVI、Lightning、H3 普通搜种及定稿 | `output/videos/<工作流>/`，H3 v3 的候选默认只生成临时预览 |
| H3 双采视频、接续片段和草稿 | `output/amiaomiao-h3-clips/<项目>/<片段ID>/`。工作台「接续控制台」可按项目查看 |
| H3 裁切得到的片段 | `output/amiaomiao-h3-segments/<项目>/` |
| H3 拼接完整成片 | `output/h3_long/<项目>/`，如 `output/h3_long/default/` |
| PixAI、WD14 的反推结果 | QQ 文字及工作台「反推记录」。记录保存在插件数据目录 `reverse_history/` |

例如，`output/videos/` 在本机就是 `G:\ComfyUI\output\videos\`。同步前，旧版普通视频可在 `output/video/`、`output/vedio/` 或 `output/vedios/` 下查找。已有的 H3 双采旧文件可在 `output/videos/h3_dual/` 或 `output/最终版万物皆可接续/` 下查找。已有旧版 PH3 图片可在 `output/images/ph3/` 或 `output/鸣潮画风测试/` 查找。

安装包的 `bridge/video_layout.json` 记录旧 `video/`、`vedio/`、`vedios/` 到 `videos/` 的迁移规则和七条视频工作流的子目录。解压安装包后，从根目录运行 `python scripts/migrate_video_layout.py G:\ComfyUI` 预览。停止 ComfyUI 后加 `--apply` 可创建子目录、合并旧目录内容，并同步这七条 ComfyUI AstrBot 画布和 API。已有的工作流子目录随迁移保留。根目录散落的旧视频和同批保存的首帧图按已知工作流前缀归位，无法归类的视频进入 `videos/legacy/`。重名时停止并返回冲突路径。

## 2. 各工作流的输出位置

### 图片与反推

AstrBot 提交的普通图片直接保存在 `unevaluate/SFW/` 或 `unevaluate/NSFW/`。每张最终结果只归档一份 PNG，控制图仍归入控制图集。在 SFW 下，自定义标签可指定一层子目录。归档文件名为 `工作流英文名__完整任务ID_图序号.png`，例如 `unevaluate/SFW/anima_t2i__0123456789abcdef0123456789abcdef_0001.png`。工作台按任务分组，完整任务 ID 在文件名中。

| QQ 简称 | 工作流 | 默认落点与文件名前缀 | 输入 |
| --- | --- | --- | --- |
| `t2i` | Anima T2I | 待评价，`anima_t2i` | 描述 |
| `i2i` | Anima I2I AIO | 待评价，`anima_i2i_aio` | QQ 附图或回复图；工作台允许无图 |
| `anima-detailer` | Anima Detailer | 待评价，`anima_detailer` | 参考图 |
| `detailer` | Detailer V40 | 待评价，`detailer_v40` | 参考图 |
| `v40` | Advanced Gemma V40 | 待评价，`advanced_gemma_v40` | 描述；参考图按所启用分支使用 |
| `wai` | WAI-Illustrious T2I | 待评价，`wai_illustrious_t2i` | 描述 |
| `sdxl` | SDXL Turbo | 待评价，`sdxl_turbo_t2i` | 描述 |
| `ph3` | PH3 图像编辑与生成 | 待评价，`ph3_image_edit` | 描述；多参考图用专属「H3 图片参考」槽 |
| `moss-ausboss` | MOSS Image AusBoss | Real 待评价，`moss_image_ausboss` | 描述或参考图，可指定换字区域 |
| `reverse` | Anima 图片反推 | 返回文字，原始输入和反推记录保存在插件数据目录的 `reverse_history/` | 附图或回复图，使用 `/comfy prompt` |

直接在 ComfyUI 打开 AstrBot 画布运行时，普通图片使用 `unevaluate/SFW/<工作流英文名>` 保存前缀，文件名由 ComfyUI 添加计数。Advanced Gemma V40 只由 `#501` 保存最终图，开启后置放大时同一节点保存放大结果。

WD14 使用同一类反推入口 `/comfy prompt wd14`，也可加序号，例如 `/comfy prompt wd14 2`。两种反推均会保存输入图、反推文字和预览缩略图，方便历史记录中查看。

### 视频

下表路径按保存前缀列出。最终文件名可带 ComfyUI 或节点追加的序号。**保存开关和本次启用的输出节点决定哪些文件真正落盘。** AstrBot 提交的视频合成任务关闭附带的首帧 PNG 和中间视频保存。

| QQ 简称 | 工作流 | 默认 ComfyUI 保存位置 | 输入和差异 |
| --- | --- | --- | --- |
| `wan-t2v` | WAN 2.2 文生视频 | `videos/wan22_t2v/wan22_t2v…mp4` | 描述 |
| `wan-i2v` | WAN 2.2 图生视频 | `videos/wan22_i2v/wan22_i2v…mp4` | 参考图和描述 |
| `svi` | WAN 2.2 SVI | `videos/wan22_svi_i2v/wan22_svi_i2v…mp4` | 参考图，可指定段数和原段号顺序 |
| `lightning` | WAN 2.2 Lightning 长视频 | `videos/wan22_lightning_long_i2v/wan22_lightning_long_i2v…mp4` | 参考图，可指定段数和原段号顺序 |
| `h3` | MiniMax H3 Seed Hunter | `videos/minimax_h3_seed_hunter/minimax_h3_seed_hunter_candidate_01…mp4`、`_02…mp4`、`_03…mp4` | 三路搜种，可选参考图 |
| `h3-final` | MiniMax H3 放大定稿 | `videos/minimax_h3_seed_final/minimax_h3_seed_final…mp4` | 填已选候选的实际种子，复用同一提示词和参考图 |
| `h3-v3` | MiniMax H3 Seed Hunter v3 | 定稿、续写等模式开启保存后用 `videos/minimax_h3_seed_hunter_v3/minimax_h3_seed_hunter_v3_final…mp4`。搜种候选默认只输出临时预览 | 先在工作台保存所需模式。搜种候选开启永久保存后，前缀为 `videos/minimax_h3_seed_hunter_v3/minimax_h3_seed_hunter_v3_candidate_01` 至 `03` |
| `h3-dual` | MiniMax H3 双采接续 | 项目库 `amiaomiao-h3-clips/<项目>/<片段ID>/`。只一采或草稿交付 `video_一采.mp4`，完整双采或补二采交付 `video_二采.mp4` | 从「接续控制台」查看及继续制作 |

AstrBot 提交的 H3 双采用项目库中的正式成片作为任务结果，视频合成节点提供临时预览。需要续写和补采的阶段资料仍在同一项目卡片上。工作台「图集 → 生成视频 → 接续项目库」可按项目、镜头和采样阶段播放原片，片段管理在「接续控制台」。独立裁切和拼接分别使用 `amiaomiao-h3-segments/` 和 `h3_long/`。PH3 的 AstrBot 任务和新版 AstrBot 画布均进入普通图片归档流程，直接运行画布时默认使用 SFW 路径。

## 3. QQ 指令怎么写

主入口为 `/comfy`，也可用 `/绘图`。常用格式如下。

```text
/comfy gen --wf <简称> [单次参数] <画面描述>
/comfy gen --wf <简称> --help
/comfy wf
/comfy wf use wai
/comfy wf check h3-dual
/comfy job result <8位任务短ID>
```

- `gen --wf` 只指定本次工作流，支持简称、编号或全名。工作台「命令添加」也可提交生成指令。`wf use` 为当前会话切换工作流。省略 `--wf` 使用当前选择。本机默认 Anima，无图走 T2I，附图或引用图可自动走 I2I AIO。
- `--wf t2v` 和 `--wf i2v` 是视频类型快捷入口，优先使用当前同类型工作流，再找配置的默认项。本机默认分别为普通 WAN 文生视频和图生视频。用 `wan-t2v` / `wan-i2v` 可以精确指定。
- 参考图优先取当前消息的附图，其次取引用消息。默认第一张，`--image 2` 选第二张。H3 双采的逐次图片、音频和视频参考，以及 PH3 的多图参考，使用「新建任务 → 简易添加」的专属槽。
- 支持 `--seed 42` 和 `--seed=42`。带空格的预设名、多项 LoRA 参数或负向词用英文引号括起。`--raw` 保留描述原文；归档标签仍按图片归档规则处理。工作流已保存的前缀、节点和 LoRA 设置仍可能影响实际生成。
- `--seed -1` 随机，`--seed 0` 有效。H3 双采上限为 `1125899906842624`；普通种子输入上限通常为 `9223372036854775807`。只有工作流支持的选项才生效，例如 `--negative "text, watermark"` 需要可改写的负向词输入。
- 个人提示词预设可用 `--preset 2` 或 `--preset "预设名称"`。管理员可用 `/comfy wf reload` 重读插件数据目录的工作流 API 文件。刚生成任务的 8 位短 ID 用于 `job result` 或收藏；普通图片文件名包含完整的 32 位任务 ID。

### 可直接复制的例子

```text
/comfy gen --wf t2i 1girl, rainy street, watercolor --raw
/comfy gen --wf wai portrait, soft lighting --lora "C1:0.85,S1:0.6" --raw
/comfy gen --wf ph3 character turnaround, four views --raw
/comfy gen --wf h3-dual 镜头缓慢靠近，人物抬头微笑
/comfy gen --wf h3 --seed 1000 a slow cinematic push-in --raw
/comfy gen --wf h3-final --seed 2000 a slow cinematic push-in --raw
```

上例从 `h3` 基准种子 1000 搜种，候选 1／2／3 分别对应 1000、2000、3000；示例选了候选 2。若使用 `h3-v3` 的专属定稿模式，按模式设置候选行、基准种子和二采种子。

以下命令要先附图或回复图片。

```text
/comfy gen --wf i2i 改成水彩 --denoise 0.55
/comfy gen --wf anima-detailer --face on detailed face --raw
/comfy gen --wf wan-i2v --image 2 镜头缓慢推进
/comfy gen --wf svi 镜头平移 --stages 3,1 --lora "3=high:动作模型:0.8"
/comfy gen --wf lightning 主体转头 --segments 2
/comfy prompt 2
```

`--segments N` 取前 N 段，`--stages 3,1` 按原段号先做第 3 段再做第 1 段，两项二选一。分段视频可用 `--frames`、`--fps`；其他视频的时长以各工作流工作台参数为准，H3 双采在简易添加的「生成设置」填秒数。

## 4. 图片从生成到收藏是怎么保存的

### 归档标签

默认进入 `unevaluate/SFW/`。工作台「新建任务」的简易添加与命令添加都可勾选「存入 NSFW 图集」，本次图片进 `unevaluate/NSFW/`。`[NSFW]` 和旧配置中的同类归档规则不再决定分类。通过 QQ 提交的图片使用 SFW 归档。

工作台「管理 → 图片归档」可设置默认文件夹及标签到目录的映射。比如设置标签 `风景` → 目录 `风景`，使用 `/comfy gen --wf t2i 雨夜街道 [风景]` 后可在 `unevaluate/SFW/风景/` 找到图片。目录名只填一层名称。PH3 同样按本次任务的图片分类写入待评价目录。

### 评价和收藏

| 操作 | 默认落点和行为 |
| --- | --- |
| 刚生成 | `unevaluate/SFW/…` 或 `unevaluate/NSFW/…` |
| 网页收藏 | 移到 `favourite/SFW/…` 或 `favourite/NSFW/…`，保留原分类、标签子目录和文件名 |
| 移入视频资源 | 在缩略卡或原图预览点「移入视频资源」，再选人物、环境或其他。原图移到对应 `video_resources/` 子目录，保留 SFW／NSFW 分类 |
| 网页跳过 | 移到 `pass/SFW/…` 或 `pass/NSFW/…` |
| 移入高清 | 移到 `hd/SFW/…` 或 `hd/NSFW/…`。这是整理已有图片，保留原尺寸。支持对照的 Detailer 结果可关联修复前原图 |
| QQ 收藏生成图 | 回复 Bot 回传的图后发送 `/comfy archive fav`，或用 `/comfy archive fav --job <短ID> --image 2`。同一用户在本会话中排在所选图前面的待评价图也会移入 `pass` |
| QQ 收藏普通引用图 | 保存到 `favourite/SFW/` 下，按内容识别重复 |
| QQ 收藏视频 | 回复视频后用 `/comfy archive fav`，或用 `/comfy archive fav --job <短ID> --video 2`。视频和旧版收藏使用 `Favorites/`，可用 `favorites_directory` 改位置 |

**`favourite` 与 `Favorites` 是两个不同的目录。** 前者用于新版生成图评价与普通引用图，后者是视频及旧版收藏默认位置。QQ 管理员可处理其他人的任务；普通用户只能移动本会话内自己的生成结果。

工作台「视频资源图集」可切换三类，选图弹窗也可直接浏览。需要重新归类时点「更换素材分类」，或在原图预览中移回收藏图集。

### 升级时的旧图迁移

插件首次初始化时会迁移待评价、收藏、Pass 和高清中的旧任务 ID 目录。已有索引的图保留任务与图片 ID、分类、评价状态、生成记录、缩略图及细化关联。无索引的旧图会以 `legacy_` 开头并作为手动图显示。迁移会核验原始内容。若遇到同名但内容不同的文件，会保留冲突目标与旧图。旧 H3 片段及视频可继续从原路径查找。

### 图片详情与筛选

点击图集中的图片进入详情。可查看生成时间、尺寸、格式、文件大小、SHA-256、工作流、种子、提示词预设、LoRA 及可读取的提示词。从图集选取参考图来重绘或细化时，插件会保留参考图的生成信息快照。本次的工作流、种子、配置和提示词照常记录。筛选可匹配本次或上游的工作流、工作流配置预设、提示词预设和 LoRA。

待评价和其他图片图集均可按时间切换最早或最新优先。缺少归档记录的手动图片使用文件修改时间。管理动作集中在「移动…」中，收藏和 Pass 保留快捷按钮，各图片图集都可单张确认删除。

从 v4.4.4 起，ComfyUI 在 AstrBot 等待结束后写出的标准 PNG，可在打开或刷新「待评价图片」时自动补建索引。插件根据已结束的任务记录核对保存目录和文件名，并读取原图及当时的生成参数。补建索引使用原路径和原文件名。

打开图片的「移动…」，可选择「当前图集 · 转为 SFW / NSFW」。操作只改变所选图片的分级目录，原图、生成信息和任务 ID 随图保留。同批次的其他图片可分别分级。

从 v4.4.1 起，电脑端在图片右侧展开本次生成信息。手机端默认折叠长信息，生成时间、尺寸和文件大小仍可直接看到。翻图与管理按钮固定在详情底部，多页时可用「跳页」直接选择页码。完整文件名、任务编号和 SHA-256 可在「文件信息」中查看。

从 v4.4.2 起，图集和选图弹窗按生成记录中的预设名称合并筛选。同名预设只显示一个筛选项，包含只有预设名称的历史记录。详情可查看记录的预设 ID，以及提交任务时工作流提示词输入中的完整正向和负向文本。预设改名或编辑后，图片归档里的名称和提示词快照仍可查阅。旧图继续从可用的任务记录或图片元数据读取提示词。

### 原图、缩略图和回传缓存

- 普通 `SaveImage` 输出通常是 PNG。评价归档按文件头识别 PNG、JPEG、WebP 或 GIF，按原字节移动或复制，保留分辨率和画质。`0001` 等序号用于任务内识别，与 ComfyUI 保存时追加的计数独立。
- `output/.astrbot-thumbnails/` 放网页列表用的 WebP 缩略图；大图下载取对应原图。插件数据目录的 `image_reviews/` 保存归档索引，`generation_metadata/` 保存生成记录，包括提交的工作流、种子等。
- 普通参考图上传到 ComfyUI 的 `input/astrbot_bridge/`。预处理产生的 ControlNet 控制图进入 `output/controlnet/unevaluated/`，可单独移到 `favourite` 或 `pass`。
- 升级后第一次启动会把原有待评价、收藏、Pass、高清目录迁入 `output/animes/`，保留文件名、排序和历史图片 ID。首次读取控制图集时会迁移旧的 `input/my_input/`。遇到非空目标目录或卷不可用时，插件保留并继续读取原目录。
- 工作台「待评价图片」合并 Animes、Real 和控制图，可按来源筛选。图集内点「观赏」可从当前页开始，沿筛选和排序跨页浏览。
- 本机配置单次最多回传 4 张图、1 个视频。工作流可生成更多结果，可在 `output/` 或工作台图集查看。本机图片回传按任务和图片序号定位已归档的原图。移动到收藏或高清图集后，仍可用 `/comfy job result <短ID>` 补发。归档失败或无法直接读取时使用 `outputs/` 的短期缓存，默认保留 24 小时。插件也会复用本机可读取的视频源文件。
- 连接远程 ComfyUI 时，节点保存的原件仍在远程 ComfyUI 的输出目录。本机插件通过接口取回副本，评价归档落到插件数据目录的 `outputs/unevaluate/`、`outputs/favourite/`、`outputs/pass/`、`outputs/hd/`、`outputs/repair/` 或 `outputs/video_resources/`。旧版收藏默认落到 `outputs/Favorites/`。

## 5. 找不到文件时按这个顺序查

1. 按第 2 节确认工作流类型、保存模式和节点。尤其确认 `h3-v3` 候选是否启用了永久保存，或在找的是 H3 项目片段、裁切结果还是拼接成片。
2. 图片评价后查对应分类目录。用工作台「任务队列 → 查看配置」或图集生成信息核对任务短 ID、工作流和预设，再用短 ID 搜索文件名。
3. 确认是本机还是远程 ComfyUI。如启动参数修改过 ComfyUI 的输出目录，核对实际节点写入位置，以及插件按 `anima_workspace/output` 读取本机图集的位置。
4. 使用自定义工作流时检查运行实例插件数据目录里的 `workflows/`。普通图片与视频保存节点的前缀可能在任务提交时改写，以「任务队列 → 查看配置」中的实际任务图为准。仅预览或使用其他自定义保存节点时，可从 ComfyUI 历史记录确认是否有永久输出。

本手册按插件的 `bridge/workflows/workflow.py`、`bridge/workflows/workflow_store.py`、`bridge/workflows/h3_toolbox.py`、`bridge/image_archive.py`、`bridge/video_library.py`、`bridge/service.py`，本机运行图和 H3 Toolbox 的片段库、裁切与拼接路径定义整理。更多选项可从插件内的 `user docs/COMMANDS.md`、`CONFIGURATION.md` 和 `H3_TOOLBOX.md` 查看。
