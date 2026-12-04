import { pageKey, readPage, savePage } from "./page_memory.js";

export function mountVideos({ get, bridge, showPanel, message, notify, canOpen }) {
  const panel = get("videos");
  const list = get("videos-list");
  const scopes = get("videos-scope").querySelectorAll("[data-video-scope]");
  const empty = get("videos-empty");
  const pageLabel = get("videos-page");
  const refreshButton = get("videos-refresh");
  const previous = get("videos-prev");
  const next = get("videos-next");
  const dialog = get("video-dialog");
  const player = get("video-player");
  const animation = get("video-animation");
  const status = get("video-play-status");
  const deleteDialog = get("video-delete-dialog");
  const deleteButton = get("video-delete-confirm");
  const deleteCancel = get("video-delete-cancel");
  const deleteStatus = get("video-delete-status");
  const date = new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "short" });
  const sourceLabels = {
    comfyui: "videos/",
    h3_first: "videos/h3_dual/pass_1/",
    h3_second: "videos/h3_dual/pass_2/",
    cache: "回传缓存",
    cache_legacy: "回传缓存",
  };
  const memoryKeys = { generated: pageKey("videos"), project: pageKey("videos", { scope: "project" }) };
  let scope = "generated";
  let page = readPage(memoryKeys[scope]);
  let pages = 1;
  let loading = false;
  let playing = 0;
  let pendingDelete;

  function mediaStatus(text) {
    status.textContent = text;
    status.hidden = !text;
  }

  async function play(item, title, load) {
    const current = ++playing;
    get("video-title").textContent = title;
    mediaStatus("正在打开视频…");
    dialog.showModal();
    try {
      const { source, name, version } = item;
      const { src } = await (load ? load() : bridge.apiPost("studio/videos/play", { source, name, version }));
      if (current !== playing || !dialog.open) return;
      const media = item.name.toLowerCase().endsWith(".gif") ? animation : player;
      media.hidden = false;
      media.src = src;
    } catch (error) {
      if (current === playing && dialog.open) mediaStatus(error.message);
    }
  }

  player.addEventListener("loadedmetadata", () => mediaStatus(""));
  animation.addEventListener("load", () => mediaStatus(""));
  for (const media of [player, animation]) {
    media.addEventListener("error", () => {
      if (dialog.open && media.hasAttribute("src")) {
        mediaStatus("无法播放此文件。请确认浏览器支持该视频格式，或关闭后重新打开。");
      }
    });
  }
  get("video-close").addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => {
    playing++;
    player.pause();
    player.removeAttribute("src");
    player.load();
    animation.removeAttribute("src");
    player.hidden = animation.hidden = true;
  });

  function row(item, currentScope = scope, choose = null) {
    const article = document.createElement("article");
    article.className = "video-row";
    const details = document.createElement("div");
    const title = document.createElement("strong");
    const project = currentScope === "project";
    title.textContent = project ? `${item.shot} · ${item.stage || "单采"}` : item.name;
    const info = document.createElement("small");
    const source = project ? item.project : (item.source.startsWith("output/")
      ? item.source.slice("output/".length) + "/" : sourceLabels[item.source] || "旧版输出目录");
    info.textContent = `${source} · ${date.format(item.modified * 1000)} · ${(item.size / 1048576).toFixed(1)} MB`;
    details.append(title, info);
    const actions = document.createElement("div");
    actions.className = "row-actions";
    const open = document.createElement("button");
    open.type = "button";
    open.textContent = "播放";
    open.addEventListener("click", () => play(item, title.textContent));
    actions.append(open);
    if (choose) {
      const select = document.createElement("button");
      select.type = "button";
      select.className = "primary";
      select.textContent = "使用";
      select.setAttribute("aria-label", `使用 ${title.textContent}`);
      select.onclick = () => choose(item);
      actions.append(select);
    } else if (!project) {
      const remove = document.createElement("button");
      remove.type = "button";
      remove.textContent = "删除";
      remove.addEventListener("click", () => {
        pendingDelete = item;
        get("video-delete-name").textContent = `确定删除「${item.name}」？`;
        deleteStatus.textContent = "";
        deleteDialog.showModal();
      });
      actions.append(remove);
    }
    article.append(details, actions);
    return article;
  }

  async function refresh(target) {
    const memoryKey = memoryKeys[scope];
    target ??= readPage(memoryKey);
    if (loading) return;
    loading = refreshButton.disabled = previous.disabled = next.disabled = true;
    for (const button of scopes) button.disabled = true;
    list.inert = true;
    try {
      const data = await bridge.apiGet("studio/videos", { page: target, scope });
      page = data.page;
      savePage(memoryKey, page);
      pages = data.pages;
      list.replaceChildren(...data.videos.map(item => row(item)));
      empty.textContent = scope === "project" ? "暂无可查看的接续项目视频。" : "暂无普通视频。";
      empty.hidden = data.videos.length > 0;
      pageLabel.textContent = data.videos.length ? `第 ${page} / ${pages} 页` : "";
    } catch (error) {
      if (!panel.hidden) message(error.message, true);
    } finally {
      loading = refreshButton.disabled = false;
      for (const button of scopes) button.disabled = false;
      list.inert = false;
      previous.disabled = page <= 1;
      next.disabled = page >= pages;
    }
  }

  get("open-videos").addEventListener("click", (event) => {
    if (!canOpen()) return;
    showPanel("videos", event.currentTarget);
    message("");
    refresh();
  });
  for (const button of scopes) {
    button.addEventListener("click", () => {
      if (loading || scope === button.dataset.videoScope) return;
      scope = button.dataset.videoScope;
      for (const option of scopes) option.setAttribute("aria-pressed", String(option === button));
      list.replaceChildren();
      empty.hidden = true;
      pageLabel.textContent = "";
      page = pages = 1;
      message("");
      refresh();
    });
  }
  refreshButton.addEventListener("click", () => refresh());
  previous.addEventListener("click", () => refresh(page - 1));
  next.addEventListener("click", () => refresh(page + 1));
  deleteCancel.addEventListener("click", () => deleteDialog.close());
  deleteDialog.addEventListener("cancel", (event) => {
    if (deleteButton.disabled) event.preventDefault();
  });
  deleteButton.addEventListener("click", async () => {
    deleteButton.disabled = deleteCancel.disabled = true;
    deleteStatus.textContent = "正在删除…";
    try {
      await bridge.apiPost("studio/videos/delete", pendingDelete);
      deleteDialog.close();
      notify("视频已删除。");
      await refresh();
    } catch (error) {
      deleteStatus.textContent = error.message;
    } finally {
      deleteButton.disabled = deleteCancel.disabled = false;
    }
  });

  const picker = get("task-video-picker");
  const pickerScope = get("task-video-scope");
  const pickerList = get("task-video-list");
  const pickerStatus = get("task-video-status");
  const pickerPrevious = get("task-video-prev");
  const pickerNext = get("task-video-next");
  let pickerPage = 1, pickerRequest = 0, selectVideo;
  async function loadPicker(target = 1) {
    const ticket = ++pickerRequest, currentScope = pickerScope.value;
    pickerPrevious.disabled = pickerNext.disabled = true;
    pickerList.replaceChildren();
    pickerStatus.textContent = "正在读取视频库…";
    try {
      const result = await bridge.apiGet("studio/videos", { page: target, scope: currentScope });
      if (ticket !== pickerRequest || !picker.open) return;
      pickerPage = result.page;
      pickerStatus.textContent = result.videos.length ? `第 ${result.page} / ${result.pages} 页` : "当前视频库没有素材。";
      pickerPrevious.disabled = pickerPage <= 1;
      pickerNext.disabled = pickerPage >= result.pages;
      pickerList.replaceChildren(...result.videos.map(item => row(item, currentScope, selection => {
        picker.close();
        selectVideo(selection);
      })));
    } catch (error) {
      if (ticket === pickerRequest && picker.open) pickerStatus.textContent = error.message;
    }
  }
  pickerScope.onchange = () => loadPicker();
  pickerPrevious.onclick = () => loadPicker(pickerPage - 1);
  pickerNext.onclick = () => loadPicker(pickerPage + 1);
  picker.addEventListener("close", () => { if (!picker.open) pickerRequest++; });
  return { play, pick(title, select) {
    get("task-video-title").textContent = title;
    selectVideo = select;
    picker.showModal();
    loadPicker();
  }};
}
