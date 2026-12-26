import { controlAssetTitle, controlBranchTitle, controlTypeTitle, mountImageReviews, mountSelectedImage, splitGallerySource } from "./image_review.js";
import { mountPromptLibrary } from "./prompt_library.js";
import { mountVideos } from "./videos.js";
import { mountVideoTask } from "./video_task.js";
import { mountMossTask } from "./moss_task.js";
import { mountH3Media, readH3GalleryFile } from "./h3_media.js";
import { mountH3Prompt } from "./h3_prompt.js";
import { mountH3Toolbox } from "./h3_toolbox.js";
import { mountTaskFeatures } from "./task_features.js";
import { inPresetGroup, mountJobDetails, mountPresetRecommendations, mountPresetVariants, mountTaskPresets, mountTaskPresetVariants,
  presetGroupFilter, presetRecommendationRow } from "./task_inspect.js";
import { mountImageTaskCopy } from "./image_task_copy.js";
import { mountReverseHistory } from "./reverse_history.js";
import { mountModelCatalog } from "./model_catalog.js";
import { initializePageMemory, pageKey, readPage, savePage, readGallerySelection, saveGallerySelection } from "./page_memory.js";
import { createTaskMemory } from "./task_memory.js";

import { meter, mountTools, taskSummary } from "./workbench_tools.js";

import { studioNavigation } from "./navigation.js";
const remote = !window.AstrBotPluginView;
const bridge = meter(window.AstrBotPluginView || (await import("./remote.js")).bridge);
const get = (id) => document.getElementById(id);
const h3GalleryOptions = {galleryScope: "h3-media", title: "从图集导入 H3 参考图"};
const h3Toolbox = mountH3Toolbox({
  bridge, host: get("queue-h3-toolbox"),
  pickGalleryImages: (add) => imageReviews.pickResource("gallery", (selections) =>
    add(selections, selection => readH3GalleryFile(bridge, selection)), {
    ...h3GalleryOptions, gallery: "images/favourite", useControls: Boolean(studio.input_available), multiple: true,
  }),
  getPrompt: () => get("queue-positive").value,
  setPrompt: (text) => {
    const input = get("queue-positive");
    if (input.value === text) return;
    input.value = text;
    input.dispatchEvent(new Event("input", {bubbles:true}));
  },
  onChange: () => queueDraftSave(),
  status: (text, error) => setStatus("queue-h3-toolbox-status", text, error),
  submit: (payload) => bridge.apiPost("studio/queue", payload),
});
const h3Prompt = mountH3Prompt({
  download: downloadJson,
  bridge, host: get("queue-h3-prompt"), textarea: get("queue-positive"),
  onChange: () => queueDraftSave(),
  status: (text, error = false) => {
    const target = get("h3-prompt-status");
    target.textContent = text;
    target.classList.toggle("error", error);
  },
});
const h3Media = mountH3Media({
  bridge, host: get("queue-h3-media"),
  pickGallery: (select) => imageReviews.pickResource("gallery", select, {
    ...h3GalleryOptions, useControls: Boolean(studio.input_available),
  }),
  onChange: (items) => { h3Prompt.references(items); queueDraftSave(); },
  status: (text, error = false) => {
    const target = get("h3-media-status");
    target.textContent = text;
    target.classList.toggle("error", error);
  },
});
const kinds = { auto_image: "文生图 / 图生图", text_to_image: "文生图", image_to_image: "图生图", text_to_video: "文生视频", image_to_video: "图生视频", video_to_video: "视频处理", image_to_text: "图片反推" };
const loraCategories = { C: "人物", S: "风格", O: "其他" };
const waiWorkflow = "WAI-Illustrious_T2I_AstrBot";
const detailerWorkflow = "Detailer_V40_AstrBot";
const animaDetailerWorkflow = "Anima_Detailer_AstrBot";
const advancedV40 = "Advanced_Gemma_V40_AstrBot";
const sviWorkflow = "WAN22_SVI_I2V_AstrBot";
const lightningWorkflow = "WAN22_Lightning_Long_I2V_AstrBot";
const h3FullWorkflow = "MiniMax_H3_Seed_Hunter_V3_AstrBot";
const names = {
  Anima_T2I_AstrBot: "Anima T2I",
  [waiWorkflow]: "WAI-Illustrious T2I",
  [detailerWorkflow]: "Detailer V40",
  [animaDetailerWorkflow]: "Anima Detailer",
  [advancedV40]: "Advanced Gemma V40",
  Anima_I2I_AIO_AstrBot: "Anima I2I AIO",
  Anima_Reverse_AstrBot: "Anima 反推流",
  WAN22_T2V_AstrBot: "WAN 2.2 · 文生视频",
  WAN22_I2V_AstrBot: "WAN 2.2 · 图生视频",
  [sviWorkflow]: "WAN 2.2 SVI · 分段图生视频",
  [lightningWorkflow]: "WAN 2.2 Lightning · 长视频",
  MiniMax_H3_Seed_Hunter_AstrBot: "MiniMax H3 · Seed Hunter",
  MiniMax_H3_Seed_Final_AstrBot: "MiniMax H3 · 放大定稿",
  MiniMax_H3_Seed_Hunter_V3_AstrBot: "MiniMax H3 · Seed Hunter v3 完整版",
  MiniMax_H3_Dual_Continuation_AstrBot: "H3 双采接续",
  MiniMax_H3_Motion_Transfer_AstrBot: "MiniMax H3 · 动作迁移",
  Video_Depth_AstrBot: "视频转深度",
  PH3_Image_Edit_AstrBot: "PH3 图像编辑与生成",
  SDXL_Turbo_T2I_AstrBot: "SDXL Turbo",
  Krea2_T2I_AstrBot: "Krea 2 · 文生图与图像反推",
  Krea2_Moody_4K_HD_AstrBot: "Krea 2 Moody · 4K 高清",
  MOSS_Image_T2I_AstrBot: "MOSS Image · 文生图",
  MOSS_Image_AusBoss_AstrBot: "MOSS Image AusBoss · 生成与换字",
};
let studio;
let persona;
let presets;
let presetIndex = -1;
let loraOrder;
let loraTagId;
let loraTagDraft;
let loraTrashDraft;
let loraPreview = "";
let loraPreviewRequest = 0;
let selected;
let unsaved = [];
let loading = false;
const workflowConfigRoute = "studio/workflow/configs";
const animaRoute = (name) => name === studio.anima ? "anima" : "";
const workflowTitle = (name) => names[name] || name;
const titles = {
  weight_style: "风格权重", weight_composition: "构图权重", weight: "权重", weight_type: "权重类型",
  expand_style: "扩展风格", combine_embeds: "嵌入合并", embeds_scaling: "嵌入缩放",
  start_at: "开始比例", end_at: "结束比例", ipadapter_file: "IP-Adapter 模型",
  unet_name: "扩散模型", weight_dtype: "加载精度", clip_name: "文本编码器", vae_name: "VAE",
  seed: "种子", steps: "步数", cfg: "CFG", sampler: "采样器", scheduler: "调度器",
  sampler_name: "采样器", denoise: "降噪幅度", filename_prefix: "保存文件名前缀",
  text: "提示词", value: "数值", loras: "LoRA 列表", model_name: "模型", image: "参考素材",
  width: "宽度", height: "高度", length: "帧数", fps: "帧率", batch_size: "批量",
  desired_width: "目标宽度", desired_height: "目标高度", divisible_by: "尺寸对齐倍数",
  motion_latent_count: "继承动作潜帧", overlap: "重叠帧数", overlap_side: "重叠侧",
  overlap_mode: "重叠过渡方式", multiplier: "插帧倍数", ckpt_name: "模型权重",
  scale_by: "放大后缩放倍数", crf: "MP4 压缩质量（CRF）",
  save_metadata: "在视频中保留工作流元数据",
  lora_name: "LoRA 文件", strength_model: "模型强度", strength_clip: "文本编码器强度",
  aspect_ratio: "宽高比", megapixels: "百万像素", multiple: "尺寸倍数", grow_mask_by: "遮罩扩张",
  lllite_name: "LLLite 模型", strength: "强度", start_percent: "开始比例", end_percent: "结束比例",
  resolution: "预处理分辨率", upscale_by: "放大倍数", upscale: "放大倍数",
  tile_width: "分块宽度", tile_height: "分块高度", tile_size: "分块尺寸", tile_overlap: "分块重叠",
  artist_chain: "画师串", threshold: "置信度阈值",
  mode: "编码模式", "mode.text": "提示词", "mode.text_g": "CLIP G 提示词",
  "mode.text_l": "CLIP L 提示词", guide_size: "修复参考尺寸", max_size: "修复最大尺寸",
  noise_seed: "种子", shift: "Shift", start_at_step: "起始步", end_at_step: "结束步 / 切换步",
  model: "模型", device: "设备", config_override: "模型配置", threshold_mode: "阈值模式",
  general_threshold: "通用标签阈值", character_threshold: "角色标签阈值", copyright_threshold: "作品标签阈值",
  style_threshold: "风格标签阈值", meta_threshold: "元标签阈值", rating_threshold: "分级标签阈值",
  sort_by_confidence: "按置信度排序", character_first: "角色和作品优先", replace_underscore: "下划线转空格",
  include_style: "包含风格标签", include_meta: "包含元标签", include_rating: "包含分级标签",
  exclude_tags: "排除标签", tipo_model: "TIPO 模型", format: "扩写格式", nl_prompt: "扩写参考描述",
  ban_tags: "禁止扩写的标签", tag_length: "标签长度", nl_length: "描述长度", temperature: "温度",
  top_p: "Top P", min_p: "Min P", top_k: "Top K", delimiter: "标签与描述分隔符", expand_caption: "启用 TIPO 扩写",
};
const priority = ["aio", "22", "40", "48", "26", "67", "74", "77", "50", "507", "510"];
const parameterCategories = [
  "模型", "模型与编码器", "基础设置", "LoRA", "SVI 与 Lightning LoRA", "FP8 Lightning LoRA",
  "参考与构图", "参考图尺寸", "参考与续写", "LLLite 控制",
  "基础采样", "采样设置", "采样与阶段切换", "局部修复", "人脸修复", "眼部修复",
  "采样与放大", "放大与重采样", "放大与插帧", "色彩与滤镜", "提示词与输出", "输出", "视频输出",
];
const modelFields = /^(?:ckpt_name|unet_name|model_name(?:_\d+)?|vae_name|clip_name(?:_\d+)?|lora_name)$/;
const aioLayout = [
  ["基础设置", [
    ["扩散模型", ["aio.loader", "1758", "1077"]],
    ["文本编码器", ["1073"]],
    ["VAE", ["1074"]],
    ["负向提示词", ["1611"]],
  ]],
  ["参考与构图", [
    ["QQ 图片重绘", ["aio.latent", "118.denoise", "1424"]],
    ["文生图尺寸", ["aio.size", "1427", "1425", "1428"]],
    ["WD14 反推", ["aio.threshold"]],
  ]],
  ["LLLite 控制", [
    ["控制模式", ["aio.control"]],
    ["参考图与深度 LLLite", ["1038", "1370"]],
    ["Inpaint LLLite", ["1039"]],
  ]],
  ["LoRA", [
    ["人物 LoRA", ["aio.1846", "1846"]],
    ["画风质量 LoRA", ["aio.1850", "1850"]],
    ["动漫 LoRA", ["aio.1849", "1849"]],
    ["写实 LoRA", ["aio.1847", "1847"]],
    ["杂项 LoRA", ["aio.1848", "1848"]],
  ]],
  ["画师混合与加速", [
    ["画师混合", ["aio.artists", "1690", "1691"]],
    ["画师混合高级参数", ["1689"]],
    ["TeaCache", ["aio.teacache", "1076"]],
    ["SageAttention", ["aio.sage", "1687"]],
    ["生成后清理显存", ["aio.cleanup", "1011"]],
  ]],
  ["采样与放大", [
    ["主采样", ["118"]],
    ["放大方式", ["aio.upscale"]],
    ["Ultimate SD Upscale", ["279", "1665"]],
    ["RTX VSR", ["1818"]],
    ["VOSR2", ["1825", "1824"]],
  ]],
  ["输出", [["图片保存", ["1649"]]]],
];

function aioParameterGroups(fields) {
  const remaining = new Map(fields.map((field) => [`${field.node}.${field.name}`, field]));
  const categories = new Map();
  for (const [category, groups] of aioLayout) {
    const assigned = new Map();
    for (const [title, keys] of groups) {
      const members = [];
      for (const key of keys) {
        for (const [id, field] of remaining) {
          if (id !== key && field.node !== key) continue;
          members.push({ ...field, category, groupTitle: title });
          remaining.delete(id);
        }
      }
      if (members.length) assigned.set(title, members);
    }
    if (assigned.size) categories.set(category, assigned);
  }
  if (remaining.size) categories.set("其他参数", new Map([["", [...remaining.values()]]]));
  return categories;
}
let current;
let controls = new Map();
let switches = new Map();

const errorNotice = get("error-notice");
const successNotice = get("success-notice");
const unsavedActions = get("unsaved-actions");
let noticeTimer;
get("dismiss-error").addEventListener("click", () => { errorNotice.hidden = true; });

function setStatus(id, text, error) {
  const status = get(id);
  status.textContent = text;
  status.classList.toggle("error", error);
  if (error && text) {
    successNotice.hidden = true;
    errorNotice.dataset.source = id;
    errorNotice.hidden = false;
    unsavedActions.hidden = true;
    get("error-notice-text").textContent = text;
  } else if (errorNotice.dataset.source === id) {
    errorNotice.hidden = true;
    unsavedActions.hidden = true;
  }
}

function message(text, error = false) {
  setStatus("status", text, error);
}

function notify(text) {
  clearTimeout(noticeTimer);
  successNotice.textContent = text;
  successNotice.hidden = false;
  noticeTimer = setTimeout(() => { successNotice.hidden = true; }, 5500);
}

function completed(text) {
  message(text);
  notify(text);
}

function sviLoraEditor(field, container) {
  container.classList.add("wide");
  const h3 = field.editor === "h3-loras";
  const input = document.createElement("input");
  input.type = "hidden";
  input.value = JSON.stringify(field.value);
  const rows = document.createElement("div");
  rows.className = "svi-lora-rows";
  const add = document.createElement("button");
  add.type = "button";
  add.textContent = "添加 LoRA";
  const sync = () => {
    input.value = JSON.stringify([...rows.children].map((row) => {
      const [target, name, strength, clip] = row.children;
      return h3
        ? { name: name.value, enabled: target.checked, model: strength.valueAsNumber, clip: clip.valueAsNumber }
        : { phase: target.value, name: name.value, strength: strength.valueAsNumber };
    }));
    add.disabled = !field.choices.length || rows.children.length >= 16;
    input.dispatchEvent(new Event("input", { bubbles: true }));
  };
  const addRow = ({ phase = "high", name = "", strength = 1, enabled = true, model = 1, clip = 1 } = {}) => {
    const row = document.createElement("div");
    row.className = "svi-lora-row";
    const target = document.createElement(h3 ? "input" : "select");
    if (h3) {
      row.classList.add("h3-lora-row");
      target.type = "checkbox";
      target.checked = enabled;
      target.setAttribute("aria-label", "启用 LoRA");
    } else {
      target.setAttribute("aria-label", "LoRA 作用阶段");
      target.add(new Option("高噪声", "high"));
      target.add(new Option("低噪声", "low"));
      target.add(new Option("高低噪声", "both"));
      if (field.node === "svi") {
        target.add(new Option("仅 SVI 高噪声", "svi-high"));
        target.add(new Option("仅 Lightning 高噪声", "lightning-high"));
      }
      target.value = phase;
    }
    const file = document.createElement("select");
    file.setAttribute("aria-label", "LoRA 文件");
    file.add(new Option("选择视频 LoRA", ""));
    for (const choice of field.choices) file.add(new Option(choice.replaceAll("\\", "/"), choice));
    if (name && !field.choices.includes(name)) file.add(new Option(`${name}（当前不可用）`, name));
    file.value = name;
    const weight = document.createElement("input");
    weight.type = "number";
    weight.step = "any";
    weight.value = h3 ? model : strength;
    weight.setAttribute("aria-label", h3 ? "模型强度" : "LoRA 强度");
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "移除";
    remove.addEventListener("click", () => { row.remove(); sync(); });
    row.addEventListener("input", sync);
    row.append(target, file, weight);
    if (h3) {
      const clipWeight = weight.cloneNode();
      weight.title = "模型强度";
      clipWeight.value = clip;
      clipWeight.title = "CLIP 强度";
      clipWeight.setAttribute("aria-label", "CLIP 强度");
      row.append(clipWeight);
    }
    row.append(remove);
    rows.append(row);
  };
  for (const row of field.value) addRow(row);
  add.disabled = !field.choices.length || rows.children.length >= 16;
  add.addEventListener("click", () => { addRow(); sync(); });
  container.append(field.label, rows, add, input);
  controls.set(`${field.node}.${field.name}`, { field, input, original: input.value, name: field.label });
  return container;
}

function fieldControl(field, registry = controls) {
  const label = document.createElement(field.editor ? "div" : "label");
  label.className = "field";
  const name = field.label || (field.node === "aio" && field.kind === "BOOLEAN" ? "启用"
    : field.node === "aio" || field.name === "value" ? field.title
    : field.class_type === "CLIPVisionLoader" && field.name === "clip_name" ? "CLIP Vision 模型" : titles[field.name] || field.name);
  const source = document.createElement("small");
  source.textContent = ["aio", "svi", "lightning"].includes(field.node) ? "" :
    (name === field.title || field.title === field.groupTitle ? "" : field.title + " · ")
    + `#${field.node}` + (field.active ? "" : " · 旁路");
  source.hidden = !source.textContent;
  label.dataset.active = String(field.active);
  label.dataset.layoutField = `${field.node}.${field.name}`;
  label.dataset.layoutTitle = name;
  label.dataset.search = [field.category, name, field.title, field.name, `#${field.node}`]
    .join(" ").toLowerCase();
  if (field.editor === "svi-loras" || field.editor === "h3-loras") return sviLoraEditor(field, label);
  const input = document.createElement(field.kind === "select" ? "select"
    : field.multiline || field.kind === "json" ? "textarea" : "input");
  if (field.kind === "select") {
    field.choices.forEach((value, index) => input.add(new Option(field.choice_labels?.[value] ?? String(value), String(index))));
    const index = field.choices.indexOf(field.value);
    if (index < 0) input.add(new Option(String(field.value) + "（当前不可用）", "-1", true, true));
    else input.value = String(index);
  } else if (field.kind === "BOOLEAN") {
    input.type = "checkbox";
    input.checked = field.value;
    if (field.node === "aio") input.setAttribute("aria-label", `启用 ${field.title}`);
  } else if (field.kind === "json") {
    input.rows = 4;
    input.value = JSON.stringify(field.value, null, 2);
  } else {
    input.value = field.value ?? "";
    if (field.placeholder) input.placeholder = field.placeholder;
    if (field.kind === "FLOAT") {
      input.type = "number";
      input.step = "any";
      if (field.min != null) input.min = field.min;
      if (field.max != null) input.max = field.max;
    } else if (field.kind === "INT") {
      input.inputMode = "numeric";
      input.pattern = "-?[0-9]+";
    }
  }
  if (input.tagName === "TEXTAREA") label.classList.add("wide");
  if (field.kind === "BOOLEAN") {
    const toggle = document.createElement("span");
    toggle.className = "parameter-toggle";
    toggle.append(input, name);
    label.append(toggle, source);
  } else {
    label.append(name, source, input);
  }
  if (field.editor === "trained-lora-stack") label.insertBefore(trainedLoraEditor(field, input), input);
  if (field.name === "loras") {
    const help = document.createElement("small");
    help.textContent = '例如 [{"name":"LoRA 文件名","strength":0.8,"active":true}]';
    label.append(help);
  }
  registry.set(`${field.node}.${field.name}`, { field, input, original: input.value, name });
  return label;
}

function trainingVersionLabel(version) {
  return version.step == null ? version.id.split("/").at(-1)
    : `${version.step} 步${version.numbered ? "" : " · 保存版"}`;
}

function trainingVersionOptions(select, entry, defaultLabel) {
  select.replaceChildren(...(defaultLabel ? [new Option(defaultLabel, "")] : []));
  for (const version of entry.versions) {
    const filename = version.id.split("/").at(-1);
    const status = (entry.recommended_version === version.id ? " · 推荐" : "")
      + (version.trashed ? " · 垃圾堆" : "") + (version.registered === false ? " · 未注册" : "");
    const option = new Option(trainingVersionLabel(version) + status, version.id);
    option.title = filename;
    select.add(option);
  }
}

function selectTrainingVersion(select, entry, value) {
  trainingVersionOptions(select, entry);
  if (value && !entry.versions.some(version => version.id === value)) {
    select.add(new Option(`已失效 · ${value.split("/").at(-1)}`, value));
  }
  select.value = value || entry.default_version;
}

function trainedLoraEditor(field, input) {
  const details = document.createElement("details");
  details.className = "trained-lora-editor";
  const summary = document.createElement("summary");
  summary.textContent = "选择自训版本";
  const picker = document.createElement("div");
  picker.className = "queue-lora-picker";
  const projectLabel = document.createElement("label");
  const versionLabel = document.createElement("label");
  projectLabel.className = versionLabel.className = "field";
  const projects = document.createElement("select");
  const versions = document.createElement("select");
  const apply = document.createElement("button");
  const status = document.createElement("small");
  status.setAttribute("role", "status");
  apply.type = "button";
  apply.textContent = "应用";
  apply.disabled = true;
  projectLabel.append("训练项目", projects);
  versionLabel.append("步数", versions);
  picker.append(projectLabel, versionLabel, apply);
  details.append(summary, picker, status);
  let entries;
  details.addEventListener("toggle", async () => {
    if (!details.open || entries) return;
    status.textContent = "正在读取训练项目…";
    try {
      const result = await bridge.apiGet("studio/queue/loras", {workflow: field.workflow, scope: "configuration"});
      entries = result.entries.filter(entry => entry.versions?.length);
      projects.replaceChildren(new Option("请选择", ""), ...entries.map(entry => new Option(entry.title, entry.id)));
      status.textContent = entries.length ? "" : "当前 LoRA 目录没有匹配的训练项目。";
    } catch (error) {
      status.textContent = error.message;
    }
  });
  const activeProject = () => entries?.find(entry => entry.id === projects.value);
  projects.addEventListener("change", () => {
    const entry = activeProject();
    if (entry) selectTrainingVersion(versions, entry);
    else versions.replaceChildren();
    apply.disabled = !entry;
    status.textContent = "";
  });
  apply.addEventListener("click", () => {
    const entry = activeProject();
    if (!entry || !versions.value) return;
    try {
      const rows = JSON.parse(input.value);
      if (!Array.isArray(rows) || rows.some(row => typeof row?.lora !== "string")) {
        throw new Error("请先修正 LoRA 列表格式。");
      }
      const folderOf = name => name.replaceAll("\\", "/").split("/").slice(0, -1).join("/");
      const folder = folderOf(versions.value);
      const row = {
        on: true, lora: versions.value, strength: entry.default_strength, strengthTwo: 0, training_project: entry.id,
      };
      const index = rows.findIndex(item => folderOf(item.lora) === folder);
      if (index < 0) rows.push(row);
      else rows[index] = row;
      input.value = JSON.stringify(rows, null, 2);
      input.dispatchEvent(new Event("input", {bubbles: true}));
      status.textContent = entry.versions.find(version => version.id === versions.value)?.registered === false
        ? "已填入。使用前请注册 AI Toolkit 目录并重启 ComfyUI。"
        : "已填入 LoRA 列表，保存配置后生效。";
    } catch (error) {
      status.textContent = error.message;
    }
  });
  return details;
}

function parameterGroup(fields, title = "", branchId) {
  const group = document.createElement("div");
  group.className = title ? "parameter-group repair-group" : "parameter-group";
  if (title && !branchId && fields.length > 0 && fields.length <= 3 && fields.every(
    (field) => !field.editor && !field.multiline && ["INT", "FLOAT", "BOOLEAN", "select"].includes(field.kind)
  )) group.classList.add("parameter-group-compact");
  group.dataset.search = title.toLowerCase();
  group.dataset.layoutTitle = title || fields[0]?.title || "参数";
  if (title) {
    const heading = document.createElement("div");
    heading.className = "repair-heading";
    const label = document.createElement("h3");
    label.textContent = title;
    heading.append(label);
    if (branchId) group.dataset.branch = branchId;
    if (switches.has(branchId)) {
      const original = switches.get(branchId).input;
      const toggle = document.createElement("label");
      toggle.className = "toggle";
      const input = document.createElement("input");
      input.type = "checkbox";
      input.checked = original.checked;
      input.setAttribute("aria-label", `启用 ${title}`);
      input.addEventListener("change", () => {
        original.checked = input.checked;
        original.dispatchEvent(new Event("change", { bubbles: true }));
      });
      original.addEventListener("change", () => { input.checked = original.checked; });
      toggle.append(input, "启用");
      heading.append(toggle);
    }
    group.append(heading);
    if (branchId === "7") {
      const note = document.createElement("small");
      note.textContent = "控制局部检测与重绘。图片归档由归档规则决定。";
      group.append(note);
    }
  }
  const grid = document.createElement("div");
  grid.className = "grid parameter-grid";
  for (const field of fields) grid.append(fieldControl(field));
  group.append(grid);
  if (!title) {
    const empty = document.createElement("small");
    empty.className = "parameter-dormant";
    empty.textContent = "此分类当前只有旁路参数。";
    group.append(empty);
  }
  return group;
}

function parameterCategory(field) {
  const type = field.class_type ?? "";
  if (field.category === "提示词与输出" && modelFields.test(field.name)) return "模型";
  if (field.category) return field.category;
  if (/LoraLoader/i.test(type)) return "LoRA";
  if (/controlnet|^LoadImage/i.test(type)) return "参考与构图";
  if (/checkpointloader|unetloader|cliploader|vaeloader/i.test(type) || modelFields.test(field.name)) return "模型";
  if (/FaceDetailer|DetailerFor/i.test(type)) return "局部修复";
  if (/upscal/i.test(type)) return "采样与放大";
  if (/sampler|scheduler/i.test(type)) return "基础采样";
  if (/saveimage|savevideo|videocombine/i.test(type)) return "输出";
  if (/textencode|conditioning|^Empty.*Latent/i.test(type)) return "参考与构图";
  return "全部参数";
}

