export function presetGroupFilter(select, groups, value = select.value) {
  select.replaceChildren(new Option("全部分组", ""), new Option("未分组", "ungrouped"),
    ...groups.map(name => new Option(name, `group:${name}`)));
  select.value = [...select.options].some(option => option.value === value) ? value : "";
}

export function inPresetGroup(row, filter) {
  return Boolean(row) && (!filter || filter === (row.group ? `group:${row.group}` : "ungrouped"));
}

export function presetRecommendationRow(label, ...actions) {
  const row = document.createElement("li");
  const title = document.createElement("span");
  title.textContent = label;
  row.append(title, ...actions);
  return row;
}

export function mountPresetRecommendations({get, bridge, configRoute, workflows, workflowTitle, onChange}) {
  const list = get("preset-recommendations"), add = get("preset-add-recommendation");
  const dialog = get("preset-recommendation-editor"), workflow = get("preset-recommended-workflow");
  const config = get("preset-recommended-config"), confirm = get("preset-recommendation-confirm");
  let rows = [], editing = -1, request = 0;

  function render() {
    list.hidden = !rows.length;
    const available = new Set(workflows().map(row => row.name));
    list.replaceChildren(...rows.map((row, index) => {
      const label = `${workflowTitle(row.workflow)} · ${row.name}`;
      const edit = document.createElement("button"), remove = document.createElement("button");
      edit.type = remove.type = "button";
      edit.textContent = "修改";
      edit.setAttribute("aria-label", `修改 ${label}`);
      edit.disabled = !available.has(row.workflow);
      edit.onclick = () => open(index);
      remove.textContent = "×";
      remove.setAttribute("aria-label", `移除 ${label}`);
      remove.onclick = () => { rows.splice(index, 1); changed(); add.focus(); };
      return presetRecommendationRow(`${label}${edit.disabled ? "（工作流不可用）" : ""}`, edit, remove);
    }));
  }

  function changed() { render(); onChange(); }

  async function loadConfigs(name = "") {
    const version = ++request;
    const selection = workflow.value;
    const prompt = new Option(selection ? "正在读取配置…" : "请先选择工作流", "");
    config.replaceChildren(prompt);
    confirm.disabled = config.disabled = true;
    if (!selection) return;
    try {
      const {names} = await bridge.apiGet(configRoute, {workflow: selection});
      if (version !== request || !dialog.open) return;
      prompt.textContent = names.length ? "请选择已保存的配置" : "此工作流还没有保存配置";
      for (const item of names) config.add(new Option(item, item));
      if (name && !names.includes(name)) prompt.textContent = `${name}（已不可用，请重新选择）`;
      if (names.includes(name)) config.value = name;
      config.disabled = !names.length;
      confirm.disabled = !config.value;
    } catch (error) {
      if (version === request && dialog.open) prompt.textContent = `读取配置失败：${error.message}`;
    }
  }

  function open(index = -1) {
    editing = index;
    const row = rows[index];
    get("preset-recommendation-title").textContent = row ? "修改建议配置" : "添加建议配置";
    const used = new Set(rows.map(item => item.workflow));
    const choices = row ? [row.workflow] : workflows().map(item => item.name).filter(name => !used.has(name));
    workflow.replaceChildren(new Option(choices.length ? "请选择工作流" : "所有可用工作流都已添加", ""),
      ...choices.map(name => new Option(workflowTitle(name), name)));
    workflow.value = row?.workflow ?? "";
    workflow.disabled = Boolean(row) || !choices.length;
    dialog.showModal();
    void loadConfigs(row?.name);
  }

  add.onclick = () => open();
  get("preset-recommendation-close").onclick = () => dialog.close();
  workflow.onchange = () => { void loadConfigs(); };
  config.onchange = () => { confirm.disabled = !config.value; };
  get("preset-recommendation-form").onsubmit = event => {
    event.preventDefault();
    if (confirm.disabled || !workflow.value || !config.value) return;
    rows[editing < 0 ? rows.length : editing] = {workflow: workflow.value, name: config.value};
    dialog.close();
    changed();
  };
  return {
    get rows() { return rows; },
    setRows(items = []) { rows = [...items]; render(); },
    setBusy(busy) { add.disabled = list.inert = busy; },
  };
}

