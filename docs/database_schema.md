# 持久数据结构

## v7.7.0 工作台持久记录

`workbench.sqlite3` 的 `records(kind,owner,id,created,detail,retry)` 保存工作台已结束任务和图片回收单。owner 是带 studio 前缀的账号摘要。按账号与类型分页，单页 20 条。仅支持重试的失败任务存储请求正文，可能含原始上传素材。历史与回收站无定时清理，手动移除。旧任务不推断归属。回收原图在输出根目录的 `.astrbot-trash/<随机ID>`，先保存文件和清单再移除原路径。恢复校验来源、内容和目标冲突。完整执行图和图集归档 JSON 仍沿用原路径。

## 图集读取索引（v7.4.2）

`bridge/gallery_index.py` 使用 Python 标准库 SQLite，在插件数据目录创建 `gallery_index.sqlite3`。表 `gallery_v1` 以文件路径 `path` 为主键，`version` 记录设备、文件标识、大小及纳秒级修改和状态时间，`payload` 保存任务归档 JSON 或手动图片的生成摘要。该文件可能包含本地路径和生成信息，按插件私有数据保管。

图集、待评价合并列表和筛选选项仍枚举实际目录，按文件版本命中索引。未命中就读取源文件，单条超过 256 KiB 不写入，每批最多 128 条，数据库增长上限为 512 MiB。移动或删除后的旧路径不会参与列表，缓存行可能保留到清理索引。数据库损坏、锁冲突或达到上限时回退读取原文件。停止插件后可删除索引重建。

归档变更、文件移动、复现和权限判断仍使用原始记录。共享排序、配置和工作流继续写 JSON。v7.5.0 在 `gallery_rows` 按目录、评级和相对路径增量同步时间排序列表。普通图集至少 48 张时用 SQL 分页，每次仍检查磁盘目录及归档版本。筛选、手动排序、精修关联、旧布局及待恢复输出回退原有路径。历史任务的生成摘要在筛选时按文件版本索引，完整执行图继续保留 JSON。

`lora_index.sqlite3` 与图集共用 `bridge/file_index.py`，保存模型头和按需计算的摘要，各库上限 512 MiB。插件停止后可删除上述两个索引库重建。删除页码库会清空短时浏览位置。

v5.4.0 将已继承的执行图、输出节点、输入摘要和每轮提示词保存到 `image_inheritance/<任务ID>/<图片序号>.json`，每条链最多 32 轮和 64 MiB。图片索引中的 `generation.inheritance` 以结果图序号保存轮次摘要，图集按该摘要筛选。继承后可以用中间结果的快照继续追溯。按档案锁先写快照再更新索引，删除图片文件继续保留历史执行记录。

v5.2.2 在 `gallery_orders/<图集>.json` 保存实例共享的 `{sort, ids}`。图集状态中的斜杠用双下划线表示。没有共享文件时，读取旧版 `gallery_orders/<账号摘要>/<图集>.json` 中最近修改的有效顺序并应用自定义排序。首次改动后原子写入共享文件，旧文件保留。旧版 `gallery_pages` 中的排序偏好保留供旧客户端读取。归档锁内按最新顺序核对拖动项和目标项。新图追加到已排序图片之后，离开图集的 ID 在读取时跳过，下次拖动保存时清除。

`task_memory/{sha256(username)}.json` 保存 `global` 的工作流与添加方式，以及各 `workflow:名称` 下的任务设置。v5.2.3 接受 `featureOverrides` 的布尔开关映射和 `lora-preset:<模型ID>` 的触发词预设名称。读取兼容旧版 `feature:<功能ID>` 和其他标量字段。服务器按账号保存，使用 `state_lock` 串行读写及原子替换，最多 200 组／5 MiB。图片文件与临时遮罩由图片草稿存储恢复。旧浏览器配置名称作为默认值，应用成功后写入账号记忆。

v3.23.0：generation.refinement 兼容增加 source_info，保存来源图片的安全展示元数据快照（id、rating、generation 的工作流／配置预设／提示词预设／LoRA／种子等）。明确选择时即捕获，图集自动匹配时捕获，在结果 remember 时深拷贝保存；没有来源信息不推断。旧数据读取时回退对应生成记录，不自动迁移。正向 source 关系仍是唯一事实来源，溯源按需扫描记录推导双向连接，支持多结果共享来源和任意深度连续修复，无反向列表写入一致性问题。detached 按结果索引标记失效边，历史边保留但不恢复移动联动。手动文件按来源摘要与相对位置形成内部稳定键以兼容移动后的 manual ID。

