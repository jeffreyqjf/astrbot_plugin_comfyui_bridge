'use strict';

const $ = (sel, root = document) => root.querySelector(sel);

const el = {
  fileInput: $('#fileInput'),
  pickBtn: $('#pickBtn'),
  emptyPickBtn: $('#emptyPickBtn'),
  sortNameBtn: $('#sortNameBtn'),
  sortTimeBtn: $('#sortTimeBtn'),
  clearBtn: $('#clearBtn'),
  modeGroup: $('#modeGroup'),
  gridField: $('#gridField'),
  rowsInput: $('#rowsInput'),
  colsInput: $('#colsInput'),
  gridHint: $('#gridHint'),
  sizeInput: $('#sizeInput'),
  sizeLabel: $('#sizeLabel'),
  gapRange: $('#gapRange'),
  gapOut: $('#gapOut'),
  bgColor: $('#bgColor'),
  bgHex: $('#bgHex'),
  transparentChk: $('#transparentChk'),
  formatGroup: $('#formatGroup'),
  qualityField: $('#qualityField'),
  qualityRange: $('#qualityRange'),
  qualityOut: $('#qualityOut'),
  exportBtn: $('#exportBtn'),
  outputDims: $('#outputDims'),
  sizeReadout: $('#sizeReadout'),
  previewCanvas: $('#previewCanvas'),
  previewChip: $('#previewChip'),
  dropZone: $('#dropZone'),
  dropOverlay: $('#dropOverlay'),
  emptyState: $('#emptyState'),
  filmstrip: $('#filmstrip'),
  stripCount: $('#stripCount'),
  toast: $('#toast'),
  themeToggle: $('#themeToggle'),
};

const state = {
  items: [],
  mode: 'h',
  rows: 3,
  cols: 4,
  size: 1080,
  gap: 0,
  bg: '#ffffff',
  transparent: false,
  format: 'png',
  quality: 0.92,
};

let seq = 0;
let exporting = false;
let renderQueued = false;
let dragThumbId = null;
let dragDepth = 0;
let toastTimer = 0;

const collator = new Intl.Collator('zh-Hans-CN', { numeric: true, sensitivity: 'base' });
const clamp = (v, min, max) => Math.min(max, Math.max(min, v));
const esc = (s) =>
  String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

/* ---------- 明暗主题 ---------- */

const THEME_KEY = 'pintu-theme';
const themeMeta = document.querySelector('meta[name="theme-color"]');

function readTheme() {
  try {
    return localStorage.getItem(THEME_KEY);
  } catch (err) {
    return null;
  }
}

function applyTheme(next) {
  const dark = next === 'dark';
  document.documentElement.dataset.theme = dark ? 'dark' : 'light';
  el.themeToggle.setAttribute('aria-label', dark ? '切换到浅色模式' : '切换到深色模式');
  el.themeToggle.setAttribute('aria-pressed', String(dark));
  el.themeToggle.title = dark ? '开灯（浅色）' : '关灯（深色）';
  if (themeMeta) themeMeta.content = dark ? '#141512' : '#f6f4ee';
}

let theme = readTheme() === 'dark' ? 'dark' : 'light';
applyTheme(theme);

el.themeToggle.addEventListener('click', () => {
  theme = theme === 'dark' ? 'light' : 'dark';
  try {
    localStorage.setItem(THEME_KEY, theme);
  } catch (err) {
    /* 隐私模式下忽略 */
  }
  applyTheme(theme);
});

/* ---------- 基础反馈 ---------- */

function toast(message) {
  el.toast.textContent = message;
  el.toast.classList.add('is-visible');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.toast.classList.remove('is-visible'), 2400);
}

/* ---------- 读取图片 ---------- */

const isImageFile = (file) =>
  !!file && (file.type ? file.type.startsWith('image/') : /\.(png|jpe?g|webp|bmp|gif|avif)$/i.test(file.name));

function loadBitmap(file) {
  if (window.createImageBitmap) {
    return createImageBitmap(file, { imageOrientation: 'from-image' }).catch(() => loadImageElement(file));
  }
  return loadImageElement(file);
}