const outfits = [
  {"name":"服装 · 圣诞红丝绒","positive":"crimson velvet fit-and-flare Christmas dress, white faux fur trim, black velvet waist ribbon, tiny gold bell brooch, sheer black tights, red Mary Janes","negative":"barefoot"},
  {"name":"服装 · 雪夜圣诞","positive":"ivory cable-knit sweater dress, cranberry scarf, snowflake embroidery at the cuffs, opaque white tights, suede ankle boots","negative":"barefoot"},
  {"name":"服装 · 冬日格纹","positive":"camel cropped duffle coat, forest green tartan pleated midi skirt, dark brown ribbed tights, leather loafers","negative":"barefoot"},
  {"name":"服装 · 壁炉暖冬","positive":"oatmeal off-shoulder knit dress, loose long sleeves, braided waist tie, bare legs, barefoot","negative":"shoes, socks, stockings, tights"},
  {"name":"服装 · 新年梅花","positive":"ruby red silk qipao dress, ivory plum blossom embroidery, mandarin collar, knotted frog buttons, sheer nude tights, satin heels","negative":"barefoot"},
  {"name":"服装 · 樱花春日","positive":"blush pink chiffon dress, scattered cherry blossom print, tiered skirt, short ivory cardigan, white sheer tights, pink ballet flats","negative":"barefoot"},
  {"name":"服装 · 雨季风衣","positive":"mist blue belted trench coat, navy A-line skirt, dotted black tights, polished black ankle boots","negative":"barefoot"},
  {"name":"服装 · 铃兰花园","positive":"sage green linen wrap dress, embroidered lily of the valley hem, puff sleeves, ivory sash, bare legs, barefoot","negative":"shoes, socks, stockings, tights"},
  {"name":"服装 · 白昼海盐","positive":"white cotton sundress, narrow shoulder straps, eyelet lace hem, sky blue waist bow, bare legs, barefoot","negative":"shoes, socks, stockings, tights"},
  {"name":"服装 · 盛夏柠檬","positive":"lemon yellow gingham halter dress, gathered waist, flared knee-length skirt, woven straw hat, bare legs, barefoot","negative":"shoes, socks, stockings, tights"},
  {"name":"服装 · 夏祭金鱼","positive":"indigo cotton yukata with goldfish and rippling water motifs, coral obi tied in a large back bow, bare feet, barefoot","negative":"shoes, socks, stockings, tights"},
  {"name":"服装 · 薄荷居家","positive":"mint green oversized cardigan, cream ribbed camisole dress, scalloped hem, bare legs, barefoot","negative":"shoes, socks, stockings, tights"},
  {"name":"服装 · 秋枫学院风","positive":"burgundy knit vest, ivory blouse with a ribbon tie, charcoal pleated skirt, opaque black tights, brown penny loafers","negative":"barefoot"},
  {"name":"服装 · 焦糖咖啡","positive":"caramel corduroy pinafore dress, cream turtleneck, dark coffee cable-knit tights, lace-up ankle boots","negative":"barefoot"},
  {"name":"服装 · 法式黑裙","positive":"black boat-neck cocktail dress, fitted waist, full midi skirt, pearl choker, sheer seamed black stockings, pointed heels","negative":"barefoot"},
  {"name":"服装 · 月光芭蕾","positive":"dusty rose ballet wrap top, layered translucent tulle skirt over an opaque lining, pale pink tights, satin ballet slippers","negative":"barefoot"},
  {"name":"服装 · 蓝莓茶会","positive":"navy Victorian tea dress, ivory lace bib, layered ruffled skirt, small velvet bows, patterned white tights, strap shoes","negative":"barefoot"},
  {"name":"服装 · 星夜礼服","positive":"midnight blue satin evening gown, asymmetric draped skirt, silver constellation beadwork, sheer navy stockings, silver heels","negative":"barefoot"},
  {"name":"服装 · 万圣南瓜","positive":"burnt orange puff-sleeve dress, black scalloped overskirt, bat-shaped brooch, striped black and orange tights, buckle boots","negative":"barefoot"},
  {"name":"服装 · 月白轻纱","positive":"moon-white flowing hanfu, pale lavender embroidered cross-collar top, long layered pleated skirt, trailing silk ribbons, bare legs, barefoot","negative":"shoes, socks, stockings, tights"},
];

export function withOutfits(rows) {
  const names = new Set(rows.map(row => row.name.toLowerCase()));
  return [...rows, ...outfits.filter(row => !names.has(row.name.toLowerCase()))];
}