function renderFields(fields, repairBranches, order, retainOpen, isAio, layout) {
  const container = get("nodes");
  const expanded = retainOpen ? new Map([...container.children].map((card) => [
    card.dataset.category, card.dataset.openBeforeSearch ?? String(card.open),
  ])) : new Map();
  const aioGroups = isAio ? aioParameterGroups(fields) : null;
  const categories = new Map();
  const rank = new Map(order.map((node, index) => [node, index]));
  const defaultRank = (field) => (rank.get(field.node) ?? order.length) - Number(modelFields.test(field.name)) * (order.length + 1);
  const sorted = [...fields].sort((a, b) => defaultRank(a) - defaultRank(b));
  for (const field of sorted) {
    const name = parameterCategory(field);
    if (!categories.has(name)) categories.set(name, []);
    categories.get(name).push({ ...field, category: name });
  }
  if (repairBranches.length && !categories.has("局部修复")) categories.set("局部修复", []);
  container.replaceChildren();
  const categoryOrder = aioGroups ? aioGroups.keys() : new Set([...parameterCategories, ...categories.keys()]);
  for (const name of categoryOrder) {
    if (!(aioGroups || categories).has(name)) continue;
    const card = document.createElement("details");
    card.className = "parameter-card";
    card.dataset.category = name;
    card.open = expanded.has(name) ? expanded.get(name) === "true" : container.children.length === 0;
    const summary = document.createElement("summary");
    const count = document.createElement("span");
    count.className = "parameter-count";
    summary.append(name, count);
    const groups = document.createElement("div");
    groups.className = "parameter-groups";
    card.append(summary, groups);
    const categoryFields = categories.get(name);
    if (aioGroups) {
      for (const [title, members] of aioGroups.get(name)) {
        const group = parameterGroup(members, title);
        if (name === "LoRA") group.classList.add("lora-parameter-group");
        groups.append(group);
      }
    } else if (name === "局部修复" && repairBranches.length) {
      const branchIds = new Set(repairBranches.map((branch) => branch.id));
      for (const branch of repairBranches) {
        const members = categoryFields.filter((field) => field.repair_group === branch.id);
        if (members.length || switches.has(branch.id)) groups.append(parameterGroup(members, branch.title, branch.id));
      }
      const shared = categoryFields.filter((field) => !branchIds.has(field.repair_group));
      if (shared.length) groups.append(parameterGroup(shared, "共用修复设置"));
    } else {
      const nodeGroups = new Map();
      for (const field of categoryFields) {
        if (!nodeGroups.has(field.node)) nodeGroups.set(field.node, []);
        nodeGroups.get(field.node).push(field);
      }
      if (nodeGroups.size === 1) {
        groups.append(parameterGroup(categoryFields));
      } else {
        for (const members of nodeGroups.values()) {
          const title = members[0].title || members[0].class_type || `#${members[0].node}`;
          groups.append(parameterGroup(members.map((field) => ({ ...field, groupTitle: title })), title));
        }
      }
    }
    container.append(card);
  }
  if (layout) {
    applyParameterLayout(layout);
    if (!retainOpen) {
      for (const [index, card] of [...container.children].entries()) card.open = index === 0;
    }
  }
  get("parameter-layout-open").hidden = !fields.length;
}

function applyParameterLayout({ categories, fields }) {
  const container = get("nodes");
  const categoryRanks = new Map(categories.map((category, index) => [category, index]));
  const fieldRanks = new Map(fields.map((id, index) => [id, index]));
  const rankField = (field) => fieldRanks.get(field.dataset.layoutField) ?? fields.length;
  const rankGroup = (group) => Math.min(fields.length, ...[...group.querySelector(".parameter-grid").children].map(rankField));
  const rankCategory = (card) => categoryRanks.get(card.dataset.category)
    ?? categories.length + Math.min(fields.length, ...[...card.querySelectorAll("[data-layout-field]")].map(rankField));
  const cards = [...container.children].sort((a, b) => rankCategory(a) - rankCategory(b));
  for (const card of cards) {
    const groups = [...card.querySelectorAll(".parameter-group")].sort((a, b) => rankGroup(a) - rankGroup(b));
    for (const group of groups) {
      const grid = group.querySelector(".parameter-grid");
      grid.append(...[...grid.children].sort((a, b) => rankField(a) - rankField(b)));
    }
    card.querySelector(".parameter-groups").append(...groups);
  }
  container.append(...cards);
}

const layoutDialog = get("parameter-layout-dialog");
const saveLayout = get("parameter-layout-save");
let layoutDraft;
let layoutCategory;
let layoutGroup;

function currentParameterLayout() {
  return [...get("nodes").children].map((card) => ({
    id: card.dataset.category,
    title: card.dataset.category,
    groups: [...card.querySelectorAll(".parameter-group")].map((group, index) => ({
      id: String(index),
      title: group.dataset.layoutTitle,
      fields: [...group.querySelector(".parameter-grid").children].map((field) => ({
        id: field.dataset.layoutField,
        title: field.dataset.layoutTitle,
        detail: field.dataset.layoutField,
      })),
    })).filter(({ fields }) => fields.length),
  }));
}

function renderLayoutEditor() {
  const groups = layoutCategory?.groups ?? [];
  const lists = [
    ["categories", layoutDraft, layoutCategory, (row) => {
      layoutCategory = row;
      layoutGroup = row.groups[0];
    }],
    ["groups", groups, layoutGroup, (row) => { layoutGroup = row; }],
    ["fields", layoutGroup?.fields ?? [], null, null],
  ];
  for (const [id, items, selectedRow, select] of lists) {
    const list = get(`parameter-layout-${id}`);
    renderOrderList(list, items, {
      locked: false, pointer: true, empty: "没有可调整的项目。",
      selectedIndex: items.indexOf(selectedRow),
      onSelect: select && ((index) => {
        select(items[index]);
        renderLayoutEditor();
        list.children[index]?.querySelector(".order-name").focus();
      }),
      onMove: (from, to) => {
        const [row] = items.splice(from, 1);
        items.splice(to, 0, row);
        renderLayoutEditor();
        const actions = list.children[to].querySelectorAll(".order-actions button");
        const movedForward = from < to;
        const preferred = actions[Number(movedForward)];
        (preferred.disabled ? actions[Number(!movedForward)] : preferred).focus();
        saveLayout.disabled = false;
        get("parameter-layout-status").textContent = "布局有未保存的改动。";
      },
    });
  }
}

get("parameter-layout-open").addEventListener("click", () => {
  if (loading || get("save").disabled) return;
  layoutDraft = currentParameterLayout();
  layoutCategory = layoutDraft[0];
  layoutGroup = layoutCategory?.groups[0];
  saveLayout.disabled = true;
  get("parameter-layout-status").textContent = "";
  renderLayoutEditor();
  layoutDialog.showModal();
});

layoutDialog.addEventListener("cancel", (event) => {
  if (get("parameter-layout-close").disabled) event.preventDefault();
});
saveLayout.addEventListener("click", async () => {
  const close = get("parameter-layout-close");
  const status = get("parameter-layout-status");
  const layout = {
    version: 1,
    categories: layoutDraft.map(({ id }) => id),
    fields: layoutDraft.flatMap(({ groups }) => groups.flatMap(({ fields }) => fields.map(({ id }) => id))),
  };
  const lists = [...layoutDialog.querySelectorAll("ol")];
  for (const list of lists) list.inert = true;
  loading = close.disabled = saveLayout.disabled = true;
  status.textContent = "正在保存布局…";
  try {
    const result = await bridge.apiPost("studio/workflow/layout", {
      workflow: current.workflow, revision: current.revision, parameter_layout: layout,
    });
    current.revision = result.revision;
    current.parameter_layout = result.parameter_layout;
    applyParameterLayout(result.parameter_layout);
    layoutDialog.close();
    notify("参数布局已保存。");
  } catch (error) {
    status.textContent = error.message;
    saveLayout.disabled = false;
  } finally {
    loading = close.disabled = false;
    for (const list of lists) list.inert = false;
  }
});

function updateBranchSummary() {
  const entries = [...switches.values()];
  const count = entries.filter(({ input }) => input.checked).length;
  const unsaved = entries.some(({ input, enabled }) => input.checked !== enabled);
  get("branch-summary").textContent = `分支开关 · ${count} 项已选${unsaved ? " · 未保存" : ""}`;
}

function renderOutputLocation(id, output) {
  const note = get(id);
  note.hidden = !output;
  note.textContent = output ? `默认输出目录 ${output.path}。${output.note || ""}` : "";
}

function render(data, workflow = selected) {
  const sameWorkflow = current?.workflow === data.workflow;
  const anima = Boolean(animaRoute(data.workflow));
  const illustrious = data.workflow === waiWorkflow;
  const reverse = data.kind === "image_to_text";
  get("workflow-title").textContent = workflowTitle(data.workflow);
  renderOutputLocation("workflow-output-note", data.output_location ?? workflow?.output_location);
  get("workflow-kind").textContent = kinds[data.kind || workflow?.kind] || "工作流";
  const note = get("workflow-note");
  note.textContent = data.requires_image ? (anima && data.reference_source === "auto"
    ? "未设置可用的面板参考图，生成时请在 QQ 附图或引用图片。"
    : "需要 QQ 附图或引用图片。")
    : data.workflow.startsWith("WAN22_") ? "高、低噪声阶段的共享步数和切换步会同步保存。" : "";
  if (data.workflow === sviWorkflow) {
    note.textContent = "在 QQ 附图或引用图片后发送 /comfy gen --wf svi。段号顺序留空时使用前 N 段；每段可独立追加提示词和 LoRA。";
  }
  if (data.workflow === lightningWorkflow) {
    note.textContent = "在 QQ 附图或引用图片后发送 /comfy gen --wf lightning。最多四段，段号顺序留空时使用前 N 段。";
  }
  if (data.workflow === studio.anima_image) note.textContent = "QQ 附图或引用图后，用 /comfy gen --wf i2i 重绘。多张图可加 --image 2。遮罩重绘请发送保留透明通道的 PNG，透明区域为重绘区域。";
  if (reverse) {
    note.textContent = "在 QQ 附图或回复图片后发送 /comfy prompt，也可以说「帮我反推这张图的提示词」。默认使用 PixAI。";
    if (!data.fields.some((field) => field.node === "416" && field.name === "model")) {
      note.textContent += " 请先在本机 ComfyUI 安装 PixAITaggerPlus 和 PixAI 模型。";
    }
    if (!data.fields.some((field) => field.node === "400" && field.name === "tipo_model")) {
      note.textContent += " 启用 TIPO 扩写前需安装 TIPO 节点和本地 GGUF 模型。";
    }
  }
  note.textContent = note.textContent.trim();
  note.hidden = !note.textContent;
  for (const id of ["reference-settings", "sync", "branch-dependencies"]) {
    get(id).hidden = !anima;
  }
  const taskBranches = new Set((data.task_features ?? workflow?.task_inputs?.features ?? []).map(feature => feature.workflow_branch));
  const settingsBranches = data.branches.filter(branch => !taskBranches.has(branch.id));
  get("anima-branches").hidden = !settingsBranches.length && !anima;
  get("workflow-branch-switches").hidden = !settingsBranches.length;
  get("workflow-task-features-note").hidden = !taskBranches.size;
  const v40 = [advancedV40, detailerWorkflow, animaDetailerWorkflow].includes(data.workflow);
  if (v40 && data.image_inputs) {
    const summary = studio.workflows.find((item) => item.name === data.workflow);
    if (summary) Object.assign(summary, { requires_image: data.requires_image, image_inputs: data.image_inputs });
  }
  get("dormant-control").hidden = !anima && !illustrious && !v40;
  if (!sameWorkflow) {
    get("show-dormant").checked = v40;
    get("filter").value = "";
  }
  get("reference-source").value = data.reference_source || "qq";
  get("reference-source").disabled = data.workflow === studio.anima_image;
  get("branch-report").hidden = true;
  get("branch-check-status").textContent = "";
  get("branch-models").textContent = "";
  controls = new Map();
  switches = new Map();
  get("prefix-setting").hidden = reverse;
  get("prompt-settings-title").textContent = reverse ? "TIPO 种子" : "提示词与种子";
  get("seed-note").textContent = reverse ? "仅在启用 TIPO 扩写时生效。随机模式每次使用新种子。"
    : "随机模式每次生成使用新种子。负向提示词与种子数值可在下方调整。";
  get("prefix").value = data.positive_prefix;
  get("fixed").checked = data.use_canvas_seed;
  get("sweep-lora-setting").hidden = !Object.hasOwn(data, "sweep_lora_family");
  const sweepFamily = get("sweep-lora-family");
  const directories = data.sweep_lora_directories ?? [];
  sweepFamily.replaceChildren(...directories.map((name) => new Option(name, name)));
  if (data.sweep_lora_optional) sweepFamily.prepend(new Option("未配置 LoRA 目录", ""));
  if (data.sweep_lora_family && !directories.includes(data.sweep_lora_family)) {
    const missing = new Option(data.sweep_lora_family + "（文件夹不可用）", data.sweep_lora_family);
    missing.disabled = true;
    sweepFamily.add(missing);
  }
  sweepFamily.value = data.sweep_lora_family || "";
  get("branches").replaceChildren();
  const categories = new Map();
  for (const branch of settingsBranches) {
    if (!categories.has(branch.category)) {
      const details = document.createElement("details");
      const summary = document.createElement("summary");
      summary.textContent = branch.category;
      const grid = document.createElement("div");
      grid.className = "grid";
      if (branch.category === "局部修复") grid.classList.add("repair-switches");
      details.append(summary, grid);
      get("branches").append(details);
      categories.set(branch.category, grid);
    }
    const label = document.createElement("label");
    label.className = "toggle";
    const input = document.createElement("input");
    input.type = "checkbox";
    input.checked = branch.enabled;
    switches.set(branch.id, { input, enabled: branch.enabled, title: branch.title });
    label.append(input, branch.title.replace(/^(?:Enable\s+)+/i, ""));
    categories.get(branch.category).append(label);
  }
  updateBranchSummary();
  const order = anima ? priority : reverse ? ["416", "caption", "400", "444"] : ["7", "13", "1", "2", "3", "6", "5", "10", "11"];
  renderFields(
    data.fields.map((field) => {
      if (field.editor === "svi-loras") return { ...field, choices: data.svi_lora_files };
      return taskBranches.has(field.repair_group) ? { ...field, active: true } : field;
    }),
    data.branches.filter((branch) => branch.category === "局部修复" &&
      (!taskBranches.has(branch.id) || data.fields.some(field => field.repair_group === branch.id))),
    order, sameWorkflow, data.workflow === studio.anima_image, data.parameter_layout,
  );
  filterFields();
  current = data;
  if (!sameWorkflow) renderWorkflowAlias();
  updateUnsaved();
}

async function checkBranches() {
  const button = get("check-branches");
  const status = get("branch-check-status");
  button.disabled = true;
  get("branch-report").hidden = true;
  get("branch-models").textContent = "";
  status.textContent = "正在检查已保存的分支配置…";
  try {
    const result = await bridge.apiGet(animaRoute(current.workflow) + "/branches");
    if (result.revision !== current.revision) {
      status.textContent = "工作流有更新，请刷新页面后重新检查。";
      return;
    }
    const labels = { ready: "依赖检查通过", blocked: "暂不可用", idle: "需搭配其他分支" };
    const tbody = get("branch-rows");
    tbody.replaceChildren();
    for (const branch of result.branches) {
      const row = tbody.insertRow();
      row.insertCell().textContent = branch.title + (branch.enabled ? "（已启用）" : "（旁路）");
      const resultCell = row.insertCell();
      resultCell.textContent = labels[branch.status];
      resultCell.dataset.state = branch.status;
      if (branch.detail) {
        const detail = document.createElement("small");
        detail.textContent = branch.detail;
        resultCell.append(detail);
      }
      row.insertCell().textContent = branch.resources.join("、") || "无独立模型";
    }
    const count = result.branches.filter((branch) => branch.status === "ready").length;
    status.textContent = `${count} / ${result.branches.length} 项通过依赖检查。结果以当前保存的分支搭配为准。`;
    get("branch-models").textContent = "共享模型：" + (result.models.join("、") || "未识别");
    get("branch-report").hidden = false;
  } catch (error) {
    status.textContent = "检查失败：" + error.message;
  } finally {
    button.disabled = false;
  }
}

get("branches").addEventListener("change", () => {
  updateBranchSummary();
  filterFields();
});
get("check-branches").addEventListener("click", checkBranches);

function filterFields() {
  const query = get("filter").value.trim().toLowerCase();
  const dormant = get("show-dormant").checked;
  let total = 0;
  let found = false;
  for (const card of get("nodes").children) {
    let count = 0;
    let visible = false;
    for (const group of card.querySelectorAll(".parameter-group")) {
      const titleMatches = group.dataset.search.includes(query);
      const showDormant = dormant || switches.get(group.dataset.branch)?.input.checked;
      let fieldCount = 0;
      const grid = group.querySelector(".parameter-grid");
      for (const field of grid.children) {
        field.hidden = (!titleMatches && !field.dataset.search.includes(query))
          || (!showDormant && field.dataset.active === "false");
        if (!field.hidden) fieldCount++;
      }
      grid.hidden = fieldCount === 0;
      const empty = group.querySelector(".parameter-dormant");
      if (empty) empty.hidden = fieldCount !== 0;
      group.hidden = Boolean(query) && !titleMatches && fieldCount === 0;
      visible ||= !group.hidden;
      count += fieldCount;
    }
    card.querySelector(".parameter-count").textContent = `${count} 项`;
    card.hidden = !visible;
    if (query) {
      card.dataset.openBeforeSearch ??= String(card.open);
      card.open = visible;
    } else if ("openBeforeSearch" in card.dataset) {
      card.open = card.dataset.openBeforeSearch === "true";
      delete card.dataset.openBeforeSearch;
    }
    total += count;
    found ||= visible;
  }
  get("count").textContent = `· ${total} 项`;
  get("parameter-empty").hidden = found;
}

function fieldChanged({ field, input, original }) {
  return field.kind === "BOOLEAN" ? input.checked !== field.value : input.value !== original;
}

function workflowChanges() {
  const changes = [];
  const add = (label, input, before, after) => {
    changes.push({ label, input, before, after, target: input.closest(".field, .toggle") || input });
  };
  const prefix = get("prefix");
  const prefixBefore = current.positive_prefix.replace(/\r\n?/g, "\n");
  if (prefix.value !== prefixBefore) add("正向提示词前缀", prefix, prefixBefore, prefix.value);
  const fixed = get("fixed");
  if (fixed.checked !== current.use_canvas_seed) add("固定种子", fixed, current.use_canvas_seed, fixed.checked);
  const sweepFamily = get("sweep-lora-family");
  if (Object.hasOwn(current, "sweep_lora_family") && sweepFamily.value !== current.sweep_lora_family) {
    add("人物 LoRA 扫图目录", sweepFamily,
      [...sweepFamily.options].find((option) => option.value === current.sweep_lora_family)?.text,
      sweepFamily.selectedOptions[0]?.text);
  }
  const reference = get("reference-source");
  const referenceBefore = current.reference_source || "qq";
  if (!get("reference-settings").hidden && reference.value !== referenceBefore) {
    add("参考图来源", reference, [...reference.options].find((option) => option.value === referenceBefore)?.text,
      reference.selectedOptions[0]?.text);
  }

  for (const { input, enabled, title } of switches.values()) {
    if (input.checked !== enabled) add(`分支 · ${title}`, input, enabled, input.checked);
  }
  for (const control of controls.values()) {
    if (!fieldChanged(control)) continue;
    const { field, input, original, name } = control;
    const group = field.groupTitle || field.title;
    const node = ["aio", "svi", "lightning"].includes(field.node) ? "" : ` · #${field.node}`;
    const label = (group && group !== name ? `${group} · ${name}` : name) + node;
    add(label, input, field.kind === "json" || field.editor ? original : field.value,
      field.kind === "BOOLEAN" ? input.checked : field.kind === "select" ? input.selectedOptions[0]?.text : input.value);
  }
  return changes;
}

function describeChange(value) {
  if (typeof value === "boolean") return value ? "开启" : "关闭";
  const text = String(value ?? "").replace(/\s+/g, " ").trim();
  return text.length > 72 ? text.slice(0, 72) + "…" : text || "（空）";
}

function workflowTab() {
  return [...get("workflow-list").children].find((item) => item.dataset.name === selected.name);
}

function locateChange({ input, target }) {
  showPanel("settings", workflowTab());
  if (target.closest("#nodes") && target.closest("[hidden]")) {
    get("filter").value = "";
    if (target.dataset.active === "false") get("show-dormant").checked = true;
    filterFields();
  }
  for (let group = target.closest("details"); group; group = group.parentElement.closest("details")) {
    group.open = true;
  }
  const control = input.type === "hidden" ? target.querySelector("select, button") : input;
  control?.focus({ preventScroll: true });
  const aboveNotice = errorNotice.getBoundingClientRect().top;
  const position = Math.min(window.innerHeight / 3, aboveNotice / 2);
  window.scrollBy(0, target.getBoundingClientRect().top - position);
}

function renderUnsavedNotice() {
  const list = get("unsaved-changes");
  list.replaceChildren();
  for (const change of unsaved) {
    const item = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = change.label;
    const values = document.createElement("small");
    values.textContent = `${describeChange(change.before)} → ${describeChange(change.after)}`;
    button.append(values);
    button.addEventListener("click", () => locateChange(change));
    item.append(button);
    list.append(item);
  }
  get("error-notice-text").textContent = `当前工作流有 ${unsaved.length} 项未保存的改动。`;
}

function updateUnsaved() {
  for (const { target } of unsaved) target.classList.remove("unsaved-field");
  unsaved = workflowChanges();
  for (const { target } of unsaved) target.classList.add("unsaved-field");
  const summary = get("show-unsaved");
  summary.hidden = get("discard").hidden = unsaved.length === 0;
  summary.textContent = `未保存 · ${unsaved.length} 项`;
  if (unsavedActions.hidden) return;
  if (unsaved.length) renderUnsavedNotice();
  else message("");
}

function showUnsavedNotice() {
  if (!unsaved.length) return;
  message("当前工作流有未保存的改动，请先保存或放弃修改。", true);
  unsavedActions.hidden = false;
  renderUnsavedNotice();
  locateChange(unsaved[0]);
}

async function save(rebuild) {
  if (loading || get("save").disabled) return;
  const configName = activeConfigs.get(current.workflow);
  get("save").disabled = get("sync").disabled = get("save-branches").disabled = true;
  const configSelect = get("workflow-config-name");
  configSelect.disabled = true;
  updateWorkflowConfigButtons();
  try {
    if (configName && !rebuild && !unsaved.length) {
      message(`正在保存配置「${configName}」…`);
      await bridge.apiPost(workflowConfigRoute, {
        action: "update", name: configName, workflow: current.workflow, revision: current.revision,
      });
      completed(`已保存配置「${configName}」。`);
      return;
    }
    const changes = {};
    for (const [key, control] of controls) {
      if (!fieldChanged(control)) continue;
      const { field, input } = control;
      changes[key] = field.kind === "BOOLEAN" ? input.checked
        : field.kind === "select" ? field.choices[Number(input.value)]
        : field.kind === "FLOAT" ? input.valueAsNumber
        : field.kind === "json" ? JSON.parse(input.value) : input.value;
    }
    const branches = {};
    for (const [id, { input, enabled }] of switches) {
      if (input.checked !== enabled) branches[id] = input.checked;
    }
    message(configName ? `正在更新「${configName}」…` : "正在保存设置…");
    const route = animaRoute(current.workflow);
    const endpoint = route ? route + "/settings" : "studio/workflow";
    render(await bridge.apiPost(endpoint, {
      workflow: current.workflow, revision: current.revision, changes, branches, rebuild,
      positive_prefix: get("prefix").value, use_canvas_seed: get("fixed").checked,
      reference_source: get("reference-source").value,
      ...(Object.hasOwn(current, "sweep_lora_family") ? { sweep_lora_family: get("sweep-lora-family").value } : {}),
      ...(configName ? { update_config: configName } : {}),
    }));
    if (configName) completed(`已保存参数并更新「${configName}」。`);
    else completed(current.kind === "image_to_text" ? "已保存。下一次反推会使用这些设置。" : "已保存。下一次生成会使用这些设置。");
  } catch (error) {
    message(error.message, true);
  } finally {
    get("save").disabled = get("sync").disabled = get("save-branches").disabled = false;
    configSelect.disabled = false;
    updateWorkflowConfigButtons();
  }
}

function activate(tab) {
  for (const button of document.querySelectorAll(".workflow-tab")) {
    button.setAttribute("aria-pressed", String(button === tab));
  }
}

const galleryWorkspace = get("gallery-workspace");
const galleryMenu = get("gallery-menu");
const galleryMenuSummary = galleryMenu.querySelector("summary");
const galleryCurrent = get("gallery-current");
const galleryResourceLabel = get("gallery-resource-label");
const galleryResourceCurrent = get("gallery-resource-current");
const galleryEntry = get("open-galleries");
const narrowGallery = matchMedia("(max-width: 1000px)");
galleryMenu.open = !narrowGallery.matches;
const managementToggle = get("management-toggle");
const managementBackdrop = get("management-backdrop");
function showManagement(open) {
  get("workspace").classList.toggle("management-open", open);
  managementToggle.setAttribute("aria-expanded", String(open));
  managementBackdrop.hidden = !open;
  if (open) get("management-list").querySelector("button:not([disabled])")?.focus();
}
managementToggle.onclick = () => showManagement(managementToggle.getAttribute("aria-expanded") !== "true");
managementBackdrop.onclick = () => { showManagement(false); managementToggle.focus(); };
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && !document.querySelector("dialog[open]") && !managementBackdrop.hidden) managementBackdrop.click();
});

galleryEntry.addEventListener("click", () => {
  const current = galleryMenu.querySelector('[aria-current="true"]:not(:disabled)');
  (current ?? get("open-image-review")).click();
});

const visitPanel = remote ? studioNavigation({get, notify, busy: () => loading || get("save").disabled}) : null;

function showPanel(id, tab) {
  visitPanel?.(id, tab);
  if (id !== "create-task" && !get("create-task").hidden) saveTaskDraft();
  const gallery = galleryMenu.contains(tab) || id === "image-review";
  showManagement(false);
  activate(galleryMenu.contains(tab) ? galleryEntry : tab);
  galleryWorkspace.hidden = !gallery;
  galleryWorkspace.classList.toggle("review-only", id === "image-review");
  for (const panel of ["settings", "archive", "persona", "lora-order", "presets", "queue", "create-task", "image-task-copy", "exports", "image-review", "image-gallery", "control-gallery", "controlnet-profiles", "videos", "reverse-history", "model-catalog", "collage"]) get(panel).hidden = panel !== id;
  if (galleryMenu.contains(tab)) {
    galleryMenu.querySelector("[aria-current]")?.removeAttribute("aria-current");
    tab.setAttribute("aria-current", "true");
    const label = tab.textContent.trim();
    const resourceGroup = tab.closest(".gallery-resource-group");
    if (resourceGroup) resourceGroup.open = true;
    const groupLabel = resourceGroup?.querySelector("summary span")?.textContent;
    galleryResourceCurrent.textContent = groupLabel === galleryResourceLabel.textContent ? label : "";
    galleryResourceCurrent.hidden = !galleryResourceCurrent.textContent;
    galleryCurrent.textContent = groupLabel ? `${groupLabel} · ${label}` : label;
    galleryCurrent.hidden = false;
    if (narrowGallery.matches && galleryMenu.open) {
      const moveFocus = galleryMenu.contains(document.activeElement);
      galleryMenu.open = false;
      if (moveFocus) galleryMenuSummary.focus();
    }
  }
  get("remote-workflow").value = id === "settings" ? selected?.name ?? "" : "";
}