v3.20.0：运行图 astrbot.workflow_config 保存最后应用的配置名称。任务受理时快照到 Job.configuration.workflow_config，生成 metadata 和归档 generation 同步保存；图片列表的 generation.workflow_config 是可选字符串，缺省为无记录。名称作为当时使用的配置来源保留，单次参数覆盖不改变该来源，不根据现有配置反推旧图片，无数据迁移。

v3 新增 `regional_prompt_presets.json`：`{version:1,presets:{名称:{regions:[{text,strength},...],base_strength}}}`。最多 64 套、2 MB，按文件摘要处理并发冲突。遮罩不存入预设，由任务上传到 ComfyUI input，已提交图中记录各 LoadImage 文件名及三区文本。旧持久数据无需迁移。

当前插件使用 JSON、媒体文件和内存任务状态。源码中未发现用于插件记录的关系数据库或 SQL schema。以下路径以 AstrBot 插件数据目录为根，媒体根目录另行说明。

| 存储 | 标识与内容 | 证据 |
| --- | --- | --- |
| `generation_metadata/<job_id>.json` | 插件任务 ID、工作流、种子、状态、参考图 SHA-256、已提交 prompt、下游 prompt ID、已上传图片的节点摘要、种子映射及可用输出信息 | [service.py](../bridge/service.py) |
| `image_reviews/<任务 ID 前两位>/<job_id>.json` | 所有者、工作流、创建时间、相对目录、图片槽位、内容摘要及可选生成信息。每张图可保存原执行输出节点、参与实际输出的任务功能与 ControlNet 参数快照 | [image_archive.py](../bridge/image_archive.py) |
| `controlnet_assets/<asset_id>.json` | 按任务、分支和产物槽标识控制图，记录媒体摘要、来源摘要、预处理类型与评价状态 | [controlnet_archive.py](../bridge/controlnet_archive.py) |
| `task_drafts/<账号摘要>/<草稿键摘要>.json` | 内嵌面板按账号、工作流和添加方式原子覆盖图片草稿。单份沿用参考图请求总大小上限，每个账号最多四倍的单份上限。独立工作台沿用浏览器 IndexedDB。 | [studio_settings.py](../bridge/studio/studio_settings.py) |
| 图片媒体目录 | `unevaluate` 待评价、`favourite` 收藏、`pass` 通过，各有 `SFW` 和 `NSFW` 分类。可用本机 ComfyUI 输出目录，否则用插件输出目录 | [image_archive.py](../bridge/image_archive.py) |
| `workflows/` 和其他设置 JSON | API 图与工作流设置、会话选择、命令简称、QQ 超时、预设和各族 LoRA 设置 | [workflow_store.py](../bridge/workflows/workflow_store.py)、[studio_settings.py](../bridge/studio/studio_settings.py)、[lora_settings.py](../bridge/lora_settings.py) |

生成图标识为 `<job_id>:<序号>`，序号从 1 开始。手动放入的图片有独立的 `manual:...` 标识。评价通过移动原图表达状态，关联记录仍以任务 ID 找回。多 LoRA 按输出节点从生成图追溯，评价记录的 `generation.loras` 按图片槽位保存。旧评价记录在需要时读取生成追溯文件补足信息。

ControlNet 产物的媒体保存在 ComfyUI `input/my_input/{unevaluated,favourite,pass}/<asset_id>.<格式>`。生成档案可在每个输出图槽记录 `controlnets`，每个关系保留 ID、分支、类型和本次是否新建。文件状态迁移时保持 ID，保存目标媒体并校验后更新索引。旧评价记录可省略控制图关系。

参数布局保存在工作流 `astrbot.parameter_layout`，以版本、分类顺序和 `节点.字段` 顺序表示。布局保存与参数值修改分开，同名导入及命名配置保留已有布局。`workflow_layout_admissions.json` 记录已接纳的工作流名，首次升级保留既有排序，之后停机期间新放入的自定义图也能在首次读取时生成初始布局。

## LoRA 预览关联

各族 `lora_order*.json` 新增可选 `previews: {LoRA_ID: image_ID}`，与排序／分类／强度保存在同一个原子替换文件内。缺省为空；该关联按目录内稳定 ID 保存，不使用预览 URL 或图片二进制。旧版列表设置仍可读取，无需迁移。

## 高清成品状态（v3.10.0）

