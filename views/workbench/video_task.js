import { mountSelectedImage } from "./image_review.js";

function action(text, click) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = text;
  button.onclick = click;
  return button;
}

export function mountVideoTask({ host, bridge, videos, pickImage, magnify, encodeReference, onChange }) {
  let workflow, spec, method, sources = {};
  const cards = new Map();
  const methodSelect = document.createElement("select");
  const methodField = document.createElement("label");
  const grid = document.createElement("div");
  grid.className = "video-task-sources";
  methodField.className = "field";
  methodField.append("深度处理方式", methodSelect);
  methodSelect.onchange = () => {
    method = methodSelect.value;
    onChange();
  };
  host.append(methodField, grid);

  function card(slot) {
    const { id, kind, label, required } = slot;
    const image = kind === "image";
    const fieldset = document.createElement("fieldset");
    fieldset.className = "video-task-slot";
    const legend = document.createElement("legend");
    const requirement = document.createElement("small");
    requirement.textContent = required ? "必选" : "可选";
    legend.append(label, requirement);
    const actions = document.createElement("div");
    actions.className = "row-actions";
    const input = document.createElement("input");
    input.type = "file";
    input.accept = image ? "image/png,image/jpeg,image/webp,image/gif" : ".mp4,.webm,.mov,.mkv,.gif";
    input.hidden = true;
    const status = document.createElement("small");
    status.className = "video-task-status";
    status.setAttribute("role", "status");
    const gallery = action(image ? "从图集选图" : "从视频库选择", () => {
      if (image) pickImage(label, ({ entry, state, src, label: name }) => {
        if (active()) choose({ gallery: { id: entry.id, state }, label: entry.name || name }, src);
      });
      else videos.pick(`选择${label}`, ({ source, name, version }) => {
        if (active()) choose({ gallery: { source, name, version }, label: name });
      });
    });
    const upload = action("选择文件", () => input.click());
    const selected = document.createElement("div");
    const filename = document.createElement("small");
    const thumbnail = document.createElement("img");
    const preview = action("", () => {
      const current = sources[id];
      if (current?.gallery) videos.play(current.gallery, current.label);
      else if (current?.video) videos.play({ name: current.label }, current.label,
        () => bridge.apiPost("studio/h3/media/preview", { file: current.video }));
    });
    const clear = action("×", () => choose(null));
    clear.className = "selected-image-remove";
    clear.setAttribute("aria-label", `移除${label}`);
    selected.className = image ? "task-image-selection" : "video-task-file";
    selected.append(...(image ? [thumbnail, filename] : [preview, clear]));
    actions.append(gallery, upload);
    fieldset.append(legend, actions, input, selected, status);
    const thumbnailFrame = image ? mountSelectedImage(thumbnail, () => choose(null), magnify) : null;
    let ticket = 0;
    const row = { fieldset, show, busy: false, dispose: () => thumbnailFrame?.show(null) };
    const active = () => cards.get(id) === row;

    async function show(src) {
      const current = sources[id], request = ++ticket;
      selected.hidden = !current;
      if (!image) {
        preview.textContent = current?.label ?? "";
        return;
      }
      filename.textContent = current?.label ?? "";
      thumbnailFrame.show(current?.file || src, current?.label, Boolean(current));
      if (current?.gallery && !src) {
        try {
          const result = await bridge.apiGet("studio/images/file", current.gallery);
          if (active() && request === ticket) thumbnailFrame.show(result.src, current.label);
        } catch (error) {
          if (active() && request === ticket) status.textContent = error.message;
        }
      }
    }

    function choose(current, src) {
      if (current) sources[id] = current;
      else delete sources[id];
      status.textContent = "";
      void show(src);
      onChange();
    }

    input.onchange = async () => {
      const file = input.files[0];
      input.value = "";
      if (!file) return;
      if (image) {
        choose({ file, label: file.name });
        return;
      }
      row.busy = gallery.disabled = upload.disabled = clear.disabled = true;
      status.textContent = "正在上传视频…";
      try {
        const { video } = await bridge.upload("studio/queue/video-source", file);
        if (active()) choose({ video, label: file.name });
      } catch (error) {
        if (active()) status.textContent = error.message;
      } finally {
        row.busy = gallery.disabled = upload.disabled = clear.disabled = false;
      }
    };
    return row;
  }

  return {
    show(name, config) {
      host.hidden = !config;
      if (config) {
        methodField.hidden = !config.methods;
        const value = method || "";
        methodSelect.replaceChildren(new Option("跟随工作流配置", ""),
          ...Object.entries(config.methods ?? {}).map(([id, label]) => new Option(label, id)));
        methodSelect.options[0].textContent += config.method ? ` · ${config.methods[config.method]}` : "";
        methodSelect.value = value;
      }
      if (name === workflow) {
        spec = config;
        return;
      }
      for (const row of cards.values()) row.dispose();
      workflow = name;
      spec = config;
      method = methodSelect.value = "";
      sources = {};
      cards.clear();
      grid.replaceChildren();
      for (const slot of config?.slots ?? []) {
        const row = card(slot);
        cards.set(slot.id, row);
        grid.append(row.fieldset);
        row.show();
      }
    },
    draft() { return spec ? { sources: { ...sources }, method } : undefined; },
    restoreDraft(saved) {
      if (!spec || !saved) return;
      sources = { ...saved.sources };
      methodSelect.value = spec.methods && Object.hasOwn(spec.methods, saved.method) ? saved.method : "";
      method = methodSelect.value;
      for (const row of cards.values()) row.show();
    },
    async payload() {
      if (!spec) return {};
      if ([...cards.values()].some(row => row.busy)) throw new Error("请等待视频上传完成。");
      const selected = {};
      for (const { id, required, label } of spec.slots) {
        const source = sources[id];
        if (source) selected[id] = source.gallery || source.video || { image: await encodeReference(source.file) };
        else if (required) throw new Error(`请选择${label}。`);
      }
      return { video_sources: selected, ...(method ? { depth_method: method } : {}) };
    },
  };
}