const workbenchTools = mountTools(bridge, () => refreshQueue());
get("wb-summary").onclick = () => workbenchTools.summary(taskSummary({
  h3Loras: h3Toolbox.loraSummary(),
  loras: queueLora.hidden ? new Map() : queueLoras,
  entries: queueLoraEntries || [], steps: queueStepSelection, mode: queueLora.hidden ? "stack" : queueLoraMode.value,
  usesReference: taskInputs.reference && mossTask.mode() !== "text",
  caption: studio.workflows.find(item => item.name === queueWorkflow.value)?.kind === "image_to_text",
  inputs: taskInputs,
}));
const imageReviews = mountImageReviews({
  loadPresetAccounts, workflows: () => studio.workflows.map(({name}) => ({name, title:workflowTitle(name)})),
  compare: workbenchTools.compare,
  get, bridge, showPanel, message, notify, workflowTitle,
  openPreset: openImagePreset, openQueue, copyTask: imageCopy => imageTaskCopy.open(imageCopy),
  onReferenceChange: () => { scheduleCommandControls(); queueDraftSave(); },
  canOpen: () => Boolean(studio && !loading && !get("save").disabled),
});
const imageTaskCopy = mountImageTaskCopy({
  get, bridge, showPanel, openQueue, workflowTitle, renderField: fieldControl, encodeReference, notify,
  loadPresetAccounts, readGallerySelection, saveGallerySelection,
  magnify: imageReviews.magnify,
  pickGallery: (select, options) => imageReviews.pickResource("gallery", select, options),
});
let collagePanel;
get("open-collage").addEventListener("click", async (event) => {
  if (!studio || loading || get("save").disabled) return;
  showPanel("collage", event.currentTarget);
  message("");
  try {
    collagePanel ??= import("./collage.js").then(({mountCollage}) => mountCollage({
      host: get("collage"), bridge, encodeReference, magnify: imageReviews.magnify,
      pickGallery: choose => imageReviews.pickResource("gallery", choose, {
        title: "为拼图选图", galleryScope: "collage", multiple: true,
      }),
      viewResult: (item, state) => imageReviews.openOriginal(item, state, {readOnly: true}),
    }));
    await collagePanel;
  } catch (error) {
    collagePanel = undefined;
    message(error.message, true);
  }
});
get("collage-open-gallery").onclick = () => get("open-character-sheets").click();

const queueMask = imageReviews.mask;
const videos = mountVideos({
  get, bridge, showPanel, message, notify,
  canOpen: () => Boolean(studio && !loading && !get("save").disabled),
});
const videoTask = mountVideoTask({
  host: get("queue-video-tool"), bridge, videos, encodeReference, magnify: imageReviews.magnify,
  pickImage: (title, select) => imageReviews.pickResource("gallery", select, {
    title: `选择${title}`, galleryScope: "video-task", gallery: "images/favourite",
  }),
  onChange: queueDraftSave,
});

function downloadJson(data, filename) {
  const file = new Blob([JSON.stringify(data, null, 2) + "\n"], { type: "application/json" });
  const url = URL.createObjectURL(file);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function movedRows(rows, from, to) {
  const result = [...rows];
  result.splice(to, 0, result.splice(from, 1)[0]);
  return result;
}

function bindOrderDrag(rows, onMove, handle) {
  const sortable = new Set(rows);
  let dragging = null;
  let marker;
  function clearMarker() {
    marker?.classList.remove("drop-before", "drop-after");
    marker = null;
  }
  for (const row of rows) {
    const grip = handle(row);
    if (!grip.draggable) continue;
    grip.addEventListener("dragstart", (event) => {
      dragging = row;
      row.classList.add("dragging");
      event.dataTransfer.effectAllowed = "move";
      event.dataTransfer.setData("text/plain", row.textContent);
      event.dataTransfer.setDragImage(row, 16, row.offsetHeight / 2);
    });
    grip.addEventListener("dragend", () => {
      dragging = null;
      row.classList.remove("dragging");
      clearMarker();
    });
    const isAfter = (event) => {
      const bounds = row.getBoundingClientRect();
      return event.clientY > bounds.top + bounds.height / 2;
    };
    row.addEventListener("dragover", (event) => {
      if (dragging === null) return;
      event.preventDefault();
      event.dataTransfer.dropEffect = "move";
      clearMarker();
      marker = row;
      row.classList.add(isAfter(event) ? "drop-after" : "drop-before");
    });
    row.addEventListener("dragleave", (event) => {
      if (marker === row && !row.contains(event.relatedTarget)) clearMarker();
    });
    row.addEventListener("drop", (event) => {
      if (dragging === null) return;
      event.preventDefault();
      const current = [...row.parentElement.children].filter((item) => sortable.has(item));
      const from = current.indexOf(dragging);
      const insertion = current.indexOf(row) + Number(isAfter(event));
      const to = insertion > from ? insertion - 1 : insertion;
      dragging.classList.remove("dragging");
      dragging = null;
      clearMarker();
      if (from !== -1 && from !== to) onMove(from, to, current);
    });
  }
}

function renderOrderList(list, items, {
  locked, onMove, onSelect, selectedIndex, empty, pointer = false, start = 0, total = start + items.length,
}) {
  list.replaceChildren();
  if (!items.length) {
    const row = document.createElement("li");
    row.className = "order-empty";
    row.textContent = empty;
    list.append(row);
    return;
  }
  items.forEach(({ title, detail, id, number: code, preview }, index) => {
    const position = start + index;
    const row = document.createElement("li");
    row.className = "order-row";
    if (id) row.dataset.id = id;
    row.classList.toggle("selected", selectedIndex === position);
    const grip = document.createElement("span");
    grip.className = "order-grip";
    grip.textContent = "⠿";
    grip.title = pointer ? "拖动调整顺序" : "拖动调整编号";
    grip.setAttribute("aria-hidden", "true");
    grip.draggable = Boolean(onMove) && !pointer && !locked && items.length > 1;
    if (onMove && pointer && !locked && items.length > 1) {
      grip.classList.add("pointer-grip");
      bindNavigationDrag(list, row, null, (source, target, after) => {
        const rows = [...list.children];
        const from = rows.indexOf(source);
        const insertion = rows.indexOf(target) + Number(after);
        const to = insertion > from ? insertion - 1 : insertion;
        if (from !== to) onMove(start + from, start + to);
      }, { selector: ".order-row", handle: grip, touch: true });
    }
    const number = document.createElement("span");
    number.className = "order-number";
    number.textContent = code ?? String(position + 1);
    const label = document.createElement(onSelect ? "button" : "div");
    label.className = "order-name";
    label.textContent = title;
    if (preview) {
      const image = document.createElement("img");
      image.className = "preset-list-preview";
      image.alt = "";
      image.dataset.image = preview;
      image.decoding = "async";
      label.prepend(image);
      imageReviews.previews.observe(image);
    }
    if (onSelect) {
      label.type = "button";
      label.disabled = locked;
      label.setAttribute("aria-pressed", String(selectedIndex === position));
      label.addEventListener("click", () => onSelect(position));
    }
    if (detail) {
      const meta = document.createElement("small");
      meta.textContent = detail;
      label.append(meta);
    }
    const actions = document.createElement("div");
    actions.className = "order-actions";
    for (const [offset, symbol, verb] of onMove ? [[-1, "↑", "上移"], [1, "↓", "下移"]] : []) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = symbol;
      button.title = verb;
      button.setAttribute("aria-label", `${verb} ${title}`);
      const to = position + offset;
      button.disabled = locked || to < 0 || to >= total;
      button.addEventListener("click", () => onMove(position, to));
      actions.append(button);
    }
    if (!onMove) grip.style.visibility = "hidden";
    row.append(grip, number, label, actions);
    list.append(row);
  });
  if (!pointer) bindOrderDrag([...list.children], (from, to) => onMove(start + from, start + to), (row) => row.firstElementChild);
}

function loraOrderQuery() {
  return { family: get("lora-family").value, light: "1" };
}

function loraDirectoryOptions() {
  return studio.lora_directories ?? Object.keys(studio.lora_families ?? {});
}

function renderLoraOrder(locked = false) {
  const entries = loraOrder?.entries ?? [];
  const category = get("lora-order-category");
  const visible = category.value ? entries.filter((row) => row.category === category.value).length : entries.length;
  get("lora-order-count").textContent = category.value ? `${visible} / ${entries.length} 个 LoRA` : `${visible} 个 LoRA`;
  get("lora-order-refresh").disabled = get("lora-family").disabled = locked;
  category.disabled = locked;
  const family = get("lora-family").value;
  const command = "/comfy lora " + (family === "illustrious" ? "wai" : family);
  get("lora-order-help").textContent =
    Object.hasOwn(studio.lora_families ?? {}, family)
      ? `QQ 查看编号用 ${command} list，预约用 ${command} use C1:0.85 S1。`
      : "人物 LoRA 扫图使用此处保存的分组、顺序、权重和附带词。";
  const groups = get("lora-order-list");
  for (const image of groups.querySelectorAll("img")) imageReviews.previews.unobserve(image);
  groups.replaceChildren();
  for (const [code, title] of Object.entries(loraCategories)) {
    if (category.value && code !== category.value) continue;
    const indices = entries.flatMap((row, index) => row.category === code ? [index] : []);
    const heading = document.createElement("h3");
    heading.textContent = `${title}（${code}）`;
    const list = document.createElement("ol");
    list.className = "order-list";
    list.setAttribute("aria-label", heading.textContent);
    const items = indices.map((index) => {
      const row = entries[index];
      if (row.versions) {
        const pinned = row.versions.find(version => version.id === row.recommended_version);
        const trashed = row.versions.filter(version => version.trashed).length;
        const status = pinned ? `推荐 · ${trainingVersionLabel(pinned)}${pinned.trashed ? "（在垃圾堆）" : ""}`
          : row.recommended_version ? "推荐版本已失效" : "默认用最新步数";
        return {...row, detail: `自训 · ${row.versions.length - trashed} 个可用${trashed ? ` · ${trashed} 个在垃圾堆` : ""} · ${status}`};
      }
      const tagStatus = row.tag_preset ? `触发词 · ${row.tag_preset}` :
        !row.sha256 ? "点击查看附带词" : row.tag ? "已启用附带词" : "无附带词";
      return { ...row, detail: `${row.filename} · 默认权重 ${row.default_strength ?? 1} · ${tagStatus}` };
    });
    renderOrderList(list, items, {
      locked, onMove: (from, to) => moveLora(indices, from, to),
      onSelect: (index) => editLoraTag(indices[index]), empty: "此分类暂无 LoRA。",
    });
    groups.append(heading, list);
  }
}

async function openLoraOrder() {
  if (!studio || loading || get("save").disabled) return;
  loading = true;
  showPanel("lora-order", get("open-lora-order"));
  loraOrder = null;
  renderLoraOrder(true);
  message("正在读取 LoRA 目录…");
  try {
    loraOrder = await bridge.apiGet("studio/lora-order", loraOrderQuery());
    message("");
  } catch (error) {
    message(error.message, true);
  } finally {
    loading = false;
    renderLoraOrder();
  }
}

async function moveLora(indices, from, to) {
  if (loading || !loraOrder) return;
  loading = true;
  renderLoraOrder(true);
  const { entries, revision } = loraOrder;
  const order = entries.map((row) => row.id);
  const reordered = movedRows(indices.map((index) => order[index]), from, to);
  indices.forEach((index, position) => { order[index] = reordered[position]; });
  message("正在保存 LoRA 编号…");
  try {
    loraOrder = await bridge.apiPost("studio/lora-order", { ...loraOrderQuery(), order, revision });
    const row = loraOrder.entries.find((entry) => entry.id === entries[indices[from]].id);
    completed(`已保存。QQ 中的 ${row.title} 现在是 ${row.number}。`);
  } catch (error) {
    message(error.message, true);
  } finally {
    loading = false;
    renderLoraOrder();
  }
}

async function editLoraTag(index) {
  if (loading) return;
  let row = loraOrder.entries[index];
  if (!row.versions && !row.sha256) {
    const id = row.id;
    loading = true;
    message("正在读取所选 LoRA 的哈希和附带词…");
    try {
      loraOrder = await bridge.apiGet("studio/lora-order", {...loraOrderQuery(), id});
      row = loraOrder.entries.find(entry => entry.id === id);
      if (!row?.sha256) throw new Error("所选 LoRA 已移走或无法读取。");
      message("");
    } catch (error) {
      message(error.message, true);
      return;
    } finally {
      loading = false;
      renderLoraOrder();
    }
  }
  loraTagId = row.id;
  get("lora-tag-name").textContent = `${row.number} · ${row.title}`;
  get("lora-category").value = row.category;
  get("lora-default-strength").value = row.default_strength ?? 1;
  get("lora-tag-hash").textContent = row.versions ? `${row.versions.length} 个版本 · 共用此项目配置` : `SHA-256 · ${row.sha256}`;
  get("lora-training-settings").hidden = !row.versions;
  const manager = get("lora-training-manager");
  manager.hidden = !row.versions;
  manager.open = false;
  get("lora-training-trash").open = false;
  loraTrashDraft = row.versions ? {
    entry: row, hidden: new Set(row.versions.filter(version => version.trashed).map(version => version.id)),
  } : null;
  const recommended = get("lora-training-recommended");
  if (row.versions) {
    trainingVersionOptions(recommended, row, "最新步数（自动）");
    if (row.recommended_version && !row.versions.some(version => version.id === row.recommended_version)) {
      recommended.add(new Option("已失效 · 请重新选择", row.recommended_version));
    }
    recommended.value = row.recommended_version || "";
    renderTrainingTrash();
  }
  loraTagDraft = {
    base: row.tag_override ?? null,
    modelTag: row.default_tag || "",
    presets: new Map(Object.entries(row.tag_presets ?? {})),
    selected: row.tag_preset || "",
  };
  get("lora-tag-preset-name").value = "";
  renderLoraTagPreset();
  loraPreview = row.preview || "";
  renderLoraPreview();
  get("lora-tag-default").textContent = row.default_tag ? `默认触发词 · ${row.default_tag}` : "这个 LoRA 没有默认触发词。";
  get("lora-tag-error").hidden = true;
  get("lora-tag-dialog").showModal();
  if (!matchMedia("(pointer: coarse)").matches) get("lora-tag-text").focus({preventScroll: true});
}

function trainingCheckbox(version, checked = false) {
  const label = document.createElement("label");
  const input = document.createElement("input");
  input.type = "checkbox";
  input.value = version.id;
  input.checked = checked;
  label.title = version.id.split("/").at(-1);
  label.append(input, trainingVersionLabel(version));
  return label;
}

function renderTrainingTrash() {
  const {entry, hidden} = loraTrashDraft;
  const move = get("lora-training-trash-add"), restore = get("lora-training-trash-restore");
  const available = get("lora-training-versions"), trash = get("lora-training-trashed");
  const versions = entry.versions.map(version => ({...version, trashed: hidden.has(version.id)}));
  available.replaceChildren(...versions.filter(version => !version.trashed).map(version => trainingCheckbox(version)));
  trash.replaceChildren(...versions.filter(version => version.trashed).map(version => trainingCheckbox(version)));
  move.disabled = restore.disabled = true;
  get("lora-training-summary").textContent = `训练步数 · ${available.childElementCount} 个可用`;
  get("lora-training-trash-title").textContent = `垃圾堆 · ${trash.childElementCount}`;
  const recommended = get("lora-training-recommended");
  const selection = recommended.value;
  trainingVersionOptions(recommended, {...entry, versions}, "最新步数（自动）");
  if (selection && !versions.some(version => version.id === selection)) {
    recommended.add(new Option("已失效 · 请重新选择", selection));
  }
  recommended.value = selection;
}

for (const [id, buttonId, intoTrash] of [
  ["lora-training-versions", "lora-training-trash-add", true],
  ["lora-training-trashed", "lora-training-trash-restore", false],
]) {
  const list = get(id), button = get(buttonId);
  const selected = () => [...list.querySelectorAll("input:checked")];
  list.addEventListener("change", () => { button.disabled = !selected().length; });
  button.onclick = () => {
    for (const {value} of selected()) {
      if (intoTrash) loraTrashDraft.hidden.add(value);
      else loraTrashDraft.hidden.delete(value);
    }
    renderTrainingTrash();
    if (intoTrash) get("lora-training-trash").open = true;
  };
}

function renderLoraTagPreset() {
  const {base, modelTag, presets, selected} = loraTagDraft;
  const select = get("lora-tag-preset");
  select.replaceChildren(new Option("基础触发词", ""), ...[...presets.keys()].map(name => new Option(name, name)));
  select.value = selected;
  get("lora-tag-text").value = selected ? presets.get(selected) : base ?? modelTag;
  get("lora-tag-preset-remove").hidden = !selected;
}

function rememberLoraTagText() {
  const value = get("lora-tag-text").value;
  if (loraTagDraft.selected) loraTagDraft.presets.set(loraTagDraft.selected, value);
  else if (loraTagDraft.base !== null || value !== loraTagDraft.modelTag) loraTagDraft.base = value;
}

get("lora-tag-preset").onchange = event => {
  rememberLoraTagText();
  loraTagDraft.selected = event.target.value;
  renderLoraTagPreset();
};
get("lora-tag-preset-add").onclick = () => {
  const input = get("lora-tag-preset-name");
  const name = input.value.trim();
  const error = get("lora-tag-error");
  if (!name || loraTagDraft.presets.size >= 20 ||
      [...loraTagDraft.presets.keys()].some(item => item.toLowerCase() === name.toLowerCase())) {
    error.textContent = "请输入不同的预设名称。每个 LoRA 最多保存 20 条。";
    error.hidden = false;
    input.focus();
    return;
  }
  rememberLoraTagText();
  loraTagDraft.presets.set(name, get("lora-tag-text").value);
  loraTagDraft.selected = name;
  input.value = "";
  error.hidden = true;
  renderLoraTagPreset();
  get("lora-tag-text").focus();
};
get("lora-tag-preset-name").onkeydown = event => {
  if (event.key !== "Enter" || event.isComposing) return;
  event.preventDefault();
  get("lora-tag-preset-add").click();
};
get("lora-tag-preset-remove").onclick = () => {
  loraTagDraft.presets.delete(loraTagDraft.selected);
  loraTagDraft.selected = "";
  renderLoraTagPreset();
  get("lora-tag-preset").focus();
};

async function saveLoraTag({reset = false} = {}) {
  if (loading) return;
  loading = true;
  const dialog = get("lora-tag-dialog");
  const errorText = get("lora-tag-error");
  const buttons = dialog.querySelectorAll("button");
  get("lora-category").disabled = true;
  get("lora-default-strength").readOnly = true;
  get("lora-tag-text").readOnly = true;
  get("lora-tag-presets").inert = true;
  get("lora-training-manager").inert = true;
  buttons.forEach((button) => { button.disabled = true; });
  errorText.hidden = true;
  try {
    rememberLoraTagText();
    loraOrder = await bridge.apiPost("studio/lora-order", {
      ...loraOrderQuery(), id: loraTagId, tag: reset ? null : loraTagDraft.base,
      tag_presets: {items: Object.fromEntries(loraTagDraft.presets), active: reset ? null : loraTagDraft.selected || null},
      ...(reset ? {} : {category: get("lora-category").value, default_strength: get("lora-default-strength").valueAsNumber}),
      ...(reset || get("lora-training-settings").hidden ? {} : {
        recommended_version: get("lora-training-recommended").value || null,
        training_trash: [...loraTrashDraft.hidden],
      }),
      preview: loraPreview, revision: loraOrder.revision,
    });
    dialog.close();
    renderLoraOrder();
    queueLoraEntries = undefined;
    queueLoraRequest++;
    const row = [...get("lora-order-list").querySelectorAll(".order-row")].find((item) => item.dataset.id === loraTagId);
    row?.querySelector(".order-name")?.focus();
    completed(reset ? "已恢复 LoRA 自带的触发词。" : "已保存 LoRA 设置。");
  } catch (error) {
    errorText.textContent = error.message;
    errorText.hidden = false;
  } finally {
    loading = false;
    get("lora-category").disabled = false;
    get("lora-default-strength").readOnly = false;
    get("lora-tag-text").readOnly = false;
    get("lora-tag-presets").inert = false;
    get("lora-training-manager").inert = false;
    buttons.forEach((button) => { button.disabled = false; });
    for (const [id, button] of [["lora-training-versions", "lora-training-trash-add"],
      ["lora-training-trashed", "lora-training-trash-restore"]]) {
      get(button).disabled = !get(id).querySelector("input:checked");
    }
  }
}

function openLoraPreview(id, title) {
  if (id) imageReviews.openOriginal({id, name: title || "LoRA 效果图", rating: "预览"}, undefined, {readOnly: true});
}
async function renderLoraPreview() {
  const version = ++loraPreviewRequest;
  const open = get("lora-preview-open"), status = get("lora-preview-status");
  open.hidden = true;
  get("lora-preview-clear").hidden = !loraPreview;
  status.textContent = loraPreview ? "正在读取效果图…" : "尚未设置效果图，选择后请保存设置。";
  if (!loraPreview) return;
  try {
    const {src} = await bridge.apiGet("studio/images/file", {id: loraPreview});
    if (version !== loraPreviewRequest) return;
    get("lora-preview-image").src = src;
    open.hidden = false;
    status.textContent = "保存设置后生效。";
  } catch {
    if (version === loraPreviewRequest) status.textContent = "效果图已不可用，请重新选择。";
  }
}
get("lora-preview-select").addEventListener("click", () => imageReviews.pickResource("gallery", ({entry}) => {
  loraPreview = entry.id; renderLoraPreview();
}, {galleryScope: "lora-preview", title: "选择 LoRA 效果图"}));
get("lora-preview-clear").addEventListener("click", () => {
  loraPreview = "";
  renderLoraPreview();
  get("lora-preview-select").focus();
});
get("lora-preview-open").addEventListener("click", () => openLoraPreview(loraPreview, get("lora-tag-name").textContent));
get("open-lora-order").addEventListener("click", openLoraOrder);
get("lora-order-refresh").addEventListener("click", openLoraOrder);
get("lora-family").addEventListener("change", openLoraOrder);
get("lora-order-category").addEventListener("change", () => renderLoraOrder());
get("lora-tag-dialog").addEventListener("cancel", (event) => {
  if (loading) event.preventDefault();
});
get("lora-tag-cancel").addEventListener("click", () => get("lora-tag-dialog").close());
get("lora-tag-reset").addEventListener("click", () => saveLoraTag({reset: true}));
get("lora-tag-form").addEventListener("submit", (event) => {
  event.preventDefault();
  saveLoraTag();
});

async function openWorkflow(workflow, tab, discard = false) {
  if (loading || get("save").disabled) return;
  if (unsaved.length && current.workflow !== workflow.name && !discard) {
    showUnsavedNotice();
    return;
  }
  loading = true;
  try {
    if (discard || current?.workflow !== workflow.name) {
      message("正在读取参数…");
      const route = animaRoute(workflow.name);
      const data = route ? await bridge.apiGet(route + "/settings")
        : await bridge.apiGet("studio/workflow", { name: workflow.name });
      render(data, workflow);
      selected = workflow;
    }
    showPanel("settings", tab);
    message("");
    await loadWorkflowConfigChoices(workflow.name);
  } catch (error) {
    message(error.message, true);
  } finally {
    loading = false;
    updateWorkflowConfigButtons();
  }
}

function renderConfigOptions(select, names, preferred) {
  const prompt = select.id === "workflow-config-name" ? "当前参数（未关联配置）" : "请选择配置";
  select.replaceChildren(new Option(names.length ? prompt : "暂无保存的配置", ""),
    ...names.map((name) => new Option(name, name)));
  if (names.includes(preferred)) select.value = preferred;
}

function updateWorkflowConfigButtons() {
  const disabled = !get("workflow-config-name").value || loading || get("save").disabled;
  for (const action of ["apply", "rename", "delete"]) {
    get(`${action}-workflow-config`).disabled = disabled;
  }
}

function renderWorkflowAlias() {
  const name = current.workflow;
  const alias = studio.workflow_aliases?.[name] ?? "";
  const fallback = current.short_name ?? name;
  get("workflow-alias").value = alias;
  get("workflow-alias").placeholder = fallback;
  get("workflow-alias-example").textContent = current.kind === "image_to_text"
    ? (alias ? `/comfy ${alias}` : "/comfy prompt")
    : `/comfy gen --wf "${alias || fallback}"`;
}

get("workflow-alias-save").addEventListener("click", async (event) => {
  if (!current || loading || get("save").disabled) return;
  const button = event.currentTarget;
  const input = get("workflow-alias");
  loading = button.disabled = input.readOnly = true;
  try {
    const { alias, short_name: short } = await bridge.apiPost("studio/workflow/alias", { workflow: current.workflow, alias: input.value });
    (studio.workflow_aliases ??= {})[current.workflow] = alias;
    current.short_name = short;
    renderWorkflowAlias();
    completed("工作流简称已保存。");
  } catch (error) {
    message(error.message, true);
  } finally {
    loading = button.disabled = input.readOnly = false;
  }
});
get("workflow-alias").addEventListener("keydown", (event) => {
  if (event.key === "Enter") {
    event.preventDefault();
    get("workflow-alias-save").click();
  }
});

async function loadWorkflowConfigChoices(workflow) {
  const select = get("workflow-config-name");
  const preferred = activeConfigs.get(workflow);
  select.replaceChildren(new Option("正在读取配置…", ""));
  get("save-workflow-config").disabled = true;
  updateWorkflowConfigButtons();
  try {
    const { names } = await bridge.apiGet(workflowConfigRoute, { workflow });
    if (preferred && !names.includes(preferred)) activeConfigs.delete(workflow);
    renderConfigOptions(select, names, preferred);
    get("save-workflow-config").disabled = false;
  } catch (error) {
    select.replaceChildren(new Option("无法读取配置", ""));
    message(error.message, true);
  }
}

const configDialog = get("workflow-config-dialog");
const activeConfigs = new Map();
const configTitle = get("workflow-config-title");
const configOverwrite = get("workflow-config-overwrite");

