function encodeDraftBlob(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve({
      $taskDraftBlob: reader.result.split(",", 2)[1],
      type: blob.type, name: blob.name, lastModified: blob.lastModified,
    });
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(blob);
  });
}

function decodeDraft(_key, value) {
  if (typeof value?.$taskDraftBlob !== "string") return value;
  const bytes = Uint8Array.from(atob(value.$taskDraftBlob), character => character.charCodeAt(0));
  return typeof value.name === "string"
    ? new File([bytes], value.name, { type: value.type, lastModified: value.lastModified })
    : new Blob([bytes], { type: value.type });
}

export function createTaskMemory(bridge, report = () => {}, { hostedDrafts = false } = {}) {
  const values = new Map(), pending = new Map();
  const drafts = new Map(), postedDrafts = new Map(), draftWrites = new Map();
  const encodedBlobs = new WeakMap();
  let scope, database, lastDraftError, lastMemoryError;
  let timer, writing = false;
  function openDrafts() {
    database ??= new Promise((resolve, reject) => {
      const request = indexedDB.open("astrbot-comfyui-task-drafts", 1);
      request.onupgradeneeded = () => request.result.createObjectStore("drafts");
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
    return database.catch(error => { database = undefined; throw error; });
  }
  function draftError(action, error) {
    const message = `图片草稿${action}失败。${error?.message ?? ""}`;
    if (lastDraftError !== message) report(message);
    lastDraftError = message;
  }
  async function encodeDraft(value) {
    if (value instanceof Blob) {
      if (!encodedBlobs.has(value)) encodedBlobs.set(value, encodeDraftBlob(value).catch(error => {
        encodedBlobs.delete(value);
        throw error;
      }));
      return encodedBlobs.get(value);
    }
    if (Array.isArray(value)) return Promise.all(value.map(encodeDraft));
    if (value && typeof value === "object") {
      return Object.fromEntries(await Promise.all(Object.entries(value).map(async ([key, item]) =>
        [key, await encodeDraft(item)])));
    }
    return value;
  }
  function saveHostedDraft(key, value) {
    const write = (draftWrites.get(key) ?? Promise.resolve()).then(async () => {
      if (drafts.get(key) !== value) return;
      const draft = await encodeDraft(value);
      const snapshot = JSON.stringify(draft);
      if (drafts.get(key) !== value || postedDrafts.get(key) === snapshot) return;
      await bridge.apiPost("studio/task-draft", { key, draft });
      postedDrafts.set(key, snapshot);
      lastDraftError = undefined;
    }).catch(error => draftError("保存", error)).finally(() => {
      if (draftWrites.get(key) === write) draftWrites.delete(key);
    });
    draftWrites.set(key, write);
    return write;
  }
  async function flush() {
    if (writing || !pending.size) return;
    clearTimeout(timer);
    writing = true;
    const failed = new Map();
    try {
      while (pending.size) {
        const [key, value] = pending.entries().next().value;
        pending.delete(key);
        try {
          await bridge.apiPost("studio/task-memory", {key, value});
          failed.delete(key);
        } catch (error) {
          failed.set(key, {value, error});
        }
      }
      for (const [key, {value}] of failed) pending.set(key, value);
      const failure = failed.values().next().value;
      const message = failure && `任务记忆保存失败。${failure.error?.message || "调整设置后会重试。"}`;
      if (message && message !== lastMemoryError) report(message);
      lastMemoryError = message;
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
      if (!scope) return;
      try {
        if (hostedDrafts) {
          const { draft } = await bridge.apiGet("studio/task-draft", { key });
          if (drafts.has(key)) return drafts.get(key);
          if (draft == null) return;
          const snapshot = JSON.stringify(draft);
          const value = JSON.parse(snapshot, decodeDraft);
          postedDrafts.set(key, snapshot);
          return value;
        }
        const database = await openDrafts();
        return await new Promise((resolve, reject) => {
          const request = database.transaction("drafts").objectStore("drafts").get([scope, key]);
          request.onsuccess = () => resolve(drafts.has(key) ? drafts.get(key) : request.result);
          request.onerror = () => reject(request.error);
        });
      } catch (error) { draftError("读取", error); }
    },
    saveDraft(key, value) {
      drafts.set(key, value);
      if (!scope) return;
      if (hostedDrafts) return saveHostedDraft(key, value);
      return openDrafts().then(database => {
        if (drafts.get(key) !== value) return;
        return new Promise((resolve, reject) => {
          const transaction = database.transaction("drafts", "readwrite");
          transaction.oncomplete = () => { lastDraftError = undefined; resolve(); };
          transaction.onabort = () => reject(transaction.error);
          transaction.objectStore("drafts").put(value, [scope, key]);
        });
      }).catch(error => draftError("保存到此浏览器", error));
    },
    save(key, value) {
      if (JSON.stringify(values.get(key)) === JSON.stringify(value)) return;
      values.set(key, structuredClone(value)); pending.set(key, structuredClone(value));
      clearTimeout(timer); timer = setTimeout(flush, 300);
    },
    flush,
  };
}
