const MAX_SIDE = 16384;
const MAX_PIXELS = 40_000_000;
const MAX_ITEMS = 32;
const collator = new Intl.Collator("zh-CN", {numeric: true, sensitivity: "base"});

export function collageLayout(items, {mode, size, gap, rows, cols}) {
  if (!items.length) return null;
  if (mode !== "grid") {
    const horizontal = mode === "h";
    let cursor = 0;
    const cells = items.map(item => {
      const length = Math.max(1, Math.round(size * (horizontal ? item.w / item.h : item.h / item.w)));
      const cell = horizontal ? {x: cursor, y: 0, w: length, h: size}
        : {x: 0, y: cursor, w: size, h: length};
      cursor += length + gap;
      return {...cell, item};
    });
    return {width: horizontal ? cursor - gap : size, height: horizontal ? size : cursor - gap, cells};
  }

  // The standalone collage uses the median source ratio for equal grid cells.
  const ratios = items.map(item => item.w / item.h).sort((a, b) => a - b);
  const cellWidth = Math.max(1, Math.round(size * ratios[Math.floor((ratios.length - 1) / 2)]));
  const cells = items.slice(0, rows * cols).map((item, index) => {
    const factor = Math.min(cellWidth / item.w, size / item.h);
    const w = Math.max(1, Math.round(item.w * factor));
    const h = Math.max(1, Math.round(item.h * factor));
    return {
      item, w, h,
      x: index % cols * (cellWidth + gap) + Math.round((cellWidth - w) / 2),
      y: Math.floor(index / cols) * (size + gap) + Math.round((size - h) / 2),
    };
  });
  return {width: cols * (cellWidth + gap) - gap, height: rows * (size + gap) - gap, cells};
}

function canvasDimensions({width, height}, maxWidth, maxHeight, maxPixels = Infinity) {
  const scale = Math.min(1, maxWidth / width, maxHeight / height, Math.sqrt(maxPixels / (width * height)));
  return [Math.max(1, Math.floor(width * scale)), Math.max(1, Math.floor(height * scale))];
}

function draw(canvas, layout, width, height, background) {
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext("2d");
  if (!context) throw new Error("浏览器无法创建拼图画布。");
  context.setTransform(width / layout.width, 0, 0, height / layout.height, 0, 0);
  if (background) {
    context.fillStyle = background;
    context.fillRect(0, 0, layout.width, layout.height);
  }
  context.imageSmoothingQuality = "high";
  for (const {item, x, y, w, h} of layout.cells) context.drawImage(item.bitmap, x, y, w, h);
}

async function loadImage(file, origin) {
  const url = URL.createObjectURL(file);
  try {
    const bitmap = new Image();
    bitmap.src = url;
    await bitmap.decode();
    return {bitmap, url, name: file.name, time: file.lastModified, w: bitmap.naturalWidth, h: bitmap.naturalHeight, origin};
  } catch (error) {
    URL.revokeObjectURL(url);
    throw error;
  }
}

async function filesFromDrop(transfer) {
  const entries = [...transfer.items].map(item => item.webkitGetAsEntry?.()).filter(Boolean);
  if (!entries.some(entry => entry.isDirectory)) return [...transfer.files];
  const files = [];
  async function collect(entry) {
    if (files.length >= MAX_ITEMS) return;
    if (entry.isFile) {
      const file = await new Promise((resolve, reject) => entry.file(resolve, reject));
      if (file.type.startsWith("image/")) files.push(file);
    } else if (entry.isDirectory) {
      const reader = entry.createReader();
      while (files.length < MAX_ITEMS) {
        const batch = await new Promise((resolve, reject) => reader.readEntries(resolve, reject));
        if (!batch.length) break;
        for (const child of batch) await collect(child);
      }
    }
  }
  for (const entry of entries) await collect(entry);
  return files;
}