function showWorkflowConfigDialog(action) {
  if (loading || get("save").disabled) return;
  if (action === "save" && unsaved.length) {
    showUnsavedNotice();
    return;
  }
  const name = get("workflow-config-name").value;
  const renaming = action === "rename";
  const naming = action !== "delete";
  configDialog.dataset.action = action;
  configDialog.returnValue = "";
  get("workflow-config-dialog-title").textContent = {
    save: "另存当前参数", rename: "重命名配置", delete: "删除工作流配置",
  }[action];
  get("workflow-config-title-field").hidden = !naming;
  configTitle.required = naming;
  configTitle.value = renaming ? name : "";
  configOverwrite.checked = false;
  get("workflow-config-overwrite-field").hidden = true;
  const note = get("workflow-config-dialog-note");
  note.hidden = naming;
  note.textContent = naming ? "" : `要删除「${name}」吗？`;
  get("workflow-config-confirm").textContent = naming ? "保存" : "删除";
  configDialog.showModal();
  if (renaming) configTitle.select();
}

configTitle.addEventListener("input", () => {
  if (configDialog.dataset.action !== "save") return;
  const name = configTitle.value.trim().toLowerCase();
  const duplicate = name && [...get("workflow-config-name").options].some((option) => option.value.toLowerCase() === name);
  get("workflow-config-overwrite-field").hidden = !duplicate;
  configOverwrite.required = Boolean(duplicate);
  configOverwrite.checked = false;
});

get("workflow-config-name").addEventListener("change", async (event) => {
  const select = event.target;
  const workflow = current.workflow;
  if (!select.value) {
    activeConfigs.delete(workflow);
    updateWorkflowConfigButtons();
    return;
  }
  if (select.value === activeConfigs.get(workflow)) return;
  await editWorkflowConfig("apply");
  updateWorkflowConfigButtons();
});
get("apply-workflow-config").addEventListener("click", () => editWorkflowConfig("apply"));
get("save-workflow-config").addEventListener("click", () => showWorkflowConfigDialog("save"));
get("rename-workflow-config").addEventListener("click", () => showWorkflowConfigDialog("rename"));
get("delete-workflow-config").addEventListener("click", () => showWorkflowConfigDialog("delete"));
configDialog.addEventListener("close", () => {
  configOverwrite.required = false;
  if (configDialog.returnValue === "confirm") editWorkflowConfig(configDialog.dataset.action);
});

async function editWorkflowConfig(action) {
  if (!current || loading || get("save").disabled) return;
  if ((action === "save" || action === "apply") && unsaved.length) {
    showUnsavedNotice();
    return;
  }
  const select = get("workflow-config-name");
  const name = action === "save" ? configTitle.value.trim() : select.value;
  if (!name) {
    message("请填写或选择配置名称。", true);
    return;
  }
  loading = true;
  const controls = [...get("settings").querySelectorAll("button, input, select, textarea")]
    .filter((control) => !control.disabled);
  controls.forEach((control) => { control.disabled = true; });
  message({
    apply: `正在应用配置「${name}」…`, save: `正在保存配置「${name}」…`,
    rename: `正在重命名配置「${name}」…`, delete: `正在删除配置「${name}」…`,
  }[action]);
  try {
    const result = await bridge.apiPost(workflowConfigRoute, {
      action, name, workflow: current.workflow, revision: current.revision, replace: configOverwrite.checked,
      ...(action === "rename" ? { new_name: configTitle.value.trim() } : {}),
    });
    if (action === "apply") {
      Object.assign(selected, result.workflow);
      render(result.settings);
      activeConfigs.set(current.workflow, result.name);
      clearQueueWorkflowOptions();
      completed(`已应用「${result.name}」。后续任务将使用这套参数。`);
    } else {
      if (action === "save" || (action === "rename" && activeConfigs.get(current.workflow) === name)) {
        activeConfigs.set(current.workflow, result.name);
      } else if (action === "delete" && activeConfigs.get(current.workflow) === name) {
        activeConfigs.delete(current.workflow);
      }
      renderConfigOptions(select, result.names, result.name);
      completed({
        save: `已保存「${result.name}」。`,
        rename: `已重命名为「${result.name}」。`,
        delete: `已删除「${name}」。`,
      }[action]);
    }
  } catch (error) {
    message(error.message, true);
  } finally {
    loading = false;
    controls.forEach((control) => { control.disabled = false; });
    updateWorkflowConfigButtons();
  }
}

function clearQueueWorkflowOptions() {
  get("queue-workflow").replaceChildren();
  get("queue-qq-workflow").replaceChildren();
  taskControlWorkflow = null;
  savedQQTimeout = undefined;
  queueSnapshot = "";
  queueJobs = [];
  queueRenderKeys.delete(get("queue-active"));
  queueRenderKeys.delete(get("queue-recent"));
}

function archiveRow(rule = { tag: "", folder: "" }) {
  const row = document.createElement("div");
  row.className = "archive-row";
  for (const [key, title] of [["tag", "标签"], ["folder", "文件夹"]]) {
    const label = document.createElement("label");
    label.className = "field";
    label.append(title);
    const input = document.createElement("input");
    input.value = rule[key];
    input.required = true;
    input.maxLength = 64;
    input.dataset.key = key;
    label.append(input);
    row.append(label);
  }
  const actions = document.createElement("div");
  actions.className = "row-actions";
  const move = document.createElement("button");
  move.type = "button";
  move.textContent = "上移";
  move.addEventListener("click", () => {
    if (row.previousElementSibling) row.parentNode.insertBefore(row, row.previousElementSibling);
  });
  const remove = document.createElement("button");
  remove.type = "button";
  remove.textContent = "删除";
  remove.addEventListener("click", () => row.remove());
  actions.append(move, remove);
  row.append(actions);
  get("archive-rows").append(row);
}

function renderArchive(archive) {
  get("archive-default").value = archive.default_folder;
  get("archive-rows").replaceChildren();
  archive.rules.forEach(archiveRow);
}

get("open-archive").addEventListener("click", () => {
  if (!studio || loading || get("save").disabled) return;
  showPanel("archive", get("open-archive"));
  message("");
});
get("archive-add").addEventListener("click", () => archiveRow());
get("archive").addEventListener("submit", async (event) => {
  event.preventDefault();
  get("archive-save").disabled = true;
  try {
    const rules = [...get("archive-rows").children].map((row) => ({
      tag: row.querySelector('[data-key="tag"]').value.trim(),
      folder: row.querySelector('[data-key="folder"]').value.trim(),
    }));
    renderArchive(await bridge.apiPost("studio/archive", {
      default_folder: get("archive-default").value.trim(), rules,
    }));
    completed("归档规则已保存。下一次出图起生效。");
  } catch (error) {
    message(error.message, true);
  } finally {
    get("archive-save").disabled = false;
  }
});

function renderPersona(data) {
  persona = data;
  get("persona-text").value = data.text;
  get("persona-path").textContent = `外置文件 · ${data.path}`;
}

async function openPersona(reload = false) {
  if (!studio || loading || get("save").disabled) return;
  loading = true;
  try {
    if (reload || !persona || get("persona-text").value === persona.text) {
      renderPersona(await bridge.apiGet("studio/persona"));
    }
    showPanel("persona", get("open-persona"));
    message(persona.warning, Boolean(persona.warning));
  } catch (error) {
    message(error.message, true);
  } finally {
    loading = false;
  }
}

get("open-persona").addEventListener("click", () => openPersona());
get("persona-reload").addEventListener("click", () => openPersona(true));
get("persona-default").addEventListener("click", () => {
  get("persona-text").value = persona.default_text;
  message("已载入默认提示词。点「保存提示词」后生效。");
});
get("persona").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (loading || !persona) return;
  loading = true;
  const input = get("persona-text");
  input.readOnly = true;
  get("persona-save").disabled = get("persona-default").disabled = get("persona-reload").disabled = true;
  try {
    renderPersona(await bridge.apiPost("studio/persona", {
      text: input.value, revision: persona.revision,
    }));
    completed("绘图提示词已保存，下次 AI 对话生效。");
  } catch (error) {
    message(error.message, true);
  } finally {
    loading = false;
    input.readOnly = false;
    get("persona-save").disabled = get("persona-default").disabled = get("persona-reload").disabled = false;
  }
});

const presetFields = ["name", "positive", "negative"];
const presetPageSize = 12;
const presetPageSelect = get("preset-page");
const presetFilter = get("preset-group-filter");
const presetGroup = get("preset-group");
let presetPage = 1;
let presetPreview = "";
let presetPreviewRequest = 0;
const presetAccountLabel = (account) => account === "legacy" ? "旧版共享预设（仅后台）" : account;
const presetGroupDefault = () => presetFilter.value.startsWith("group:") ? presetFilter.value.slice(6) : "";
const recommendableWorkflow = row => row?.task_inputs?.simple && row.task_inputs.presets;
const presetRecommendations = mountPresetRecommendations({get, bridge, configRoute: workflowConfigRoute, workflowTitle,
  workflows: () => orderByWorkflowTabs(studio.workflows.filter(recommendableWorkflow)), onChange: updatePresetDraft});
const presetVariants = mountPresetVariants({
  get, canEdit: () => Boolean(presets) && !loading,
  reportError: error => message(error, true),
  async save(variants) {
    const {account, revision, groups, presets: rows} = presets;
    loading = true;
    setPresetBusy(true);
    try {
      presets = await bridge.apiPost("studio/presets", {account, revision, groups, presets: rows, variants});
      presetVariants.setRows(presets.variants);
      completed("次预设已保存。");
    } finally {
      loading = false;
      setPresetBusy(false);
    }
  },
});

function matchingPresetIndices() {
  return presets.presets.flatMap((row, index) => inPresetGroup(row, presetFilter.value) ? [index] : []);
}

async function loadPresetAccounts(select, placeholder, current = "") {
  const data = await bridge.apiGet("studio/presets/accounts");
  const accounts = data.legacy ? ["legacy", ...data.accounts] : data.accounts;
  if (current && !accounts.includes(current)) accounts.push(current);
  select.replaceChildren(new Option(placeholder, ""));
  for (const account of accounts) select.add(new Option(presetAccountLabel(account), account));
  select.value = current;
}

function renderPresetList(busy = loading) {
  const locked = busy || !get("preset-discard").hidden;
  get("preset-new").disabled = presetFilter.disabled = get("preset-manage-groups").disabled = locked;
  const list = get("preset-list");
  const indices = presets ? matchingPresetIndices() : [];
  const last = Math.max(1, Math.ceil(indices.length / presetPageSize));
  presetPage = Math.min(presetPage, last);
  const start = (presetPage - 1) * presetPageSize;
  get("preset-pages").hidden = last <= 1;
  if (presetPageSelect.options.length !== last) {
    presetPageSelect.replaceChildren(...Array.from({ length: last }, (_, index) => new Option(`第 ${index + 1} 页`, index + 1)));
  }
  presetPageSelect.value = presetPage;
  presetPageSelect.disabled = busy;
  get("preset-page-prev").disabled = busy || presetPage <= 1;
  get("preset-page-next").disabled = busy || presetPage >= last;
  for (const image of list.querySelectorAll("img")) imageReviews.previews.unobserve(image);
  renderOrderList(list, indices.slice(start, start + presetPageSize).map(index => {
    const row = presets.presets[index];
    return { title: row.name, preview: row.preview, number: index + 1, detail: presetFilter.value ? "" : row.group };
  }), {
    locked, start, total: indices.length, onMove: presetFilter.value ? null : movePreset,
    onSelect: position => selectPreset(indices[position]), selectedIndex: indices.indexOf(presetIndex),
    empty: presetFilter.value ? "此分组没有预设。" : "还没有预设。新建的第一条会成为 1 号。",
  });
}

function flipPresetPage(page) {
  if (loading || !presets) return;
  presetPage = page;
  renderPresetList();
}

presetPageSelect.addEventListener("change", () => flipPresetPage(Number(presetPageSelect.value)));
get("preset-page-prev").addEventListener("click", () => flipPresetPage(presetPage - 1));
get("preset-page-next").addEventListener("click", () => flipPresetPage(presetPage + 1));
presetFilter.addEventListener("change", () => {
  saveGallerySelection(`preset-group/manage/${presets.account}`, presetFilter.value);
  const indices = matchingPresetIndices();
  if (!indices.includes(presetIndex)) presetIndex = indices[0] ?? -1;
  presetPage = 1;
  fillPreset();
});

presetGroup.addEventListener("change", updatePresetDraft);

function fillPreset() {
  const row = presets.presets[presetIndex];
  for (const key of presetFields) get(`preset-${key}`).value = row?.[key] ?? "";
  presetGroup.replaceChildren(new Option("未分组", ""), ...presets.groups.map(group => new Option(group, group)));
  presetGroup.value = row ? row.group ?? "" : presetGroupDefault();
  presetRecommendations.setRows(row?.recommended_configs);
  presetPreview = row?.preview ?? "";
  renderPresetPreview();
  const byNumber = `#${presetIndex + 1}`;
  const reference = !row ? "1" : presets.presets.some((entry) => entry.name === byNumber) ? `"${row.name}"` : byNumber;
  get("preset-command").textContent = `/comfy gen --preset ${reference}`;
  get("preset-discard").hidden = true;
  renderPresetList();
}

function selectPreset(index) {
  if (loading || !get("preset-discard").hidden) return;
  presetIndex = index;
  fillPreset();
  message("");
  get("preset-name").focus();
}

async function movePreset(from, to) {
  if (loading || !presets || !get("preset-discard").hidden) return;
  const { account, revision } = presets;
  const rows = movedRows(presets.presets, from, to);
  const active = presets.presets[presetIndex];
  loading = true;
  setPresetBusy(true);
  message("正在保存预设编号…");
  try {
    const saved = await bridge.apiPost("studio/presets", { account, revision, presets: rows });
    renderPresets(saved, rows.indexOf(active), to);
    completed(`已保存。${rows[to].name} 现在是 ${to + 1} 号。`);
  } catch (error) {
    message(error.message, true);
  } finally {
    loading = false;
    setPresetBusy(false);
  }
}

function renderPresets(data, index, pageIndex = index, reveal = false) {
  const savedGroup = readGallerySelection(`preset-group/manage/${data.account}`);
  presetGroupFilter(presetFilter, data.groups, savedGroup ?? "");
  presets = data;
  const accounts = get("preset-account");
  if (![...accounts.options].some((option) => option.value === data.account)) {
    accounts.add(new Option(presetAccountLabel(data.account), data.account));
  }
  accounts.value = data.account;
  get("preset-account-title").textContent = presetAccountLabel(data.account);
  get("preset-usage").hidden = data.account === "legacy";
  get("preset-form").hidden = get("preset-reload").hidden = false;
  get("preset-variants-panel").hidden = false;
  presetVariants.setRows(data.variants);
  get("preset-path").textContent = `本地文件 · ${data.path}`;
  presetIndex = index;
  if (pageIndex >= 0 && !inPresetGroup(data.presets[pageIndex], presetFilter.value)) {
    if (reveal) presetFilter.value = "";
    else presetIndex = pageIndex = matchingPresetIndices()[0] ?? -1;
  }
  presetPage = Math.floor(Math.max(0, matchingPresetIndices().indexOf(pageIndex)) / presetPageSize) + 1;
  fillPreset();
}

async function openPresetAccount(account, reload = false, identity) {
  if (loading || !get("preset-discard").hidden) {
    get("preset-account").value = presets?.account ?? "";
    if (!loading) message("请先保存或放弃当前修改。", true);
    return;
  }
  if (!account) {
    presets = undefined;
    get("preset-form").hidden = get("preset-reload").hidden = get("preset-variants-panel").hidden = true;
    message("");
    return;
  }
  loading = true;
  setPresetBusy(true);
  try {
    const [data] = await Promise.all([
      bridge.apiGet("studio/presets", { account }),
      ...(identity ? [loadPresetAccounts(get("preset-account"), "请选择用户", account)] : []),
    ]);
    const name = account === presets?.account ? presets.presets[presetIndex]?.name : "";
    const index = identity ? data.presets.findIndex((row) => row.id === identity)
      : name ? data.presets.findIndex((row) => row.name === name) : 0;
    renderPresets(data, data.presets.length ? index : -1, undefined, Boolean(identity));
    if (identity && index < 0) message("这条预设已删除。", true);
    else if (reload) completed("已重新读取提示词预设文件。");
    else message("");
  } catch (error) {
    get("preset-account").value = presets?.account ?? "";
    message(error.message, true);
  } finally {
    setPresetBusy(false);
    loading = false;
  }
}
function openImagePreset(account, identity) {
  if (!studio || loading || get("save").disabled) return;
  if (!get("preset-discard").hidden) {
    showPanel("presets", get("open-presets"));
    message("请先保存或放弃未保存的预设改动。", true);
    return;
  }
  showPanel("presets", get("open-presets"));
  openPresetAccount(account, false, identity);
}
get("open-presets").addEventListener("click", async () => {
  if (!studio || loading || get("save").disabled || !get("presets").hidden) return;
  loading = true;
  try {
    await loadPresetAccounts(get("preset-account"), "请选择用户", presets?.account);
    showPanel("presets", get("open-presets"));
    message("");
  } catch (error) {
    message(error.message, true);
  } finally {
    loading = false;
  }
});
get("preset-account").addEventListener("change", (event) => openPresetAccount(event.target.value));
get("preset-open-account").addEventListener("click", () => {
  const platform = get("preset-platform").value.trim();
  const user = get("preset-user").value.trim();
  if (!platform || platform.includes(":") || !user) {
    message("请填写有效的平台实例 ID 和用户 ID。", true);
    return;
  }
  openPresetAccount(`${platform}:${user}`);
});
get("preset-reload").addEventListener("click", () => openPresetAccount(presets.account, true));

function setPresetBusy(busy) {
  for (const key of presetFields) get(`preset-${key}`).readOnly = busy;
  for (const id of ["preset-save", "preset-discard", "preset-reload", "preset-account", "preset-open-account"]) get(id).disabled = busy;
  get("preset-preview-select").disabled = get("preset-preview-clear").disabled = busy;
  presetGroup.disabled = busy;
  presetRecommendations.setBusy(busy);
  presetVariants.setBusy(busy);
  renderPresetList(busy);
}

const presetGroupsDialog = get("preset-groups-dialog");
const presetGroupsEdit = get("preset-groups-edit");
const presetGroupName = get("preset-group-name");
const presetGroupsStatus = get("preset-groups-status");
function editPresetGroup() {
  const group = presetGroupsEdit.value;
  presetGroupName.value = group;
  get("preset-group-save").textContent = group ? "保存组名" : "添加分组";
  get("preset-group-delete").hidden = !group;
  presetGroupsStatus.textContent = group ? "删除分组会把组内预设移到「未分组」。" : "";
}

get("preset-manage-groups").addEventListener("click", () => {
  presetGroupsEdit.replaceChildren(new Option("＋ 新加分组", ""), ...presets.groups.map(group => new Option(group, group)));
  presetGroupsEdit.value = presetGroupDefault();
  editPresetGroup();
  presetGroupsDialog.showModal();
});
presetGroupsEdit.addEventListener("change", editPresetGroup);
get("preset-groups-close").addEventListener("click", () => presetGroupsDialog.close());
presetGroupsDialog.addEventListener("cancel", event => { if (loading) event.preventDefault(); });
get("preset-groups-form").addEventListener("submit", event => { event.preventDefault(); void savePresetGroup(false); });
get("preset-group-delete").addEventListener("click", () => savePresetGroup(true));

async function savePresetGroup(remove) {
  if (loading || !presets) return;
  const previous = presetGroupsEdit.value;
  const name = remove ? "" : presetGroupName.value.trim();
  const {account, revision, groups} = presets;
  if (!remove && !name) { presetGroupsStatus.textContent = "请填写分组名称。"; return; }
  if (groups.some(group => group !== previous && group.toLowerCase() === name.toLowerCase())) {
    presetGroupsStatus.textContent = "已有同名分组。";
    return;
  }
  const rows = presets.presets.map(row => row.group === previous ? {...row, group: name || null} : row);
  const updatedGroups = previous ? groups.map(group => group === previous ? name : group).filter(Boolean) : [...groups, name];
  const fields = [...presetGroupsDialog.querySelectorAll("button, input, select")];
  loading = true;
  fields.forEach(field => { field.disabled = true; });
  try {
    const data = await bridge.apiPost("studio/presets", {account, revision, presets: rows, groups: updatedGroups});
    const filter = !previous || presetGroupDefault() === previous ? (name ? `group:${name}` : "ungrouped") : presetFilter.value;
    saveGallerySelection(`preset-group/manage/${account}`, filter);
    presetGroupFilter(presetFilter, data.groups, filter);
    const index = inPresetGroup(data.presets[presetIndex], filter) ? presetIndex : data.presets.findIndex(row => inPresetGroup(row, filter));
    renderPresets(data, index);
    presetGroupsDialog.close();
    completed(remove ? "分组已删除。" : "分组已保存。");
  } catch (error) {
    presetGroupsStatus.textContent = error.message;
  } finally {
    loading = false;
    fields.forEach(field => { field.disabled = false; });
    setPresetBusy(false);
  }
}

function comparePresets(existing, incoming, index, total, variant = false) {
  const dialog = get("preset-conflict");
  get("preset-conflict-progress").textContent = `第 ${index} / ${total} 个冲突 · ${incoming.name}`;
  const comparison = get("preset-comparison");
  comparison.replaceChildren();
  const columns = document.createElement("div");
  columns.className = "preset-pair";
  for (const title of ["现有版", "导入版"]) {
    const label = document.createElement("strong");
    label.textContent = title;
    columns.append(label);
  }
  comparison.append(columns);
  const details = variant ? [] : [["group", "分组"], ["recommended_configs", "建议配置"]];
  for (const [key, title] of [["name", "名称"], ...details,
    ["positive", "正向提示词"], ["negative", "负向提示词"]]) {
    const label = document.createElement("h3");
    const values = [existing, incoming].map(row => key === "recommended_configs"
      ? (row[key] ?? []).map(({workflow, name}) => `${workflowTitle(workflow)} · ${name}`).join("\n") : row[key] ?? "");
    const changed = values[0] !== values[1];
    label.textContent = changed ? `${title} · 有差异` : title;
    const pair = document.createElement("div");
    pair.className = "preset-pair";
    pair.classList.toggle("changed", changed);
    for (const value of values) {
      const content = document.createElement("pre");
      content.textContent = value || "（空）";
      pair.append(content);
    }
    comparison.append(label, pair);
  }
  dialog.returnValue = "cancel";
  return new Promise((resolve) => {
    dialog.addEventListener("close", () => resolve(dialog.returnValue), { once: true });
    dialog.showModal();
  });
}

get("preset-conflict").addEventListener("cancel", (event) => {
  event.preventDefault();
  event.currentTarget.close("cancel");
});

async function importPresets(file) {
  const account = get("export-preset-account").value;
  if (presets?.account === account && !get("preset-discard").hidden) {
    throw new Error("此用户有未保存的预设修改，请先保存或放弃修改。");
  }
  const incoming = await readImportJson(file);
  const data = await bridge.apiPost("studio/presets/import", {
    presets: Array.isArray(incoming) ? incoming : incoming?.presets, groups: incoming?.groups ?? [],
    variants: incoming?.variants ?? [], account,
  });
  const rows = [...data.presets];
  const reviewedPositions = new Set();
  const total = data.positions.filter((position) => position !== null).length;
  let added = 0;
  let replaced = 0;
  let reviewed = 0;
  let firstReplacement = -1;
  for (const [index, row] of data.incoming.entries()) {
    const position = data.positions[index];
    if (position === null) {
      rows.push(row);
      added++;
      continue;
    }
    if (reviewedPositions.has(position)) throw new Error("导入文件中有多条预设指向同一个现有预设。");
    reviewedPositions.add(position);
    const choice = await comparePresets(rows[position], row, ++reviewed, total);
    if (choice !== "existing" && choice !== "incoming") {
      message("已取消导入。");
      return;
    }
    if (choice === "incoming") {
      rows[position] = { ...row, id: rows[position].id };
      if (!replaced) firstReplacement = position;
      replaced++;
    }
  }
  const groupKeys = new Set(data.groups.map(group => group.toLowerCase()));
  const newGroups = data.incoming_groups.filter(group => !groupKeys.has(group.toLowerCase()));
  const variants = new Map(data.variants.map(row => [row.name.toLowerCase(), row]));
  const incomingVariants = data.incoming_variants.filter(row => {
    const current = variants.get(row.name.toLowerCase());
    return !current || current.positive !== row.positive || current.negative !== row.negative;
  });
  const variantConflicts = incomingVariants.filter(row => variants.has(row.name.toLowerCase())).length;
  let changedVariants = 0, variantIndex = 0;
  for (const variant of incomingVariants) {
    const key = variant.name.toLowerCase();
    if (variants.has(key)) {
      const choice = await comparePresets(variants.get(key), variant, ++variantIndex, variantConflicts, true);
      if (choice === "existing") continue;
      if (choice !== "incoming") {
        message("已取消导入。");
        return;
      }
    }
    variants.set(key, variant);
    changedVariants++;
  }
  if (!added && !replaced && !newGroups.length && !changedVariants) {
    completed("已保留全部现有预设。");
    return;
  }
  const saved = await bridge.apiPost("studio/presets", {
    presets: rows, groups: [...data.groups, ...newGroups], variants: [...variants.values()], revision: data.revision, account,
  });
  if (presets?.account === account) {
    renderPresets(saved, added ? data.presets.length : replaced ? firstReplacement : presetIndex);
  }
  completed(`已导入 ${added} 项预设及 ${newGroups.length} 个分组，覆盖 ${replaced} 项主预设，保存 ${changedVariants} 项次预设。`);
}

get("preset-new").addEventListener("click", () => selectPreset(-1));
function updatePresetDraft() {
  const row = presets.presets[presetIndex];
  const modified = presetPreview !== (row?.preview ?? "")
    || presetGroup.value !== (row ? row.group ?? "" : presetGroupDefault())
    || JSON.stringify(presetRecommendations.rows) !== JSON.stringify(row?.recommended_configs ?? [])
    || presetFields.some((key) => get(`preset-${key}`).value !== (row?.[key] ?? ""));
  if (get("preset-discard").hidden === !modified) return;
  get("preset-discard").hidden = !modified;
  renderPresetList();
}

async function renderPresetPreview() {
  const request = ++presetPreviewRequest;
  const open = get("preset-preview-open");
  const img = get("preset-preview-image");
  const status = get("preset-preview-status");
  open.hidden = true;
  img.removeAttribute("src");
  get("preset-preview-clear").hidden = !presetPreview;
  status.textContent = presetPreview ? "正在读取预览…" : "可以从图集中选择图片作为效果参考。";
  if (!presetPreview) return;
  try {
    const { src } = await bridge.apiGet("studio/images/file", { id: presetPreview });
    if (request !== presetPreviewRequest) return;
    img.src = src;
    open.hidden = false;
    status.textContent = "";
  } catch {
    if (request === presetPreviewRequest) status.textContent = "预览图已不可用，可以重新选择。";
  }
}