function loadImageElement(file) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => {
      URL.revokeObjectURL(url);
      reject(new Error('decode failed'));
    };
    img.src = url;
  });
}

async function filesFromDataTransfer(dt) {
  const items = dt.items ? Array.from(dt.items) : [];
  const entries = items
    .map((i) => (typeof i.webkitGetAsEntry === 'function' ? i.webkitGetAsEntry() : null))
    .filter(Boolean);
  if (!entries.length || !entries.some((e) => e.isDirectory)) return Array.from(dt.files || []);

  const out = [];
  for (const entry of entries) await walkEntry(entry, out);
  return out;
}

async function walkEntry(entry, out) {
  if (entry.isFile) {
    const file = await new Promise((res, rej) => entry.file(res, rej));
    out.push(file);
    return;
  }
  if (!entry.isDirectory) return;
  const reader = entry.createReader();
  let batch;
  do {
    batch = await new Promise((res, rej) => reader.readEntries(res, rej));
    for (const child of batch) await walkEntry(child, out);
  } while (batch.length);
}

async function addFiles(fileList) {
  const files = Array.from(fileList || []).filter(isImageFile);
  if (!files.length) {
    toast('没有找到可用的图片文件');
    return;
  }

  const wasEmpty = state.items.length === 0;
  document.body.classList.add('is-busy');

  const loaded = [];
  const failed = [];
  for (const file of files) {
    try {
      const bitmap = await loadBitmap(file);
      const w = bitmap.width || bitmap.naturalWidth;
      const h = bitmap.height || bitmap.naturalHeight;
      if (!w || !h) throw new Error('empty image');
      loaded.push({
        id: ++seq,
        name: file.name,
        bitmap,
        w,
        h,
        lastModified: file.lastModified || Date.now(),
        url: URL.createObjectURL(file),
      });
    } catch (err) {
      failed.push(file.name);
    }
  }

  loaded.sort((a, b) => collator.compare(a.name, b.name));
  if (loaded.length) {
    state.items = state.items.concat(loaded);
    if (wasEmpty) applyDefaultSize();
  }

  document.body.classList.remove('is-busy');
  renderFilmstrip();
  scheduleRender();

  if (failed.length) toast(`${failed.length} 张图片读取失败，已跳过`);
  else if (loaded.length) toast(`已导入 ${loaded.length} 张图片`);
}

function applyDefaultSize() {
  if (!state.items.length) return;
  const cross = state.items.map((it) => (state.mode === 'v' ? it.w : it.h));
  const value = clamp(Math.max(...cross), 40, 4096);
  state.size = value;
  el.sizeInput.value = String(value);
}

/* ---------- 布局计算 ---------- */

function buildLayout(scale) {
  if (!state.items.length) return null;
  return state.mode === 'grid' ? buildGridLayout(scale) : buildStripLayout(scale);
}

function buildStripLayout(scale) {
  const target = state.size * scale;
  const cross = Math.max(1, Math.round(target));
  const gapPx = Math.round(state.gap * scale);
  const cells = [];
  let cursor = 0;

  for (const item of state.items) {
    const ratio = state.mode === 'h' ? item.w / item.h : item.h / item.w;
    const start = Math.round(cursor);
    const len = Math.max(1, Math.round(target * ratio));
    cells.push(
      state.mode === 'h'
        ? { item, x: start, y: 0, w: len, h: cross }
        : { item, x: 0, y: start, w: cross, h: len }
    );
    cursor = start + len + gapPx;
  }

  const total = Math.max(1, Math.round(cursor - gapPx));
  return {
    width: state.mode === 'h' ? total : cross,
    height: state.mode === 'h' ? cross : total,
    cells,
  };
}

/* 宫格：单元格等比，取所有图片宽高比的中位数 */
function cellRatio() {
  const ratios = state.items.map((it) => it.w / it.h).sort((a, b) => a - b);
  return ratios[Math.floor((ratios.length - 1) / 2)] || 1;
}

function fitInside(item, boxX, boxY, boxW, boxH) {
  const s = Math.min(boxW / item.w, boxH / item.h);
  const w = Math.max(1, Math.round(item.w * s));
  const h = Math.max(1, Math.round(item.h * s));
  return { x: boxX + Math.round((boxW - w) / 2), y: boxY + Math.round((boxH - h) / 2), w, h };
}

