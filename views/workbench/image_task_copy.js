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

// Only split the exact format produced by studio_settings. Legacy records
// lack a digest, so even a shortened preset must not be mistaken for a prefix.
function splitPreset(text, negative, original, row) {
  if (!row || !row.positive || row.account !== original.account || row.id !== original.id) return null;
  if (original.digest ? original.digest !== row.digest :
      text !== row.positive || (negative !== undefined && negative !== row.negative)) return null;
  if (text === row.positive) return "";
  const prefix = row.positive + ", ";
  return text.startsWith(prefix) ? text.slice(prefix.length) : null;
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
      if (row.field.is_seed && data.random) return [];
      const value = row.compose ? row.compose() : fieldValue(row);
      row.undo.hidden = Object.is(value, row.field.value) ||
        (row.field.kind === "STRING" && value === row.original);
      if (row.undo.hidden) return [];
      return [{ key, value, label: `${row.name} · #${row.field.node}`,
        detail: `${valueLabel(row.field.value, row.field)} → ${valueLabel(value, row.field)}` }];
    });
  }

  function renderChanges(data) {
    data.preview?.();
    const rows = changeRows(data);
    for (const item of data.added.values()) rows.push({label: "追加 LoRA",
      detail: item.title + " × " + item.strength.value + (item.version ? " · " + item.version.selectedOptions[0].text : "")});
    if (data.random !== data.defaultRandom) rows.push({label: "种子方式",
      detail: data.random ? "随机换种" : "使用表单种子"});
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
    data.dirty = count > 0;
    changesTitle.textContent = count ? `本次改动（${count}）` : data.random ? "沿用原参数，提交时随机换种" : "沿用原参数";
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
    const first = rows.find(row => row.field.prompt_role === "positive");
    const positive = first?.input;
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
    const caption = positive.closest("label").firstChild;
    const title = caption.textContent;
    const source = original.name ? "原预设「" + original.name + "」" : "";
    first.compose = () => active
      ? active.positive + (positive.value ? ", " + positive.value : "")
      : positive.value;

    const preview = get("copy-preview");
    preview.open = false;
    get("copy-negative-preview").hidden = !negative;
    data.preview = () => {
      if (!preview.open) return;
      get("copy-final-positive").textContent = first.compose() || "（空）";
      get("copy-final-negative").textContent = negative?.value || "（空）";
    };
    preview.ontoggle = data.preview;

    function display(row) {
      active = row;
      preset.value = row?.name ?? "";
      picker.updateButton();
      caption.textContent = row ? "附加正向词（可留空）" : title;
      positive.placeholder = row ? "只填写预设以外的内容" : "";
      note.textContent = row
        ? "已选「" + row.name + "」，提交时自动合并附加词。负向词以输入框为准。"
        : source + (source ? (data.mode === "weak" && data.preset === undefined ? "已变化或无法核对，" : "仅作来源记录，") : "")
          + "使用输入框中的完整提示词，不叠加预设。";
    }
    function mark(row) {
      data.preset = row ? {account: row.account, id: row.id, digest: row.digest} : null;
      data.presetName = row?.name;
    }
    function restoreSelection() {
      const match = library.find(row => row.id === original.id);
      const extra = data.mode === "weak" ? splitPreset(positive.value, negative?.value, original, match) : null;
      if (extra !== null) positive.value = extra;
      display(extra === null ? undefined : match);
      data.initialPreset = active ? {account: active.account, id: active.id, digest: active.digest} : null;
    }
    data.restorePrompts = () => {
      for (const row of rows) {
        if (row === first || row.input === negative) row.input.value = row.original;
      }
      data.preset = data.presetName = undefined;
      variants.restore();
      restoreSelection();
      renderChanges(data);
    };
    first.reset = () => {
      if (data.preset !== undefined) return data.restorePrompts();
      positive.value = first.original;
      restoreSelection();
      variants.restore();
      renderChanges(data);
    };
    function clearOptions() {
      library = [];
      preset.disabled = true;
      preset.replaceChildren(new Option("不使用预设", ""));
      picker.setRows([]);
      variants.setRows([], true, {mode: "append"});
    }
    preset.onchange = () => {
      const next = library.find(row => row.name === preset.value);
      if (next && !active && positive.value.trim()) {
        const extra = splitPreset(positive.value, negative?.value, original, library.find(row => row.id === original.id));
        if (extra === null && positive.value !== next.positive &&
            !window.confirm("无法可靠分离旧预设和附加词。用所选预设替换第一栏完整正向词？")) {
          preset.value = "";
          picker.updateButton();
          return;
        }
        positive.value = extra ?? "";
      }
      if (!next) positive.value = first.compose();
      const previous = active ?? library.find(row => original.digest && row.digest === original.digest &&
        row.id === original.id && row.account === original.account);
      if (next && negative && (!negative.value.trim() || negative.value === previous?.negative)) {
        negative.value = next.negative || "";
      }
      mark(next);
      display(next);
      variants.restore();
      renderChanges(data);
    };
    async function load() {
      const request = ++version, owner = account.value;
      if (active) {
        positive.value = first.compose();
        mark(null);
      }
      clearOptions();
      display(undefined);
      renderChanges(data);
      if (!owner) return;
      try {
        const result = await bridge.apiGet("studio/presets", {account: owner, copy: "1"});
        if (!current() || request !== version) return;
        library = result.presets.map(row => ({...row, account: owner}));
        for (const [i, row] of library.entries()) preset.add(new Option((i + 1) + ". " + row.name, row.name));
        preset.disabled = false;
        picker.setRows(library, result.groups);
        if (data.preset === undefined && positive.value === first.original) restoreSelection();
        renderChanges(data);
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
      if (row.reset) return row.reset();
      if (field.kind === "BOOLEAN") input.checked = field.value;
      else input.value = row.original;
      if (slider) slider.value = input.value;
      if (filter) { filter.value = ""; filter.oninput(); }
      renderChanges(data);
    };
    row.wrap = wrap;
    row.undo = undo;
    data.fields.set(field.id, row);
    if (filter) wrap.append(filter);
    wrap.append(label);
    if (slider) wrap.append(slider);
    wrap.append(undo);
    parent.append(wrap);
  }

  function extraLoras(data, detail, block) {
    const load = button("＋ 添加 LoRA");
    const reset = button("还原全部新增项");
    const list = element("div", "", "copy-extra-list");
    const picker = element("div", "", "copy-extra-picker");
    const note = element("small", "仅叠加模型权重，保留原 CLIP 和提示词。");
    const search = element("input", ""), select = element("select", "");
    search.type = "search";
    search.placeholder = "搜索名称或编号";
    search.setAttribute("aria-label", search.placeholder);
    select.setAttribute("aria-label", "选择新增 LoRA");
    const add = button("添加");
    add.className = "primary";
    picker.append(search, select, add);
    picker.hidden = reset.hidden = true;
    block.append(list, load, picker, note, reset);
    let entries = [];
    function refresh() {
      const query = search.value.trim().toLowerCase();
      const choices = entries.filter(row => !data.added.has(row.id) &&
        (row.number + " " + row.title + " " + row.id).toLowerCase().includes(query));
      select.replaceChildren(...choices.map(row => new Option(row.number + " · " + row.title, row.id)));
      if (!choices.length) select.add(new Option("没有匹配的 LoRA", ""));
      add.disabled = !choices.length || data.added.size >= 32;
      reset.hidden = !data.added.size;
    }
    load.onclick = async () => {
      load.disabled = true;
      load.textContent = "读取中…";
      try {
        const result = await bridge.apiGet("studio/queue/loras", {workflow: detail.workflow});
        if (session !== data) return;
        entries = result.entries.filter(row => !row.versions || row.versions.some(v => v.registered !== false));
        load.hidden = true;
        picker.hidden = false;
        refresh();
        search.focus();
      } catch (error) {
        note.textContent = error.message;
        load.textContent = "重新读取 LoRA";
        load.disabled = false;
      }
    };
    search.oninput = refresh;
    search.onkeydown = event => { if (event.key === "Enter") event.preventDefault(); };
    reset.onclick = () => {
      data.added.clear();
      list.replaceChildren();
      refresh();
      renderChanges(data);
    };
    add.onclick = () => {
      const entry = entries.find(row => row.id === select.value);
      if (!entry || data.added.has(entry.id)) return;
      const card = element("div", "", "copy-lora-slot");
      const strength = element("input", "");
      Object.assign(strength, {type:"number", min:"-100", max:"100", step:"any", required:true,
        value:entry.default_strength ?? 1});
      const label = element("label", "模型强度", "field");
      label.append(strength);
      const item = {title:entry.title, strength};
      const remove = button("撤销添加");
      remove.onclick = () => {
        data.added.delete(entry.id);
        card.remove();
        refresh();
        renderChanges(data);
      };
      card.append(element("strong", entry.title, "wide"), label);
      if (entry.versions) {
        const version = element("select", "");
        version.setAttribute("aria-label", "训练版本");
        for (const v of entry.versions) {
          if (v.registered !== false) version.add(new Option(v.label || v.id, v.id, false, v.id === entry.default_version));
        }
        item.version = version;
        card.append(version);
      }
      card.append(remove);
      list.append(card);
      data.added.set(entry.id, item);
      search.value = "";
      refresh();
      renderChanges(data);
    };
  }

  async function open({query, mode, back}) {
    if (formFields.disabled && session?.posting) return;
    const data = {query, mode, fields: new Map(), images: new Map(), added: new Map()};
    if (session) for (const row of session.images.values()) row.dispose();
    session = data;
    showPanel("image-task-copy", get("open-create-task"));
    get("copy-heading").textContent = mode === "weak" ? "弱复制 · 微调后新建" : "强复制 · 按原参数复现";
    const goBack = get("copy-return");
    goBack.disabled = false;
    data.leave = () => {
      session = null;
      for (const row of data.images.values()) row.dispose();
      back();
    };
    goBack.onclick = () => {
      if (data.posting || data !== session) return;
      if (data.dirty && !window.confirm("本次修改还未提交，放弃修改并返回原图？")) return;
      data.leave();
    };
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
      const policy = get("copy-seed-policy");
      get("copy-seeds").hidden = !detail.has_seed;
      data.defaultRandom = mode === "weak" && Boolean(detail.has_seed);
      policy.value = data.defaultRandom ? "random" : "original";
      heading.textContent = workflowTitle(detail.workflow) + (detail.has_seed ? "" : " · 无可更改的种子");
      policy.onchange = () => {
        data.random = policy.value === "random";
        for (const row of data.fields.values()) {
          if (!row.field.is_seed) continue;
          row.wrap.hidden = row.input.disabled = data.random;
        }
        renderChanges(data);
      };
      for (const [key, label] of groups) {
        const fields = detail.fields.filter(field => (field.lora_slot ? "loras" : field.group) === key);
        const imageRows = key === "control" ? detail.images : [];
        const canAdd = key === "loras" && detail.lora_family;
        if (!fields.length && !imageRows.length && !canAdd) continue;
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
        if (canAdd) extraLoras(data, detail, block);
        container.append(block);
      }
      policy.onchange();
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
    const returnAfter = event.submitter === get("copy-submit-return");
    const selection = data.preset === undefined ? data.initialPreset ?? null : data.preset;
    const updates = Object.fromEntries(changeRows(data).map(row => [row.key, row.value]));
    get("copy-return").disabled = formFields.disabled = data.posting = true;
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
        ...(data.added.size ? {add_loras: [...data.added].map(([id, item]) => ({
          id, strength: item.strength.valueAsNumber, version: item.version?.value,
        }))} : {}),
        copy_mode: data.random ? "weak" : "strong",
        preset: selection});
      if (session === data && !panel.hidden) {
        if (returnAfter) data.leave();
        else openQueue();
      }
      notify(`复制任务已加入队列 · ${job.id.slice(0, 8)}`);
    } catch (error) {
      if (session === data) announce(error.message, true);
    } finally {
      data.posting = false;
      if (session === data) get("copy-return").disabled = formFields.disabled = false;
    }
  });

  return {open};
}