get("preset-preview-select").addEventListener("click", () => {
  if (loading || !presets) return;
  imageReviews.pickResource("gallery", ({entry}) => {
    presetPreview = entry.id;
    renderPresetPreview();
    updatePresetDraft();
  }, {galleryScope: "preset-preview", title: "从图集选择预设效果图"});
});
get("preset-preview-clear").addEventListener("click", () => {
  presetPreview = "";
  renderPresetPreview();
  updatePresetDraft();
  get("preset-preview-select").focus();
});
get("preset-preview-open").addEventListener("click", () => {
  if (presetPreview) imageReviews.openOriginal({
    id: presetPreview, name: get("preset-name").value || "预设效果图", rating: "预览",
  }, undefined, { readOnly: true });
});
get("preset-form").addEventListener("input", updatePresetDraft);
get("preset-discard").addEventListener("click", () => {
  fillPreset();
  message("");
});
get("preset-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (loading || !presets) return;
  loading = true;
  const saved = presets.presets[presetIndex];
  const row = saved ? { id: saved.id } : {};
  for (const key of presetFields) {
    const input = get(`preset-${key}`);
    row[key] = input.value;
  }
  if (presetPreview) row.preview = presetPreview;
  if (presetGroup.value) row.group = presetGroup.value;
  if (presetRecommendations.rows.length) row.recommended_configs = presetRecommendations.rows;
  const rows = [...presets.presets];
  const index = presetIndex === -1 ? rows.length : presetIndex;
  rows[index] = row;
  setPresetBusy(true);
  try {
    const data = await bridge.apiPost("studio/presets", { presets: rows, revision: presets.revision, account: presets.account });
    renderPresets(data, index);
    completed("提示词预设已保存。");
  } catch (error) {
    message(error.message, true);
  } finally {
    setPresetBusy(false);
    loading = false;
  }
});

mountPromptLibrary({ get, bridge, message, notify });
mountReverseHistory({get, bridge, showPanel, notify, canOpen: () => studio && !loading && !get("save").disabled});
mountModelCatalog({get, bridge, showPanel, workflowTitle, orderWorkflows: orderByWorkflowTabs,
  canOpen: () => studio && !loading && !get("save").disabled});

const queueStates = { queued: "等待中", running: "处理中", completed: "已完成", failed: "失败", cancelled: "已取消" };
const queuePresetGroupScope = () => `preset-group/task/${get("queue-preset-account").value}`;
const taskPresets = mountTaskPresets({bridge, select: get("queue-preset"), button: get("queue-preset-picker"),
  onSelect: showQueuePresetRecommendations, readGroup: () => readGallerySelection(queuePresetGroupScope()),
  saveGroup: value => saveGallerySelection(queuePresetGroupScope(), value)});
const queuePresetVariants = mountTaskPresetVariants({
  container: get("queue-preset-variant-field"), modeControl: get("queue-preset-variant-mode"),
  select: get("queue-preset-variant"), positive: get("queue-positive"), negative: get("queue-negative"),
  onChange: queueDraftSave, reportError: error => createTaskMessage(error, true),
});
const jobDetails = mountJobDetails({bridge, workflowTitle, states: queueStates});
let queueSnapshot = "";
let queueJobs = [];
let queueReading = false;
let queueWriting = false;
let queueMutation = 0;
let queueTimeouts;
let qqTimeouts;
let savedQQTimeout;

function renderQQTimeout(reset = false) {
  const name = get("queue-qq-workflow").value;
  const workflow = studio.workflows.find((item) => item.name === name);
  if (!qqTimeouts || !workflow) return;
  const seconds = qqTimeouts.get(name) ?? null;
  const limits = queueTimeouts[workflow.output_type === "video" ? "video" : "image"];
  const input = get("queue-qq-timeout");
  if (reset || savedQQTimeout === undefined || input.value === String(savedQQTimeout ?? "")) {
    input.value = seconds ?? "";
  }
  savedQQTimeout = seconds;
  input.min = queueTimeouts.min;
  input.max = limits.max;
  input.placeholder = `默认 ${limits.default} 秒`;
  input.disabled = get("queue-qq-timeout-save").disabled = false;
  get("queue-qq-timeout-note").textContent = seconds === null
    ? `当前使用默认值 ${limits.default} 秒。`
    : `当前使用 ${seconds} 秒。`;
}

function queueMessage(text, error = false) {
  setStatus("queue-status", text, error);
}

function createTaskMessage(text, error = false) {
  setStatus("create-task-status", text, error);
}

const queueRenderKeys = new WeakMap();
function renderQueueJobs(id, jobs, empty) {
  const list = get(id);
  const signature = JSON.stringify([jobs, empty]);
  if (queueRenderKeys.get(list) === signature) return;
  queueRenderKeys.set(list, signature);
  list.replaceChildren();
  if (!jobs.length) {
    const note = document.createElement("p");
    note.textContent = empty;
    list.append(note);
    return;
  }
  for (const job of jobs) {
    const row = document.createElement("article");
    row.className = "queue-row";
    row.dataset.state = job.state;
    const heading = document.createElement("div");
    heading.className = "queue-heading";
    const title = document.createElement("strong");
    title.textContent = workflowTitle(job.workflow);
    const state = document.createElement("span");
    state.className = "pill";
    state.textContent = job.preparing ? "准备工作流中" : (queueStates[job.state] ?? job.state);
    heading.append(title, state);
    const inspect = document.createElement("button");
    inspect.type = "button";
    inspect.className = "queue-detail-open";
    inspect.textContent = "查看配置";
    inspect.dataset.jobId = job.id;
    inspect.addEventListener("click", () => jobDetails.open(job.id));
    heading.append(inspect);
    row.addEventListener("click", event => {
      if (!event.target.closest("button, a") && !window.getSelection()?.toString()) jobDetails.open(job.id);
    });
    if (job.can_cancel) {
      const cancel = document.createElement("button");
      cancel.type = "button";
      cancel.textContent = "取消任务";
      cancel.className = "queue-stop";
      cancel.addEventListener("click", () => changeQueue(
        "studio/queue/cancel", { id: job.id }, cancel,
        (result) => result.state === "cancelled" ? "任务已取消。" : "任务已结束。",
      ));
      heading.append(cancel);
    }
    const details = document.createElement("small");
    const timing = job.timeout_scope === "qq" ? "QQ 等待提醒" : job.timeout_scope === "caption" ? "反推超时" : "";
    details.textContent = `任务 ${job.id}${job.seed ? ` · 种子 ${job.seed}` : ""}${timing ? ` · ${timing} ${job.timeout_seconds} 秒` : ""}`;
    row.append(heading, details);
    const outputs = remote ? job.outputs.map((path) => path.split(/[\\/]/).at(-1)) : job.outputs;
    for (const text of [job.error, ...outputs].filter(Boolean)) {
      const detail = document.createElement("small");
      detail.textContent = text;
      if (text === job.error) detail.className = "job-error";
      row.append(detail);
    }
    if (job.video_previews?.length) {
      const actions = document.createElement("div");
      actions.className = "row-actions";
      for (const { label, name, file } of job.video_previews) {
        const preview = document.createElement("button");
        preview.type = "button";
        preview.textContent = label;
        preview.onclick = () => videos.play({ name }, label, () => bridge.apiPost("studio/h3/media/preview", { file }));
        actions.append(preview);
      }
      row.append(actions);
    }
    list.append(row);
  }
}

const activeQueueJob = job => job.state === "queued" || job.state === "running";
const activeQueuePageSize = 6;
const activeQueueKey = pageKey("active-queue");
let activeQueuePage = 1;

function renderActiveQueue() {
  const jobs = queueJobs.filter(activeQueueJob);
  const pages = Math.max(1, Math.ceil(jobs.length / activeQueuePageSize));
  activeQueuePage = Math.min(pages, Math.max(1, activeQueuePage));
  const start = (activeQueuePage - 1) * activeQueuePageSize;
  renderQueueJobs("queue-active", jobs.slice(start, start + activeQueuePageSize), "当前没有等待或处理中的任务。");
  get("queue-active-pages").hidden = pages === 1;
  get("queue-active-page").textContent = `第 ${activeQueuePage} / ${pages} 页`;
  get("queue-active-prev").disabled = activeQueuePage === 1;
  get("queue-active-next").disabled = activeQueuePage === pages;
}
get("queue-active-prev").onclick = () => { activeQueuePage--; renderActiveQueue(); savePage(activeQueueKey, activeQueuePage); };
get("queue-active-next").onclick = () => { activeQueuePage++; renderActiveQueue(); savePage(activeQueueKey, activeQueuePage); };
const recentState = get("recent-state"), recentSearch = get("recent-search");
const recentKey = pageKey("recent-queue");
let recentPage = 1;
function renderRecentQueue() {
  if (!get("queue-recent-disclosure").open) return;
  const query = recentSearch.value.trim().toLowerCase();
  const rows = queueJobs.filter(job => {
    if (activeQueueJob(job) || (recentState.value && job.state !== recentState.value)) return false;
    if (!query) return true;
    const names = job.outputs.map((path) => path.split(/[\\/]/).at(-1));
    return [job.workflow, workflowTitle(job.workflow), job.id, job.seed, job.error, ...names]
      .some(value => String(value ?? "").toLowerCase().includes(query));
  }).reverse();
  const pages = Math.max(1, Math.ceil(rows.length / 10));
  recentPage = Math.max(1, Math.min(recentPage, pages));
  renderQueueJobs("queue-recent", rows.slice((recentPage - 1) * 10, recentPage * 10),
    query || recentState.value ? "没有匹配的任务，请调整关键词或状态。" : "暂无最近任务。");
  get("recent-pages").hidden = !rows.length;
  get("recent-count").textContent = `共 ${rows.length} 项 · ${recentPage} / ${pages} 页`;
  get("recent-prev").disabled = recentPage === 1;
  get("recent-next").disabled = recentPage === pages;
}
recentSearch.oninput = recentState.onchange = () => { recentPage = 1; renderRecentQueue(); };
function stepRecent(delta) {
  recentPage += delta;
  renderRecentQueue();
  if (!recentState.value && !recentSearch.value.trim()) savePage(recentKey, recentPage);
}
get("recent-prev").onclick = () => stepRecent(-1);
get("recent-next").onclick = () => stepRecent(1);
get("queue-recent-disclosure").addEventListener("toggle", () => {
  if (!recentState.value && !recentSearch.value.trim()) recentPage = readPage(recentKey);
  renderRecentQueue();
});

function updateQueueJobs(jobs) {
  queueJobs = jobs;
  const activity = get("queue-activity");
  const waiting = jobs.filter(job => job.state === "queued").length;
  const running = jobs.filter(job => job.state === "running").length;
  activity.hidden = !waiting && !running;
  activity.textContent = `处理中 ${running}　·　等待中 ${waiting}`;
  get("queue-cancel-all").disabled = !jobs.some(activeQueueJob);
  renderActiveQueue();
  renderRecentQueue();
}

function showAcceptedJobs(rows) {
  if (!rows?.length) return;
  const jobs = new Map(queueJobs.map(job => [job.id, job]));
  for (const job of rows) jobs.set(job.id, job);
  updateQueueJobs([...jobs.values()]);
  queueSnapshot = "";
  get("queue-summary").textContent = "任务已受理，正在同步队列…";
}

async function refreshQueue(reportError = false) {
  const panel = get("queue");
  if (panel.hidden) return;
  if (queueReading || queueWriting) {
    if (reportError) notify("队列正在更新。");
    return;
  }
  queueReading = true;
  const mutation = queueMutation;
  const summary = get("queue-summary");
  if (!queueSnapshot) summary.textContent = "正在读取队列…";
  if (reportError || !queueSnapshot) summary.setAttribute("aria-busy", "true");
  try {
    const data = await bridge.apiGet("studio/queue");
    if (panel.hidden || queueWriting || mutation !== queueMutation) return;
    if (reportError) {
      queueMessage("");
      notify("队列已刷新。");
    }
    get("queue-sync-warning").hidden = true;
    get("queue-cancel-all").disabled = !data.jobs.some(activeQueueJob);
    const snapshot = JSON.stringify(data);
    if (snapshot === queueSnapshot) return;
    queueSnapshot = snapshot;
    get("queue-count").max = data.limit;
    queueTimeouts = data.timeouts;
    qqTimeouts = new Map(Object.entries(data.qq_timeouts));
    renderQQTimeout();
    summary.textContent = `当前队列 · ${data.active} / ${data.limit}`;
    updateQueueJobs(data.jobs);
  } catch (error) {
    if (!panel.hidden && mutation === queueMutation) {
      const warning = get("queue-sync-warning");
      warning.hidden = false;
      warning.textContent = (queueSnapshot ? "当前显示上次同步的队列。" : "队列读取失败。") + "正在自动重试。";
      get("queue-cancel-all").disabled = true;
      if (reportError) notify(error.message);
    }
  } finally {
    queueReading = false;
    summary.removeAttribute("aria-busy");
    if (!queueSnapshot) summary.textContent = "当前队列";
    if (mutation !== queueMutation && !queueWriting) void refreshQueue();
  }
}

async function changeQueue(endpoint, data, button, successMessage, { create = false, opensQueue = () => false } = {}) {
  if (queueWriting) {
    notify("正在处理上一项操作。");
    return;
  }
  queueWriting = button.disabled = true;
  queueMutation++;
  const report = (text, error = false) => create && !get("create-task").hidden ? createTaskMessage(text, error) : queueMessage(text, error);
  const accepted = (result) => {
    if (!create || !opensQueue(result)) return;
    if (!get("create-task").hidden) openQueue();
    if (!get("queue").hidden) showAcceptedJobs(result.jobs);
  };
  report("正在处理…");
  notify("正在处理…");
  try {
    const payload = typeof data === "function" ? await data() : data;
    let result;
    if (Array.isArray(payload)) {
      result = {jobs: []};
      for (const [index, item] of payload.entries()) {
        report(`正在提交第 ${index + 1} / ${payload.length} 张…`);
        try {
          const response = await bridge.apiPost(endpoint, typeof item === "function" ? await item() : item);
          result.jobs.push(...(response.jobs ?? []));
          accepted(response);
        } catch (error) {
          throw new Error(`第 ${index + 1} 张失败：${error.message}。前 ${index} 张已受理，请勿重复提交。`);
        }
      }
    } else {
      result = await bridge.apiPost(endpoint, payload);
      accepted(result);
    }
    const text = successMessage(result);
    report(text);
    notify(text);
  } catch (error) {
    report(error.message, true);
  } finally {
    queueWriting = button.disabled = false;
    if (create && !get("create-task").hidden) queueDraftSave();
    void refreshQueue();
  }
}

let queuePresetRequest = 0;
async function loadQueuePresets(keep = false) {
  const scope = get("queue-preset-account");
  const account = scope.value;
  const select = get("queue-preset");
  const version = ++queuePresetRequest;
  const current = () => version === queuePresetRequest && !select.disabled && scope.value === account;
  const selectedPreset = keep ? select.value : "";
  const selectedVariant = keep ? queuePresetVariants.selection : undefined;
  select.replaceChildren(new Option("不使用预设", ""));
  taskPresets.setRows([]);
  queuePresetVariants.setRows([], !select.disabled, selectedVariant);
  if (!account || !current()) return;
  try {
    const data = await bridge.apiGet("studio/presets", { account });
    if (!current()) return;
    for (const [index, row] of data.presets.entries()) select.add(new Option(`${index + 1}. ${row.name}`, row.name));
    if (data.presets.some((row) => row.name === selectedPreset)) select.value = selectedPreset;
    taskPresets.setRows(data.presets, data.groups);
    queuePresetVariants.setRows(data.variants ?? [], true, selectedVariant);
  } catch (error) {
    if (!get("create-task").hidden && current()) createTaskMessage(error.message, true);
  }
}

const builtinQueueCommands = [
  ["遍历人物 LoRA", "/comfy sweep lora --wf wai --preset 1"],
  ["Advanced Gemma V40 人物 LoRA 扫图", "/comfy sweep lora --wf v40 --preset 1 --seed 42"],
  ["遍历提示词预设", "/comfy sweep presets --wf wai --lora C1"],
  ["选择下次 LoRA", "/comfy lora wai use C1"],
  ["生成图片", "/comfy gen --wf wai watercolor landscape"],
  ["Detailer V40 局部修复", "/comfy gen --wf detailer detailed face"],
  ["Advanced Gemma V40", "/comfy gen --wf v40 --feet on 1girl, full body --raw"],
  ["按多个预设遍历人物 LoRA", "/comfy sweep lora --wf v40 --preset 1,2 --seed 42"],
  ["Anima T2I 深度控制", "/comfy gen --wf t2i 雨夜街景 --raw"],
  ["MiniMax H3 · 搜种", "/comfy gen --wf h3 --seed 1000 A red fox walks through snow --raw"],
  ["MiniMax H3 · 放大定稿", "/comfy gen --wf h3-final --seed 2000 A red fox walks through snow --raw"],
];
const commandTemplateSelect = get("queue-command-template");
const commandTemplateSave = get("queue-command-template-save");
const commandTemplateDelete = get("queue-command-template-delete");
let savedQueueCommands = new Map();

function renderCommandTemplates(templates, selection = commandTemplateSelect.value) {
  savedQueueCommands = new Map(Object.entries(templates));
  commandTemplateSelect.replaceChildren(new Option("选择模板", ""));
  for (const [index, [title]] of builtinQueueCommands.entries()) {
    commandTemplateSelect.add(new Option(title, `builtin:${index}`));
  }
  for (const name of savedQueueCommands.keys()) {
    commandTemplateSelect.add(new Option(name, `saved:${name}`));
  }
  if ([...commandTemplateSelect.options].some((option) => option.value === selection)) {
    commandTemplateSelect.value = selection;
  }
  commandTemplateDelete.disabled = !commandTemplateSelect.value.startsWith("saved:");
}

async function refreshCommandTemplates() {
  if (commandTemplateSave.disabled) return;
  commandTemplateSave.disabled = commandTemplateDelete.disabled = true;
  try {
    const { templates } = await bridge.apiGet("studio/queue/templates");
    renderCommandTemplates(templates);
  } catch (error) {
    if (!get("create-task").hidden) createTaskMessage(error.message, true);
  } finally {
    commandTemplateSave.disabled = false;
    commandTemplateDelete.disabled = !commandTemplateSelect.value.startsWith("saved:");
  }
}

async function changeCommandTemplate(name, command) {
  if (commandTemplateSave.disabled) return;
  commandTemplateSave.disabled = commandTemplateDelete.disabled = true;
  try {
    const { templates } = await bridge.apiPost("studio/queue/templates", { name, command });
    renderCommandTemplates(templates, command === null ? "" : `saved:${name.trim()}`);
    if (command === null) get("queue-command-template-name").value = "";
    const text = command === null ? "已删除常用命令。" : "已保存常用命令。";
    createTaskMessage(text);
    notify(text);
  } catch (error) {
    createTaskMessage(error.message, true);
  } finally {
    commandTemplateSave.disabled = false;
    commandTemplateDelete.disabled = !commandTemplateSelect.value.startsWith("saved:");
  }
}

renderCommandTemplates({});
commandTemplateSelect.addEventListener("change", () => {
  const value = commandTemplateSelect.value;
  const saved = value.startsWith("saved:");
  commandTemplateDelete.disabled = !saved || commandTemplateSave.disabled;
  if (!value) return;
  const name = saved ? value.slice(6) : "";
  get("queue-command-template-name").value = name;
  get("queue-command-text").value = saved ? savedQueueCommands.get(name) : builtinQueueCommands[Number(value.slice(8))][1];
  scheduleCommandControls();
});
commandTemplateSave.addEventListener("click", () =>
  changeCommandTemplate(get("queue-command-template-name").value, get("queue-command-text").value));
commandTemplateDelete.addEventListener("click", () =>
  changeCommandTemplate(commandTemplateSelect.value.slice(6), null));

const queueMode = get("queue-create-mode");
const queueWorkflow = get("queue-workflow");
const queueConfig = get("queue-workflow-config");
let queueConfigReady = Promise.resolve();
let queueConfigRevision;
let queueConfigError = "";
let appliedQueueConfig;
let queuePresetRecommendation;
let applyingQueuePreset = false;
const queueConfigKey = name => `comfy-task-config:${name}`;
const taskMemory = createTaskMemory(bridge, text => notify(text, true), {
  hostedDrafts: !remote && window.origin === "null",
});
let taskMemoryWorkflow, restoringTaskMemory = false, taskMemoryVersion = 0;
const queueVideoDuration = get("queue-video-duration");
const queuePresetFields = ["queue-preset-account", "queue-preset"];
const rememberedFields = ["queue-positive", "queue-negative", "queue-count", ...queuePresetFields, "queue-lora-mode", "queue-command-text", "remote-command-account", "queue-video-duration"];
const taskFieldDefaults = Object.fromEntries(rememberedFields.map(id => [id, get(id).value]));
function rememberedQueueConfig(name) {
  const saved = taskMemory.read(`workflow:${name}`);
  if (Object.hasOwn(saved, "config")) return saved.config;
  try { return localStorage.getItem(queueConfigKey(name)) || ""; } catch { return ""; }
}
function rememberQueueConfig(name, value) {
  taskMemory.save(`workflow:${name}`, {...taskMemory.read(`workflow:${name}`), config: value});
  try { localStorage.setItem(queueConfigKey(name), value); } catch { /* Browser storage may be disabled. */ }
}
async function applyQueueConfig() {
  const workflow = queueWorkflow.value, name = queueConfig.value;
  queueConfigError = "";
  appliedQueueConfig = null;
  queueWorkflow.disabled = queueConfig.disabled = get("queue-add").disabled = true;
  get("queue-features").inert = true;
  try {
    if (name) {
      if (unsaved.length) throw new Error("工作流参数尚未保存，请先保存或放弃更改。");
      createTaskMessage(`正在应用配置「${name}」…`);
      queueConfigRevision ??= (await bridge.apiGet(workflowConfigRoute, {workflow, task: "1"})).revision;
      const result = await bridge.apiPost(workflowConfigRoute, {
        action: "apply", workflow, name, revision: queueConfigRevision, task: true,
      });
      queueConfigRevision = result.settings.revision;
      Object.assign(studio.workflows.find(row => row.name === workflow), result.workflow);
      activeConfigs.set(workflow, result.name);
      appliedQueueConfig = {
        workflow, name, enabled: new Set(result.settings.branches.filter(branch => branch.enabled).map(branch => branch.id)),
      };
      // Re-read the settings page next time it opens instead of displaying stale values.
      if (current?.workflow === workflow) current = null;
    }
    if (queueMode.value === "simple") {
      taskControlWorkflow = undefined;
      const hadPresets = taskInputs.presets;
      renderTaskControlnets();
      renderQueueLoras();
      if (!hadPresets && taskInputs.presets) await loadCreatePresetAccounts("simple");
    }
    rememberQueueConfig(workflow, name);
    createTaskMessage(name ? `已选用「${name}」，下次继续使用。` : "使用当前参数，可调整本次功能。");
  } catch (error) {
    queueConfigRevision = undefined;
    queueConfigError = error.message;
    createTaskMessage(`配置未应用：${error.message}，请重新选择或选择当前参数。`, true);
  } finally {
    queueWorkflow.disabled = queueConfig.disabled = false;
    get("queue-add").disabled = Boolean(queueConfigError) || queueWriting;
    get("queue-features").inert = false;
  }
}
async function loadQueueConfigs(preferred) {
  const workflow = queueWorkflow.value;
  queueConfigError = "";
  queueWorkflow.disabled = queueConfig.disabled = get("queue-add").disabled = true;
  try {
    const {names, revision} = preferred ?? await bridge.apiGet(workflowConfigRoute, {workflow, task: "1"});
    queueConfigRevision = revision;
    const cached = preferred?.name ?? rememberedQueueConfig(workflow);
    queueConfig.replaceChildren(new Option("当前参数（自行调整）", ""), ...names.map(name => new Option(name, name)));
    if (cached && !names.includes(cached)) queueConfig.add(new Option(`${cached}（已失效，请重新选择）`, cached));
    queueConfig.value = cached;
    await applyQueueConfig();
  } catch (error) {
    queueConfigError = error.message;
    createTaskMessage(`读取配置失败：${error.message}，请重新打开新建任务重试。`, true);
  } finally {
    queueWorkflow.disabled = queueConfig.disabled = false;
    get("queue-add").disabled = Boolean(queueConfigError) || queueWriting;
  }
}
function changeTaskConfig() {
  clearTimeout(draftTimer);
  saveRichTaskDraft(queueMode.value);
  queueConfigReady = applyQueueConfig().then(async () => {
    queueWorkflow.disabled = queueConfig.disabled = get("queue-add").disabled = true;
    try { await restoreRichTaskDraft(); }
    finally {
      queueWorkflow.disabled = queueConfig.disabled = false;
      get("queue-add").disabled = Boolean(queueConfigError) || queueWriting;
    }
    saveTaskDraft();
  });
  return queueConfigReady;
}
queueConfig.addEventListener("change", changeTaskConfig);

function showQueuePresetRecommendations(row) {
  queuePresetRecommendation = row;
  const recommendations = get("queue-preset").disabled ? [] : row?.recommended_configs ?? [];
  get("queue-preset-recommendation").hidden = !recommendations.length;
  get("queue-preset-recommendations").replaceChildren(...recommendations.map(recommendation => {
    const {workflow, name} = recommendation;
    const available = recommendableWorkflow(studio.workflows.find(item => item.name === workflow));
    const label = `${workflowTitle(workflow)} · ${name}`;
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = "使用";
    button.setAttribute("aria-label", `使用建议配置 ${label}`);
    button.disabled = !available || applyingQueuePreset;
    button.onclick = () => applyQueuePresetRecommendation(row, recommendation);
    return presetRecommendationRow(`${label}${available ? "" : "（工作流不可用）"}`, button);
  }));
}