function buildGridLayout(scale) {
  const cellH = Math.max(1, Math.round(state.size * scale));
  const cellW = Math.max(1, Math.round(cellH * cellRatio()));
  const gapPx = Math.max(0, Math.round(state.gap * scale));
  const cols = Math.max(1, state.cols);
  const rows = Math.max(1, state.rows);
  const cells = [];
  const limit = Math.min(state.items.length, rows * cols);

  for (let i = 0; i < limit; i += 1) {
    const item = state.items[i];
    const boxX = (i % cols) * (cellW + gapPx);
    const boxY = Math.floor(i / cols) * (cellH + gapPx);
    cells.push({ item, ...fitInside(item, boxX, boxY, cellW, cellH) });
  }

  return {
    width: Math.max(1, cols * cellW + (cols - 1) * gapPx),
    height: Math.max(1, rows * cellH + (rows - 1) * gapPx),
    cells,
  };
}

/* ---------- 预览 ---------- */

function scheduleRender() {
  if (renderQueued) return;
  renderQueued = true;
  requestAnimationFrame(() => {
    renderQueued = false;
    renderPreview();
  });
}

function renderPreview() {
  const canvas = el.previewCanvas;
  updateGridHint();
  const layout = buildLayout(1);

  if (!layout) {
    canvas.hidden = true;
    el.emptyState.hidden = false;
    el.previewChip.textContent = '—';
    updateMeta(null, 1);
    return;
  }

  el.emptyState.hidden = true;
  canvas.hidden = false;

  const availW = Math.max(60, el.dropZone.clientWidth - 56);
  const availH = Math.max(60, el.dropZone.clientHeight - 56);
  const fit = Math.min(availW / layout.width, availH / layout.height, 1);
  const preview = fit >= 0.999 ? layout : buildLayout(fit);

  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  canvas.width = Math.max(1, Math.round(preview.width * dpr));
  canvas.height = Math.max(1, Math.round(preview.height * dpr));
  canvas.style.width = `${preview.width}px`;
  canvas.style.height = `${preview.height}px`;

  const ctx = canvas.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, preview.width, preview.height);

  if (!state.transparent) {
    ctx.fillStyle = state.bg;
    ctx.fillRect(0, 0, preview.width, preview.height);
  }

  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = 'high';
  for (const cell of preview.cells) {
    ctx.drawImage(cell.item.bitmap, cell.x, cell.y, cell.w, cell.h);
  }

  el.previewChip.textContent = `${Math.round(fit * 100)}%`;
  updateMeta(layout, fit);
}

function updateGridHint() {
  if (state.mode !== 'grid') return;
  const cap = state.rows * state.cols;
  const count = state.items.length;
  const base = `${state.rows} 行 × ${state.cols} 列 · 共 ${cap} 格`;
  el.gridHint.classList.toggle('is-warn', count > cap);
  if (!count) el.gridHint.textContent = base;
  else if (count > cap) el.gridHint.textContent = `${base}，仅显示前 ${cap} 张，还有 ${count - cap} 张未放入`;
  else el.gridHint.textContent = `${base}，已用 ${count} 格`;
}

function updateMeta(layout, fit) {
  const count = state.items.length;
  el.stripCount.textContent = `共 ${count} 张`;

  if (!layout) {
    el.sizeReadout.textContent = '未导入图片';
    el.outputDims.textContent = '—';
    el.exportBtn.disabled = true;
    return;
  }

  const dims = `${layout.width.toLocaleString('zh-CN')} × ${layout.height.toLocaleString('zh-CN')} px`;
  el.sizeReadout.textContent = `${count} 张 · ${dims}`;
  el.outputDims.textContent = `${layout.width} × ${layout.height}`;
  el.exportBtn.disabled = exporting;
  if (fit < 0.999) el.previewChip.title = `当前按 ${Math.round(fit * 100)}% 缩放预览，导出为原始尺寸`;
  else el.previewChip.removeAttribute('title');
}

