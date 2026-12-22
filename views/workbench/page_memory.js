const pages = new Map();
let ttl = 30 * 60 * 1000, pagesLoaded = false;
const validPage = page => Number.isSafeInteger(page) && page >= 1 && page <= 1000000;
const localPageKey = key => "short:" + key;
const selections = new Map();
const pending = new Map();
let bridge, reportError, writing = false, selectionsLoaded = false;
const selectionPrefix = "comfy-gallery-selection:";

export async function initializePageMemory(api, onError = () => {}) {
  bridge = api; reportError = onError;
  try {
    const {pages: saved, selections: savedSelections, remaining, ttl: seconds} = await bridge.apiGet("studio/gallery-pages");
    if (Number.isSafeInteger(seconds) && seconds > 0) ttl = seconds * 1000;
    pages.clear();
    pagesLoaded = true;
    const now = Date.now();
    for (const [key, page] of Object.entries(saved)) {
      const duration = remaining ? remaining[key] * 1000 : ttl;
      if (validPage(page) && duration > 0 && duration <= ttl) pages.set(key, {page, expires: now + duration});
    }
    if (savedSelections) {
      for (const [key, selection] of Object.entries(savedSelections)) selections.set(key, selection);
      selectionsLoaded = true;
    }
  } catch { reportError("图集记忆读取失败，本次先使用浏览器记忆。"); }
}

async function flush() {
  if (!bridge || writing) return;
  writing = true;
  const failed = new Map();
  try {
    while (pending.size) {
      const [key, data] = pending.entries().next().value;
      pending.delete(key);
      const {expires, ...payload} = data;
      if (expires && expires <= Date.now()) continue;
      try {
        await bridge.apiPost("studio/gallery-pages", {key, ...payload});
        failed.delete(key);
      } catch {
        failed.set(key, data);
      }
    }
    for (const [key, data] of failed) pending.set(key, data);
    if (failed.size) reportError("部分浏览记忆保存失败，下次切换或翻页时会重试。");
  } finally { writing = false; }
}

export function pageKey(view, query = {}) {
  return `comfy-gallery-page:${JSON.stringify([view, Object.entries(query).sort(([a], [b]) => a.localeCompare(b))])}`;
}

export function readPage(key) {
  let entry = pages.get(key);
  if (!entry && !pagesLoaded) {
    try { entry = JSON.parse(localStorage.getItem(localPageKey(key))); } catch { /* Optional offline cache. */ }
  }
  const left = entry?.expires - Date.now();
  if (validPage(entry?.page) && left > 0 && left <= ttl) return entry.page;
  pages.delete(key);
  return 1;
}

export function savePage(key, page) {
  if (!validPage(page)) return;
  const now = Date.now(), previous = pages.get(key);
  if (previous?.page === page && previous.expires - now > ttl - Math.min(60000, ttl / 2) && !pending.has(key)) return;
  const entry = {page, expires: now + ttl};
  pages.set(key, entry);
  if (!pagesLoaded) {
    try { localStorage.setItem(localPageKey(key), JSON.stringify(entry)); } catch { /* Memory only. */ }
  }
  if (bridge) { pending.set(key, {page, expires: entry.expires}); flush(); }
}

export function readGallerySelection(scope) {
  const key = selectionPrefix + scope;
  let value = selections.get(key);
  if (value === undefined && !selectionsLoaded) {
    try { value = localStorage.getItem(key); } catch { /* Browser storage may be disabled. */ }
  }
  return value;
}

export function restoreGallerySelection(scope, select, fallback) {
  const value = readGallerySelection(scope);
  const available = [...select.options].some(option => option.value === value &&
    !option.disabled && !option.closest("optgroup")?.disabled);
  select.value = available ? value : fallback;
}

export function saveGallerySelection(scope, selection) {
  const key = selectionPrefix + scope;
  if (selections.get(key) === selection && !pending.has(key)) return;
  selections.set(key, selection);
  try { localStorage.setItem(key, selection); } catch { /* Keep session and account memory. */ }
  if (bridge) { pending.set(key, {selection}); flush(); }
}