async function applyQueuePresetRecommendation(row, {workflow, name}) {
  if (applyingQueuePreset || queueWorkflow.disabled || queueWriting || queuePresetRecommendation !== row) return;
  const originalWorkflow = queueWorkflow.value;
  const accountSelect = get("queue-preset-account"), presetSelect = get("queue-preset");
  const account = accountSelect.value;
  applyingQueuePreset = true;
  showQueuePresetRecommendations(row);
  try {
    const configs = await bridge.apiGet(workflowConfigRoute, {workflow, task: "1"});
    if (get("create-task").hidden || queueMode.value !== "simple" || queueWorkflow.disabled || originalWorkflow !== queueWorkflow.value
        || queuePresetRecommendation !== row || accountSelect.value !== account) return;
    if (!configs.names.includes(name)) throw new Error(`建议配置「${name}」已不可用，请在提示词预设中重新选择。`);
    if (workflow === originalWorkflow) {
      queueConfig.replaceChildren(new Option("当前参数（自行调整）", ""), ...configs.names.map(name => new Option(name, name)));
      queueConfigRevision = configs.revision;
      queueConfig.value = name;
      await changeTaskConfig();
    } else {
      const variant = queuePresetVariants.selection;
      const prompts = variant.name ? {positive: get("queue-positive").value, negative: get("queue-negative").value} : {};
      queueWorkflow.value = workflow;
      await changeTaskWorkflow({...configs, name}, {account, name: row.name, variant, ...prompts});
      if (queueWorkflow.value !== workflow || queueMode.value !== "simple" || get("create-task").hidden || queueConfigError) return;
      if (accountSelect.value !== account || presetSelect.value !== row.name) throw new Error("所选提示词预设已不可用，请重新选择。");
      saveTaskDraft();
    }
  } catch (error) {
    createTaskMessage(error.message, true);
  } finally {
    applyingQueuePreset = false;
    showQueuePresetRecommendations(queuePresetRecommendation);
  }
}
const queueLora = get("queue-lora");
const queueLoraMode = get("queue-lora-mode");
const queueLoraChoice = get("queue-lora-choice");
const queueLoraAdd = get("queue-lora-add");
const queueLoraRows = get("queue-lora-rows");
const queueLoraStatus = get("queue-lora-status");
const queueLoras = new Map();
const queueStepProject = get("queue-lora-step-project");
const queueStepVersions = get("queue-lora-step-versions");
let queueStepSelection = {id: "", versions: []};
const queueAccountLoads = new Set();
let queueLoraWorkflow;
let queueLoraFamily;
let queueLoraRequest = 0;
let queueLoraEntries;
const taskControlnets = new Map();
const taskFeatures = mountTaskFeatures({
  bridge, host: get("queue-features"), fieldControl, encodeReference, magnify: imageReviews.magnify,
  onDraftChange: queueDraftSave,
  pickAdapterImage: (select, title) => imageReviews.pickResource("gallery", select, {
    gallery: "images/favourite", galleryScope: "reference", title,
  }),
  pickGallery: select => imageReviews.pickResource("gallery", select, {
    useControls: true, gallery: "images/favourite", galleryScope: "regional", title: "选择区域绘制参考底图",
  }),
  onControlChange(branch, checked, defaultEnabled) {
    const settings = taskControlnets.get(branch);
    if (!settings) return;
    settings.enabled.value = checked ? "on" : defaultEnabled === false ? "" : "off";
    settings.inherited = checked && defaultEnabled === true;
    settings.row.querySelector("[data-control-inherit]").hidden = !settings.inherited;
    settings.row.hidden = !checked;
    settings.fields.hidden = !checked;
    for (const input of settings.adjustments) input.disabled = !checked;
    get("queue-controlnets").hidden = ![...taskControlnets.values()].some(item => item.enabled.value === "on");
  },
});
let taskControlWorkflow;
let taskInputs = {};
let finalDefaults = "";

function renderQueueLoraChoices() {
  const previous = queueLoraChoice.value;
  const entries = (queueLoraEntries ?? []).filter(({ id }) => !queueLoras.has(id));
  queueLoraChoice.replaceChildren(new Option("请选择", ""), ...entries.map(
    ({ id, number, title, versions }) => new Option(`${number} · ${title}${versions ? " · 自训" : ""}`, id)
  ));
  if (entries.some(({ id }) => id === previous)) queueLoraChoice.value = previous;
  queueLoraAdd.disabled = !queueLoraChoice.value;
  get("queue-lora-preview").disabled = !queueLoraEntries?.find(row => row.id === queueLoraChoice.value)?.preview;
  const sweep = queueLoraMode.value === "sweep";
  const steps = queueLoraMode.value === "steps";
  const count = queueLoras.size;
  const selected = (queueLoraEntries ?? []).filter(({id}) => queueLoras.has(id));
  const characters = selected.filter(({category}) => category === "C").length;
  const fixed = selected.length - characters;
  get("queue-lora-hint").hidden = !sweep;
  renderQueueStepSweep(steps);
  if (!steps) get("queue-lora-summary").textContent = sweep
    ? `遍历 · ${characters ? `${characters} 个人物` : "全部人物"}${fixed ? ` ＋ ${fixed} 项固定叠加` : ""}`
    : (count ? `叠加 · ${count} 项` : "");
}

function renderQueueStepSweep(enabled, projectId = queueStepSelection.id) {
  get("queue-lora-step-sweep").hidden = !enabled;
  if (enabled) {
    const available = version => !version.trashed && version.registered !== false;
    const projects = (queueLoraEntries ?? []).filter(row =>
      queueLoras.has(row.id) && row.versions?.filter(available).length >= 2);
    const project = projects.find(row => row.id === projectId) ?? projects[0];
    queueStepProject.replaceChildren(...(projects.length
      ? projects.map(row => new Option(row.title, row.id)) : [new Option("暂无可遍历的训练项目", "")]));
    queueStepProject.disabled = !projects.length;
    queueStepProject.value = project?.id ?? "";
    const versions = project?.versions.filter(available) ?? [];
    const saved = queueStepSelection.id === project?.id ? new Set(queueStepSelection.versions) : null;
    queueStepVersions.replaceChildren(...versions.map(version =>
      trainingCheckbox(version, saved ? saved.has(version.id) : project.category === "C")));
    updateQueueStepSelection();
  }
  for (const [id, row] of queueLoras) {
    if (row.versionLabel) row.versionLabel.hidden = enabled && id === queueStepSelection.id;
  }
}

function updateQueueStepSelection() {
  const options = [...queueStepVersions.querySelectorAll("input")];
  queueStepSelection = {id: queueStepProject.value, versions: options.filter(input => input.checked).map(input => input.value)};
  const count = queueStepSelection.versions.length;
  get("queue-lora-step-all").hidden = !options.length;
  get("queue-lora-step-all").textContent = count === options.length ? "取消全选" : "全选步数";
  get("queue-lora-step-note").textContent = options.length
    ? "每个步数生成一个任务，同一批次共用种子。其他 LoRA 保持叠加。"
    : "请先添加至少有两个可用步数的训练项目。";
  get("queue-lora-summary").textContent = `步数遍历 · 已选 ${count} 个`;
}

queueStepProject.onchange = () => renderQueueStepSweep(true, queueStepProject.value);
queueStepVersions.addEventListener("change", updateQueueStepSelection);
get("queue-lora-step-all").onclick = () => {
  const inputs = [...queueStepVersions.querySelectorAll("input")];
  const check = inputs.some(input => !input.checked);
  for (const input of inputs) input.checked = check;
  updateQueueStepSelection();
};

let queueLoraReading;
async function loadQueueLoras() {
  if (!queueLora.open || !queueLoraFamily || queueLoraEntries) return;
  if (queueLoraReading?.version === queueLoraRequest) return queueLoraReading.promise;
  const version = ++queueLoraRequest;
  queueLoraStatus.textContent = "正在读取 LoRA…";
  const promise = (async () => {
  try {
    const { entries } = await bridge.apiGet("studio/queue/loras", { workflow: queueLoraWorkflow });
    if (version !== queueLoraRequest) return;
    queueLoraEntries = entries;
    for (const [id, selected] of queueLoras) {
      if (!entries.some(entry => entry.id === id)) selected.remove.click();
    }
    for (const entry of entries) {
      const selected = queueLoras.get(entry.id);
      if (selected) {
        renderQueueLoraPreset(selected.preset, entry);
        if (selected.version) selectTrainingVersion(selected.version, entry, selected.version.value);
      }
    }
    renderQueueLoraChoices();
    queueLoraStatus.textContent = entries.length ? "" : "此目录没有可用的 LoRA。";
  } catch (error) {
    if (version === queueLoraRequest) queueLoraStatus.textContent = error.message;
  } finally {
    if (queueLoraReading?.version === version) queueLoraReading = null;
  }
  })();
  queueLoraReading = {version, promise};
  return promise;
}

function renderQueueLoras() {
  const name = queueWorkflow.value;
  const family = studio.workflows.find((workflow) => workflow.name === name)?.sweep_lora_family;
  queueLora.hidden = !family;
  if (name === queueLoraWorkflow && family === queueLoraFamily) { loadQueueLoras(); return; }
  queueLoraWorkflow = name;
  queueLoraFamily = family;
  queueLoraRequest++;
  queueLoraEntries = undefined;
  queueLoras.clear();
  queueStepSelection = {id: "", versions: []};
  for (const image of queueLoraRows.querySelectorAll("img")) imageReviews.previews.unobserve(image);
  queueLoraRows.replaceChildren();
  queueLoraMode.value = "stack";
  queueLoraStatus.textContent = "";
  if (!family) queueLora.open = false;
  renderQueueLoraChoices();
  loadQueueLoras();
}

queueLora.addEventListener("toggle", loadQueueLoras);
queueLoraMode.addEventListener("change", renderQueueLoraChoices);
queueLoraChoice.addEventListener("change", renderQueueLoraChoices);
get("queue-lora-preview").addEventListener("click", () => {
  const row = queueLoraEntries?.find(row => row.id === queueLoraChoice.value);
  if (row) openLoraPreview(row.preview, row.title);
});
function renderQueueLoraPreset(select, entry) {
  const current = select.value;
  const names = entry.tag_presets ?? [];
  select.replaceChildren(new Option(entry.tag_preset ? `默认 · ${entry.tag_preset}` : "使用默认触发词", ""),
    ...names.map(name => new Option(name, name)));
  if (names.includes(current)) select.value = current;
  select.closest("label").hidden = !names.length;
}

queueLoraAdd.addEventListener("click", () => {
  const entry = queueLoraEntries?.find(({ id }) => id === queueLoraChoice.value);
  if (!entry || queueLoras.has(entry.id)) return;
  const row = document.createElement("div");
  row.className = "queue-lora-row";
  const title = document.createElement("span");
  title.textContent = `${entry.number} · ${entry.title}`;
  if (entry.preview) {
    const image = document.createElement("img");
    image.className = "lora-task-thumbnail";
    image.alt = `${entry.title} 效果预览`;
    image.dataset.image = entry.preview;
    const preview = document.createElement("button");
    preview.type = "button"; preview.className = "lora-thumbnail-open";
    preview.setAttribute("aria-label", `查看 ${entry.title} 效果图`);
    preview.append(image); title.prepend(preview);
    preview.onclick = () => openLoraPreview(entry.preview, entry.title);
    imageReviews.previews.observe(image);
  }
  const slider = document.createElement("input");
  slider.type = "range";
  slider.step = "0.01";
  slider.setAttribute("aria-label", `${entry.title} 强度滑条`);
  const number = document.createElement("input");
  number.type = "number";
  number.step = "any";
  number.inputMode = "decimal";
  number.setAttribute("aria-label", `${entry.title} 强度`);
  number.value = entry.default_strength;
  function syncSlider() {
    const strength = number.valueAsNumber;
    if (!(strength >= -100 && strength <= 100)) return;
    slider.min = Math.min(-2, Math.floor(strength));
    slider.max = Math.max(2, Math.ceil(strength));
    slider.value = strength;
  }
  syncSlider();
  slider.addEventListener("input", () => { number.value = slider.value; });
  number.addEventListener("input", syncSlider);
  const remove = document.createElement("button");
  remove.type = "button";
  remove.textContent = "移除";
  remove.setAttribute("aria-label", `移除 ${entry.title}`);
  remove.addEventListener("click", () => {
    queueLoras.delete(entry.id);
    for (const image of row.querySelectorAll("img")) imageReviews.previews.unobserve(image);
    row.remove();
    renderQueueLoraChoices();
  });
  const preset = document.createElement("select");
  const label = document.createElement("label");
  label.className = "field queue-lora-tag-preset";
  preset.setAttribute("aria-label", `${entry.title} 本次触发词预设`);
  label.append("触发词预设", preset);
  renderQueueLoraPreset(preset, entry);
  row.append(title, slider, number, remove, label);
  let version, versionLabel;
  if (entry.versions) {
    version = document.createElement("select");
    selectTrainingVersion(version, entry);
    versionLabel = document.createElement("label");
    versionLabel.className = "field queue-lora-version";
    versionLabel.append("训练步数", version);
    row.append(versionLabel);
  }
  queueLoras.set(entry.id, {number, preset, version, versionLabel, remove});
  queueLoraRows.append(row);
  renderQueueLoraChoices();
});

const queueCommand = get("queue-command-text");
let commandControlsTimer;
let commandControlsRequest;

function commandHasReference() {
  return Boolean(taskInputs.reference && (get("queue-reference-id").value || get("queue-reference-file").files.length));
}

async function resolveCommandControls() {
  clearTimeout(commandControlsTimer);
  if (queueMode.value !== "command") return false;
  const command = queueCommand.value.trim();
  const hasReference = commandHasReference();
  if (!command) {
    commandControlsRequest = undefined;
    saveRichTaskDraft("command");
    renderTaskControlnets(null);
    return true;
  }
  if (commandControlsRequest?.command !== command || commandControlsRequest.hasReference !== hasReference) {
    const result = bridge.apiPost("studio/queue/command/workflow", { command, has_reference: hasReference });
    commandControlsRequest = { command, hasReference, result };
  }
  const request = commandControlsRequest;
  try {
    const { workflow, positive, task_inputs: inputs } = await request.result;
    if (request !== commandControlsRequest || queueMode.value !== "command"
        || command !== queueCommand.value.trim() || hasReference !== commandHasReference()) return false;
    const changed = taskControlWorkflow !== workflow;
    if (changed) saveRichTaskDraft("command");
    renderTaskControlnets(workflow, inputs);
    if (changed) await restoreRichTaskDraft();
    if (taskInputs.h3_prompt) await h3Prompt.show(workflow, positive);
    return true;
  } catch (error) {
    if (request !== commandControlsRequest) return false;
    commandControlsRequest = undefined;
    throw error;
  }
}

function scheduleCommandControls() {
  clearTimeout(commandControlsTimer);
  if (queueMode.value === "command") {
    commandControlsTimer = setTimeout(() => resolveCommandControls().catch(() => {}), 200);
  }
}

queueCommand.addEventListener("input", scheduleCommandControls);
function queueUsesReference(name) {
  return Boolean(studio?.workflows.find((workflow) => workflow.name === name)?.task_inputs?.reference);
}

function showQueueReference() {
  const reference = get("queue-reference");
  reference.hidden = !taskInputs.reference;
  get("queue-reference-label").textContent = taskInputs.reference_label || "参考图";
  const note = get("queue-reference-note");
  note.textContent = taskInputs.reference_note || "";
  note.hidden = !taskInputs.reference_note;
  get("queue-reference-edit").hidden = !taskInputs.mask;
  get("queue-reference-remove-mask").hidden = !taskInputs.mask || !queueMask();
  if (!reference.hidden) {
    get(queueMode.value === "command" ? "remote-command-send" : "queue-add").closest("footer").before(reference);
  }
}

const mossTask = mountMossTask({get, onChange: () => { refreshMossInputs(); queueDraftSave(); }});

function refreshMossInputs() {
  const mode = mossTask.mode();
  if (!mode) return;
  const presets = mode !== "replace";
  get("queue-reference").hidden = mode === "text";
  get("queue-reference-file").multiple = false;
  get("queue-positive").closest("label").hidden = !presets;
  for (const id of queuePresetFields) get(id).closest("label").hidden = !presets;
  queuePresetVariants.show(presets);
  get("queue-reference-note").textContent = mode === "replace" ? "选图后在原文字上绘制布局框。" : "会按参考图自动撰写提示词，可输入想调整的内容。";
  get("queue-reference-note").hidden = false;
}

function renderTaskControlnets(selectedName = queueWorkflow.value, inputs) {
  const isCommand = queueMode.value === "command";
  const form = get(isCommand ? "remote-command-form" : "queue-form");
  const controls = get("queue-controlnets");
  const workflow = studio.workflows.find(({ name }) => name === selectedName);
  if (!isCommand) renderOutputLocation("queue-output-note", workflow?.output_location);
  taskInputs = inputs ?? workflow?.task_inputs ?? {};
  const final = !isCommand && taskInputs.h3_final;
  get("queue-h3-final").hidden = !final;
  for (const input of get("queue-h3-final").querySelectorAll("input")) {
    input.disabled = !final;
    if (final && finalDefaults !== JSON.stringify(final)) input.value = final[input.dataset.final];
  }
  finalDefaults = final ? JSON.stringify(final) : "";
  function field(id, visible) {
    const input = get(id);
    input.closest("label").hidden = !visible;
    input.disabled = !visible || queueAccountLoads.has(input);
  }
  field("queue-negative", taskInputs.negative);
  const duration = !isCommand && taskInputs.video_duration;
  field("queue-video-duration", duration);
  if (duration) {
    queueVideoDuration.min = duration.min;
    queueVideoDuration.max = duration.max;
    queueVideoDuration.placeholder = `默认约 ${Number(duration.default.toFixed(2))} 秒`;
    get("queue-video-duration-title").textContent = duration.continuation ? "续写片段时长（秒）" : "视频时长（秒）";
  }
  const presets = !isCommand && taskInputs.presets;
  for (const id of queuePresetFields) field(id, presets);
  taskPresets.updateButton();
  queuePresetVariants.show(presets);
  get("queue-positive-title").textContent = presets ? "正向提示词或本次补充" : "正向提示词";
  get("queue-negative").placeholder = presets ? "留空沿用预设或工作流" : "留空沿用工作流";
  field("remote-command-account", isCommand);
  showQueueReference();
  const reference = get("queue-reference");
  const submitFooter = get(isCommand ? "remote-command-send" : "queue-add").closest("footer");
  const archiveRating = get("queue-image-nsfw");
  submitFooter.before(archiveRating.closest("label"));
  field("queue-image-nsfw", workflow?.output_type === "image");
  if (archiveRating.disabled) archiveRating.checked = false;
  const position = form.contains(reference) && !reference.hidden ? reference : submitFooter;
  position.before(get("queue-h3-media"));
  const promptAnchor = get(isCommand ? "queue-command-text" : "queue-positive").closest("label");
  promptAnchor.after(get("queue-h3-prompt"));
  h3Prompt.show(taskInputs.h3_prompt ? selectedName : null);
  h3Media.show(taskInputs.h3_media ? selectedName : null);
  position.before(get("queue-h3-toolbox"));
  const toolbox = !isCommand && taskInputs.h3_toolbox;
  h3Toolbox.show(toolbox ? selectedName : null, toolbox);
  const videoTool = !isCommand && taskInputs.video_tool;
  videoTask.show(videoTool ? selectedName : null, videoTool);
  get("queue-positive").placeholder = taskInputs.prompt_from_reference ? "可填写描述或选图后补充提示词"
    : videoTool && taskInputs.positive ? "留空沿用工作流的默认提示词" : "";
  field("queue-positive", taskInputs.positive);
  field("queue-count", workflow?.kind !== "image_to_text");
  get("queue-add").textContent = workflow?.kind === "image_to_text" ? "开始反推" : "加入队列";
  if (taskInputs.h3_prompt || toolbox) get("queue-positive").closest("label").hidden = true;
  position.before(get("queue-features"));
  mossTask.show(!isCommand ? taskInputs.moss : undefined);
  if (!isCommand && taskInputs.moss) {
    get("queue-workflow-config").closest("label").after(get("queue-moss"));
    reference.after(get("queue-moss-layout"));
    refreshMossInputs();
  } else {
    get("queue-reference-file").multiple = true;
  }
  if (selectedName === taskControlWorkflow) return;
  taskControlWorkflow = selectedName;
  const features = taskInputs.features ?? [];
  const configEnabled = !isCommand && appliedQueueConfig && appliedQueueConfig.workflow === selectedName &&
    appliedQueueConfig.name === queueConfig.value ? appliedQueueConfig.enabled : null;
  const defaults = configEnabled && Object.fromEntries(features.map(({id, workflow_branch}) => [id, configEnabled.has(workflow_branch)]));
  get("queue-feature-defaults-note").hidden = !defaults;
  const branches = get("queue-controlnet-branches");
  for (const {setSource} of taskControlnets.values()) setSource(null, null, false);
  branches.replaceChildren();
  taskControlnets.clear();
  controls.hidden = true;
  for (const [branch, { types, modes, profiles = [] }] of Object.entries(workflow?.controlnets ?? {})) {
    if (!features.some(feature => feature.kind === "controlnet" && feature.branch === branch)) continue;
    const row = get("queue-controlnet-branch").content.firstElementChild.cloneNode(true);
    row.querySelector("legend").textContent = controlBranchTitle(branch);
    const enabled = row.querySelector("[data-control-enabled]");
    const fields = row.querySelector("[data-control-fields]");
    const type = row.querySelector("[data-control-type]");
    const profile = row.querySelector("[data-control-profile]");
    const mode = row.querySelector("[data-control-mode]");
    const browse = row.querySelector("[data-control-input]");
    const browseOnWeb = remote || matchMedia("(hover: none) and (pointer: coarse)").matches;
    const chooseGallery = row.querySelector("[data-control-gallery]");
    const upload = row.querySelector("[data-control-upload]");
    const file = row.querySelector("input[type=file]");
    const status = row.querySelector("[data-control-source]");
    const thumbnail = mountSelectedImage(row.querySelector("[data-control-thumbnail]"), () => {
      setSource(null);
      upload.focus();
    }, imageReviews.magnify);
    const adjustments = [...row.querySelectorAll("[data-control-value]")];
    adjustments[0].min = branch === "lllite" ? -10 : 0;
    const settings = { enabled, type, profile, mode, row, fields, adjustments, source: null, setSource };
    enabled.closest("label").hidden = true;
    row.hidden = true;
    let sourceVersion = 0;
    taskControlnets.set(branch, settings);
    for (const value of types) type.add(new Option(controlTypeTitle(value), value));
    row.querySelector("[data-control-profile-field]").hidden = !profiles.length;
    function updateModes() {
      const selected = profiles.find(({ id }) => id === profile.value);
      const available = selected?.modes ?? modes;
      for (const input of adjustments) input.placeholder = selected?.[input.dataset.controlValue] ?? "沿用默认";
      const previous = mode.value;
      mode.replaceChildren(...available.filter((value) => value !== "preprocess" || studio.input_available)
        .map((value) => new Option(value === "direct" ? "直接使用已处理图片" : "预处理原图", value)));
      if ([...mode.options].some(({ value }) => value === previous)) mode.value = previous;
    }
    function updateProfiles() {
      profile.replaceChildren(...profiles.filter((entry) => entry.type === type.value)
        .map((entry) => new Option(entry.label, entry.id)));
      updateModes();
    }
    updateProfiles();
    enabled.querySelector('option[value="on"]').disabled = !mode.options.length;
    browse.disabled = !studio.input_available;
    browse.textContent = browseOnWeb ? "网页浏览" : "浏览 ComfyUI input";

    function setSource(source, preview, remember = true, details) {
      sourceVersion++;
      settings.source = source;
      file.value = "";
      const label = source?.asset_id && !preview ? "正在读取控制图…" : source?.label ?? "";
      status.textContent = label || (!studio.input_available ? "当前无法浏览 ComfyUI input。" : "");
      const metadata = {...details, ...source?.gallery, rating: source?.rating, asset_id: source?.asset_id};
      thumbnail.show(preview || source?.file, label, Boolean(source), Boolean(source), metadata);
      if (source && !source.file && !preview) {
        const [route, query] = source.id ? ["studio/input/preview", {id: source.id}]
          : source.asset_id ? ["studio/control-assets/preview", {id: source.asset_id}]
          : ["studio/images/file", source.gallery];
        bridge.apiGet(route, query).then(({src, asset}) => {
          if (!row.isConnected || settings.source !== source) return;
          const label = asset ? controlAssetTitle(asset) : source.label;
          settings.source = {...source, label};
          status.textContent = label;
          thumbnail.show(src, label, true, true, asset || metadata);
        }).catch(error => {
          if (row.isConnected && settings.source === source) status.textContent = error.message;
        });
      }
      if (remember) queueDraftSave();
    }
    setSource(null, null, false);
    enabled.addEventListener("change", () => {
      sourceVersion++;
      fields.hidden = enabled.value !== "on";
    });
    type.addEventListener("change", updateProfiles);
    profile.addEventListener("change", updateModes);
    const pickInputOnWeb = () => imageReviews.pickResource("input", ({ entry, src }) => {
      setSource({ id: entry.id, label: entry.name || entry.id }, src);
    });
    browse.addEventListener("click", async () => {
      if (browseOnWeb || !studio.input_file_dialog) {
        pickInputOnWeb();
        return;
      }
      const version = sourceVersion;
      browse.disabled = true;
      status.textContent = "请在运行 AstrBot 的 Windows 电脑上选择图片。";
      try {
        const result = await bridge.apiPost("studio/input/pick", {});
        if (row.isConnected && version === sourceVersion && !result.cancelled) setSource({ id: result.id, label: result.id });
        else status.textContent = settings.source?.label ?? "";
      } catch (error) {
        status.textContent = settings.source?.label ?? "";
        notify(error.message, true);
      } finally {
        browse.disabled = false;
      }
    });
    chooseGallery.addEventListener("click", () => imageReviews.pickResource("gallery", ({ entry, kind, state, src, label }) => {
      const source = kind === "controls" ? { asset_id: entry.asset_id ?? entry.id } : { gallery: { id: entry.id, state } };
      setSource({ ...source, label, rating: entry.rating }, src, true, entry);
    }, {
      type: type.value, useControls: studio.input_available && mode.value === "direct",
      galleryScope: mode.value === "direct" ? "controlnet-direct" : "controlnet-source",
    }));
    upload.addEventListener("click", () => file.click());
    file.addEventListener("change", () => {
      const image = file.files[0];
      if (image) setSource({ file: image, label: image.name });
    });
    branches.append(row);
  }
  taskFeatures.configure(features, defaults);
  const status = get("queue-controlnet-config-status");
  status.textContent = studio.controlnet_profile_error || "";
  status.hidden = !status.textContent;
}

async function queueControlnetPayload() {
  const entries = [...taskControlnets].filter(([, { enabled, inherited, source, adjustments }]) =>
    enabled.value && (!inherited || source || adjustments.some(input => input.value || input.validity.badInput)));
  if (!entries.length) return {};
  const controlnets = await Promise.all(entries.map(async ([branch, { enabled, type, profile, mode, source, inherited, adjustments }]) => {
    if (enabled.value === "off") return [branch, null];
    const values = {};
    for (const input of adjustments) {
      if (!input.checkValidity()) throw new Error(`${controlBranchTitle(branch)} 的强度或生效比例无效。`);
      if (input.value) values[input.dataset.controlValue] = input.valueAsNumber;
    }
    if ((values.start_percent ?? 0) > (values.end_percent ?? 1)) throw new Error("ControlNet 开始比例须小于或等于结束比例。");
    if (!source && inherited) return [branch, {adjustments: values}];
    if (!source) throw new Error(`请为 ${controlBranchTitle(branch)} 选择控制图。`);
    const binding = { type: type.value, mode: mode.value };
    if (Object.keys(values).length) binding.adjustments = values;
    if (profile.value) binding.profile = profile.value;
    if (source.file) binding.image = await encodeReference(source.file);
    else if (source.asset_id) binding.asset_id = source.asset_id;
    else if (source.gallery) binding.gallery = source.gallery;
    else binding.id = source.id;
    return [branch, binding];
  }));
  return { controlnets: Object.fromEntries(controlnets) };
}

