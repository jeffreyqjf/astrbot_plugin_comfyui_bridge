export function createTaskMemory(bridge, report = () => {}) {
  const values = new Map(), pending = new Map();
  const drafts = new Map();
  let scope, database;
  let timer, writing = false;
  function openDrafts() {
    database ??= new Promise((resolve, reject) => {
      const request = indexedDB.open("astrbot-comfyui-task-drafts", 1);
      request.onupgradeneeded = () => request.result.createObjectStore("drafts");
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
    return database;
  }
  async function flush() {
    if (writing) return;
    writing = true;
    let current;
    try {
      while (pending.size) {
        current = pending.entries().next().value;
        pending.delete(current[0]);
        await bridge.apiPost("studio/task-memory", {key: current[0], value: current[1]});
        current = null;
      }
    } catch {
      if (current && !pending.has(current[0])) pending.set(...current);
      report("任务记忆保存失败，下次调整时会重试。");
    } finally { writing = false; }
  }
  return {
    async initialize() {
      try {
        const {memory, scope: accountScope} = await bridge.apiGet("studio/task-memory");
        scope = accountScope;
        for (const [key, value] of Object.entries(memory)) if (value && typeof value === "object" && !Array.isArray(value)) values.set(key, value);
      } catch { report("任务记忆读取失败，本次使用当前页面设置。"); }
    },
    read(key) { return structuredClone(values.get(key) ?? {}); },
    async readDraft(key) {
      if (drafts.has(key)) return drafts.get(key);
      if (!scope || !globalThis.indexedDB) return;
      try {
        const database = await openDrafts();
        return await new Promise((resolve, reject) => {
          const request = database.transaction("drafts").objectStore("drafts").get([scope, key]);
          request.onsuccess = () => resolve(drafts.has(key) ? drafts.get(key) : request.result);
          request.onerror = () => reject(request.error);
        });
      } catch { report("无法读取此浏览器中的图片草稿。"); }
    },
    saveDraft(key, value) {
      drafts.set(key, value);
      if (!scope || !globalThis.indexedDB) return;
      openDrafts().then(database => {
        if (drafts.get(key) !== value) return;
        const transaction = database.transaction("drafts", "readwrite");
        transaction.objectStore("drafts").put(value, [scope, key]);
        transaction.onabort = () => report("图片草稿无法保存到此浏览器。");
      }).catch(() => report("图片草稿无法保存到此浏览器。"));
    },
    save(key, value) {
      if (JSON.stringify(values.get(key)) === JSON.stringify(value)) return;
      values.set(key, structuredClone(value)); pending.set(key, structuredClone(value));
      clearTimeout(timer); timer = setTimeout(flush, 300);
    },
    flush,
  };
}
