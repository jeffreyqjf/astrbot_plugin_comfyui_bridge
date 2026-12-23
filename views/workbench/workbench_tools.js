const get = id => document.getElementById(id);
const metrics = new Map();
export function meter(client) {
  const wrapped = Object.create(client);
  for (const method of ["apiGet", "apiPost", "ready", "download", "upload"]) {
    if (typeof client[method] !== "function") continue;
    Object.defineProperty(wrapped, method, {value: async (...args) => {
      const start = performance.now();
      const name = method + " " + String(args[0] || "").split("?")[0].split("/").slice(0, 3).join("/");
      const row = metrics.get(name) || {calls: 0, errors: 0, total: 0};
      try { return await client[method](...args); }
      catch (error) { row.errors++; throw error; }
      finally {
        row.calls++; row.total += performance.now() - start;
        metrics.set(name, row);
      }
    }});
  }
  return wrapped;
}

function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}

function button(text, action) {
  const b = el("button", text);
  b.type = "button";
  b.onclick = action;
  return b;
}

function value(v) {
  if (v == null || v === "" || (Array.isArray(v) && !v.length)) return "—";
  if (Array.isArray(v)) return v.map(value).join("\n");
  if (typeof v === "object") return JSON.stringify(v, null, 2);
  return String(v);
}

function fields(rows) {
  const dl = el("dl", null, "wb-fields");
  for (const [label, data] of rows) dl.append(el("dt", label), el("dd", value(data)));
  return dl;
}

export function comparisonRows(a, b) {
  const keys = [
    ["工作流", x => x.generation?.workflow], ["配置", x => x.generation?.workflow_config],
    ["尺寸", x => x.width + " × " + x.height], ["种子", x => x.generation?.seed],
    ["LoRA", x => x.generation?.loras], ["采样节点", x => x.samplers],
    ["正向提示词", x => x.prompts?.positive ?? x.prompts?.historical],
    ["负向提示词", x => x.prompts?.negative], ["预设", x => x.generation?.preset?.name],
    ["可选功能", x => x.generation?.task_features], ["控制图", x => x.generation?.controlnets],
  ];
  return keys.map(([key, read]) => [key, value(read(a)), value(read(b))]);
}

export function taskSummary({loras, h3Loras = [], entries, steps, mode, usesReference, caption, inputs}) {
  const selected = entries.filter(entry => loras.has(entry.id));
  const characters = entries.filter(entry => entry.category === "C");
  const versions = mode === "steps" ? steps.versions.length : mode === "sweep"
    ? characters.filter(entry => loras.has(entry.id)).length || characters.length : 1;
  const files = usesReference ? [...get("queue-reference-file").files] : [];
  const count = caption ? 1 : get("queue-count").valueAsNumber;
  const expected = files.length > 1 ? (mode === "stack" ? files.length : 0) : versions * count;
  const option = id => get(id).selectedOptions[0]?.textContent;
  const names = [...loras].map(([key, row]) => {
    const name = selected.find(entry => entry.id === key)?.title || key;
    return name + " × " + row.number.value + (row.version?.value ? " · " + row.version.value : "");
  });
  return [
    ["工作流", option("queue-workflow")], ["配置", option("queue-workflow-config")],
    ["预计任务", expected > 0 ? expected + " 个" : "请检查数量或遍历选项"],
    ["LoRA 模式", mode === "sweep" ? "人物遍历" : mode === "steps" ? "步数遍历" : "叠加"],
    ["LoRA", [...names, ...h3Loras]], ["遍历步数", mode === "steps" ? steps.versions : null],
    ["参考图", files.length ? files.map(file => file.name) : usesReference && get("queue-reference-id").value || "无"],
    ["归档", get("queue-image-nsfw").checked ? "NSFW" : "默认"],
    ["已选功能", [...get("queue-features").querySelectorAll("input[data-feature]:checked")].map(n => n.parentElement.textContent.trim())],
    ["预设", inputs.presets && get("queue-preset").value ? option("queue-preset") : null],
    ["正向提示词", inputs.positive ? get("queue-positive").value : null], ["负向提示词", inputs.negative ? get("queue-negative").value : null],
  ];
}