export function mountPresetVariants({get, canEdit, save, reportError}) {
  const list = get("preset-variants"), add = get("preset-add-variant");
  const dialog = get("preset-variant-editor"), form = get("preset-variant-form"), status = get("preset-variant-status");
  const fields = Object.fromEntries(["name", "positive", "negative"].map(key => [key, get(`preset-variant-${key}`)]));
  let rows = [], index = -1, saving = false;

  function open(position = -1) {
    if (!canEdit() || saving) return;
    index = position;
    get("preset-variant-title").textContent = index < 0 ? "新建次预设" : "编辑次预设";
    for (const [key, input] of Object.entries(fields)) input.value = rows[index]?.[key] ?? "";
    status.textContent = "";
    dialog.showModal();
    fields.name.focus();
  }

  function setRows(items = []) {
    rows = items;
    list.hidden = !rows.length;
    list.replaceChildren(...rows.map(({name}, position) => {
      const edit = document.createElement("button"), remove = document.createElement("button");
      edit.type = remove.type = "button";
      edit.textContent = "编辑";
      remove.textContent = "移除";
      edit.setAttribute("aria-label", `编辑 ${name}`);
      remove.setAttribute("aria-label", `移除 ${name}`);
      edit.onclick = () => open(position);
      remove.onclick = async () => {
        if (!canEdit() || saving || !window.confirm(`移除次预设「${name}」？`)) return;
        try { await save(rows.filter((_row, index) => index !== position)); }
        catch (error) { reportError(error.message); }
      };
      return presetRecommendationRow(name, edit, remove);
    }));
  }

  const importOutfits = get("preset-import-outfits");
  importOutfits.onclick = async () => {
    if (!canEdit() || saving) return;
    const next = withOutfits(rows);
    if (next.length === rows.length) return window.alert("当前账号已包含全部服装次预设。");
    if (!window.confirm(`向当前账号添加 ${next.length - rows.length} 套服装？同名次预设将保留现有内容。`)) return;
    saving = true;
    try { await save(next); }
    catch (error) { reportError(error.message); }
    finally { saving = false; }
  };
  add.onclick = () => open();
  get("preset-variant-close").onclick = () => dialog.close();
  dialog.addEventListener("cancel", event => { if (saving) event.preventDefault(); });
  form.onsubmit = async event => {
    event.preventDefault();
    if (!canEdit() || saving) return;
    const row = Object.fromEntries(Object.entries(fields).map(([key, input]) => [key, input.value]));
    row.name = row.name.trim();
    const next = [...rows];
    next[index < 0 ? rows.length : index] = row;
    saving = form.inert = true;
    status.textContent = "";
    try {
      await save(next);
      dialog.close();
    } catch (error) {
      status.textContent = error.message;
    } finally {
      saving = form.inert = false;
    }
  };
  return {setRows, setBusy(busy) { importOutfits.disabled = add.disabled = list.inert = busy; }};
}

