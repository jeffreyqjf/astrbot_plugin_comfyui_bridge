import { app, configureH3Transport, prepareH3Files } from "./h3_media_transport.js";

const workflowName = "MiniMax_H3_Seed_Hunter_V3_AstrBot";
const imageSuffixes = { "image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp", "image/gif": ".gif" };

export async function readH3GalleryFile(bridge, {entry, kind, state, label}) {
  const controls = kind === "controls";
  const {src} = await bridge.apiGet(
    controls ? "studio/control-assets/preview" : "studio/images/file",
    {id: controls ? entry.asset_id ?? entry.id : entry.id, ...(controls ? {} : {state}), original: "1"},
  );
  const match = /^data:(image\/(?:png|jpeg|webp|gif));base64,([A-Za-z0-9+/=\r\n]+)$/.exec(src);
  if (!match) throw new Error("图集返回的图片格式无效。");
  const [, type, encoded] = match;
  const name = (entry.name || label || "图集图片").replace(/\.(png|jpe?g|webp|gif)$/i, "")
    .replace(/[<>:"/\\|?*\x00-\x1f]/g, "_").slice(0, 100) + imageSuffixes[type];
  const bytes = Uint8Array.from(atob(encoded), character => character.charCodeAt(0));
  return new File([bytes], name, {type});
}

export function mountH3Media({ bridge, host, status, pickGallery, onChange = () => {} }) {
  configureH3Transport(bridge);
  const area = host.querySelector("[data-h3-panel]");
  const state = { items: [], panel: null, active: false, loading: null };
  let pasteFiles;
  let loadError = "";
  let uploads = 0;
  const node = {
    id: 416, type: "MiniMaxH3MediaLoader", size: [900, 600], properties: {},
    widgets: [{
      name: "media_state",
      get value() { return JSON.stringify(state.items); },
      set value(value) {
        state.items = JSON.parse(value);
        onChange(state.items);
      },
    }],
    graph: app.graph,
    setDirtyCanvas() {},
  };
  app.graph._nodes = [node];

  async function load() {
    host.querySelector("[data-h3-reload]").disabled = true;
    status("正在加载 H3 参考素材…");
    try {
      const [result, { LoaderPanel, pastedFiles }] = await Promise.all([
        bridge.apiGet("studio/h3/media"), import("./h3_media_vendor.js"),
      ]);
      if (!result.available) throw new Error("当前模式没有启用 Fantastic H3 Media Loader。");
      await prepareH3Files(result.items);
      if (!state.active) return;
      pasteFiles = pastedFiles;
      for (const player of state.panel?.players || []) player.stop();
      state.items = result.items;
      onChange(state.items);
      if (state.panel) {
        clearTimeout(state.panel._dimsCommit);
        clearTimeout(state.panel._matchTimer);
        state.panel.items = state.panel.read();
        state.panel.presetName = "";
        state.panel.render();
      } else {
        state.panel = node._mmlPanel = new LoaderPanel(node);
        const add = state.panel.add.bind(state.panel);
        state.panel.add = async (files) => {
          uploads++;
          try { await add(files); }
          finally { uploads--; }
        };
      }
      area.replaceChildren(state.panel.root);
      area.querySelectorAll("button").forEach((button) => { button.type = "button"; });
      loadError = "";
      status("");
    } catch (error) {
      loadError = error.message;
      status(loadError, true);
    } finally {
      host.querySelector("[data-h3-reload]").disabled = false;
    }
  }

  host.querySelector("[data-h3-reload]").addEventListener("click", () => {
    if (state.loading || state.panel?.busy || uploads) return;
    state.loading = load().finally(() => { state.loading = null; });
  });
  const galleryButton = host.querySelector("[data-h3-gallery]");
  galleryButton.addEventListener("click", () => {
    if (!state.panel || state.loading || uploads) return;
    pickGallery(async (selection) => {
      uploads++;
      galleryButton.disabled = true;
      status("正在导入图集原图…");
      try {
        const file = await readH3GalleryFile(bridge, selection);
        if (state.active) await state.panel.add([file]);
        status("");
      } catch (error) {
        status(error.message, true);
      } finally {
        uploads--;
        galleryButton.disabled = false;
      }
    });
  });
  host.addEventListener("paste", (event) => {
    if (!state.active || !state.panel) return;
    const files = pasteFiles(event);
    if (!files.length) return;
    event.preventDefault();
    state.panel.add(files);
  });

  return {
    draft: () => state.active && state.panel ? structuredClone(state.items) : undefined,
    async restoreDraft(items) {
      if (!state.active || !Array.isArray(items)) return;
      await state.loading;
      if (!state.active || !state.panel) return;
      state.items = structuredClone(items);
      await prepareH3Files(state.items);
      if (!state.active) return;
      state.panel.items = state.panel.read();
      state.panel.render();
      onChange(state.items);
    },
    async show(name) {
      state.active = name === workflowName;
      host.hidden = !state.active;
      if (!state.active) {
        for (const player of state.panel?.players || []) player.stop();
        onChange([]);
        return;
      }
      if (!state.panel && !state.loading) state.loading = load().finally(() => { state.loading = null; });
      await state.loading;
      if (state.active && state.panel) {
        onChange(state.items);
        try { await prepareH3Files(state.items); }
        catch (error) { status(error.message, true); }
      }
    },
    async payload() {
      if (!state.active) return {};
      await state.loading;
      if (loadError) throw new Error(loadError);
      if (!state.panel || state.panel.busy || uploads) throw new Error("请等待 H3 素材上传完成。");
      return { h3_media: structuredClone(state.items) };
    },
  };
}
