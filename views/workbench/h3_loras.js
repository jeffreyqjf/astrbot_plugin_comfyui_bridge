const targets = {both:"两采共用", first:"仅一采", second:"仅二采", accelerator:"替换加速"};
const isH3 = id => /(?:mini[-_ ]?max[-_ ]?)?h3/i.test(id);

export function taskLoraRows(rows) {
  return rows.filter(row => row.enabled).map(({id, target, strength, clip}) => {
    const values = [strength, target === "both" ? clip : 0];
    if (values.some(v => v === "" || !(Number(v) >= -100 && Number(v) <= 100))) {
      throw Error("请填写 H3 LoRA 强度（-100 至 100）。");
    }
    return {id, target, strength:Number(values[0]), clip:Number(values[1])};
  });
}

export function mountH3Loras(bridge, workflow, onChange) {
  const element = document.createElement("details");
  element.className = "toolbox-widget h3-loras";
  element.innerHTML = `
    <summary>LoRA · <span></span></summary>
    <div class="h3-lora-controls">
      <div class="h3-lora-find">
        <input type="search" placeholder="搜索文件名或目录" aria-label="搜索 H3 LoRA">
        <select aria-label="LoRA 目录"><option value="h3">H3 文件</option><option value="all">全部文件</option></select>
        <button type="button">刷新</button>
      </div>
      <div class="h3-lora-find">
        <select aria-label="选择 LoRA 文件"></select>
        <select aria-label="添加到采样阶段"></select>
        <button type="button" disabled>添加</button>
      </div>
      <small role="status"></small>
      <small>仅选用与 H3 兼容的权重。加速模型请选「替换加速」。草稿转二采时，一采不会重跑。两采共用文本编码器，CLIP 默认 0。</small>
      <div class="h3-lora-stack"></div>
    </div>`;
  const [scope, files, stage] = element.querySelectorAll("select");
  const [refresh, add] = element.querySelectorAll("button");
  const search = element.querySelector("input"), note = element.querySelector("small");
  const stack = element.querySelector(".h3-lora-stack");
  let catalog, rows = [];
  function options(select) {
    for (const [id, label] of Object.entries(targets)) select.add(new Option(label, id));
  }
  options(stage);
  function filter() {
    const query = search.value.trim().toLowerCase();
    const matches = (catalog?.files ?? []).filter(id => (scope.value === "all" || isH3(id)) && id.toLowerCase().includes(query));
    files.replaceChildren(...matches.map(id => new Option(id, id)));
    add.disabled = !matches.length;
    if (catalog) note.textContent = matches.length
      ? `${matches.length} 个文件 · 工作流加速：${catalog.accelerator}`
      : "没有匹配项，请切换到全部文件或刷新。";
  }
  async function load(force) {
    if (refresh.disabled) return;
    refresh.disabled = true;
    note.textContent = "读取 ComfyUI LoRA 列表…";
    try {
      catalog = await bridge.apiGet("studio/queue/loras", {workflow, ...(force ? {refresh:"1"} : {})});
      if (!catalog.files.some(isH3)) scope.value = "all";
      filter();
    } catch (error) { note.textContent = error.message; }
    finally { refresh.disabled = false; }
  }
  function count() {
    element.querySelector("summary span").textContent = rows.length ? `${rows.filter(r => r.enabled).length} / ${rows.length} 已启用` : "添加模型";
  }
  function changed() { count(); onChange(); }
  function render() {
    count();
    stack.replaceChildren();
    for (const row of rows) {
      const card = document.createElement("div");
      card.className = "h3-lora-card";
      card.innerHTML = `
        <label><input type="checkbox"><span></span></label>
        <button type="button" aria-label="移除 LoRA">×</button>
        <div class="h3-lora-weights">
          <label>生效阶段<select></select></label>
          <label>模型强度<input type="number" step="any" min="-100" max="100"></label>
          <label>CLIP 强度<input type="number" step="any" min="-100" max="100"></label>
        </div>`;
      card.querySelector("span").textContent = row.id;
      const [enabled, model, clip] = card.querySelectorAll("input");
      const target = card.querySelector("select");
      options(target);
      target.value = row.target;
      enabled.checked = row.enabled;
      model.value = row.strength;
      clip.value = row.clip;
      function sync() {
        model.disabled = target.disabled = !row.enabled;
        clip.disabled = !row.enabled || row.target !== "both";
        clip.parentElement.hidden = row.target !== "both";
      }
      sync();
      enabled.onchange = () => { row.enabled = enabled.checked; sync(); changed(); };
      target.onchange = () => { row.target = target.value; sync(); changed(); };
      model.oninput = () => { row.strength = model.value; changed(); };
      clip.oninput = () => { row.clip = clip.value; changed(); };
      card.querySelector("button").onclick = () => { rows.splice(rows.indexOf(row), 1); render(); changed(); };
      stack.append(card);
    }
  }
  scope.onchange = search.oninput = filter;
  refresh.onclick = () => load(true);
  element.ontoggle = () => { if (element.open && !catalog) void load(false); };
  add.onclick = () => {
    if (!files.value) return;
    if (rows.length >= 32) { note.textContent = "最多添加 32 个 LoRA。"; return; }
    rows.push({id:files.value, target:stage.value, strength:1, clip:0, enabled:true});
    render();
    changed();
  };
  count();
  return {
    element,
    draft: () => rows.map(row => ({...row})),
    restore(saved) {
      rows = Array.isArray(saved) ? saved.map(row => ({...row})) : [];
      render();
    },
    summary: () => rows.filter(r => r.enabled).map(r =>
      `${targets[r.target]} · ${r.id} × ${r.strength}${r.target === "both" && Number(r.clip) ? " · CLIP " + r.clip : ""}`),
    payload: () => taskLoraRows(rows),
  };
}