export function mountTaskPresetVariants({container, select, modeControl, positive, negative, onChange, reportError}) {
  const prompts = {positive, negative};
  const modes = [...modeControl.querySelectorAll("input")];
  const separators = {comma: ", ", space: " ", joined: ""};
  let rows = [], chosen, applied = {};

  function withoutVariant(key, value) {
    const text = chosen?.[key], kind = applied[key];
    if (!text) return value;
    if (kind === "replace") return value === text ? "" : value;
    if (!Object.hasOwn(separators, kind) || !text.trim()) return value;
    const suffix = separators[kind] + text.trim();
    if (!value.endsWith(suffix)) return value;
    const base = value.slice(0, -suffix.length);
    return kind === "joined" && base && !/\s$/.test(base) ? value : base;
  }

  function clear() {
    for (const [key, input] of Object.entries(prompts)) input.value = withoutVariant(key, input.value);
    select.value = "";
    chosen = undefined;
    applied = {};
  }

  function restore({name, mode, application} = {}) {
    if (mode !== undefined) {
      for (const radio of modes) radio.checked = radio.value === (mode === "append" ? mode : "replace");
    }
    chosen = rows.find(row => row.name === name);
    select.value = chosen?.name ?? "";
    const [positive, negative] = typeof application === "string" ? application.split("|") : ["replace", "replace"];
    applied = chosen ? {positive, negative} : {};
  }

  function show(allowed) {
    container.hidden = select.disabled = !allowed || !rows.length;
    for (const radio of modes) radio.disabled = select.disabled;
  }
  const mode = () => modes.find(radio => radio.checked)?.value ?? "replace";
  modeControl.onchange = onChange;
  select.onchange = () => {
    const variant = rows.find(row => row.name === select.value);
    if (variant) {
      const next = {};
      const append = mode() === "append";
      for (const [key, input] of Object.entries(prompts)) {
        if (input.disabled) continue;
        if (!append) {
          next[key] = {value: variant[key], kind: "replace"};
          continue;
        }
        const base = withoutVariant(key, input.value);
        const text = variant[key].trim();
        const kind = !base.trim() || /\n\s*$/.test(base) ? "joined"
          : /[,，]\s*$/.test(base) ? (/\s$/.test(base) ? "joined" : "space") : "comma";
        next[key] = text ? {value: base + separators[kind] + text, kind} : {value: base, kind: ""};
      }
      if (Object.entries(next).some(([key, {value}]) => prompts[key].maxLength >= 0 && value.length > prompts[key].maxLength)) {
        select.value = chosen?.name ?? "";
        reportError("应用次预设后提示词太长，请缩短提示词或改用替换。");
        return;
      }
      chosen = variant;
      applied = {};
      for (const [key, {value, kind}] of Object.entries(next)) {
        prompts[key].value = value;
        applied[key] = kind;
      }
    } else clear();
    onChange();
  };
  return {clear, restore, show,
    get selection() { return {name: select.value, mode: mode(), application: [applied.positive ?? "", applied.negative ?? ""].join("|")}; },
    setRows(items, allowed, selection) {
      rows = withOutfits(items);
      select.replaceChildren(new Option("不使用次预设", ""), ...rows.map(row => new Option(row.name, row.name)));
      restore(selection);
      show(allowed);
    },
  };
}