/* ---------- 缩略图 ---------- */

function renderFilmstrip() {
  if (!state.items.length) {
    el.filmstrip.innerHTML = '<p class="strip-empty">暂无图片，导入后会在这里按顺序排列</p>';
    return;
  }

  el.filmstrip.innerHTML = state.items
    .map((item, index) => {
      const safeName = esc(item.name);
      return `
        <div class="thumb" draggable="true" data-id="${item.id}">
          <div class="thumb-media"><img src="${item.url}" alt="" draggable="false" /></div>
          <span class="thumb-index">${index + 1}</span>
          <button class="thumb-remove" type="button" title="移除这张" aria-label="移除 ${safeName}">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round">
              <path d="M5 5l14 14M19 5L5 19"/>
            </svg>
          </button>
          <span class="thumb-name" title="${safeName} · ${item.w}×${item.h}">${safeName}</span>
        </div>`;
    })
    .join('');
}

function removeItem(id) {
  const index = state.items.findIndex((it) => String(it.id) === String(id));
  if (index === -1) return;
  const [removed] = state.items.splice(index, 1);
  URL.revokeObjectURL(removed.url);
  renderFilmstrip();
  scheduleRender();
}

function clearAll() {
  if (!state.items.length) return;
  state.items.forEach((it) => URL.revokeObjectURL(it.url));
  state.items = [];
  renderFilmstrip();
  scheduleRender();
}

/* ---------- 导出 ---------- */

function exportFileName() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, '0');
  const stamp = `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}-${p(d.getHours())}${p(d.getMinutes())}`;
  return `拼接-${state.items.length}张-${stamp}.${state.format === 'jpeg' ? 'jpg' : 'png'}`;
}

async function doExport() {
  if (!state.items.length || exporting) return;

  exporting = true;
  el.exportBtn.disabled = true;
  el.exportBtn.textContent = '生成中…';
  const restoreLabel = () => {
    el.exportBtn.innerHTML = `
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
        <path d="M12 4v11m0 0 4-4m-4 4-4-4"/>
        <path d="M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2"/>
      </svg>
      下载成图`;
  };

  await new Promise((r) => requestAnimationFrame(() => r()));

  let canvas;
  try {
    let layout = buildLayout(1);
    const LIMIT = 16384;
    const MAX_AREA = 180e6;
    let factor = 1;
    if (layout.width > LIMIT) factor = Math.min(factor, LIMIT / layout.width);
    if (layout.height > LIMIT) factor = Math.min(factor, LIMIT / layout.height);
    if (layout.width * layout.height * factor * factor > MAX_AREA) {
      factor = Math.min(factor, Math.sqrt(MAX_AREA / (layout.width * layout.height)));
    }
    if (factor < 0.999) {
      layout = buildLayout(factor);
      toast('图片过大，已按比例缩小导出');
    }

    canvas = document.createElement('canvas');
    canvas.width = layout.width;
    canvas.height = layout.height;
    const ctx = canvas.getContext('2d');

    const mime = state.format === 'jpeg' ? 'image/jpeg' : 'image/png';
    const useBg = !(state.transparent && mime === 'image/png');
    if (useBg) {
      ctx.fillStyle = state.bg;
      ctx.fillRect(0, 0, layout.width, layout.height);
    }

    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = 'high';
    for (const cell of layout.cells) {
      ctx.drawImage(cell.item.bitmap, cell.x, cell.y, cell.w, cell.h);
    }

    const blob = await new Promise((resolve, reject) => {
      canvas.toBlob((b) => (b ? resolve(b) : reject(new Error('画布导出失败'))), mime, state.quality);
    });

    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = exportFileName();
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 5000);

    toast(`已导出 ${layout.width} × ${layout.height} · ${(blob.size / 1048576).toFixed(2)} MB`);
  } catch (err) {
    console.error(err);
    toast(`导出失败：${err.message || '未知错误'}`);
  } finally {
    if (canvas) {
      canvas.width = 0;
      canvas.height = 0;
    }
    exporting = false;
    restoreLabel();
    el.exportBtn.disabled = !state.items.length;
  }
}

/* ---------- 事件绑定 ---------- */