图片归档增加 `hd`，属于 REVIEW_STATES 和 GALLERY_STATES，目录 `hd/{SFW|NSFW}/…`。已有任务图片保持 `{job_id}:{index}` 标识，手动文件支持 `manual:hd:…`。状态仍由原图所在目录表示，不更改旧记录 schema；原图按原有摘要验证移动，任务与 LoRA 元数据不变。预设／LoRA 预览标识校验接受 manual:hd，图片查找枚举新状态。

## 永久反推记录

插件数据目录 `reverse_history/{UUID}.json` 保存 `id/prompt/source/created_at/suffix`；`{UUID}{suffix}` 保存输入原图独立副本，`{UUID}.thumb.jpg` 保存 480px 内缩略图。JSON 原子写入作为成功记录提交点；所有写入和删除使用同一锁，不设条数清理。列表按记录文件时间倒序分页。只删除请求 ID 对应的托管文件，其他目录／原图不受影响。新建目录按需生成，旧数据无需迁移。

## Detailer 原图关联（v3.12.0）

新 Detailer 记录增加可选 `generation.refinement:{input_id,suffix,source}`。input_id 使用结果任务 UUID；输入字节独立保存在 `image_reviews/detailer_inputs/{UUID}{suffix}`，缩略图为 `{UUID}.thumb.webp`。source 为 null 或 `{id,state,digest,relative}`，记录核验过的源图 ID、当时状态、SHA-256 及相对于状态根目录的路径；网页只返回 input_id/linked。

移入 hd 时保持源图原相对路径，因此生成记录 ID／LoRA／预设继续有效。联动移动在图集锁内先校验、复制两张图，再移除旧路径，失败回滚。HD 隐藏来源卡片依赖仍有高清结果及相同摘要的来源文件；快照用于预览和导出，不依赖来源仍存在。旧记录缺省无关联，不迁移或猜测历史来源。图集 ZIP 同时包含对应输入副本。

v3.19.0 兼容增加 refinement.detached 整数数组，记录已解除的图片索引（从 1 开始），缺省为空。不删除共享快照／来源元数据，其他结果仍可对照；列表、联动移动、来源隐藏与 ZIP 按有效索引判断。解除前验证当前结果及输入快照，必要时完整保留原图，之后原子写入索引；写失败清理本次新建原图。没有来源的上传输入在移入高清时保存至 hd/{rating}/detailer_inputs/{job_id}{suffix}，主列表隐藏，选图窗口可独立读取；旧的仅有快照记录在主动解除时保留该副本，无自动数据迁移。所有结果解除／移走／删除后来源恢复独立卡片，删除单图不级联。

## 模型下载状态（v3.15.0）

模型存在检查只读目录与 extra_model_paths.yaml，无索引落盘。下载历史为 ModelDownloads.jobs 的当前进程内记录（最多约 20 项），各用户仅能列出和取消自己的任务。临时模型位于目标目录 `.{文件名}.{UUID}.part`，完整后排他发布为目标名称；取消、失败、插件退出时清理。既有模型不覆盖，下载完成不自动修改工作流。断电等进程外强制终止可能留下 part 文件，不会被作为正式模型识别；本轮未迁移现有数据。

## 模型自定义链接（v3.16.0）

plugin_data/model_links.json 为 `{工作流名:{SHA256([name,folder]):{name,folder,links:[URL…]}}}`，UTF-8 JSON 原子写入，读写限制 8 MiB、revision 为文件字节摘要。无配置时沿用随包来源链接；显式空数组移除入口；配置与权重／工作流图独立，不变更随包来源清单或已核对下载 URL。按工作流导出使用带 format/version 的模型行列表，导入同模型合并。未命中的旧模型条目保存在配置文件中但不影响新图。

v3.17.0：model_links.json 中的模型项可附加 note（简介，最多 4000 字）。缺失为沿用既有说明，空字符串为显式清空；保存／导入缺失字段时保留当前自定义值。导出附带有效简介，仍兼容 version:1 链接配置，无需旧数据迁移。

## 浏览记忆（v7.5.0）

`page_memory.sqlite3` 的 `pages(owner, name, page, saved)` 按账号摘要与浏览位置组成主键。saved 为 Unix 秒。按配置有效期在访问时清理过期记录，每账号按时间保留最近 1000 项。旧版无时间戳的 JSON 页码忽略，下次保存长期选择时清理。长期偏好继续使用 `gallery_pages/{SHA256(username)}.json`，最大 5 MiB。

同一文件中的 `comfy-gallery-selection:` 键保存各入口的图集选项字符串。图集选择随账号恢复，和页码一起原子保存。既有仅含页码的文件可直接读取。
