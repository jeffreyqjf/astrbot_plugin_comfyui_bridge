// Annotation values belong to the gallery. Keep the source generation object for replay.
export function displayGeneration(item) {
  return item.manual ? {...item.generation, ...item.manual} : item.generation;
}

export function annotationChanges(original, values) {
  const changed = {};
  for (const [key, value] of Object.entries(values)) {
    const empty = key === "preset" ? null : Array.isArray(value) ? [] : "";
    const before = original[key] ?? empty;
    const equal = key === "preset"
      ? before?.name === value?.name && before?.id === value?.id && before?.account === value?.account
      : key === "loras" ? before.length === value.length && before.every((row, i) =>
        ["name", "model", "clip"].every(field => row[field] === value[i][field]))
      : JSON.stringify(before) === JSON.stringify(value);
    if (!equal) changed[key] = value;
  }
  return changed;
}

export function markManual(element) {
  const badge = document.createElement("sup");
  badge.className = "image-manual-mark";
  badge.textContent = "手";
  badge.title = "手动标注";
  badge.setAttribute("aria-label", badge.title);
  element.append(badge);
}

export function editAnnotations({container, detail, bridge, state, workflows, loadPresetAccounts, saved, cancel}) {
  const original = detail.generation ?? {};
  const initial = displayGeneration(detail) ?? {};
  const editor = document.createElement("div");
  editor.className = "image-annotations";
  editor.innerHTML = `
    <small>手动标注用于展示和搜索，不改动原图及复现参数。清空字段可隐藏原值。</small>
    <label>提示词预设<input data-key="preset" placeholder="填写名称或从预设库选择"></label>
    <details><summary>从预设库选择</summary>
      <select aria-label="预设账号"></select><select aria-label="已有预设"></select>
    </details>
    <div class="annotation-bar"><strong>LoRA</strong><button type="button" data-files>读取模型列表</button>
      <button type="button" data-add>＋ 添加</button></div>
    <div data-rows></div><datalist id="annotation-files"></datalist>
    <label>工作流<input data-key="workflow" list="annotation-workflows"></label>
    <datalist id="annotation-workflows"></datalist>
    <label>工作流配置<input data-key="workflow_config" list="annotation-configs"></label>
    <datalist id="annotation-configs"></datalist>
    <label>底模<input data-key="model" placeholder="模型名称"></label>
    <label>种子<input data-key="seed" inputmode="numeric" placeholder="保留完整整数"></label>
    <label>标签<input data-key="tags" placeholder="多个标签用逗号分隔"></label>
    <label>备注<textarea data-key="note" rows="2" maxlength="1024" placeholder="如采样器、步数、参考来源"></textarea></label>
    <div role="status"></div>
    <div class="annotation-bar"><button type="button" data-reset>还原原始信息</button>
      <button type="button" data-cancel>取消</button><button type="button" data-save>保存</button></div>`;
  const get = s => editor.querySelector(s);
  const status = get('[role="status"]');
  const fields = Object.fromEntries([...editor.querySelectorAll("[data-key]")].map(n => [n.dataset.key,n]));
  const stack = get("[data-rows]");
  const [account, library] = editor.querySelectorAll("select");
  let preset;
  function add(row = {}) {
    const line = document.createElement("div");
    line.className = "annotation-lora";
    line.innerHTML = `<input list="annotation-files" placeholder="文件名或名称" aria-label="LoRA 名称">
      <button type="button" aria-label="移除 LoRA">×</button>
      <label>模型<input type="number" min="-100" max="100" step="any"></label>
      <label>CLIP<input type="number" min="-100" max="100" step="any"></label>`;
    const [name, model, clip] = line.querySelectorAll("input");
    name.value = row.name ?? "";
    model.value = row.model ?? 1;
    clip.value = row.clip ?? row.model ?? 1;
    line.querySelector("button").onclick = () => line.remove();
    stack.append(line);
    return name;
  }
  function fill(info) {
    preset = info.preset;
    for (const [key, input] of Object.entries(fields)) {
      input.value = key === "preset" ? preset?.name ?? "" : key === "tags" ? (info.tags ?? []).join("，") : info[key] ?? "";
    }
    stack.replaceChildren();
    for (const row of info.loras ?? []) add(row);
    library.value = "";
  }
  fill(initial);
  container.replaceChildren(editor);
  get("[data-add]").onclick = () => add().focus();
  get("[data-reset]").onclick = () => { fill(original); status.textContent = "保存后恢复原始信息。"; };
  get("[data-cancel]").onclick = cancel;
  fields.preset.oninput = () => { library.value = ""; };
  const fail = error => { status.textContent = error.message; };
  get("details").ontoggle = async event => {
    if (!event.target.open || account.options.length) return;
    try { await loadPresetAccounts(account, "选择账号"); } catch (error) { fail(error); }
  };
  account.onchange = async () => {
    const id = account.value;
    library.replaceChildren(new Option("选择预设", ""));
    if (!id) return;
    try {
      const {presets} = await bridge.apiGet("studio/presets", {account:id});
      if (account.value !== id) return;
      for (const row of presets) library.add(new Option(row.name, row.id));
    } catch (error) { fail(error); }
  };
  library.onchange = () => {
    if (!library.value) return;
    preset = {id:library.value, account:account.value, name:library.selectedOptions[0].text};
    fields.preset.value = preset.name;
  };
  for (const row of workflows) get("datalist#annotation-workflows").append(new Option(row.title, row.name));
  fields.workflow_config.onfocus = async () => {
    const workflow = fields.workflow.value.trim();
    if (!workflows.some(row => row.name === workflow)) return;
    try {
      const {names} = await bridge.apiGet("studio/workflow/configs", {workflow});
      if (fields.workflow.value.trim() === workflow) get("#annotation-configs").replaceChildren(...names.map(n => new Option(n,n)));
    } catch (error) { fail(error); }
  };
  get("[data-files]").onclick = async () => {
    const button = get("[data-files]");
    button.disabled = true;
    try {
      const {files} = await bridge.apiGet("studio/images/details", {choices:"loras"});
      get("#annotation-files").replaceChildren(...files.map(n => new Option(n,n)));
      status.textContent = `已读取 ${files.length} 个 LoRA，输入名称可搜索。`;
      if (!stack.children.length) add().focus();
    } catch (error) { fail(error); }
    finally { button.disabled = false; }
  };
  get("[data-save]").onclick = async () => {
    const values = Object.fromEntries(Object.entries(fields).map(([key,n]) => [key,n.value.trim()]));
    values.tags = [...new Set(values.tags.split(/[,，]/).map(v => v.trim()).filter(Boolean))];
    values.preset = !values.preset ? null : preset?.name === values.preset ? preset : {name:values.preset};
    values.loras = [];
    for (const line of stack.children) {
      const [name, model, clip] = line.querySelectorAll("input");
      if (!name.value.trim() || !Number.isFinite(model.valueAsNumber) || !Number.isFinite(clip.valueAsNumber)) {
        status.textContent = "请补全 LoRA 名称和强度，或移除空行。";
        return;
      }
      values.loras.push({name:name.value.trim(), model:model.valueAsNumber, clip:clip.valueAsNumber});
    }
    const manual = annotationChanges(original, values);
    const controls = [...editor.querySelectorAll("button,input,select,textarea")].filter(n => !n.disabled);
    controls.forEach(n => { n.disabled = true; });
    status.textContent = "正在保存…";
    try {
      const result = await bridge.apiPost("studio/images/details", {
        id:detail.id, state, revision:detail.manual_revision ?? "", manual,
      });
      saved(result);
    } catch (error) { fail(error); }
    finally { controls.forEach(n => { n.disabled = false; }); }
  };
}