el.pickBtn.addEventListener('click', () => el.fileInput.click());
el.emptyPickBtn.addEventListener('click', () => el.fileInput.click());
el.fileInput.addEventListener('change', async () => {
  const files = el.fileInput.files;
  await addFiles(files);
  el.fileInput.value = '';
});

el.sortNameBtn.addEventListener('click', () => {
  if (state.items.length < 2) return;
  state.items.sort((a, b) => collator.compare(a.name, b.name));
  renderFilmstrip();
  scheduleRender();
});

el.sortTimeBtn.addEventListener('click', () => {
  if (state.items.length < 2) return;
  state.items.sort((a, b) => a.lastModified - b.lastModified || collator.compare(a.name, b.name));
  renderFilmstrip();
  scheduleRender();
});

el.clearBtn.addEventListener('click', clearAll);

el.filmstrip.addEventListener('click', (e) => {
  const btn = e.target.closest('.thumb-remove');
  if (!btn) return;
  removeItem(btn.closest('.thumb').dataset.id);
});

/* 拖动排序 */
el.filmstrip.addEventListener('dragstart', (e) => {
  const thumb = e.target.closest('.thumb');
  if (!thumb) return;
  dragThumbId = thumb.dataset.id;
  thumb.classList.add('is-dragging');
  e.dataTransfer.effectAllowed = 'move';
  try {
    e.dataTransfer.setData('text/plain', dragThumbId);
  } catch (err) {
    /* ignore */
  }
});

el.filmstrip.addEventListener('dragover', (e) => {
  if (!dragThumbId) return;
  e.preventDefault();
  const dragging = el.filmstrip.querySelector('.thumb.is-dragging');
  if (!dragging) return;
  const after = getDragAfterElement(e.clientX);
  if (!after) {
    if (dragging.nextElementSibling) el.filmstrip.appendChild(dragging);
  } else if (after !== dragging) {
    el.filmstrip.insertBefore(dragging, after);
  }
});

el.filmstrip.addEventListener('drop', (e) => {
  if (dragThumbId) e.preventDefault();
});

el.filmstrip.addEventListener('dragend', () => {
  if (!dragThumbId) return;
  dragThumbId = null;
  const order = Array.from(el.filmstrip.querySelectorAll('.thumb')).map((node) => node.dataset.id);
  state.items.sort((a, b) => order.indexOf(String(a.id)) - order.indexOf(String(b.id)));
  renderFilmstrip();
  scheduleRender();
});

function getDragAfterElement(x) {
  const nodes = Array.from(el.filmstrip.querySelectorAll('.thumb:not(.is-dragging)'));
  let closest = { offset: -Infinity, node: null };
  for (const node of nodes) {
    const box = node.getBoundingClientRect();
    const offset = x - (box.left + box.width / 2);
    if (offset < 0 && offset > closest.offset) closest = { offset, node };
  }
  return closest.node;
}

/* 布局 */
el.modeGroup.addEventListener('click', (e) => {
  const btn = e.target.closest('.seg');
  if (!btn) return;
  state.mode = btn.dataset.mode;
  el.modeGroup.querySelectorAll('.seg').forEach((b) => b.classList.toggle('is-active', b === btn));
  el.gridField.hidden = state.mode !== 'grid';
  el.sizeLabel.textContent = state.mode === 'v' ? '统一宽度' : state.mode === 'grid' ? '单元格高度' : '统一高度';
  scheduleRender();
});

/* 宫格行列 */
function setGridDim(key, value) {
  const next = clamp(Math.round(value) || 1, 1, 30);
  state[key] = next;
  (key === 'rows' ? el.rowsInput : el.colsInput).value = String(next);
  scheduleRender();
}

el.rowsInput.addEventListener('input', () => {
  const value = parseInt(el.rowsInput.value, 10);
  if (!Number.isFinite(value)) return;
  state.rows = clamp(value, 1, 30);
  scheduleRender();
});
el.rowsInput.addEventListener('blur', () => {
  el.rowsInput.value = String(state.rows);
});
el.colsInput.addEventListener('input', () => {
  const value = parseInt(el.colsInput.value, 10);
  if (!Number.isFinite(value)) return;
  state.cols = clamp(value, 1, 30);
  scheduleRender();
});
el.colsInput.addEventListener('blur', () => {
  el.colsInput.value = String(state.cols);
});