export function mountTaskPresets({bridge, select, button, onSelect, readGroup, saveGroup, prefix = "task-preset"}) {
  const dialog = document.createElement("dialog");
  dialog.className = "task-info-dialog preset-picker-dialog";
  dialog.setAttribute("aria-labelledby", prefix + "-title");
  dialog.innerHTML = `<div class="panel-heading"><h2 id="${prefix}-title">选择提示词预设</h2><button type="button" data-close>关闭</button></div>
    <small id="${prefix}-hint">点按选择，长按预览效果图；键盘可按住空格预览。</small>
    <label class="field">按分组查看<select data-group></select></label>
    <div class="task-preset-options"></div><footer class="task-preset-pages"><button type="button" data-prev>上一页</button><span data-page></span><button type="button" data-next>下一页</button></footer>
    <div class="task-preset-preview" role="status" hidden><strong></strong><img alt="提示词预设效果图" hidden><small></small></div>`;
  document.body.append(dialog);
  const list = dialog.querySelector(".task-preset-options");
  const group = dialog.querySelector("[data-group]");
  const preview = dialog.querySelector(".task-preset-preview");
  const image = preview.querySelector("img"), note = preview.querySelector("small");
  const cache = new Map();
  let rows = [], page = 1, timer, request = 0, stopPress = () => {};
  const entries = () => [{name: "不使用预设", value: ""}, ...rows.map((row, index) => ({...row, index: index + 1, value: row.name}))
    .filter(row => inPresetGroup(row, group.value))];

  function hidePreview() {
    clearTimeout(timer);
    request++;
    preview.hidden = true;
    image.hidden = true;
    image.removeAttribute("src");
  }
  function position(x, y) {
    const rect = preview.getBoundingClientRect();
    preview.style.left = `${Math.max(12, Math.min(innerWidth - rect.width - 12, x - rect.width / 2))}px`;
    preview.style.top = `${Math.max(12, Math.min(innerHeight - rect.height - 12, y - rect.height - 18))}px`;
  }
  async function showPreview(row, x, y) {
    const version = ++request;
    preview.querySelector("strong").textContent = row.name;
    note.textContent = row.preview ? "正在读取预览…" : "此预设尚未设置效果图。";
    preview.hidden = false;
    position(x, y);
    if (!row.preview) return;
    try {
      let src = cache.get(row.preview);
      if (!src) {
        ({src} = await bridge.apiGet("studio/images/file", {id: row.preview}));
        if (cache.size >= 24) cache.delete(cache.keys().next().value);
        cache.set(row.preview, src);
      }
      if (version !== request || !dialog.open) return;
      image.onload = () => { if (version === request) position(x, y); };
      image.onerror = () => { if (version === request) { image.hidden = true; note.textContent = "预览图已不可用。"; } };
      image.src = src;
      image.hidden = false;
      note.textContent = "松开返回列表";
      position(x, y);
    } catch {
      if (version === request) note.textContent = "预览图已不可用，可在预设管理中重新选择。";
    }
  }
  function render() {
    stopPress();
    hidePreview();
    list.replaceChildren();
    const filtered = entries();
    const pages = Math.max(1, Math.ceil(filtered.length / 12));
    page = Math.min(page, pages);
    filtered.slice((page - 1) * 12, page * 12).forEach(row => {
      const item = document.createElement("button");
      item.type = "button";
      item.className = "task-preset-option";
      item.textContent = row.value ? `${row.index}. ${row.name}${!group.value && row.group ? ` · ${row.group}` : ""}` : row.name;
      item.dataset.preset = row.value;
      item.setAttribute("aria-pressed", String(row.value === select.value));
      item.setAttribute("aria-describedby", prefix + "-hint");
      let consumed = false, origin;
      const cancel = () => { if (origin) { origin = null; hidePreview(); } };
      function start(x, y) {
        stopPress();
        consumed = false;
        origin = {x, y};
        stopPress = cancel;
        timer = setTimeout(() => { consumed = true; showPreview(row, x, y); }, 450);
      }
      item.addEventListener("pointerdown", event => { if (event.button === 0) start(event.clientX, event.clientY); });
      item.addEventListener("pointermove", event => {
        if (origin && Math.hypot(event.clientX - origin.x, event.clientY - origin.y) > 10) cancel();
      });
      for (const event of ["pointerup", "pointercancel", "pointerleave", "blur"]) item.addEventListener(event, cancel);
      item.addEventListener("contextmenu", event => event.preventDefault());
      item.addEventListener("keydown", event => {
        if (event.code === "Space" && !event.repeat) {
          const box = item.getBoundingClientRect(); start(box.x + box.width / 2, box.y);
        }
      });
      item.addEventListener("keyup", event => { if (event.code === "Space") cancel(); });
      item.addEventListener("click", event => {
        if (consumed) { event.preventDefault(); consumed = false; return; }
        select.value = row.value;
        select.dispatchEvent(new Event("change", {bubbles: true}));
        dialog.close();
      });
      list.append(item);
    });
    dialog.querySelector("[data-page]").textContent = `第 ${page} / ${pages} 页`;
    dialog.querySelector("[data-prev]").disabled = page === 1;
    dialog.querySelector("[data-next]").disabled = page === pages;
  }
  function updateButton() {
    button.textContent = select.selectedOptions[0]?.textContent || "不使用预设";
    button.disabled = select.disabled || !rows.length;
    if (select.disabled && dialog.open) dialog.close();
    onSelect(rows.find(row => row.name === select.value));
  }
  select.addEventListener("change", updateButton);
  button.addEventListener("click", () => {
    const index = entries().findIndex(row => row.value === select.value);
    page = Math.floor(Math.max(index, 0) / 12) + 1;
    render(); dialog.showModal(); button.setAttribute("aria-expanded", "true");
  });
  dialog.querySelector("[data-close]").onclick = () => dialog.close();
  group.addEventListener("change", () => { saveGroup(group.value); page = 1; render(); });
  dialog.querySelector("[data-prev]").onclick = () => { page--; render(); };
  dialog.querySelector("[data-next]").onclick = () => { page++; render(); };
  dialog.addEventListener("close", () => { stopPress(); hidePreview(); button.setAttribute("aria-expanded", "false"); });
  return {updateButton, setRows(values, groups = []) {
    rows = values;
    presetGroupFilter(group, groups, readGroup() ?? "");
    group.closest("label").hidden = !groups.length;
    stopPress(); hidePreview(); updateButton(); if (dialog.open) render();
  }};
}

