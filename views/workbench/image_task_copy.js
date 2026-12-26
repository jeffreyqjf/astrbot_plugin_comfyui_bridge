import { mountTaskPresets, mountTaskPresetVariants } from "./task_inspect.js";
import { editMask } from "./mask_editor.js";
import { mountSelectedImage } from "./image_review.js";

const route = "studio/images/copy-task";
const groups = [
  ["basic", "基础配置"],
  ["loras", "LoRA"],
  ["model", "模型"],
  ["control", "参考与控制"],
  ["advanced", "高级参数"],
];

function element(tag, label, className = "") {
  const node = document.createElement(tag);
  node.textContent = label;
  node.className = className;
  return node;
}

function button(label) {
  const node = element("button", label);
  node.type = "button";
  return node;
}

function imageBlob(src) {
  const [, mime, encoded] = /^data:(image\/(?:png|jpeg|webp|gif));base64,([A-Za-z0-9+/=\r\n]+)$/.exec(src) || [];
  if (!encoded) throw new Error("输入图片格式无效。");
  return new Blob([Uint8Array.from(atob(encoded), value => value.charCodeAt(0))], { type: mime });
}

function fieldValue({ field, input }) {
  if (field.kind === "BOOLEAN") return input.checked;
  if (field.kind === "select") return input.value === "-1" ? field.value : field.choices[Number(input.value)];
  if (field.kind === "FLOAT") return input.valueAsNumber;
  return input.value;
}

function valueLabel(value, field) {
  if (typeof value === "boolean") return value ? "启用" : "关闭";
  const text = field.choice_labels?.[value] ?? String(value ?? "空");
  return text.length > 60 ? text.slice(0, 57) + "…" : text;
}

function replacePresetText(text, before, after) {
  if (!text.trim()) return after;
  if (!before || !text.includes(before) || text.indexOf(before) !== text.lastIndexOf(before)) return null;
  return text.replace(before, () => after);
}