/* 统一尺寸 */
el.sizeInput.addEventListener('input', () => {
  const value = parseInt(el.sizeInput.value, 10);
  if (!Number.isFinite(value)) return;
  state.size = clamp(value, 40, 8192);
  scheduleRender();
});
el.sizeInput.addEventListener('blur', () => {
  el.sizeInput.value = String(state.size);
});
document.querySelectorAll('.step').forEach((btn) => {
  btn.addEventListener('click', () => {
    if (btn.dataset.grid) {
      setGridDim(btn.dataset.grid, state[btn.dataset.grid] + Number(btn.dataset.delta));
      return;
    }
    state.size = clamp(state.size + Number(btn.dataset.step), 40, 8192);
    el.sizeInput.value = String(state.size);
    scheduleRender();
  });
});

/* 间距 */
el.gapRange.addEventListener('input', () => {
  state.gap = Number(el.gapRange.value);
  el.gapOut.textContent = `${state.gap} px`;
  scheduleRender();
});

/* 背景 */
el.bgColor.addEventListener('input', () => {
  state.bg = el.bgColor.value;
  el.bgHex.value = state.bg.toUpperCase();
  scheduleRender();
});
el.bgHex.addEventListener('change', () => {
  const raw = el.bgHex.value.trim().replace(/^#/, '');
  const value = /^[0-9a-f]{6}$/i.test(raw) ? `#${raw.toLowerCase()}` : null;
  if (value) {
    state.bg = value;
    el.bgColor.value = value;
    el.bgHex.value = value.toUpperCase();
    scheduleRender();
  } else {
    el.bgHex.value = state.bg.toUpperCase();
    toast('颜色格式应为 #RRGGBB');
  }
});
el.transparentChk.addEventListener('change', () => {
  state.transparent = el.transparentChk.checked;
  el.bgColor.disabled = state.transparent;
  el.bgHex.disabled = state.transparent;
  scheduleRender();
});

/* 格式 */
el.formatGroup.addEventListener('click', (e) => {
  const btn = e.target.closest('.seg');
  if (!btn) return;
  state.format = btn.dataset.format;
  el.formatGroup.querySelectorAll('.seg').forEach((b) => b.classList.toggle('is-active', b === btn));
  el.qualityField.hidden = state.format !== 'jpeg';
});
el.qualityRange.addEventListener('input', () => {
  state.quality = Number(el.qualityRange.value) / 100;
  el.qualityOut.textContent = `${el.qualityRange.value}%`;
});

el.exportBtn.addEventListener('click', doExport);

/* ---------- 全局拖拽导入 ---------- */

const isFileDrag = (e) => Array.from(e.dataTransfer?.types || []).includes('Files');

document.addEventListener('dragenter', (e) => {
  if (!isFileDrag(e)) return;
  e.preventDefault();
  dragDepth += 1;
  el.dropOverlay.classList.add('is-active');
});
document.addEventListener('dragover', (e) => {
  if (!isFileDrag(e)) return;
  e.preventDefault();
  e.dataTransfer.dropEffect = 'copy';
});
document.addEventListener('dragleave', (e) => {
  if (!isFileDrag(e)) return;
  dragDepth = Math.max(0, dragDepth - 1);
  if (dragDepth === 0) el.dropOverlay.classList.remove('is-active');
});
document.addEventListener('drop', async (e) => {
  if (!isFileDrag(e)) return;
  e.preventDefault();
  dragDepth = 0;
  el.dropOverlay.classList.remove('is-active');
  const files = await filesFromDataTransfer(e.dataTransfer);
  await addFiles(files);
});

/* ---------- 窗口变化 ---------- */

if (window.ResizeObserver) {
  new ResizeObserver(() => scheduleRender()).observe(el.dropZone);
} else {
  window.addEventListener('resize', scheduleRender);
}

/* ---------- 启动 ---------- */
renderFilmstrip();
scheduleRender();