export function mountJobDetails({bridge, workflowTitle, states}) {
  const dialog = document.createElement("dialog");
  dialog.className = "task-info-dialog job-details-dialog";
  dialog.setAttribute("aria-labelledby", "job-details-title");
  dialog.innerHTML = `<div class="panel-heading"><h2 id="job-details-title">任务配置</h2><button type="button" data-close>关闭</button></div><p data-status role="status"></p><div data-content></div>`;
  document.body.append(dialog);
  const status = dialog.querySelector("[data-status]"), content = dialog.querySelector("[data-content]");
  let request = 0;
  dialog.querySelector("[data-close]").onclick = () => dialog.close();
  dialog.addEventListener("close", () => request++);
  const text = (tag, value, parent) => {
    const item = document.createElement(tag); item.textContent = value; parent.append(item); return item;
  };
  const valueText = value => typeof value === "object" ? JSON.stringify(value, null, 2) : String(value ?? "");
  function fields(rows, parent) {
    const list = document.createElement("dl"); list.className = "job-detail-fields";
    for (const [key, value] of rows) { text("dt", key, list); text("dd", valueText(value), list); }
    parent.append(list);
  }
  function section(title) { const block = document.createElement("section"); text("h3", title, block); content.append(block); return block; }
  return {async open(identity) {
    const version = ++request;
    content.replaceChildren(); status.textContent = "正在读取任务配置…";
    if (!dialog.open) dialog.showModal();
    try {
      const {job, preset, configuration, caption, caption_title, image_comparison, elapsed} =
        await bridge.apiGet("studio/queue/details", {id: identity});
      if (version !== request || !dialog.open) return;
      const timing = job.timeout_scope === "qq" ? "QQ 等待提醒" : job.timeout_scope === "caption" ? "反推超时" : "";
      fields([["工作流", workflowTitle(job.workflow)], ["任务", job.id], ["状态", states[job.state] || job.state],
        ["种子", job.seed], ...(timing ? [[timing, `${job.timeout_seconds} 秒`]] : []),
        ...(elapsed != null ? [["运行用时", `${elapsed} 秒`]] : []),
        ["提示词预设", preset?.name || "未使用"]], content);
      if (caption) text("pre", caption, section(caption_title || "反推结果"));
      if (image_comparison?.length === 2) {
        const comparison = section("参考图对照");
        const show = text("button", "加载对照", comparison);
        show.type = "button";
        show.onclick = async () => {
          show.disabled = true;
          try {
            const rows = await Promise.all(["a", "b"].map(side => bridge.apiGet("studio/queue/comparison", {id: identity, side})));
            const pair = document.createElement("div");
            pair.className = "moss-comparison";
            rows.forEach(({src}, index) => {
              const figure = document.createElement("figure");
              const image = document.createElement("img");
              image.alt = index ? "生成结果" : "处理后的参考图";
              image.src = src;
              figure.append(image);
              text("figcaption", image.alt, figure);
              pair.append(figure);
            });
            show.replaceWith(pair);
          } catch (error) {
            show.disabled = false;
            status.textContent = error.message;
          }
        };
      }
      if (!configuration) { status.textContent = "此任务没有可用的配置记录。"; return; }
      status.textContent = "本次任务实际使用的配置";
      const prompts = section("提示词");
      for (const [key, title] of [["positive", "正向"], ["negative", "负向"]]) {
        for (const row of configuration[key]) { text("h4", `${title} · #${row.node}`, prompts); text("pre", row.text, prompts); }
      }
      const loras = section("LoRA 与强度");
      let count = 0;
      for (const [output, rows] of Object.entries(configuration.loras)) {
        if (!rows.length) continue;
        text("h4", `输出 #${output}`, loras);
        const table = document.createElement("table");
        const head = table.createTHead().insertRow();
        for (const title of ["LoRA 文件", "模型强度", "CLIP 强度"]) text("th", title, head);
        for (const row of rows) { const tr = table.insertRow(); for (const value of [row.name, row.model, row.clip]) text("td", valueText(value), tr); count++; }
        loras.append(table);
      }
      if (!count) text("p", "未使用 LoRA。", loras);
      if (configuration.models.length) fields(configuration.models.map(row => [`#${row.node} · ${row.field}`, row.name]), section("模型"));
      const nodes = section("全部节点参数");
      for (const row of configuration.nodes) {
        const detail = document.createElement("details");
        text("summary", `#${row.id} · ${row.title}`, detail); fields(Object.entries(row.parameters), detail); nodes.append(detail);
      }
    } catch (error) { if (version === request) status.textContent = error.message; }
  }};
}
