import { mountSelectedImage } from "./image_review.js";

export function mountTaskFeatures({bridge, host, onControlChange, pickGallery, fieldControl, encodeReference,
  pickAdapterImage, onDraftChange, magnify}) {
  const featureNames = {
    regional: "Regional Prompting",
    "upscale.pre": "Ultimate SD Upscale Pre Detailer",
    "upscale.post": "Ultimate SD Upscale Post Detailer",
  };
  const choices = host.querySelector("[data-feature-choices]");
  const regionHost = host.querySelector("[data-regional]");
  const regionalSource = document.createElement("button");
  regionalSource.type = "button";
  regionalSource.hidden = true;
  regionHost.before(regionalSource);
  const detailerNote = document.createElement("small");
  detailerNote.hidden = true;
  detailerNote.textContent = "Inpaint / Mask Detailer 使用参考图遮罩，可在参考图预览中绘制；Outpaint 的四边扩展量及采样、放大参数沿用工作流设置。";
  choices.after(detailerNote);
  const adapterHost = document.createElement("div");
  adapterHost.className = "task-adapters";
  regionHost.after(adapterHost);
  const adapters = new Map();
  const inheritedAdapters = new Set();
  const overrides = new Map();
  let entries = [], active = new Set(), defaults = null, replaceRegional = false;
  const regional = mountRegional({bridge, host: regionHost, pickGallery, onDraftChange, magnify});
  function showRegional() {
    const checked = active.has("regional") && entries.some(item => item.kind === "regional");
    regionalSource.hidden = !checked || !defaults?.regional;
    regionalSource.textContent = replaceRegional ? "沿用配置的区域设置" : "改用本次区域设置";
    regionHost.hidden = !checked || (defaults?.regional && !replaceRegional);
    if (!regionHost.hidden) regional.refresh(false);
  }
  regionalSource.addEventListener("click", () => {
    replaceRegional = !replaceRegional;
    showRegional();
  });
  function branchOptions(prefix) {
    const features = entries.filter(item => item.id.startsWith(prefix + "."));
    if (!features.some(({id}) => defaults === null || active.has(id) !== defaults[id])) return;
    return Object.fromEntries(features.map(({id, branch}) => [branch, active.has(id)]));
  }
  return {
    draft() {
      const draft = {};
      if (entries.some(item => item.kind === "regional")) Object.assign(draft, {replaceRegional, editor: regional.draft()});
      if (adapters.size) draft.adapters = Object.fromEntries([...adapters].map(([id, row]) => [id.replace(/^ip_adapter\./, ""), row.draft()]));
      if (Object.keys(draft).length) return draft;
    },
    async restoreDraft(draft) {
      for (const [id, row] of adapters) row.restore(draft?.adapters?.[id.replace(/^ip_adapter\./, "")]);
      if (!entries.some(item => item.kind === "regional")) return;
      replaceRegional = Boolean(draft?.replaceRegional);
      showRegional();
      await regional.restoreDraft(draft?.editor);
    },
    featureOverrides() {
      return Object.fromEntries(overrides);
    },
    restoreFeatureChoices(values, {legacy = false} = {}) {
      overrides.clear();
      if (!legacy) {
        for (const [id, checked] of Object.entries(values ?? {})) {
          if (typeof checked === "boolean") overrides.set(id, checked);
        }
      }
      for (const input of choices.querySelectorAll("[data-feature]")) {
        const checked = values?.[input.dataset.feature];
        if (typeof checked === "boolean" && checked !== input.checked) {
          input.checked = checked;
          input.dispatchEvent(new Event("change"));
        }
      }
    },
    configure(features = [], configDefaults = null) {
      entries = features;
      defaults = configDefaults;
      replaceRegional = false;
      overrides.clear();
      for (const adapter of adapters.values()) adapter.dispose();
      adapters.clear();
      inheritedAdapters.clear();
      adapterHost.replaceChildren();
      active = new Set(features.filter(({id, kind, enabled}) => defaults === null
        ? (kind === "ip_adapter" || kind === "krea2") && enabled : defaults[id]).map(({id}) => id));
      detailerNote.textContent = features.some(item => item.id.startsWith("anima_detailer."))
        ? "Mask Detailer 使用参考图遮罩；In/Outpaint 共用原版分支，扩展量在工作流参数中设置。Hires 和放大沿用保存的模型、倍率与采样参数。"
        : "Inpaint / Mask Detailer 使用参考图遮罩，可在参考图预览中绘制；Outpaint 的四边扩展量及采样、放大参数沿用工作流设置。";
      choices.replaceChildren();
      detailerNote.hidden = true;
      host.hidden = !features.length;
      showRegional();
      for (const feature of features) {
        const label = document.createElement("label");
        label.className = "task-feature-choice";
        const input = document.createElement("input");
        input.type = "checkbox";
        input.checked = active.has(feature.id);
        input.dataset.feature = feature.id;
        const title = featureNames[feature.id] || feature.title;
        label.append(input, document.createTextNode(title.replace(/^(?:Enable\s+)+/i, "")));
        const adapter = feature.kind === "ip_adapter" || feature.kind === "role_ref_kv";
        if (adapter) {
          if (feature.kind === "ip_adapter" && (defaults?.[feature.id] ?? feature.enabled)) inheritedAdapters.add(feature.id);
          adapters.set(feature.id, mountAdapter({
            bridge, host: adapterHost, feature, pickAdapterImage, fieldControl, encodeReference, onDraftChange, magnify,
          }));
        }
        const apply = () => {
          detailerNote.hidden = !features.some(item => (item.id.startsWith("detailer.") || item.id.startsWith("anima_detailer.")) && active.has(item.id));
          if (feature.kind === "controlnet") onControlChange(feature.branch, input.checked, defaults?.[feature.id]);
          if (feature.kind === "regional") showRegional();
          if (adapter) adapters.get(feature.id).show(input.checked);
        };
        input.addEventListener("change", () => {
          overrides.set(feature.id, input.checked);
          if (input.checked) active.add(feature.id); else active.delete(feature.id);
          apply();
        });
        choices.append(label);
        if (feature.kind !== "regional") apply();
      }
    },
    async payload() {
      const result = {};
      const ipAdapters = {};
      for (const [id, row] of adapters) {
        if (id === "role_ref_kv") {
          if (active.has(id)) {
            const reference = await row.payload();
            if (Object.keys(reference.images).length) result.role_ref_kv = reference;
          }
          continue;
        }
        const key = id.slice("ip_adapter.".length);
        if (active.has(id)) ipAdapters[key] = await row.payload();
        else if (inheritedAdapters.has(id)) ipAdapters[key] = null;
      }
      if (Object.keys(ipAdapters).length) result.ip_adapters = ipAdapters;
      if (entries.some(item => item.kind === "regional")) {
        if (active.has("regional")) {
          if (!defaults?.regional || replaceRegional) result.regional = regional.payload();
        } else if (defaults?.regional !== false) result.regional = null;
      }
      for (const prefix of ["upscale", "sampling", "detailer", "anima_detailer", "krea2"]) {
        const options = branchOptions(prefix);
        if (options) result[prefix] = options;
      }
      const ultimate = branchOptions("anima");
      if (ultimate) result.anima_upscale = ultimate.ultimate;
      return result;
    },
  };
}