export function mountCollage({host, bridge, encodeReference, pickGallery, magnify, viewResult}) {
  const get = key => host.querySelector("[data-collage=" + key + "]");
  const fileInput = get("file");
  const strip = get("strip");
  const canvas = get("canvas");
  const stage = get("stage");
  const save = get("save");
  const download = get("download");
  const status = get("status");
  const view = get("view");
  const items = [];
  let result;
  let busy = false;
  let dragIndex = -1;

  function number(key, fallback) {
    const input = get(key);
    return Math.max(Number(input.min), Math.min(Number(input.max), Math.round(input.valueAsNumber || fallback)));
  }

  function settings() {
    return {
      mode: get("layout").value, size: number("size", 1080), gap: number("gap", 0),
      rows: number("rows", 2), cols: number("cols", 2), format: get("format").value,
    };
  }

  function background(format) {
    return format === "png" && get("transparent").checked ? null : get("background").value;
  }

  function render() {
    const options = settings();
    const layout = collageLayout(items, options);
    const grid = options.mode === "grid";
    const truncated = grid && items.length > options.rows * options.cols;
    get("grid").hidden = !grid;
    get("quality-field").hidden = options.format !== "jpeg";
    get("transparent").disabled = options.format === "jpeg";
    get("cross-size").textContent = options.mode === "v" ? "统一宽度" : "统一高度";
    get("grid-note").textContent = truncated
      ? "行列数不足，请增加格数以放入所有图片。" : "";
    save.disabled = download.disabled = busy || !layout || truncated;
    canvas.hidden = !layout;
    get("empty").hidden = Boolean(layout);
    get("count").textContent = items.length ? "已选 " + items.length + " 张" : "";
    get("open-picker").disabled = get("open-files").disabled = busy;
    for (const key of ["sort-name", "sort-time", "clear"]) get(key).disabled = busy || !items.length;
    if (!layout) {
      get("dimensions").textContent = "";
      return;
    }
    const [w, h] = canvasDimensions(layout, MAX_SIDE, MAX_SIDE, MAX_PIXELS);
    get("dimensions").textContent = w + " × " + h + (w < layout.width || h < layout.height ? " · 等比缩小" : "");
    draw(canvas, layout, ...canvasDimensions(layout, Math.max(stage.clientWidth - 24, 240), 400),
         background(options.format));
  }

  function updateItems() {
    const rows = items.map((item, index) => {
      const tile = document.createElement("li");
      tile.draggable = true;
      const zoom = button(item.name, () => magnify(item.url, item.origin));
      zoom.title = item.name;
      const image = document.createElement("img");
      image.src = item.url;
      image.alt = "";
      zoom.prepend(image);
      const actions = document.createElement("div");
      actions.className = "row-actions";
      const previous = button("←", () => move(index, index - 1), "向前移动 " + item.name);
      const next = button("→", () => move(index, index + 1), "向后移动 " + item.name);
      previous.disabled = index === 0;
      next.disabled = index === items.length - 1;
      actions.append(previous, next, button("×", () => {
        items.splice(index, 1);
        URL.revokeObjectURL(item.url);
        updateItems();
      }, "移除 " + item.name));
      tile.ondragstart = event => {
        dragIndex = index;
        event.dataTransfer.effectAllowed = "move";
        event.dataTransfer.setData("text/plain", item.name);
      };
      tile.ondragend = () => { dragIndex = -1; };
      tile.ondragover = event => { if (dragIndex >= 0) event.preventDefault(); };
      tile.ondrop = event => {
        if (dragIndex < 0) return;
        event.preventDefault();
        const from = dragIndex;
        dragIndex = -1;
        move(from, index);
      };
      tile.append(zoom, actions);
      return tile;
    });
    strip.replaceChildren(...rows);
    render();
  }

  function button(label, click, ariaLabel = label) {
    const element = document.createElement("button");
    element.type = "button";
    element.textContent = label;
    element.setAttribute("aria-label", ariaLabel);
    element.onclick = click;
    return element;
  }

  function move(from, to) {
    if (from === to || to < 0 || to >= items.length) return;
    items.splice(to, 0, items.splice(from, 1)[0]);
    updateItems();
    strip.children[to].querySelector("button").focus({preventScroll: true});
  }

  async function add(sources, resolveFile) {
    if (busy) return;
    if (!sources.length) { status.textContent = "没有找到可用的图片。"; return; }
    if (items.length === MAX_ITEMS) { status.textContent = "最多可选 32 张图片。"; return; }
    busy = true;
    status.textContent = "正在导入图片…";
    const before = items.length;
    const available = sources.slice(0, MAX_ITEMS - before);
    let failed = 0;
    render();
    for (const source of available) {
      try {
        const {file, origin} = await resolveFile(source);
        items.push(await loadImage(file, origin));
        if (origin?.rating === "NSFW") get("rating").value = "NSFW";
      } catch {
        failed++;
      }
    }
    if (!before && items.length) {
      const vertical = get("layout").value === "v";
      get("size").value = Math.max(40, Math.min(4096, Math.max(...items.map(item => vertical ? item.w : item.h))));
    }
    busy = false;
    const skipped = sources.length - available.length;
    status.textContent = [
      "已导入 " + (items.length - before) + " 张",
      failed ? failed + " 张读取失败" : "",
      skipped ? skipped + " 张超过数量上限" : "",
    ].filter(Boolean).join(" · ");
    updateItems();
  }

  function addLocal(files) {
    const sources = [...files].filter(file => file.type.startsWith("image/") || /\.(png|jpe?g|webp|bmp|gif|avif)$/i.test(file.name));
    sources.sort((a, b) => collator.compare(a.name, b.name));
    return add(sources, file => ({file, origin: {name: file.name, size: file.size, format: file.type}}));
  }

  function addGallery(selections) {
    return add(selections, async ({entry, state}) => {
      const {src} = await bridge.apiGet("studio/images/file", {id: entry.id, state, original: "1"});
      const match = /^data:(image\/(?:png|jpeg|webp|gif));base64,([A-Za-z0-9+/=\r\n]+)$/.exec(src);
      if (!match) throw new Error("图集原图格式无效。");
      const bytes = Uint8Array.from(atob(match[2]), value => value.charCodeAt(0));
      return {
        file: new File([bytes], entry.name || entry.id, {
          type: match[1], lastModified: (entry.created ?? entry.file_modified ?? Date.now() / 1000) * 1000,
        }),
        origin: {...entry, state},
      };
    });
  }

  async function exportImage(store) {
    const options = settings();
    const layout = collageLayout(items, options);
    if (!layout || busy || layout.cells.length !== items.length) return;
    const rating = get("rating").value;
    const mime = "image/" + options.format;
    const quality = number("quality", 92) / 100;
    const output = document.createElement("canvas");
    busy = true;
    status.textContent = store ? "正在保存拼图…" : "正在导出拼图…";
    render();
    try {
      const [w, h] = canvasDimensions(layout, MAX_SIDE, MAX_SIDE, MAX_PIXELS);
      draw(output, layout, w, h, background(options.format));
      const blob = await new Promise(resolve => output.toBlob(resolve, mime, quality));
      if (!blob) throw new Error("画布导出失败，请缩小拼图尺寸后重试。");
      if (store) {
        result = await bridge.apiPost("studio/images/character-sheet", {data: await encodeReference(blob), rating});
        view.hidden = false;
        status.textContent = "已保存到人物四视图 · " + result.image.name;
      } else {
        const link = document.createElement("a");
        link.href = URL.createObjectURL(blob);
        link.download = "character_sheet." + (options.format === "jpeg" ? "jpg" : "png");
        host.append(link);
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(link.href), 1000);
        status.textContent = "已导出 " + w + " × " + h;
      }
    } catch (error) {
      status.textContent = error.message;
    } finally {
      output.width = output.height = 0;
      busy = false;
      render();
    }
  }

  get("open-files").onclick = () => fileInput.click();
  fileInput.onchange = () => {
    void addLocal(fileInput.files);
    fileInput.value = "";
  };
  get("open-picker").onclick = () => pickGallery(addGallery);
  get("sort-name").onclick = () => { items.sort((a, b) => collator.compare(a.name, b.name)); updateItems(); };
  get("sort-time").onclick = () => { items.sort((a, b) => a.time - b.time || collator.compare(a.name, b.name)); updateItems(); };
  get("clear").onclick = () => {
    items.splice(0).forEach(item => URL.revokeObjectURL(item.url));
    status.textContent = "";
    updateItems();
  };
  stage.ondragover = event => { if (event.dataTransfer.types.includes("Files")) event.preventDefault(); };
  stage.ondrop = async event => {
    event.preventDefault();
    if (busy) return;
    try { await addLocal(await filesFromDrop(event.dataTransfer)); }
    catch { status.textContent = "读取拖入的文件失败。"; }
  };
  host.addEventListener("input", render);
  new ResizeObserver(() => { if (!host.hidden) render(); }).observe(stage);
  save.onclick = () => exportImage(true);
  download.onclick = () => exportImage(false);
  view.onclick = () => viewResult(result.image, result.state);
  render();
}