export function mountTools(bridge, refresh) {
  const dialog = get("wb-dialog"), body = get("wb-content"), status = get("wb-status");
  let revision = 0, busy = false;
  const show = title => {
    get("wb-title").textContent = title;
    status.textContent = "";
    body.replaceChildren();
    if (!dialog.open) dialog.showModal();
    body.scrollTop = 0;
    return ++revision;
  };
  get("wb-close").onclick = () => dialog.close();
  dialog.addEventListener("close", () => { revision++; body.replaceChildren(); });
  const states = {completed:"已完成", failed:"失败", cancelled:"已取消"};
  const sizes = bytes => (bytes / 1048576).toFixed(2) + " MiB";

  async function list(kind, page = 1, message = "") {
    const trash = kind === "trash";
    const token = show(trash ? "图片回收站" : "任务历史");
    status.textContent = "正在读取…";
    try {
      const data = await bridge.apiGet("studio/records", {kind, page});
      if (revision !== token) return;
      status.textContent = message || (trash ? "恢复至原位置，同名文件不会被覆盖。" : "保留本账号从新版新建任务提交的记录。重试使用当前配置重新验证原请求。");
      if (!data.total) body.append(el("p", trash ? "回收站为空" : "暂无历史记录"));
      for (const item of data.items) {
        const card = el("article", null, "wb-record");
        card.append(el("strong", trash ? item.name : item.workflow + " · " + (states[item.state] || item.state)));
        card.append(el("small", new Date(item.created * 1000).toLocaleString() + " · " +
          (trash ? item.state + " / " + item.relative + " · " + sizes(item.size) : item.id.slice(0, 8) + " · 种子 " + (item.seed || "—"))));
        if (item.error) card.append(el("p", item.error, "job-error"));
        if (item.outputs?.length) card.append(el("small", item.outputs.join(" · ")));
        const actions = el("div", null, "row-actions");
        function action(label, key, confirm = false) {
          const b = button(label, async () => {
            if (busy) return;
            if (confirm && b.textContent === label) {
              b.textContent = "确认" + label;
              setTimeout(() => { b.textContent = label; }, 4000);
              return;
            }
            busy = true; b.disabled = true;
            try {
              const result = await bridge.apiPost("studio/records", {action:key, id:item.id});
              if (key === "restore") document.dispatchEvent(new Event("wb-restored"));
              if (key === "retry") refresh();
              if (revision === token) await list(kind, data.page, key === "retry" ?
                "已加入队列 · " + result.jobs[0].id.slice(0, 8) : label + "成功");
            } catch (error) { if (revision === token) status.textContent = error.message; }
            finally { busy = false; b.disabled = false; }
          });
          if (confirm) b.className = "wb-danger";
          actions.append(b);
        }
        if (trash) { action("恢复", "restore"); action("永久删除", "purge", true); }
        else {
          if (item.retryable) action("重试", "retry");
          action("移除记录", "forget", true);
        }
        card.append(actions); body.append(card);
      }
      if (data.total > 20) {
        const prev = button("上一页", () => list(kind, data.page - 1));
        const next = button("下一页", () => list(kind, data.page + 1));
        prev.disabled = data.page === 1; next.disabled = data.page * 20 >= data.total;
        const nav = el("nav", null, "image-pages");
        nav.append(prev, el("span", data.page + " / " + Math.ceil(data.total / 20)), next);
        body.append(nav);
      }
    } catch (error) { if (revision === token) status.textContent = error.message; }
  }
  get("wb-history").onclick = () => list("history");
  get("wb-trash").onclick = () => list("trash");
  get("wb-diagnostics").onclick = async () => {
    const token = show("性能诊断");
    status.textContent = "正在统计本机存储…";
    try {
      const data = await bridge.apiGet("studio/records", {kind:"diagnostics"});
      if (revision !== token) return;
      status.textContent = "接口统计来自当前页面，文件索引统计自插件启动起累计。";
      body.append(el("h3", "本地存储"), fields([
        ...Object.entries(data.files).map(([key, size]) => [key, sizes(size)]),
        ...Object.entries(data.usage).map(([key, [count, size]]) => [key, count + " 个文件 · " + sizes(size)]),
      ]));
      const {hits = 0, misses = 0, errors = 0} = data.cache;
      body.append(el("h3", "文件索引"), fields([["命中 / 未命中", hits + " / " + misses], ["数据库异常", errors]]));
      body.append(el("h3", "接口平均耗时"), fields([...metrics.entries()]
        .sort((a,b) => b[1].total / b[1].calls - a[1].total / a[1].calls)
        .map(([key, row]) => [key, Math.round(row.total / row.calls) + " ms · " + row.calls + " 次 · 失败 " + row.errors])));
    } catch (error) { if (revision === token) status.textContent = error.message; }
  };
  return {
    summary(rows) { show("提交前核对"); body.append(fields(rows)); },
    async compare(ids, state) {
      const token = show("图片参数对比");
      status.textContent = "正在读取两张图片…";
      try {
        const [a,b] = await Promise.all(ids.map(id => bridge.apiGet("studio/images/details", {id, state, compare:"1"})));
        if (token !== revision) return;
        const rows = comparisonRows(a,b);
        status.textContent = rows.filter(([,x,y]) => x !== y).length + " 项不同 · 横线表示未记录";
        const grid = el("div", null, "wb-compare");
        const toggle = button("只看差异", () => {
          toggle.textContent = grid.classList.toggle("different") ? "显示全部" : "只看差异";
        });
        grid.append(el("strong", "A · " + a.name), el("strong", "B · " + b.name));
        for (const [label, x, y] of rows) {
          const row = el("section", null, x === y ? "same" : "changed");
          row.append(el("strong", label), el("div", x), el("div", y)); grid.append(row);
        }
        body.append(toggle, grid);
      } catch (error) { if (token === revision) status.textContent = error.message; }
    }
  };
}