function mountAdapter({bridge, host, feature, pickAdapterImage, fieldControl, encodeReference, onDraftChange, magnify}) {
  const roleRef = feature.kind === "role_ref_kv";
  const row = document.createElement("fieldset");
  row.className = "task-adapter";
  row.dataset.adapter = feature.id;
  const title = document.createElement("legend");
  title.textContent = feature.title;
  const fields = document.createElement("div");
  fields.className = "parameter-grid";
  const images = document.createElement("div");
  images.className = "parameter-grid";
  const status = document.createElement("small");
  status.setAttribute("role", "status");
  row.append(title, images, fields, status);
  if (roleRef) {
    const note = document.createElement("small");
    note.className = "section-note";
    note.textContent = "角色图和姿态图可分别启用。未选图片的参考项会跳过。";
    title.after(note);
  }
  host.append(row);
  const controls = new Map(), sources = new Map(), previews = new Map();
  const enabledSlots = new Set(), slotToggles = new Map();
  let loaded = false, loading, restored;

  function values() {
    const changes = {};
    for (const [key, {field, input, original}] of controls) {
      if (field.kind === "BOOLEAN" ? input.checked === field.value : input.value === original) continue;
      changes[key] = field.kind === "BOOLEAN" ? input.checked
        : field.kind === "FLOAT" ? input.valueAsNumber
        : field.kind === "select" ? field.choices[Number(input.value)] : input.value;
    }
    return changes;
  }

  function applyDraft() {
    for (const [key, {field, input}] of controls) {
      const value = restored?.fields?.[key];
      if (value === undefined) continue;
      if (field.kind === "BOOLEAN") input.checked = value;
      else if (field.kind === "select") {
        const index = field.choices.indexOf(value);
        if (index >= 0) input.value = String(index);
      } else input.value = value;
    }
    for (const [key, sync] of slotToggles) sync(enabledSlots.has(key));
    for (const [key, render] of previews) render(sources.get(key));
  }

  function imageSlot(key, label) {
    const group = document.createElement("div");
    group.className = "field task-adapter-image";
    const note = document.createElement("small");
    const file = document.createElement("input");
    file.type = "file";
    file.accept = "image/png,image/jpeg,image/webp,image/gif";
    file.hidden = true;
    const select = document.createElement("button");
    select.type = "button";
    select.textContent = "从图集选图";
    select.setAttribute("aria-label", `从图集选择${label}`);
    const upload = document.createElement("button");
    upload.type = "button";
    upload.textContent = "上传本地图片";
    upload.setAttribute("aria-label", `上传${label}`);
    upload.onclick = () => file.click();
    const actions = document.createElement("div");
    actions.className = "row-actions control-source-actions";
    actions.append(select, upload, file);
    const image = document.createElement("img");
    const thumbnail = mountSelectedImage(image, () => {
      update(null);
      select.focus();
    }, (src, metadata) => magnify(src, {...metadata, ...sources.get(key)}));
    const selection = document.createElement("div");
    selection.className = "task-image-selection";
    selection.append(thumbnail.frame, note);

    const render = (source, preview) => {
      note.textContent = source?.label || (roleRef ? "尚未选择图片" : "沿用工作流图片");
      thumbnail.show(preview || source?.file, source?.label || label, Boolean(source));
      if (!source?.id || preview) return;
      bridge.apiGet("studio/images/file", {id: source.id, state: source.state}).then(({src}) => {
        if (row.isConnected && sources.get(key) === source) thumbnail.show(src, source.label);
      }).catch(() => {
        if (row.isConnected && sources.get(key) === source) note.textContent = `${source.label} · 预览不可用`;
      });
    };
    function update(source, preview) {
      if (source) sources.set(key, source); else sources.delete(key);
      render(source, preview);
      onDraftChange();
    }
    file.onchange = () => {
      if (file.files[0]) update({file: file.files[0], label: file.files[0].name});
      file.value = "";
    };
    select.onclick = () => pickAdapterImage(({entry, state, src}) => {
      if (row.isConnected) update({id: entry.id, state, rating: entry.rating, label: entry.name || label}, src);
    }, `选择${feature.title} · ${label}`);
    previews.set(key, render);
    if (roleRef) {
      const choice = document.createElement("label");
      choice.className = "task-feature-choice";
      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.dataset.roleRefSlot = key;
      choice.append(checkbox, `启用${label}`);
      const editor = document.createElement("div");
      editor.append(actions, selection);
      const sync = checked => {
        checkbox.checked = checked;
        editor.hidden = !checked;
      };
      checkbox.onchange = () => {
        if (checkbox.checked) enabledSlots.add(key); else enabledSlots.delete(key);
        sync(checkbox.checked);
        onDraftChange();
      };
      slotToggles.set(key, sync);
      group.append(choice, editor);
    } else group.append(label, actions, selection);
    return group;
  }

  function load() {
    if (loaded) return Promise.resolve();
    if (!loading) {
      status.textContent = "正在读取工作流参数…";
      const request = roleRef ? bridge.apiGet("studio/queue/role-ref-kv")
        : bridge.apiGet("studio/queue/ip-adapter", {branch: feature.branch});
      loading = request.then(data => {
        if (!row.isConnected) return;
        images.replaceChildren(...Object.entries(data.slots).map(([key, label]) => imageSlot(key, label)));
        fields.replaceChildren(...data.fields.map(field => fieldControl(field, controls)));
        applyDraft();
        loaded = true;
        status.textContent = "";
      }).catch(error => {
        status.textContent = error.message;
        throw error;
      }).finally(() => { loading = null; });
    }
    return loading;
  }

  return {
    show(enabled) {
      row.hidden = row.disabled = !enabled;
      if (enabled) load().catch(() => {});
    },
    draft() {
      return {fields: loaded ? values() : restored?.fields, images: Object.fromEntries(sources),
        ...(roleRef ? {enabledSlots: [...enabledSlots]} : {})};
    },
    restore(draft) {
      restored = draft;
      enabledSlots.clear();
      for (const key of draft?.enabledSlots ?? []) enabledSlots.add(key);
      sources.clear();
      for (const [key, value] of Object.entries(draft?.images ?? {})) sources.set(key, value);
      if (loaded) applyDraft();
    },
    dispose() {
      sources.clear();
      for (const render of previews.values()) render(null);
    },
    async payload() {
      if (roleRef && ![...enabledSlots].some(key => sources.has(key))) return {images: {}};
      await load();
      const images = {};
      for (const [key, source] of sources) {
        if (!previews.has(key) || (roleRef && !enabledSlots.has(key))) continue;
        if (source.file) images[key] = await encodeReference(source.file);
        else {
          const {src} = await bridge.apiGet("studio/images/file", {id: source.id, state: source.state, original: "1"});
          const match = /^data:image\/(?:png|jpeg|webp|gif);base64,([A-Za-z0-9+/=]+)$/.exec(src);
          if (!match) throw new Error("图集参考原图格式无效。");
          images[key] = match[1];
        }
      }
      return {fields: values(), images};
    },
  };
}