export function mountImageTaskCopy({get, bridge, showPanel, openQueue, workflowTitle, renderField, pickGallery,
  encodeReference, notify, magnify, loadPresetAccounts, readGallerySelection, saveGallerySelection}) {
  const panel = get("image-task-copy");
  const form = get("image-task-copy-form");
  const container = get("image-task-copy-fields");
  const formFields = get("image-task-copy-editor");
  const changesTitle = get("image-task-copy-changes-title");
  const changes = get("image-task-copy-changes");
  const status = get("image-task-copy-status");
  const heading = get("image-task-copy-title");
  let session;

  function announce(text, error = false) {
    status.textContent = text;
    status.classList.toggle("error", error);
  }

  function changeRows(data) {
    return [...data.fields].flatMap(([key, row]) => {
      const value = fieldValue(row);
      row.undo.hidden = Object.is(value, row.field.value) ||
        (row.field.kind === "STRING" && value === row.original);
      if (row.undo.hidden) return [];
      return [{ key, value, label: `${row.name} · #${row.field.node}`,
        detail: `${valueLabel(row.field.value, row.field)} → ${valueLabel(value, row.field)}` }];
    });
  }

  function renderChanges(data) {
    const rows = changeRows(data);
    if (data.preset !== undefined) rows.unshift({label: "提示词预设", detail: data.presetName || "解除关联"});
    const images = [...data.images.values()].filter(row => row.file || row.selection || row.mask);
    changes.replaceChildren(...[
      ...rows.map(row => element("li", `${row.label} · ${row.detail}`)),
      ...images.map(row => element("li", `${row.spec.title} · ${[
        row.file?.name || row.selection?.label,
        row.mask ? "遮罩已编辑" : "",
      ].filter(Boolean).join(" · ")}`)),
    ]);
    if (data.preset !== undefined) {
      const reset = button("还原预设和提示词");
      reset.onclick = data.restorePrompts;
      changes.firstElementChild.append(reset);
    }
    const count = rows.length + images.length;
    changesTitle.textContent = count ? `本次改动（${count}）` : "沿用原参数";
  }

  function renderImageInput(data, spec) {
    const entry = { spec, file: null, selection: null, mask: null };
    data.images.set(spec.id, entry);
    const card = element("div", "", "copy-task-image");
    const title = element("strong", spec.title);
    const filename = element("small", spec.filename);
    const preview = document.createElement("img");
    preview.alt = spec.title;
    preview.hidden = true;
    const chooser = document.createElement("input");
    chooser.type = "file";
    chooser.accept = "image/png,image/jpeg,image/webp,image/gif";
    chooser.hidden = true;
    const select = button("上传图片");
    const fromGallery = button("从图集选择");
    const view = button("查看原图");
    const resetMask = button("还原原遮罩");
    const changeMask = button("编辑遮罩");
    const localStatus = element("small", "");
    localStatus.setAttribute("role", "status");
    changeMask.hidden = !spec.mask;
    resetMask.hidden = true;
    const thumbnail = mountSelectedImage(preview, () => {
      useImage(null, null);
      fromGallery.focus();
    }, (src, metadata) => magnify(src, {
      ...metadata, ...entry.selection?.entry, state: entry.selection?.state,
    }));
    entry.dispose = () => thumbnail.show(null);

    function showImage(source) {
      const replacement = entry.file || entry.selection;
      const label = entry.file?.name || entry.selection?.label || spec.filename || spec.title;
      thumbnail.show(source, label, Boolean(source || replacement), Boolean(replacement));
    }

    function update() {
      resetMask.hidden = !entry.mask || Boolean(entry.file || entry.selection);
      filename.textContent = entry.file?.name ?? entry.selection?.label ?? spec.filename;
      if (entry.mask) filename.textContent += " · 已编辑遮罩";
      renderChanges(data);
    }

    function useImage(file, selection) {
      entry.file = file;
      entry.selection = selection;
      entry.mask = null;
      showImage(file || selection?.src);
      localStatus.textContent = "";
      update();
    }
    select.onclick = () => chooser.click();
    chooser.onchange = () => {
      if (chooser.files[0]) useImage(chooser.files[0], null);
      chooser.value = "";
    };
    fromGallery.onclick = () => pickGallery(selection => {
      if (session !== data || panel.hidden || formFields.disabled) return;
      useImage(null, selection);
      if (selection.src) return;
      const {entry: image, kind, state} = selection;
      const fetch = kind === "controls"
        ? bridge.apiGet("studio/control-assets/preview", {id: image.asset_id ?? image.id})
        : bridge.apiGet("studio/images/file", {id: image.id, state});
      fetch.then(({src}) => {
        if (session === data && entry.selection === selection) showImage(src);
      }).catch(error => {
        if (session === data && entry.selection === selection) localStatus.textContent = error.message;
      });
    }, {useControls: spec.control, galleryScope: "reference", title: `为${spec.title}选图`});
    const original = () => bridge.apiGet(route + "/input", {...data.query, node: spec.id});
    view.onclick = async () => {
      view.disabled = true;
      localStatus.textContent = "正在读取原图…";
      try {
        const {src} = await original();
        if (session === data && !entry.file && !entry.selection) showImage(src);
        localStatus.textContent = entry.file || entry.selection ? "当前已选择替换图。还原后可查看原输入。" : "";
      } catch (error) { localStatus.textContent = error.message; }
      finally { view.disabled = false; }
    };
    changeMask.onclick = async () => {
      changeMask.disabled = true;
      localStatus.textContent = "";
      const revision = [entry.file, entry.selection];
      try {
        let source = entry.file, saved = entry.mask;
        if (!source) {
          const selection = entry.selection;
          const result = selection ? await bridge.apiGet(selection.kind === "controls" ? "studio/control-assets/preview" : "studio/images/file", {
            id: selection.kind === "controls" ? selection.entry.asset_id ?? selection.entry.id : selection.entry.id,
            ...(selection.kind === "controls" ? {} : {state: selection.state}), original: "1",
          }) : await original();
          source = result.src;
          saved ??= result.mask ? imageBlob(result.mask) : null;
        }
        const current = () => session === data && !panel.hidden && !formFields.disabled &&
          revision[0] === entry.file && revision[1] === entry.selection;
        if (!current()) return;
        const mask = await editMask(source, saved);
        if (mask && current()) { entry.mask = mask; update(); }
      } catch (error) { localStatus.textContent = error.message; }
      finally { changeMask.disabled = false; }
    };
    resetMask.onclick = () => { entry.mask = null; update(); };
    const actions = element("div", "", "row-actions");
    actions.append(view, select, fromGallery, changeMask, resetMask);
    card.append(title, filename, thumbnail.frame, chooser, actions, localStatus);
    return card;
  }

  const account = get("copy-account"), preset = get("copy-preset"), note = get("copy-note");
  const scope = () => "preset-group/task/" + account.value;
  const picker = mountTaskPresets({
    bridge, select: preset, button: get("copy-picker"), prefix: "copy-picker",
    readGroup: () => readGallerySelection(scope()), saveGroup: value => saveGallerySelection(scope(), value),
    onSelect() {},
  });

  async function initPresets(data, original) {
    const rows = [...data.fields.values()];
    const positive = rows.find(row => row.field.prompt_role === "positive")?.input;
    const negative = rows.find(row => row.field.prompt_role === "negative")?.input;
    get("copy-presets").hidden = !positive;
    if (!positive) return;
    const variants = mountTaskPresetVariants({
      container: get("copy-variant-field"), select: get("copy-variant"), modeControl: get("copy-mode"),
      positive, negative: negative ?? {disabled: true, value: ""},
      onChange: () => renderChanges(data), reportError: message => announce(message, true),
    });
    const current = () => session === data;
    let version = 0, library = [], active;
    data.restorePrompts = () => {
      for (const row of rows) {
        if (row.field.prompt_role) row.input.value = row.original;
      }
      data.preset = undefined;
      data.presetName = undefined;
      variants.restore();
      active = original.account === account.value ? library.find(row => row.id === original.id) : undefined;
      preset.value = active?.name ?? "";
      picker.updateButton();
      hint();
      renderChanges(data);
    };
    const hint = () => {
      const name = data.preset === undefined ? original.name : active?.name;
      note.textContent = (name ? "当前预设 · " + name + "。 " : "") +
        "选用预设会更新首组提示词，保留可识别的附加词。选择「不使用预设」仅解除关联。";
    };
    function clearOptions() {
      preset.disabled = true;
      preset.replaceChildren(new Option("不使用预设", ""));
      picker.setRows([]);
      variants.setRows([], false, {mode: "append"});
    }
    preset.onchange = () => {
      const next = library.find(row => row.name === preset.value);
      if (next) {
        const replacement = replacePresetText(positive.value, active?.positive, next.positive);
        if (replacement === null && !window.confirm("未能准确定位原预设。要用新预设替换第一栏正向提示词吗？")) {
          preset.value = library.includes(active) ? active.name : "";
          picker.updateButton();
          return;
        }
        positive.value = replacement ?? next.positive;
        if (negative && next.negative && (!negative.value.trim() || negative.value === active?.negative)) {
          negative.value = next.negative;
        }
      }
      active = next;
      data.preset = next ? {account: account.value, id: next.id} : null;
      data.presetName = next?.name;
      variants.restore();
      hint();
      renderChanges(data);
    };
    async function load() {
      const request = ++version, owner = account.value;
      clearOptions();
      hint();
      if (!owner) return;
      try {
        const result = await bridge.apiGet("studio/presets", {account: owner});
        if (!current() || request !== version) return;
        library = result.presets;
        for (const [i, row] of library.entries()) preset.add(new Option((i + 1) + ". " + row.name, row.name));
        const saved = data.preset === undefined ? original : data.preset;
        const match = saved?.account === owner && library.find(row => row.id === saved.id);
        if (match) { active = match; preset.value = match.name; }
        preset.disabled = false;
        picker.setRows(library, result.groups);
        variants.setRows(result.variants ?? [], true, {mode: "append"});
      } catch (error) {
        if (current() && request === version) note.textContent = error.message;
      }
    }
    clearOptions();
    account.disabled = true;
    account.replaceChildren();
    note.textContent = "正在读取预设…";
    account.onchange = load;
    try {
      const options = document.createElement("select");
      await loadPresetAccounts(options, "请选择用户");
      if (!current()) return;
      account.replaceChildren(...options.options);
      const owners = [...account.options].map(option => option.value);
      account.value = owners.includes(original.account) ? original.account : owners.length === 2 ? owners[1] : "";
      account.disabled = false;
      await load();
    } catch (error) {
      if (current()) note.textContent = error.message;
    }
  }

  function renderParameter(data, field, parent) {
    const controls = new Map();
    const label = renderField(field, controls);
    const row = controls.get(field.node + "." + field.name);
    const {input} = row;
    if (["INT", "FLOAT"].includes(field.kind)) input.required = true;
    if (field.prompt_role) input.rows = field.prompt_role === "negative" ? 2 : 4;
    let filter;
    if (field.name === "lora_name" && field.kind === "select") {
      filter = element("input", "");
      filter.type = "search";
      filter.placeholder = "搜索编号、名称或文件路径";
      filter.setAttribute("aria-label", "搜索 LoRA");
      const options = [...input.options];
      const names = options.map(option => (option.text + " " + field.choices[option.value]).toLowerCase());
      filter.onkeydown = event => { if (event.key === "Enter") event.preventDefault(); };
      filter.oninput = () => {
        const text = filter.value.trim().toLowerCase();
        for (const [i, option] of options.entries()) option.hidden = !option.selected && !names[i].includes(text);
      };
      input.onchange = filter.oninput;
    }
    const wrap = element("div", "", "copy-parameter" + (field.multiline ? " wide" : ""));
    if (field.name === "lora_name") wrap.classList.add("copy-lora-name");
    let slider;
    if (field.lora_slot && field.kind === "FLOAT") {
      slider = element("input", "");
      slider.type = "range";
      slider.min = Math.max(field.min ?? -2, Math.min(-2, field.value));
      slider.max = Math.min(field.max ?? 2, Math.max(2, field.value));
      slider.step = "0.01";
      slider.value = input.value;
      slider.setAttribute("aria-label", row.name + "滑块");
      slider.oninput = () => { input.value = slider.value; };
      input.oninput = () => { slider.value = input.value; };
    }
    const undo = button("还原");
    undo.className = "copy-undo";
    undo.hidden = true;
    undo.setAttribute("aria-label", "还原" + row.name);
    undo.onclick = () => {
      if (field.kind === "BOOLEAN") input.checked = field.value;
      else input.value = row.original;
      if (slider) slider.value = input.value;
      if (filter) { filter.value = ""; filter.oninput(); }
      renderChanges(data);
    };
    row.undo = undo;
    data.fields.set(field.id, row);
    if (filter) wrap.append(filter);
    wrap.append(label);
    if (slider) wrap.append(slider);
    wrap.append(undo);
    parent.append(wrap);
  }

  async function open(query) {
    if (formFields.disabled && session?.posting) return;
    const data = {query, fields: new Map(), images: new Map()};
    if (session) for (const row of session.images.values()) row.dispose();
    session = data;
    showPanel("image-task-copy", get("open-create-task"));
    heading.textContent = "";
    panel.insertBefore(status, form);
    form.hidden = true;
    formFields.disabled = false;
    container.replaceChildren();
    announce("正在读取原任务参数…");
    try {
      const detail = await bridge.apiGet(route, query);
      if (session !== data || panel.hidden) return;
      data.revision = detail.revision;
      heading.textContent = workflowTitle(detail.workflow);
      for (const [key, label] of groups) {
        const fields = detail.fields.filter(field => (field.lora_slot ? "loras" : field.group) === key);
        const imageRows = key === "control" ? detail.images : [];
        if (!fields.length && !imageRows.length) continue;
        if (key === "loras") fields.sort((a, b) => Number(b.name === "lora_name") - Number(a.name === "lora_name"));
        const compact = ["model", "advanced", "loras"].includes(key);
        const block = document.createElement(compact ? "details" : "section");
        if (compact) {
          block.className = "compact-disclosure";
          block.open = key === "loras";
        }
        block.append(element(compact ? "summary" : "h2", label));
        const slots = new Map();
        for (const field of fields) {
          const id = field.lora_slot || "";
          if (!slots.has(id)) {
            const grid = element("div", "", id ? "copy-lora-slot" : "parameter-grid");
            slots.set(id, grid);
            block.append(grid);
          }
          renderParameter(data, field, slots.get(id));
        }
        if (imageRows.length) {
          const images = element("div", "", "copy-task-images");
          for (const row of imageRows) images.append(renderImageInput(data, row));
          block.append(images);
        }
        container.append(block);
      }
      initPresets(data, detail.preset ?? {});
      form.querySelector("footer").before(status);
      form.hidden = false;
      announce("");
      renderChanges(data);
    } catch (error) {
      if (session === data) announce(error.message, true);
    }
  }

  form.addEventListener("input", () => { if (session) renderChanges(session); });
  form.addEventListener("change", () => { if (session) renderChanges(session); });
  form.addEventListener("submit", async event => {
    event.preventDefault();
    const data = session;
    if (!data?.revision || formFields.disabled || panel.hidden) return;
    const updates = Object.fromEntries(changeRows(data).map(row => [row.key, row.value]));
    formFields.disabled = data.posting = true;
    announce("正在检查参数并加入队列…");
    try {
      const images = {};
      for (const [key, {file, selection, mask}] of data.images) {
        if (!file && !selection && !mask) continue;
        const row = {};
        if (file) row.image = await encodeReference(file);
        else if (selection?.kind === "controls") row.asset_id = selection.entry.asset_id ?? selection.entry.id;
        else if (selection) row.gallery = {id: selection.entry.id, state: selection.state};
        if (mask) row.mask = await encodeReference(mask);
        images[key] = row;
      }
      const {job} = await bridge.apiPost(route, {...data.query, revision: data.revision, changes: updates, images,
        ...(data.preset !== undefined ? {preset: data.preset} : {})});
      if (session === data && !panel.hidden) openQueue();
      notify(`复制任务已加入队列 · ${job.id.slice(0, 8)}`);
    } catch (error) {
      if (session === data) announce(error.message, true);
    } finally {
      data.posting = false;
      if (session === data) formFields.disabled = false;
    }
  });

  return {open};
}
