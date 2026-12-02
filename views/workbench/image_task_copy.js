import { editMask } from "./mask_editor.js";
import { mountSelectedImage } from "./image_review.js";

const route = "studio/images/copy-task";
const groups = [
  ["basic", "基础"],
  ["model", "模型与 LoRA"],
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

export function mountImageTaskCopy({get, bridge, showPanel, openQueue, workflowTitle, renderField, pickGallery,
  encodeReference, notify, magnify}) {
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
      if (Object.is(value, row.field.value)) return [];
      return [{ key, value, label: `${row.name} · #${row.field.node}`,
        detail: `${valueLabel(row.field.value, row.field)} → ${valueLabel(value, row.field)}` }];
    });
  }

  function renderChanges(data) {
    const rows = changeRows(data);
    const images = [...data.images.values()].filter(row => row.file || row.selection || row.mask);
    changes.replaceChildren(...[
      ...rows.map(row => element("li", `${row.label} · ${row.detail}`)),
      ...images.map(row => element("li", `${row.spec.title} · ${[
        row.file?.name || row.selection?.label,
        row.mask ? "遮罩已编辑" : "",
      ].filter(Boolean).join(" · ")}`)),
    ]);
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
        const fields = detail.fields.filter(field => field.group === key);
        const imageRows = key === "control" ? detail.images : [];
        if (!fields.length && !imageRows.length) continue;
        const block = document.createElement(key === "advanced" ? "details" : "section");
        if (key === "advanced") block.className = "compact-disclosure";
        block.append(element(key === "advanced" ? "summary" : "h2", label));
        const grid = element("div", "", "parameter-grid");
        for (const field of fields) {
          const controls = new Map();
          const label = renderField(field, controls);
          const row = controls.get(`${field.node}.${field.name}`);
          if (["INT", "FLOAT"].includes(field.kind)) row.input.required = true;
          data.fields.set(field.id, row);
          grid.append(label);
        }
        if (fields.length) block.append(grid);
        if (imageRows.length) {
          const images = element("div", "", "copy-task-images");
          for (const row of imageRows) images.append(renderImageInput(data, row));
          block.append(images);
        }
        container.append(block);
      }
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
      const {job} = await bridge.apiPost(route, {...data.query, revision: data.revision, changes: updates, images});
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