const controlProfileRoute = "studio/controlnet/profiles";
const controlProfileField = (field) => get(`controlnet-profile-${field}`);
const controlProfileWorkflow = controlProfileField("workflow");
const controlProfileBranch = controlProfileField("branch");
const controlProfileSelect = controlProfileField("select");
const controlProfileForm = controlProfileField("form");
const controlProfileNumbers = ["resolution", "strength", "start_percent", "end_percent"];
let controlProfileData;
let controlProfileBusy = false;

function controlProfileStatus(text, error = false) {
  const status = controlProfileField("status");
  status.textContent = text;
  status.classList.toggle("error", error);
}

function setControlProfileBusy(busy) {
  controlProfileBusy = busy;
  for (const control of [controlProfileWorkflow, controlProfileBranch, controlProfileField("refresh"),
    ...controlProfileForm.querySelectorAll("input, select, button")]) control.disabled = busy;
  controlProfileSelect.disabled = busy || !controlProfileData;
  controlProfileField("save").disabled = busy || !controlProfileData?.models.length;
  controlProfileField("resolution").disabled = busy || !controlProfileField("preprocessor").value;
}

function renderControlProfile() {
  const row = controlProfileData.profiles.find(({ id }) => id === controlProfileSelect.value);
  const model = controlProfileField("model");
  model.replaceChildren(new Option("选择模型", ""), ...controlProfileData.models.map((value) => new Option(value, value)));
  const preprocessor = controlProfileField("preprocessor");
  preprocessor.replaceChildren(new Option("仅直用（不预处理）", ""),
    ...controlProfileData.preprocessors.map((value) => new Option(value, value)));
  for (const [select, value] of [[model, row?.model], [preprocessor, row?.preprocessor]]) {
    if (value && ![...select.options].some((option) => option.value === value)) {
      select.add(new Option(`${value}（当前不可用）`, value));
    }
    select.value = value ?? "";
  }
  controlProfileField("label").value = row?.label ?? "";
  controlProfileField("type").value = row?.type ?? "";
  for (const field of controlProfileNumbers) controlProfileField(field).value = (row ?? controlProfileData.defaults)[field];
  controlProfileField("strength").min = controlProfileData.strength_min;
  controlProfileField("delete").hidden = !row;
  controlProfileForm.hidden = false;
  setControlProfileBusy(false);
}

function renderControlProfileList(identity = "") {
  controlProfileSelect.replaceChildren(new Option("新建预设", ""), ...controlProfileData.profiles.map(
    ({ id, label, type }) => new Option(`${label} · ${controlTypeTitle(type)}`, id)
  ));
  controlProfileSelect.value = controlProfileData.profiles.some(({ id }) => id === identity) ? identity : "";
  controlProfileField("path").textContent = controlProfileData.path;
  renderControlProfile();
}

async function loadControlProfiles(identity = "") {
  if (controlProfileBusy || !controlProfileBranch.value) return;
  controlProfileData = undefined;
  controlProfileForm.hidden = true;
  setControlProfileBusy(true);
  controlProfileStatus("正在读取模型和预设…");
  try {
    controlProfileData = await bridge.apiGet(controlProfileRoute, {
      workflow: controlProfileWorkflow.value, branch: controlProfileBranch.value,
    });
    renderControlProfileList(identity);
    controlProfileStatus(controlProfileData.catalog_error, Boolean(controlProfileData.catalog_error));
  } catch (error) {
    controlProfileStatus(error.message, true);
  } finally {
    setControlProfileBusy(false);
  }
}

function selectControlProfileWorkflow() {
  const workflow = studio.workflows.find(({ name }) => name === controlProfileWorkflow.value);
  controlProfileBranch.replaceChildren(...Object.keys(workflow.controlnets).map(
    (branch) => new Option(controlBranchTitle(branch), branch)
  ));
  loadControlProfiles();
}

function openControlProfiles(workflowName) {
  if (!studio || loading || controlProfileBusy || get("save").disabled) return;
  const available = studio.workflows.filter(({ controlnets }) => Object.keys(controlnets ?? {}).length);
  if (!available.length) {
    message("暂无可配置 ControlNet 的工作流。", true);
    return;
  }
  showPanel("controlnet-profiles", get("open-controlnet-profiles"));
  message("");
  const prior = workflowName ?? controlProfileWorkflow.value;
  controlProfileWorkflow.replaceChildren(...available.map(({ name }) => new Option(workflowTitle(name), name)));
  if (available.some(({ name }) => name === prior)) controlProfileWorkflow.value = prior;
  selectControlProfileWorkflow();
}

async function writeControlProfile(remove = false) {
  if (controlProfileBusy || !controlProfileData) return;
  const workflow = controlProfileWorkflow.value;
  const id = controlProfileSelect.value || null;
  const profile = remove ? null : {
    label: controlProfileField("label").value.trim(),
    type: controlProfileField("type").value.trim(),
    model: controlProfileField("model").value,
    preprocessor: controlProfileField("preprocessor").value,
    ...Object.fromEntries(controlProfileNumbers.map((field) => [field, controlProfileField(field).valueAsNumber])),
  };
  setControlProfileBusy(true);
  try {
    const result = await bridge.apiPost(controlProfileRoute, {
      workflow, branch: controlProfileBranch.value, id, profile, revision: controlProfileData.revision,
    });
    Object.assign(controlProfileData, result);
    studio.workflows.find(({ name }) => name === workflow).controlnets = result.capabilities;
    if (taskControlWorkflow === workflow) taskControlWorkflow = undefined;
    renderControlProfileList(result.id);
    controlProfileStatus(remove ? "预设已删除。" : "预设已保存，可在新建任务中使用。");
  } catch (error) {
    controlProfileStatus(error.message, true);
  } finally {
    setControlProfileBusy(false);
  }
}

get("open-controlnet-profiles").addEventListener("click", () => openControlProfiles());
get("queue-controlnet-configure").addEventListener("click", () => openControlProfiles(taskControlWorkflow));
controlProfileWorkflow.addEventListener("change", selectControlProfileWorkflow);
controlProfileBranch.addEventListener("change", () => loadControlProfiles());
controlProfileSelect.addEventListener("change", renderControlProfile);
controlProfileField("refresh").addEventListener("click", () => loadControlProfiles(controlProfileSelect.value));
controlProfileField("preprocessor").addEventListener("change", () => setControlProfileBusy(false));
controlProfileField("delete").addEventListener("click", () => writeControlProfile(true));
controlProfileForm.addEventListener("submit", (event) => {
  event.preventDefault();
  writeControlProfile();
});

function changeTaskWorkflow(preferred, presetSelection) {
  clearTimeout(draftTimer);
  saveTaskDraft();
  taskMemoryWorkflow = queueWorkflow.value;
  queueVideoDuration.value = "";
  for (const id of ["queue-positive", "queue-negative", "queue-preset-account"]) get(id).value = "";
  loadQueuePresets();
  taskMemory.save("global", {workflow: queueWorkflow.value, mode: queueMode.value});
  queueConfigReady = Promise.all([showCreateMode(), loadQueueConfigs(preferred)]).then(() => restoreTaskDraft(presetSelection));
  return queueConfigReady;
}
queueWorkflow.addEventListener("change", () => changeTaskWorkflow());
function showCreateMode() {
  const mode = queueMode.value;
  get("remote-command-form").hidden = mode !== "command";
  get("queue-form").hidden = mode !== "simple";
  if (mode === "simple") renderQueueLoras();
  if (mode === "command") {
    renderTaskControlnets(null);
    scheduleCommandControls();
  }
  else renderTaskControlnets();
  if (!mode) return;
  if (mode === "command") refreshCommandTemplates();
  if (mode === "command" || taskInputs.presets) return loadCreatePresetAccounts(mode);
}
async function loadCreatePresetAccounts(mode) {
  const accounts = get(mode === "command" ? "remote-command-account" : "queue-preset-account");
  if (queueAccountLoads.has(accounts)) return;
  queueAccountLoads.add(accounts);
  accounts.disabled = true;
  try {
    await loadPresetAccounts(accounts, "不使用预设", accounts.value);
    if (mode === "simple") await loadQueuePresets(true);
  } catch (error) {
    if (!get("create-task").hidden && queueMode.value === mode && (mode === "command" || taskInputs.presets)) {
      createTaskMessage(error.message, true);
    }
  } finally {
    queueAccountLoads.delete(accounts);
    accounts.disabled = queueMode.value !== mode || (mode === "simple" && !taskInputs.presets);
  }
}
queueMode.addEventListener("change", () => {
  saveTaskDraft(get("remote-command-form").hidden ? "simple" : "command");
  taskMemory.save("global", {workflow: queueWorkflow.value, mode: queueMode.value});
  queueConfigReady = Promise.all([queueConfigReady, showCreateMode()]).then(() => restoreTaskDraft());
});

function saveTaskDraft(mode = queueMode.value) {
  if (restoringTaskMemory || !taskMemoryWorkflow || queueConfigError || queueConfig.disabled) return;
  saveRichTaskDraft(mode);
  if (mode === "command") {
    taskMemory.save(`workflow:${taskMemoryWorkflow}`, {
      ...taskMemory.read(`workflow:${taskMemoryWorkflow}`),
      "field:queue-command-text": get("queue-command-text").value,
      "field:remote-command-account": get("remote-command-account").value,
    });
    return;
  }
  const value = {config: rememberedQueueConfig(taskMemoryWorkflow), featureOverrides: taskFeatures.featureOverrides()};
  if (taskInputs.presets) {
    const {name, mode, application} = queuePresetVariants.selection;
    Object.assign(value, {
      "field:queue-preset-variant": name,
      "field:queue-preset-variant-mode": mode,
      "field:queue-preset-variant-application": application,
    });
  }
  for (const id of rememberedFields) {
    if (!taskInputs.presets && queuePresetFields.includes(id)) continue;
    value[`field:${id}`] = get(id).value;
  }
  for (const [id, {number, preset, version}] of queueLoras) {
    if (Number.isFinite(number.valueAsNumber)) value[`lora:${id}`] = number.valueAsNumber;
    if (preset?.value) value[`lora-preset:${id}`] = preset.value;
    if (version?.value) value[`lora-version:${id}`] = version.value;
  }
  if (queueStepSelection.id) value["field:queue-lora-step-sweep"] = JSON.stringify(queueStepSelection);
  for (const [branch, settings] of taskControlnets) for (const field of ["type", "profile", "mode"]) value[`control:${branch}:${field}`] = settings[field].value;
  value["open:queue-lora"] = queueLora.open;
  taskMemory.save(`workflow:${taskMemoryWorkflow}`, value);
}

function richDraftKey(mode) {
  const workflow = mode === "command" ? taskControlWorkflow : taskMemoryWorkflow;
  return workflow ? `${mode}:${workflow}` : "";
}

function saveRichTaskDraft(mode) {
  const key = richDraftKey(mode);
  if (!key || !["simple", "command"].includes(mode) || restoringTaskMemory || queueConfigError || queueConfig.disabled) return;
  const controls = Object.fromEntries([...taskControlnets].map(([branch, row]) => [branch, {
    type: row.type.value, profile: row.profile.value, mode: row.mode.value, source: row.source,
    values: Object.fromEntries(row.adjustments.map(input => [input.dataset.controlValue, input.value])),
  }]));
  const final = Object.fromEntries([...get("queue-h3-final").querySelectorAll("[data-final]")]
    .map(input => [input.dataset.final, input.value]));
  taskMemory.saveDraft(key, {
    reference: imageReviews.referenceDraft(), controls, featureOverrides: taskFeatures.featureOverrides(), final,
    nsfw: get("queue-image-nsfw").checked, regional: taskFeatures.draft(),
    toolbox: mode === "simple" ? h3Toolbox.draft() : undefined, h3Media: h3Media.draft(),
    videoTool: mode === "simple" ? videoTask.draft() : undefined,
    moss: mode === "simple" ? mossTask.draft() : undefined,
  });
}

async function restoreRichTaskDraft() {
  if (queueConfigError) return;
  const mode = queueMode.value, key = richDraftKey(mode);
  if (!key) return;
  const draft = await taskMemory.readDraft(key);
  if (mode !== queueMode.value || key !== richDraftKey(mode)) return;
  const wasRestoring = restoringTaskMemory;
  restoringTaskMemory = true;
  try {
    imageReviews.restoreReference(draft?.reference);
    if (!get("queue-image-nsfw").disabled) get("queue-image-nsfw").checked = Boolean(draft?.nsfw);
    const memory = mode === "simple" ? taskMemory.read(`workflow:${queueWorkflow.value}`) : {};
    const overrides = draft?.featureOverrides ?? memory.featureOverrides;
    if (overrides) taskFeatures.restoreFeatureChoices(overrides);
    else if (draft?.features && (mode === "command" || draft.config === queueConfig.value)) {
      taskFeatures.restoreFeatureChoices(draft.features, {legacy: true});
    } else if (mode === "simple" && !queueConfig.value) {
      const choices = Object.fromEntries(Object.entries(memory).filter(([key]) => key.startsWith("feature:"))
        .map(([key, checked]) => [key.slice("feature:".length), checked]));
      taskFeatures.restoreFeatureChoices(choices, {legacy: true});
    }
    for (const [branch, row] of taskControlnets) {
      const saved = draft?.controls?.[branch];
      if (!saved) continue;
      for (const field of ["type", "profile", "mode"]) {
        const input = row[field];
        if ([...input.options].some(option => option.value === saved[field])) {
          input.value = saved[field];
          input.dispatchEvent(new Event("change"));
        }
      }
      for (const input of row.adjustments) input.value = saved.values?.[input.dataset.controlValue] ?? "";
      row.setSource(saved.source, null, false);
    }
    if (draft?.final && taskInputs.h3_final) {
      for (const input of get("queue-h3-final").querySelectorAll("[data-final]")) {
        if (draft.final[input.dataset.final] !== undefined) input.value = draft.final[input.dataset.final];
      }
    }
    await Promise.all([
      taskFeatures.restoreDraft(draft?.regional),
      h3Media.restoreDraft(draft?.h3Media),
      mode === "simple" && h3Toolbox.restoreDraft(draft?.toolbox),
    ]);
    if (mode === "simple") {
      videoTask.restoreDraft(draft?.videoTool);
      mossTask.restoreDraft(draft?.moss);
    }
  } catch (error) {
    createTaskMessage(`部分任务草稿无法恢复：${error.message}`, true);
  } finally {
    restoringTaskMemory = wasRestoring;
  }
}

async function restoreTaskDraft(presetSelection) {
  const workflow = queueWorkflow.value, version = ++taskMemoryVersion;
  let value = taskMemory.read(`workflow:${workflow}`);
  if (presetSelection && !queueConfigError) {
    const {name, mode, application} = presetSelection.variant;
    value = {...value, "field:queue-preset-account": presetSelection.account, "field:queue-preset": presetSelection.name,
      "field:queue-preset-variant": name, "field:queue-preset-variant-mode": mode, "field:queue-preset-variant-application": application};
    if (name) {
      value["field:queue-positive"] = presetSelection.positive;
      value["field:queue-negative"] = presetSelection.negative;
    }
  }
  restoringTaskMemory = true;
  queueWorkflow.disabled = queueConfig.disabled = get("queue-add").disabled = true;
  const current = () => version === taskMemoryVersion && workflow === queueWorkflow.value;
  const restore = (input, saved) => {
    if (saved == null || !input) return;
    if (input.tagName === "SELECT" && ![...input.options].some(option => option.value === String(saved))) return;
    input.value = String(saved);
  };
  try {
    const account = get("queue-preset-account");
    const savedAccount = value["field:queue-preset-account"] ?? "";
    const presets = queueMode.value === "simple" && taskInputs.presets;
    if (presets && account.value !== savedAccount) {
      if (![...account.options].some(option => option.value === savedAccount)) {
        await loadPresetAccounts(account, "不使用预设", savedAccount);
        if (!current()) return;
      }
      restore(account, savedAccount);
      await loadQueuePresets();
      if (!current()) return;
    }
    for (const id of rememberedFields) {
      if (!presets && queuePresetFields.includes(id)) continue;
      restore(get(id), value[`field:${id}`] ?? taskFieldDefaults[id]);
    }
    taskPresets.updateButton();
    queuePresetVariants.restore({
      name: presets ? value["field:queue-preset-variant"] : "",
      mode: value["field:queue-preset-variant-mode"] ?? "replace",
      application: value["field:queue-preset-variant-application"],
    });
    if (queueMode.value === "simple" && taskInputs.h3_prompt && Object.hasOwn(value, "field:queue-positive")) {
      await h3Prompt.ready();
      h3Prompt.restoreText(value["field:queue-positive"]);
    }
    await h3Toolbox.restorePrompt();
    if (!current()) return;
    for (const [branch, settings] of taskControlnets) for (const field of ["type", "profile", "mode"]) {
      restore(settings[field], value[`control:${branch}:${field}`]);
      settings[field].dispatchEvent(new Event("change", {bubbles: true}));
    }
    const loras = Object.entries(value).filter(([key]) => key.startsWith("lora:"));
    const restoreLoras = loras.length && !queueLora.hidden && queueLoraFamily;
    if (restoreLoras) queueLora.open = true;
    await Promise.all([
      queueMode.value === "simple" && restoreRichTaskDraft(),
      restoreLoras && loadQueueLoras(),
    ]);
    if (!current()) return;
    if (restoreLoras) {
      if (!queueLoraEntries) {
        queueConfigError = "LoRA 记忆恢复失败，请重新打开新建任务重试。";
        createTaskMessage(queueConfigError, true);
        return;
      }
      for (const [key, strength] of loras) {
        const id = key.slice(5);
        if (!queueLoras.has(id) && queueLoraEntries?.some(entry => entry.id === id)) {
          queueLoraChoice.value = id; queueLoraAdd.disabled = false; queueLoraAdd.click();
        }
        const entry = queueLoras.get(id);
        if (entry) {
          entry.number.value = strength;
          entry.number.dispatchEvent(new Event("input", {bubbles: true}));
          restore(entry.preset, value[`lora-preset:${id}`] ?? "");
          if (entry.version) selectTrainingVersion(
            entry.version, queueLoraEntries.find(item => item.id === id), value[`lora-version:${id}`],
          );
        } else notify(`已保存的 LoRA「${id}」不再可用，请重新选择。`, true);
      }
    }
    if (value["field:queue-lora-step-sweep"]) {
      const selection = JSON.parse(value["field:queue-lora-step-sweep"]);
      if (typeof selection?.id === "string" && Array.isArray(selection.versions)) queueStepSelection = selection;
    }
    queueLora.open = Boolean(value["open:queue-lora"]);
    renderQueueLoraChoices();
  } catch (error) {
    createTaskMessage(`部分任务草稿无法恢复：${error.message}`, true);
  } finally {
    if (version === taskMemoryVersion) {
      restoringTaskMemory = false;
      queueWorkflow.disabled = queueConfig.disabled = false;
      get("queue-add").disabled = Boolean(queueConfigError) || queueWriting;
    }
  }
}
let draftTimer;
function queueDraftSave() {
  if (restoringTaskMemory || queueWriting || get("create-task").hidden) return;
  clearTimeout(draftTimer);
  draftTimer = setTimeout(() => { if (!queueWriting && !get("create-task").hidden) saveTaskDraft(); }, 100);
}
for (const event of ["input", "change", "click"]) get("create-task").addEventListener(event, e => {
  if (e.target === queueWorkflow || e.target === queueConfig) return;
  queueDraftSave();
});
queueLora.addEventListener("toggle", () => { if (!restoringTaskMemory) saveTaskDraft(); });
window.addEventListener("pagehide", () => { if (!get("create-task").hidden) saveTaskDraft(); taskMemory.flush(); });

function openCreateTask() {
  if (!studio || loading || get("save").disabled || !get("create-task").hidden) return;
  showPanel("create-task", get("open-create-task"));
  message("");
  createTaskMessage("");
  if (!queueWorkflow.options.length) {
    queueVideoDuration.value = "";
    for (const workflow of studio.workflows.filter((item) => item.task_inputs?.simple)) {
      queueWorkflow.add(new Option(workflowTitle(workflow.name), workflow.name));
    }
    if ([...queueWorkflow.options].some((item) => item.value === studio.default)) queueWorkflow.value = studio.default;
    const saved = taskMemory.read("global");
    if ([...queueWorkflow.options].some(item => item.value === saved.workflow)) queueWorkflow.value = saved.workflow;
    if (["simple", "command"].includes(saved.mode)) queueMode.value = saved.mode;
    taskMemoryWorkflow = queueWorkflow.value;
    get("queue-add").disabled = !queueWorkflow.options.length || queueWriting;
  }
  const modeReady = showCreateMode();
  queueConfigReady = Promise.all([modeReady, loadQueueConfigs()]).then(() => restoreTaskDraft());
}

function openQueue() {
  if (!studio || loading || get("save").disabled || !get("queue").hidden) return;
  activeQueuePage = readPage(activeQueueKey);
  if (!recentState.value && !recentSearch.value.trim()) recentPage = readPage(recentKey);
  showPanel("queue", get("open-queue"));
  if (matchMedia("(max-width: 710px)").matches) {
    get("queue-top").scrollIntoView({block: "start", behavior: "instant"});
    get("queue-open-create").focus({preventScroll: true});
  }
  message("");
  queueMessage("");
  const qqWorkflows = get("queue-qq-workflow");
  if (!qqWorkflows.options.length) {
    for (const workflow of studio.workflows.filter((item) => item.output_type !== "text")) {
      qqWorkflows.add(new Option(workflowTitle(workflow.name), workflow.name));
    }
    if ([...qqWorkflows.options].some((item) => item.value === studio.default)) qqWorkflows.value = studio.default;
  }
  refreshQueue();
}
get("open-create-task").addEventListener("click", openCreateTask);
get("queue-open-create").addEventListener("click", openCreateTask);
get("open-queue").addEventListener("click", openQueue);
get("create-open-queue").addEventListener("click", openQueue);
get("queue-preset-account").addEventListener("change", () => {
  queuePresetVariants.clear();
  void loadQueuePresets();
});
get("queue-refresh").addEventListener("click", () => refreshQueue(true));
const cancelQueueDialog = get("queue-cancel-dialog");
let cancelIds = [];
get("queue-cancel-all").addEventListener("click", () => {
  cancelIds = queueJobs.filter(activeQueueJob).map(job => job.id);
  if (!cancelIds.length) return;
  get("cancel-scope").textContent = `将取消当前的 ${cancelIds.length} 个任务，包括正在处理的任务。之后加入的任务不受影响。`;
  cancelQueueDialog.returnValue = "";
  cancelQueueDialog.showModal();
});
cancelQueueDialog.addEventListener("close", () => {
  if (cancelQueueDialog.returnValue !== "cancel-all") return;
  changeQueue("studio/queue/cancel-all", {ids: cancelIds}, get("queue-cancel-all"), ({ cancelled, finished, failed }) =>
    [`已取消 ${cancelled} 项 · 已结束 ${finished} 项 · 未确认取消 ${failed.length} 项`,
      ...failed.map((job) => `ID ${job.id} · ${job.message}`)].join("\n"));
});
get("queue-qq-workflow").addEventListener("change", () => renderQQTimeout(true));
get("queue-qq-timeout-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const input = get("queue-qq-timeout");
  changeQueue("studio/queue/qq-timeout", {
    workflow: get("queue-qq-workflow").value,
    timeout_seconds: input.value ? input.valueAsNumber : null,
  }, get("queue-qq-timeout-save"), (result) => {
    if (result.qq_timeout_seconds === null) qqTimeouts.delete(result.workflow);
    else qqTimeouts.set(result.workflow, result.qq_timeout_seconds);
    renderQQTimeout();
    const title = workflowTitle(result.workflow);
    return result.qq_timeout_seconds === null
      ? `${title} 已恢复默认 QQ 提醒时间。`
      : `${title} 已保存 QQ 提醒时间。`;
  });
});
let preparingTask = false;
get("queue-form").addEventListener("submit", async event => {
  event.preventDefault();
  const button = get("queue-add"), note = get("submit-note");
  if (preparingTask || queueWriting || applyingQueuePreset || button.disabled) return;
  preparingTask = true;
  button.disabled = true;
  button.setAttribute("aria-busy", "true");
  note.textContent = "正在准备任务…";
  try {
    await submitTask(queueWorkflow.value, queueConfig.value);
  } catch (error) {
    createTaskMessage(error.message, true);
  } finally {
    preparingTask = false;
    button.removeAttribute("aria-busy");
    note.textContent = "";
    button.disabled = queueWriting || Boolean(queueConfigError) || queueWorkflow.disabled || !queueWorkflow.options.length;
  }
});