function mountRegional({bridge, host, pickGallery, onDraftChange, magnify}) {
  host.innerHTML = `
    <div class="panel-heading"><h3>区域提示词 <small>RGB 三区</small></h3></div>
    <p class="section-note">先涂区域，再填写对应提示词。黑色不分区；参考底图仅辅助绘制。</p>
    <div class="regional-preset-row">
      <label class="field">整套提示词预设<select data-preset><option value="">选择即填入三个区域</option></select></label>
      <input data-preset-name maxlength="64" aria-label="区域预设名称" placeholder="预设名称">
      <button type="button" data-save>保存预设</button>
      <details class="h3-template-menu"><summary aria-label="更多区域预设操作">⋯</summary><div>
        <button type="button" data-refresh>刷新预设</button><button type="button" data-delete>删除所选预设</button>
      </div></details>
    </div>
    <p data-status role="status"></p>
    <div class="regional-tools">
      <button type="button" data-layout="columns">三列</button><button type="button" data-layout="rows">三行</button>
      <select data-ratio aria-label="画布比例"><option value="1">正方形</option><option value="1.5">横向 3:2</option><option value="0.6666667">纵向 2:3</option></select>
      <button type="button" data-tool="brush" aria-pressed="true">画笔</button>
      <button type="button" data-tool="rect" aria-pressed="false">矩形</button>
      <button type="button" data-tool="erase" aria-pressed="false">橡皮</button>
      <label>笔径 <input type="range" data-size min="4" max="120" value="32"></label>
      <button type="button" data-undo disabled>撤销</button><button type="button" data-clear>清空遮罩</button>
    </div>
    <div class="regional-stage"><img data-guide alt="绘制参考底图" hidden><canvas width="512" height="512" tabindex="0" aria-label="RGB 区域遮罩画布"></canvas></div>
    <div class="row-actions regional-sources">
      <button type="button" data-local>本地参考底图</button><button type="button" data-gallery>图集参考底图</button>
      <button type="button" data-import>导入 RGB 遮罩</button>
      <input type="file" data-guide-file accept="image/*" hidden><input type="file" data-mask-file accept="image/png" hidden>
    </div>
    <div class="task-image-selection" data-guide-selection></div>
    <div class="regional-prompts"></div>
    <label class="field regional-base">全局提示词强度<input type="number" data-base value="1" min="0" max="10" step="0.05"></label>`;
  const get = name => host.querySelector(`[data-${name}]`);
  const canvas = host.querySelector("canvas"), ctx = canvas.getContext("2d", {willReadFrequently: true});
  const colors = ["#ff0000", "#00ff00", "#0000ff"];
  const names = ["红色区域", "绿色区域", "蓝色区域"];
  const prompts = [], history = [];
  let channel = 0, tool = "brush", pointer, presetData, busy = false, guideSource, guideDetails;
  const route = "studio/regional/presets";
  for (let index = 0; index < 3; index++) {
    const card = document.createElement("div");
    card.className = `regional-prompt regional-channel-${index}`;
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = names[index];
    button.dataset.channel = index;
    button.setAttribute("aria-pressed", String(index === 0));
    button.addEventListener("click", () => {
      channel = index;
      for (const option of host.querySelectorAll("[data-channel]")) option.setAttribute("aria-pressed", String(option === button));
    });
    const text = document.createElement("textarea");
    text.rows = 3;
    text.maxLength = 8000;
    text.placeholder = `填写${names[index]}的主体与细节`;
    text.setAttribute("aria-label", `${names[index]}提示词`);
    const label = document.createElement("label");
    label.className = "field";
    label.append("区域强度");
    const strength = document.createElement("input");
    strength.type = "number"; strength.min = 0; strength.max = 10; strength.step = .05; strength.value = 1;
    label.append(strength);
    card.append(button, text, label);
    host.querySelector(".regional-prompts").append(card);
    prompts.push({text, strength});
  }
  function note(text, error = false) { get("status").textContent = text; get("status").classList.toggle("error", error); }
  function snapshot() { return ctx.getImageData(0, 0, canvas.width, canvas.height); }
  function remember() { history.push(snapshot()); if (history.length > 20) history.shift(); get("undo").disabled = false; }
  function layout(kind) {
    ctx.fillStyle = "black"; ctx.fillRect(0, 0, canvas.width, canvas.height);
    colors.forEach((color, index) => {
      ctx.fillStyle = color;
      if (kind === "columns") ctx.fillRect(index * canvas.width / 3, 0, canvas.width / 3 + 1, canvas.height);
      if (kind === "rows") ctx.fillRect(0, index * canvas.height / 3, canvas.width, canvas.height / 3 + 1);
    });
  }
  layout("columns");
  for (const button of host.querySelectorAll("[data-layout]")) button.onclick = () => { remember(); layout(button.dataset.layout); };
  for (const button of host.querySelectorAll("[data-tool]")) button.onclick = () => {
    tool = button.dataset.tool;
    for (const option of host.querySelectorAll("[data-tool]")) option.setAttribute("aria-pressed", String(option === button));
  };
  get("clear").onclick = () => { remember(); layout("empty"); };
  get("undo").onclick = () => {
    if (history.length) ctx.putImageData(history.pop(), 0, 0);
    get("undo").disabled = !history.length;
  };
  get("ratio").onchange = () => {
    const copy = document.createElement("canvas"); copy.width = canvas.width; copy.height = canvas.height;
    copy.getContext("2d").drawImage(canvas, 0, 0);
    canvas.width = 512; canvas.height = Math.round(512 / Number(get("ratio").value));
    ctx.drawImage(copy, 0, 0, canvas.width, canvas.height);
    history.length = 0; get("undo").disabled = true;
  };
  const point = event => {
    const box = canvas.getBoundingClientRect();
    return {x: (event.clientX - box.left) * canvas.width / box.width, y: (event.clientY - box.top) * canvas.height / box.height};
  };
  function stroke(a, b) {
    ctx.strokeStyle = ctx.fillStyle = tool === "erase" ? "black" : colors[channel];
    ctx.lineWidth = Number(get("size").value); ctx.lineCap = ctx.lineJoin = "round";
    ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
    if (a.x === b.x && a.y === b.y) {ctx.beginPath(); ctx.arc(a.x, a.y, ctx.lineWidth / 2, 0, Math.PI * 2); ctx.fill();}
  }
  canvas.onpointerdown = event => {
    if (pointer || event.button !== 0) return;
    event.preventDefault(); canvas.setPointerCapture(event.pointerId); remember();
    const start = point(event);
    pointer = {id: event.pointerId, start, last: start, before: history.at(-1)};
    if (tool !== "rect") stroke(start, start);
  };
  canvas.onpointermove = event => {
    if (event.pointerId !== pointer?.id) return;
    const next = point(event);
    if (tool === "rect") {
      ctx.putImageData(pointer.before, 0, 0); ctx.fillStyle = colors[channel];
      ctx.fillRect(pointer.start.x, pointer.start.y, next.x - pointer.start.x, next.y - pointer.start.y);
    } else stroke(pointer.last, next);
    pointer.last = next;
  };
  for (const type of ["pointerup", "pointercancel", "lostpointercapture"]) canvas.addEventListener(type, event => {
    if (event.pointerId === pointer?.id) pointer = null;
  });
  const guideImage = document.createElement("img");
  const guidePreview = mountSelectedImage(guideImage, () => {
    guide(null);
    onDraftChange();
    get("local").focus();
  }, magnify);
  get("guide-selection").append(guidePreview.frame);
  function guide(src, metadata) {
    guideSource = src;
    guideDetails = metadata;
    guidePreview.show(src, metadata?.name || src?.name || "区域参考底图", Boolean(src), Boolean(src), metadata);
    const background = get("guide");
    if (src) background.src = guideImage.src; else background.removeAttribute("src");
    background.hidden = !src;
    canvas.classList.toggle("regional-guided", Boolean(src));
  }
  get("local").onclick = () => get("guide-file").click();
  get("guide-file").onchange = () => {
    const file = get("guide-file").files[0];
    if (file) {
      guide(file);
      onDraftChange();
    }
    get("guide-file").value = "";
  };
  get("gallery").onclick = () => pickGallery(({src, entry, state}) => {
    guide(src, {id: entry.id, state, name: entry.name, rating: entry.rating});
    onDraftChange();
  });
  get("import").onclick = () => { get("mask-file").value = ""; get("mask-file").click(); };
  get("mask-file").onchange = async () => {
    const file = get("mask-file").files[0]; if (!file) return;
    try {
      if (file.size > 20 * 1024 * 1024) throw new Error("遮罩文件不能超过 20 MB。");
      const image = await createImageBitmap(file);
      remember(); layout("empty"); ctx.drawImage(image, 0, 0, canvas.width, canvas.height); image.close();
    } catch (error) { note(error.message, true); }
  };
  function textData() {
    const data = {base_strength: get("base").valueAsNumber,
      regions: prompts.map(({text, strength}) => ({text: text.value, strength: strength.valueAsNumber}))};
    if ([data.base_strength, ...data.regions.map(row => row.strength)].some(x => !(x >= 0 && x <= 10))) throw new Error("强度须为 0 到 10。");
    return data;
  }
  function catalog(data) {
    presetData = data;
    const value = get("preset").value;
    get("preset").replaceChildren(new Option("选择即填入三个区域", ""));
    for (const name of Object.keys(data.presets)) get("preset").add(new Option(name, name));
    get("preset").value = Object.hasOwn(data.presets, value) ? value : "";
  }
  async function refresh(force = true) {
    if (busy || (presetData && !force)) return;
    busy = true;
    try { catalog(await bridge.apiGet(route)); note(""); }
    catch (error) { note(error.message, true); }
    finally {busy = false;}
  }
  get("preset").onchange = () => {
    const name = get("preset").value, data = presetData?.presets[name];
    get("preset-name").value = name; if (!data) return;
    get("base").value = data.base_strength;
    data.regions.forEach((row, index) => {prompts[index].text.value = row.text; prompts[index].strength.value = row.strength;});
    note(`已填入「${name}」的三个区域提示词。`);
  };
  get("refresh").onclick = () => refresh();
  async function save(deleting = false) {
    if (busy) return;
    const name = deleting ? get("preset").value : get("preset-name").value.trim();
    if (!name) {note("请填写或选择预设名称。", true); return;}
    busy = true;
    try {
      if (!presetData) catalog(await bridge.apiGet(route));
      const data = await bridge.apiPost(route, {name, preset: deleting ? null : textData(), revision: presetData.revision});
      catalog(data); get("preset").value = deleting ? "" : name;
      note(deleting ? "预设已删除，当前草稿保留。" : "三个区域提示词已保存。");
    } catch (error) {note(error.message, true);}
    finally {busy = false; host.querySelector("details").open = false;}
  }
  get("save").onclick = () => save(); get("delete").onclick = () => save(true);
  get("preset-name").onkeydown = event => {
    if (event.key === "Enter" && !event.isComposing) {event.preventDefault(); save();}
  };
  return {
    refresh,
    draft() {
      return {mask: canvas.toDataURL("image/png"), guide: guideSource, guideDetails, ratio: get("ratio").value,
        base: get("base").value, regions: prompts.map(({text, strength}) => [text.value, strength.value])};
    },
    async restoreDraft(draft) {
      guide(draft?.guide ?? null, draft?.guideDetails);
      get("base").value = draft?.base ?? 1;
      prompts.forEach(({text, strength}, index) => {
        [text.value, strength.value] = draft?.regions[index] ?? ["", 1];
      });
      get("ratio").value = draft?.ratio ?? "1";
      canvas.width = 512;
      canvas.height = Math.round(512 / Number(get("ratio").value || 1));
      history.length = 0;
      get("undo").disabled = true;
      layout("columns");
      if (draft?.mask) {
        const image = new Image();
        image.src = draft.mask;
        await image.decode();
        ctx.drawImage(image, 0, 0, canvas.width, canvas.height);
      }
    },
    payload() { return {...textData(), mask: canvas.toDataURL("image/png").split(",")[1]}; },
  };
}