async function submitTask(initialWorkflow, initialConfig) {
  const originalLoad = queueConfigReady;
  const configurationChanged = () => originalLoad !== queueConfigReady || initialWorkflow !== queueWorkflow.value ||
    initialConfig !== queueConfig.value || get("queue-form").hidden || get("create-task").hidden;
  await queueConfigReady;
  if (queueConfigError) { createTaskMessage(queueConfigError, true); return; }
  let toolboxPayload;
  try {
    await h3Prompt.ready();
    toolboxPayload = await h3Toolbox.payload();
  }
  catch (error) { createTaskMessage(error.message, true); return; }
  if (configurationChanged()) {
    createTaskMessage("任务配置已切换，请确认后重新提交。", true);
    return;
  }
  const mossMode = mossTask.mode();
  const usesPresets = taskInputs.presets && mossMode !== "replace";
  const preset = usesPresets ? get("queue-preset").value : "";
  const positive = taskInputs.positive && mossMode !== "replace" ? get("queue-positive").value : "";
  const workflow = queueWorkflow.value;
  const withReference = taskInputs.reference && mossMode !== "text";
  const referencePrompt = taskInputs.prompt_from_reference &&
    withReference && (get("queue-reference-id").value || get("queue-reference-file").files.length);
  if (taskInputs.positive && mossMode !== "replace" && !taskInputs.video_tool && !referencePrompt && !preset && !positive.trim() && !toolboxPayload.h3_toolbox?.picker?.refine_clip &&
      ![advancedV40, detailerWorkflow, animaDetailerWorkflow].includes(workflow)) {
    createTaskMessage(taskInputs.presets ? "请填写正向提示词或选择预设。" : "请填写正向提示词。", true);
    return;
  }
  const requiresImage = studio.workflows.find((item) => item.name === workflow)?.requires_image;
  if ((mossMode ? mossMode !== "text" : queueUsesReference(workflow) && requiresImage)
      && !get("queue-reference-id").value && !get("queue-reference-file").files.length) {
    createTaskMessage("请先选择一张参考图。", true);
    return;
  }
  const data = {
    workflow,
    ...(taskInputs.positive ? {positive} : {}),
    ...(usesPresets ? {preset, preset_account: get("queue-preset-account").value} : {}),
    ...(taskInputs.negative && (!queueConfig.value || get("queue-negative").value.trim()) ? {negative: get("queue-negative").value} : {}),
    count: studio.workflows.find(item => item.name === workflow)?.kind === "image_to_text" ? 1 : get("queue-count").valueAsNumber,
  };
  if (get("queue-image-nsfw").checked) data.image_nsfw = true;
  if (taskInputs.video_duration && queueVideoDuration.value) {
    if (!queueVideoDuration.reportValidity()) return;
    data.video_duration = queueVideoDuration.valueAsNumber;
  }
  if (taskInputs.h3_final) {
    data.h3_final = Object.fromEntries([...get("queue-h3-final").querySelectorAll("input")].map(input => [
      input.dataset.final, input.type === "number" ? input.valueAsNumber : input.value,
    ]));
  }
  if (!queueLora.hidden) {
    const stepMode = queueLoraMode.value === "steps";
    if (stepMode && (!queueStepSelection.id || queueStepSelection.versions.length < 2)) {
      queueLora.open = true;
      createTaskMessage("请选择一个训练项目并勾选至少两个步数。", true);
      return;
    }
    const loras = [...queueLoras].map(([id, {number, preset, version}]) => ({
      id, strength: number.valueAsNumber, ...(preset?.value ? {tag_preset: preset.value} : {}),
      ...(version?.value && !(stepMode && id === queueStepSelection.id) ? {version: version.value} : {}),
    }));
    if (loras.some(({ strength }) => !(strength >= -100 && strength <= 100))) {
      queueLora.open = true;
      createTaskMessage("LoRA 强度须为 -100 到 100 的数值。", true);
      return;
    }
    if (loras.length) data.loras = loras;
    if (queueLoraMode.value === "sweep") data.lora_sweep = true;
    if (stepMode) data.lora_step_sweep = queueStepSelection;
  }
  await changeQueue("studio/queue", async () => {
    const files = withReference ? [...get("queue-reference-file").files] : [];
    const multiple = files.length > 1;
    if (multiple) {
      if (files.length > 32) throw new Error("每次最多选择 32 张图片，请分批添加。");
      if (data.lora_sweep || data.lora_step_sweep) throw new Error("多图输入请使用叠加 LoRA 模式，每张图一个任务。");
      if (queueMask()) throw new Error("多图输入请先移除单图遮罩，每张图片需使用各自的遮罩。");
    }
    const [reference, controlnets, media, features, videoSources] = await Promise.all([
      withReference && !multiple ? queueReferencePayload(taskInputs.mask) : {},
      queueControlnetPayload(),
      h3Media.payload(),
      taskFeatures.payload(),
      videoTask.payload(),
    ]);
    if (configurationChanged()) {
      throw new Error("任务配置已切换，请确认后重新提交。");
    }
    get("submit-note").textContent = "正在提交…";
    const payload = {...data, ...reference, ...controlnets, ...media, ...toolboxPayload, ...features, ...videoSources, ...mossTask.payload()};
    if (workflow === "Anima_T2I_AstrBot") payload.defer_preparation = true;
    return multiple ? files.map(file => async () => ({...payload, count: 1, ...await queueReferencePayload(false, file)})) : payload;
  }, get("queue-add"), (result) => {
    get("queue-image-nsfw").checked = false;
    if (toolboxPayload.h3_toolbox) void h3Toolbox.watch(result.jobs);
    return `已加入 ${result.jobs.length} 项任务，可在任务队列查看进度。`;
  }, { create: true, opensQueue: (result) => !toolboxPayload.h3_toolbox && result.jobs.length > 0 });
}
setInterval(() => { if (!document.hidden) void refreshQueue(); }, 2500);
document.addEventListener("visibilitychange", () => { if (!document.hidden) void refreshQueue(); });

get("remote-workflow").hidden = false;
get("remote-logout").hidden = !remote;
get("remote-workflow").addEventListener("change", async (event) => {
  const select = event.target;
  const workflow = studio?.workflows.find((item) => item.name === select.value);
  const tab = [...get("workflow-list").children].find((item) => item.dataset.name === select.value);
  if (workflow && tab) await openWorkflow(workflow, tab);
  select.value = get("settings").hidden ? "" : selected?.name ?? "";
});

function encodeReference(file) {
  if (!file?.size) return "";
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.split(",", 2)[1]);
    reader.onerror = () => reject(new Error("无法读取参考图或遮罩。"));
    reader.readAsDataURL(file);
  });
}

async function queueReferencePayload(withMask = true, file = get("queue-reference-file").files[0]) {
  const referenceId = file ? "" : get("queue-reference-id").value;
  const origin = imageReviews.referenceOrigin(file);
  const [image, mask] = await Promise.all([
    origin?.sha256 ? "" : encodeReference(file),
    encodeReference(withMask ? queueMask() : null),
  ]);
  return { reference_id: referenceId, image, mask, reference_origin: origin };
}

get("remote-command-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const target = event.currentTarget;
  try {
    if (!await resolveCommandControls()) return;
  } catch (error) {
    createTaskMessage(error.message, true);
    return;
  }
  const button = get("remote-command-send");
  const form = new FormData(target);
  const imageNsfw = get("queue-image-nsfw").checked;
  const file = get("queue-reference-file").files[0];
  const options = { create: true, opensQueue: ({ queued }) => queued === true };
  const hasControls = [...taskControlnets.values()].some(({ enabled }) => enabled.value);
  if (remote && !imageNsfw && taskInputs.reference && file?.size && !imageReviews.referenceOrigin(file)?.sha256
      && (!taskInputs.mask || !queueMask()) && !hasControls && !taskInputs.features?.length) {
    form.set("image", file);
    changeQueue("command", form, button, (result) => result.message, options);
    return;
  }
  changeQueue("studio/queue/command", async () => {
    const [reference, controlnets, media, prompt] = await Promise.all([
      taskInputs.reference ? queueReferencePayload(taskInputs.mask) : {}, queueControlnetPayload(), h3Media.payload(),
      h3Prompt.payload(),
    ]);
    return { command: form.get("command"), account: form.get("account") ?? "",
      ...(imageNsfw ? {image_nsfw: true} : {}), ...reference, ...controlnets, ...media, ...prompt, ...await taskFeatures.payload() };
  }, button, (result) => {
    if (result.queued) get("queue-image-nsfw").checked = false;
    return result.message;
  }, options);
});

function workflowEdited(event) {
  if (event.target.matches("input, select, textarea") && !["filter", "show-dormant"].includes(event.target.id)) {
    updateUnsaved();
  }
}

get("settings").addEventListener("input", workflowEdited);
get("settings").addEventListener("change", workflowEdited);
get("show-unsaved").addEventListener("click", showUnsavedNotice);
for (const id of ["discard", "discard-unsaved"]) {
  get(id).addEventListener("click", () => openWorkflow(selected, workflowTab(), true));
}
get("filter").addEventListener("input", filterFields);
get("show-dormant").addEventListener("change", filterFields);
get("settings").addEventListener("submit", (event) => { event.preventDefault(); save(false); });
get("sync").addEventListener("click", () => save(true));

function orderByWorkflowTabs(rows, name = (row) => row.name) {
  const ranks = new Map(Array.from(get("workflow-list").children, (tab, index) => [tab.dataset.name, index]));
  const rank = (row) => ranks.get(name(row)) ?? ranks.size;
  return [...rows].sort((a, b) => rank(a) - rank(b));
}

function syncWorkflowLists() {
  studio.workflows = orderByWorkflowTabs(studio.workflows);
  for (const select of [queueWorkflow, get("queue-qq-workflow"), get("export-workflow-name"),
    get("transfer-config-workflow"), get("transfer-model-workflow"), controlProfileWorkflow,
    document.querySelector("[data-model-workflow]")]) {
    if (select.options.length < 2) continue;
    const value = select.value;
    select.append(...orderByWorkflowTabs(select.options, (option) => option.value));
    select.value = value;
  }
  const select = get("remote-workflow");
  const value = select.value;
  select.replaceChildren(new Option("选择工作流参数", ""));
  for (const { name } of studio.workflows) {
    select.add(new Option(workflowTitle(name), name));
  }
  select.value = [...select.options].some((option) => option.value === value) ? value : "";
}

function bindNavigationDrag(list, tab, anchor, onDrop, { selector = ".nav-sortable", handle = tab, touch = false } = {}) {
  let press;
  let marker;
  let suppressClick = false;

  function clearMarker() {
    marker?.tab.classList.remove("drop-before", "drop-after");
    marker = null;
  }

  function markTarget(event) {
    clearMarker();
    const hit = document.elementFromPoint(event.clientX, event.clientY);
    if (!hit || !list.contains(hit) || (anchor && anchor.contains(hit))) return;
    let target = hit.closest(selector);
    if (!target) {
      const visible = [...list.querySelectorAll(selector)].filter((item) => item.getClientRects().length);
      target = visible.find((item) => event.clientY < item.getBoundingClientRect().bottom) ?? visible.at(-1);
    }
    if (!target) return;
    const bounds = target.getBoundingClientRect();
    const after = event.clientY > bounds.top + bounds.height / 2;
    target.classList.add(after ? "drop-after" : "drop-before");
    marker = { tab: target, after };
  }

  function reset() {
    press?.listeners.abort();
    press = null;
    tab.classList.remove("dragging");
    clearMarker();
  }

  function move(event) {
    if (event.pointerId !== press?.id) return;
    if (!suppressClick && Math.hypot(event.clientX - press.x, event.clientY - press.y) < 5) return;
    suppressClick = true;
    tab.classList.add("dragging");
    markTarget(event);
  }

  function drop(event) {
    if (event.pointerId !== press?.id) return;
    if (suppressClick) markTarget(event);
    const target = marker;
    reset();
    if (target) onDrop(tab, target.tab, target.after);
  }

  handle.addEventListener("pointerdown", (event) => {
    if (press || event.button !== 0 || !event.isPrimary) return;
    suppressClick = false;
    if (!touch && event.pointerType === "touch") return;
    const listeners = new AbortController();
    press = { id: event.pointerId, x: event.clientX, y: event.clientY, listeners };
    const options = { signal: listeners.signal };
    handle.setPointerCapture(event.pointerId);
    document.addEventListener("pointermove", move, options);
    document.addEventListener("pointerup", drop, options);
    document.addEventListener("pointercancel", (event) => {
      if (event.pointerId === press?.id) reset();
    }, options);
    handle.addEventListener("lostpointercapture", reset, options);
    window.addEventListener("blur", reset, options);
  });
  tab.addEventListener("click", (event) => {
    if (!suppressClick || !event.detail) return;
    suppressClick = false;
    event.preventDefault();
    event.stopImmediatePropagation();
  }, true);
}

function mountNavigationOrder(list, section, key, anchor = null) {
  const tabs = [...list.children].filter((tab) => tab !== anchor);
  const saved = studio.navigation_order?.[section];
  const ranks = new Map((Array.isArray(saved) ? saved : []).map((name, index) => [name, index]));
  if (section === "management" && !ranks.has(galleryEntry.id)) {
    const formerEntries = ["open-video-resources", ...Array.from(galleryMenu.querySelectorAll("button[id]"), button => button.id)];
    const galleryRanks = formerEntries.map(id => ranks.get(id)).filter(Number.isInteger);
    if (galleryRanks.length) ranks.set(galleryEntry.id, Math.min(...galleryRanks));
  }
  const rank = (tab) => ranks.get(key(tab)) ?? ranks.size;
  for (const tab of tabs.sort((a, b) => rank(a) - rank(b))) {
    list.insertBefore(tab, anchor);
  }
  if (tabs.length < 2) return;
  let saving = false;
  async function move(moved, target, after) {
    if (saving || loading) return;
    const current = [...list.children].filter((tab) => tab !== anchor);
    const from = current.indexOf(moved);
    const targetIndex = current.indexOf(target);
    if (from < 0 || targetIndex < 0) return;
    const insertion = targetIndex + Number(after);
    const to = insertion > from ? insertion - 1 : insertion;
    if (from === to) return;
    const next = movedRows(current, from, to);
    const order = next.map(key);
    saving = true;
    try {
      await bridge.apiPost("studio/navigation-order", { section, order });
      (studio.navigation_order ??= {})[section] = order;
      if (moved.parentElement !== list) return;
      list.insertBefore(moved, next[to + 1] ?? anchor);
      if (section === "workflows") syncWorkflowLists();
      notify("导航顺序已保存。");
    } catch (error) {
      message(`保存导航顺序失败：${error.message}`, true);
    } finally {
      saving = false;
    }
  }
  for (const tab of tabs) {
    tab.classList.add("nav-sortable");
    tab.title = "上下拖动排序";
    const grip = document.createElement("span");
    grip.className = "nav-grip";
    grip.textContent = "⠿";
    grip.setAttribute("aria-hidden", "true");
    tab.append(grip);
    bindNavigationDrag(list, tab, anchor, move);
  }
}

const workflowNav = get("workflow-list").parentElement;

function fitWorkflowNav() {
  const top = Math.max(12, workflowNav.getBoundingClientRect().top);
  workflowNav.style.setProperty("--workflow-nav-top", `${top}px`);
}

window.addEventListener("scroll", fitWorkflowNav, { passive: true });
window.addEventListener("resize", fitWorkflowNav);

function renderWorkflowTabs() {
  for (const controlGallery of get("gallery-list").querySelectorAll("[data-control-gallery]")) {
    controlGallery.disabled = !studio.input_available;
    controlGallery.title = studio.input_available ? "" : "当前无法访问 ComfyUI input。";
  }
  const list = get("workflow-list");
  list.replaceChildren();
  for (const workflow of studio.workflows) {
    const tab = document.createElement("button");
    tab.type = "button";
    tab.className = "workflow-tab";
    tab.dataset.name = workflow.name;
    tab.setAttribute("aria-controls", "settings");
    tab.setAttribute("aria-pressed", "false");
    const title = document.createElement("strong");
    title.textContent = workflowTitle(workflow.name);
    const type = document.createElement("small");
    type.textContent = kinds[workflow.kind] || "工作流";
    tab.append(title, type);
    tab.addEventListener("click", () => openWorkflow(workflow, tab));
    list.append(tab);
  }
  mountNavigationOrder(list, "workflows", (tab) => tab.dataset.name);
  syncWorkflowLists();
  fitWorkflowNav();
  const first = [...list.children].find((tab) => tab.dataset.name === studio.default) ?? list.firstElementChild;
  if (first) return [studio.workflows.find(({ name }) => name === first.dataset.name), first];
}

function renderTransferWorkflows(preferred) {
  const names = get("export-workflow-name");
  names.replaceChildren(...studio.workflows.map(({ name }) => new Option(workflowTitle(name), name)));
  if (studio.workflows.some(({ name }) => name === preferred)) names.value = preferred;
  get("export-workflow").disabled = !names.value;
  get("export-workflows").disabled = !names.options.length;
  const configWorkflows = get("transfer-config-workflow");
  const configWorkflow = configWorkflows.value || preferred;
  configWorkflows.replaceChildren(...Array.from(names.options, (option) => new Option(option.text, option.value)));
  if (studio.workflows.some(({ name }) => name === configWorkflow)) configWorkflows.value = configWorkflow;
  loadTransferConfigs();
  const modelWorkflows = get("transfer-model-workflow");
  const modelWorkflow = modelWorkflows.value || preferred;
  modelWorkflows.replaceChildren(...Array.from(names.options, option => new Option(option.text, option.value)));
  if (studio.workflows.some(({name}) => name === modelWorkflow)) modelWorkflows.value = modelWorkflow;
}

let transferConfigRequest = 0;

async function loadTransferConfigs(preferred) {
  const request = ++transferConfigRequest;
  const workflow = get("transfer-config-workflow").value;
  const select = get("transfer-config-name");
  const button = get("export-workflow-config");
  button.disabled = true;
  select.replaceChildren(new Option(workflow ? "正在读取配置…" : "暂无可用的工作流", ""));
  if (!workflow) return;
  try {
    const { names } = await bridge.apiGet(workflowConfigRoute, { workflow });
    if (request !== transferConfigRequest) return;
    renderConfigOptions(select, names, preferred ?? names[0]);
    button.disabled = !select.value;
  } catch (error) {
    if (request !== transferConfigRequest) return;
    select.replaceChildren(new Option("无法读取配置", ""));
    if (!get("exports").hidden) message(error.message, true);
  }
}

get("transfer-config-workflow").addEventListener("change", () => loadTransferConfigs());
get("transfer-config-name").addEventListener("change", (event) => {
  get("export-workflow-config").disabled = !event.target.value;
});
get("export-workflow-config").addEventListener("click", async () => {
  if (loading) return;
  const workflow = get("transfer-config-workflow").value;
  const select = get("transfer-config-name");
  const name = select.value;
  const button = get("export-workflow-config");
  button.disabled = true;
  try {
    await bridge.download(workflowConfigRoute + "/export", { workflow, name }, `${workflow}-${name}.json`);
    completed(`已导出配置「${name}」。`);
  } catch (error) {
    message(error.message, true);
  } finally {
    button.disabled = !select.value;
  }
});

function renderTransferPresetButtons() {
  get("preset-import").disabled = get("export-presets").disabled = !get("export-preset-account").value;
}

get("export-model-links").onclick = async () => {
  const button = get("export-model-links"); button.disabled = true;
  try {
    const workflow = get("transfer-model-workflow").value;
    const data = await bridge.apiGet("studio/model-links", {workflow});
    downloadJson(data, `${workflow}-model-links.json`);
    completed("已导出该工作流的模型信息。");
  } catch (error) { message(error.message, true); }
  finally { button.disabled = false; }
};

get("open-exports").addEventListener("click", async () => {
  if (!studio || loading || get("save").disabled || !get("exports").hidden) return;
  if (unsaved.length) {
    showUnsavedNotice();
    return;
  }
  get("open-workflow-directory").hidden = !studio.local_workflow_files;
  renderTransferWorkflows(get("export-workflow-name").value || selected?.name);
  const families = get("export-lora-family");
  const previousFamily = families.value;
  families.replaceChildren(...loraDirectoryOptions().map((family) => new Option(family, family)));
  if (loraDirectoryOptions().includes(previousFamily)) families.value = previousFamily;
  get("lora-tags-import").disabled = get("export-lora-tags").disabled = !families.value;
  showPanel("exports", get("open-exports"));
  message("");
  const account = get("export-preset-account");
  const previousAccount = account.value || presets?.account;
  account.replaceChildren(new Option("正在读取用户…", ""));
  renderTransferPresetButtons();
  get("transfer-preset-account").disabled = true;
  try {
    await loadPresetAccounts(account, "请选择用户", previousAccount);
  } catch (error) {
    account.replaceChildren(new Option("无法读取用户", ""));
    if (!get("exports").hidden) message(error.message, true);
  } finally {
    get("transfer-preset-account").disabled = false;
    renderTransferPresetButtons();
  }
});

get("export-preset-account").addEventListener("change", renderTransferPresetButtons);
get("transfer-preset-account").addEventListener("click", () => {
  if (loading) return;
  const platform = get("transfer-preset-platform").value.trim();
  const user = get("transfer-preset-user").value.trim();
  if (!platform || platform.includes(":") || !user) {
    message("请填写有效的平台实例 ID 和用户 ID。", true);
    return;
  }
  const account = `${platform}:${user}`;
  const accounts = get("export-preset-account");
  if (![...accounts.options].some((option) => option.value === account)) {
    accounts.add(new Option(presetAccountLabel(account), account));
  }
  accounts.value = account;
  renderTransferPresetButtons();
  get("transfer-preset-account").closest("details").open = false;
  message("");
});

function exportJson(id, getFile) {
  const button = get(id);
  button.addEventListener("click", async () => {
    if (loading) return;
    button.disabled = true;
    try {
      const [data, filename] = await getFile();
      downloadJson(data, filename);
      completed(`已导出 ${filename}。`);
    } catch (error) {
      message(error.message, true);
    } finally {
      button.disabled = id === "export-presets" && !get("export-preset-account").value;
    }
  });
}

exportJson("export-workflow", async () => {
  const name = get("export-workflow-name").value;
  return [await bridge.apiGet("studio/workflow/export", { name }), `${name}.json`];
});
exportJson("export-presets", async () => {
  const account = get("export-preset-account").value;
  const { presets, groups, variants } = await bridge.apiGet("studio/presets", { account });
  return [groups.length || variants.length ? {presets, groups, variants} : presets, "presets.json"];
});
exportJson("export-commands", async () => {
  const { templates } = await bridge.apiGet("studio/queue/templates");
  return [templates, "command_templates.json"];
});
exportJson("export-lora-tags", async () => {
  const family = get("export-lora-family").value;
  return [await bridge.apiGet("studio/lora-tags", { family }), `lora_tags_${family}.json`];
});

get("export-workflows").addEventListener("click", async () => {
  if (loading) return;
  const button = get("export-workflows");
  button.disabled = true;
  message(studio.local_workflow_files ? "请在 Windows 另存为窗口选择保存位置…" : "正在导出工作流…");
  try {
    if (studio.local_workflow_files) {
      const { cancelled, path } = await bridge.apiPost("studio/workflows/save", {});
      completed(cancelled ? "已取消导出。" : `工作流 ZIP 已保存到 ${path}`);
    } else {
      await bridge.download("studio/workflows/export", {}, "astrbot-comfyui-workflows.zip");
      completed("已交给浏览器下载工作流 ZIP。");
    }
  } catch (error) {
    message(error.message, true);
  } finally {
    button.disabled = false;
  }
});

get("export-gallery").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  const selection = get("export-gallery-selection");
  const [kind, state] = splitGallerySource(selection.value);
  button.disabled = selection.disabled = true;
  message("正在打包图集原图…");
  try {
    await bridge.download("studio/images/export", { kind, state }, `astrbot-${kind}-${state}.zip`);
    completed("已交给浏览器下载图集 ZIP。");
  } catch (error) {
    message(error.message, true);
  } finally {
    button.disabled = selection.disabled = false;
  }
});

get("open-workflow-directory").addEventListener("click", async () => {
  const button = get("open-workflow-directory");
  button.disabled = true;
  try {
    await bridge.apiPost("studio/workflows/open", {});
    completed("已打开插件的工作流目录。");
  } catch (error) {
    message(error.message, true);
  } finally {
    button.disabled = false;
  }
});

function bindImport(buttonId, inputId, maxMB, run) {
  const button = get(buttonId);
  const input = get(inputId);
  button.addEventListener("click", () => {
    if (!loading) input.click();
  });
  input.addEventListener("change", async () => {
    const file = input.files[0];
    input.value = "";
    if (!file || loading || get("exports").hidden) return;
    if (file.size > maxMB * 1024 * 1024) {
      message(`导入文件不能超过 ${maxMB} MB。`, true);
      return;
    }
    loading = true;
    const controls = [...get("exports").querySelectorAll("button, input, select")].filter((control) => !control.disabled);
    controls.forEach((control) => { control.disabled = true; });
    message("正在校验导入文件…");
    try {
      await run(file);
    } catch (error) {
      message(error.message, true);
    } finally {
      loading = false;
      controls.forEach((control) => { control.disabled = false; });
      renderTransferPresetButtons();
    }
  });
}

async function readImportJson(file) {
  try {
    return JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer()));
  } catch {
    throw new Error("请选择有效的 UTF-8 JSON 文件。");
  }
}

bindImport("import-workflows", "workflow-import-file", 16, async (file) => {
  const replace = get("replace-workflows");
  const route = replace.checked ? "replace" : "import";
  const { imported, skipped } = await bridge.upload("studio/workflows/" + route, file);
  if (imported.length) {
    studio = await bridge.apiGet("studio");
    renderWorkflowTabs();
    current = selected = undefined;
    clearQueueWorkflowOptions();
    renderTransferWorkflows(imported[0]);
  }
  replace.checked = false;
  completed(`已导入 ${imported.length} 项，跳过 ${skipped.length} 项。`);
});
bindImport("import-workflow-config", "workflow-config-file", 9, async (file) => {
  const { workflow, name } = await bridge.upload(workflowConfigRoute + "/import", file);
  get("transfer-config-workflow").value = workflow;
  await loadTransferConfigs(name);
  completed(`已导入「${workflowTitle(workflow)}」的配置「${name}」。`);
});
bindImport("preset-import", "preset-file", 1, importPresets);
bindImport("import-model-links", "model-links-file", 2, async file => {
  const document = await readImportJson(file);
  const workflow = get("transfer-model-workflow").value;
  const {revision} = await bridge.apiGet("studio/model-links", {workflow});
  const {imported} = await bridge.apiPost("studio/model-links", {workflow, document, revision, action:"import"});
  completed(`已导入「${workflowTitle(workflow)}」的 ${imported} 项模型信息。`);
});
bindImport("import-commands", "commands-import-file", 6, async (file) => {
  const replace = get("replace-commands");
  const { templates, imported, skipped } = await bridge.apiPost("studio/queue/templates/import", {
    templates: await readImportJson(file), replace: replace.checked,
  });
  renderCommandTemplates(templates);
  replace.checked = false;
  completed(`已导入 ${imported} 条常用命令，跳过 ${skipped} 条。`);
});
bindImport("lora-tags-import", "lora-tags-file", 2, async (file) => {
  const { matched, missing, presets } = await bridge.apiPost("studio/lora-tags", {
    family: get("export-lora-family").value, tags: await readImportJson(file),
  });
  completed(`已匹配 ${matched} 条附带词，${missing} 条等待对应模型。${presets ? `导入 ${presets} 套触发词预设。` : ""}`);
});

try {
  const ready = await bridge.ready();
  [studio] = await Promise.all([
    (remote && ready) || bridge.apiGet("studio"),
    initializePageMemory(bridge, notify),
    taskMemory.initialize(),
  ]);
  mountNavigationOrder(get("management-list"), "management", (tab) => tab.id, get("remote-logout"));
  renderArchive(studio.archive);
  for (const family of loraDirectoryOptions()) {
    get("lora-family").add(new Option(studio.lora_families?.[family] ?? family, family));
  }
  const first = renderWorkflowTabs();
  if (first) await openWorkflow(...first);
  else message("暂无可用工作流。", true);
} catch (error) {
  message(error.message, true);
}
