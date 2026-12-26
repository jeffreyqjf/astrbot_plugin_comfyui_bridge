import {displayGeneration, editAnnotations, markManual} from "./image_annotations.js";
import {galleryLoader, prepareFirstTiles} from "./gallery_loading.js";
import { mountImageReorder, setImageReorderEnabled } from "./image_reorder.js";
import { pageKey, readPage, restoreGallerySelection, saveGallerySelection, savePage } from "./page_memory.js";

const controlBranches = { openpose: "OpenPose", any: "Any", lllite: "LLLite" };
const controlTypes = { openpose: "OpenPose", canny: "Canny", depth: "Depth" };
const controlStates = { unevaluated: "待评价", favourite: "收藏", pass: "Pass" };
const familyTitles = { animes: "Animes", real: "Real", control: "控制图" };
const imageDestination = (state, destination) => state?.startsWith("real/") ? `real/${destination}` : destination;
export const controlBranchTitle = (name) => controlBranches[name] ?? name;
export const controlTypeTitle = (name) => controlTypes[name] ?? name;
const controlAssetId = (asset) => asset.asset_id ?? asset.id;
export const controlAssetTitle = (asset) => asset.name || `${controlBranchTitle(asset.branch)} · ${controlTypeTitle(asset.type)}`;

export function splitGallerySource(value) {
  const [kind, ...state] = value.split("/");
  return [kind, state.join("/")];
}

export function setTaskImagePreview(image, source) {
  const previous = image.getAttribute("src");
  if (previous?.startsWith("blob:")) URL.revokeObjectURL(previous);
  if (source) image.src = typeof source === "string" ? source : URL.createObjectURL(source);
  else image.removeAttribute("src");
  image.hidden = !source;
}

export function mountSelectedImage(image, onRemove, onZoom) {
  const frame = document.createElement("div");
  frame.className = "selected-image";
  frame.hidden = true;
  const zoom = document.createElement("button");
  zoom.type = "button";
  zoom.className = "selected-image-zoom";
  let details;
  zoom.onclick = () => onZoom(image.src, {
    name: image.alt, width: image.naturalWidth, height: image.naturalHeight, ...details,
  });
  const remove = document.createElement("button");
  remove.type = "button";
  remove.className = "selected-image-remove";
  remove.textContent = "×";
  remove.title = "移除此图";
  remove.onclick = onRemove;
  image.replaceWith(frame);
  zoom.append(image);
  frame.append(zoom, remove);
  return {
    frame,
    show(source, label = "图片", selected = Boolean(source), removable = selected, metadata) {
      details = typeof source === "string" ? metadata : {size: source?.size, format: source?.type, ...metadata};
      setTaskImagePreview(image, source);
      image.alt = label;
      frame.hidden = !selected;
      zoom.disabled = !source;
      remove.hidden = !removable;
      zoom.setAttribute("aria-label", `放大查看 ${label}`);
      remove.setAttribute("aria-label", `移除 ${label}`);
    },
  };
}

export function mountImageReviews({
  loadPresetAccounts, workflows,
  get, bridge, showPanel, message, notify, canOpen, workflowTitle, openPreset, openQueue, copyTask, onReferenceChange, compare,
}) {
  const pending = get("image-review");
  const gallery = get("image-gallery");
  const dialog = get("image-original");
  const original = get("image-original-file");
  const originalMedia = original.parentElement;
  const originalStatus = get("image-original-status");
  const moveOriginal = get("image-original-move");
  const deleteOriginal = get("image-original-delete");
  const inheritOriginal = get("image-original-inherit");
  const inheritStatus = get("image-inherit-status");
  const inherited = get("image-detail-inherited");
  const replayOriginal = get("image-original-replay");
  const weakCopy = get("image-original-weak-copy");
  const copyOriginal = get("image-original-copy-task");
  const replayDialog = get("image-replay-dialog");
  const replayForm = get("image-replay-form");
  const replayMode = get("image-replay-seed-mode");
  const replayStage = get("image-replay-stage");
  const replaySeed = get("image-replay-seed");
  const replayCancel = get("image-replay-cancel");
  const replayConfirm = get("image-replay-confirm");
  const replayStatus = get("image-replay-status");
  const resourceTabs = [...get("gallery-list").querySelectorAll("[data-video-resource]")];
  const resourceMove = get("video-resource-move");
  const resourceDestination = get("video-resource-destination");
  const resourceMoveConfirm = get("video-resource-move-confirm");
  const resourceMoveCancel = get("video-resource-move-cancel");
  const resourceMoveStatus = get("video-resource-move-status");
  const downloadOriginal = get("image-original-download");
  const favouriteOriginal = get("image-original-favourite");
  const passOriginal = get("image-original-pass");
  const originalNav = get("image-original-navigation");
  const originalPrev = get("image-original-prev");
  const originalNext = get("image-original-next");
  const originalPageToggle = get("image-original-page-toggle");
  const detailScroll = get("image-detail-scroll");
  const generationSection = get("image-detail-generation");
  const compactDetail = matchMedia("(max-width: 710px)");
  const originalControls = get("image-original-controls");
  const controlGallery = get("control-gallery");
  const controlPreview = get("control-preview");
  const controlPreviewAsset = get("control-preview-asset");
  const resourcePicker = get("task-resource-picker");
  const resourceList = get("task-resource-items");
  const resourcePreview = get("task-resource-preview");
  const resourceImage = get("task-resource-image");
  const resourceZoom = get("task-resource-zoom");
  const resourceExit = get("task-resource-exit");
  const resourceGallery = get("task-resource-gallery");
  const resourceChoose = get("task-resource-choose");
  const deleteDialog = get("image-delete-dialog");
  const deleteStatus = get("image-delete-status");
  const deleteConfirm = get("image-delete-confirm");
  const deleteCancel = get("image-delete-cancel");
  const referencePicker = get("queue-reference-picker");
  const referenceGrid = get("queue-reference-grid");
  const referenceFile = get("queue-reference-file");
  const referenceId = get("queue-reference-id");
  const referenceThumbnail = get("queue-reference-thumbnail");
  const editReference = get("queue-reference-edit");
  const removeMask = get("queue-reference-remove-mask");
  const referencePrev = get("queue-reference-prev");
  const referenceNext = get("queue-reference-next");
  const cards = new Map();
  const referenceOrigins = new WeakMap();
  const lightbox = document.createElement("dialog"); lightbox.className = "image-lightbox";
  lightbox.setAttribute("aria-label", "放大查看图片");
  const lightboxMedia = document.createElement("div");
  const lightboxImage = document.createElement("img"); lightboxImage.alt = "放大查看图片";
  const lightboxActions = document.createElement("div"); lightboxActions.className = "image-lightbox-actions";
  const zoomDetails = document.createElement("button");
  zoomDetails.type = "button"; zoomDetails.textContent = "详情";
  const lightboxClose = document.createElement("button");
  lightboxClose.type = "button"; lightboxClose.textContent = "关闭 ×";
  lightboxClose.onclick = () => lightbox.close();
  lightboxActions.append(zoomDetails, lightboxClose);
  lightboxMedia.append(lightboxImage);
  lightbox.append(lightboxActions, lightboxMedia);
  document.body.append(lightbox);

  const detailPopup = document.createElement("dialog"); detailPopup.className = "image-details-popup";
  detailPopup.setAttribute("aria-label", "图片详情");
  const detailHeader = document.createElement("div"); detailHeader.className = "panel-heading";
  const detailTitle = document.createElement("h2"); detailTitle.textContent = "图片详情";
  const detailClose = document.createElement("button");
  detailClose.type = "button"; detailClose.className = "image-dialog-close"; detailClose.textContent = "×";
  detailClose.setAttribute("aria-label", "关闭详情");
  detailClose.onclick = () => detailPopup.close();
  detailHeader.append(detailTitle, detailClose);
  const popupStatus = document.createElement("p"); popupStatus.setAttribute("role", "status");
  const detailBody = document.createElement("div");
  detailPopup.append(detailHeader, popupStatus, detailBody);
  document.body.append(detailPopup);

  let zoomedItem;
  let detailRequest = 0;
  detailPopup.addEventListener("close", () => { if (!detailPopup.open) detailRequest++; });
  zoomDetails.onclick = async () => {
    const version = ++detailRequest;
    const item = zoomedItem ?? {};
    const list = document.createElement("dl");
    list.className = "image-generation-info";
    detailBody.replaceChildren(list);
    popupStatus.textContent = "";
    detailPopup.showModal();

    function fill(detail) {
      const width = detail.width || lightboxImage.naturalWidth;
      const height = detail.height || lightboxImage.naturalHeight;
      list.replaceChildren();
      appendFields(list, [
        ["文件名", detail.name || detail.label], ["分级", detail.rating],
        ["分辨率", width && height ? width + " × " + height : ""], ["格式", detail.format],
        ["文件大小", Number.isFinite(detail.size) ? (detail.size / 1048576).toFixed(2) + " MB" : ""],
        ...(detail.asset_id ? [
          ["控制分支", controlBranchTitle(detail.branch)], ["控制类型", controlTypeTitle(detail.type)],
          ["预处理器", detail.preprocessor], ["来源", detail.source_label],
        ] : generationFields(detail)),
      ]);
    }
    fill(item);
    if (!item.id || item.asset_id) return;
    popupStatus.textContent = "正在读取生成参数…";
    try {
      const detail = await bridge.apiGet("studio/images/details", {id: item.id, ...(item.state ? {state: item.state} : {})});
      if (!detailPopup.open || version !== detailRequest) return;
      popupStatus.textContent = "";
      fill(detail);
      appendPrompts(detailBody, detail.prompts);
      const features = optionalFeatures(detail.generation?.task_features);
      if (features) detailBody.append(features);
    } catch (error) {
      if (detailPopup.open && version === detailRequest) popupStatus.textContent = error.message;
    }
  };
  lightbox.addEventListener("click", event => { if (event.target === lightbox) lightbox.close(); });
  lightbox.addEventListener("close", () => {
    if (lightbox.open) return;
    zoomedItem = null;
    lightboxImage.removeAttribute("src");
    protectPreview(lightboxMedia);
  });
  function magnify(src, item) {
    if (!src) return;
    zoomedItem = item;
    protectPreview(lightboxMedia, item);
    lightboxImage.src = src;
    if (!lightbox.open) lightbox.showModal();
  }
  original.style.cursor = "zoom-in";
  const batchPreview = document.createElement("div"); batchPreview.className = "reference-batch";
  referenceThumbnail.parentElement.after(batchPreview);
  const selectedReference = mountSelectedImage(referenceThumbnail, () => {
    referenceOrigin = null;
    referenceId.value = referenceFile.value = "";
    updateReference("");
    get("queue-reference-upload").focus();
    notify("参考图已清除。");
  }, magnify);
  const pendingList = imageList("review", pending, "image-review-pages");
  const galleryList = imageList("favourite", gallery, "image-gallery-pages");
  const controlList = {panel: controlGallery, state: "unevaluated", items: [], loading: false};
  const batchToolbar = get("image-batch");
  const batchToggle = get("image-batch-toggle");
  const batchPage = get("image-batch-page");
  const batch = {list: pendingList, state: pendingList.state, active: false, selected: new Map()};
  const batchLimit = 100;
  const originalPager = makePager("image-original-pages", (page) => browseOriginalPage(page, "first"), false);
  const controlPager = makePager("control-gallery-pages", loadControlGallery);
  const resourcePager = makePager("task-resource-pages", loadResources);
  const controlWrites = new Set();
  let controlGalleryVersion = 0;
  let controlPage = 1;
  let controlLastPage = 0;
  let resourceVersion = 0, resourcePreviewVersion = 0;
  let resourceRequest;
  let originalVersion = 0;
  let openedImage;
  const viewer = get("gallery-viewer");
  const viewerMedia = get("gallery-viewer-media");
  const viewerImage = get("gallery-viewer-image");
  const viewerStatus = get("gallery-viewer-status");
  const viewerPrev = get("gallery-viewer-prev"), viewerNext = get("gallery-viewer-next");
  const viewerRotate = get("gallery-viewer-rotate");
  const viewerPointers = new Map();
  let viewing, viewerVersion = 0, viewerScale = 1, viewerX = 0, viewerY = 0;

  function zoomViewer(scale) {
    viewerScale = Math.max(1, Math.min(5, scale));
    if (viewerScale === 1) viewerX = viewerY = 0;
    viewerImage.style.transform = `translate(${viewerX}px, ${viewerY}px) scale(${viewerScale})`;
    get("gallery-viewer-reset").textContent = viewerScale === 1 ? "适屏" : `${Math.round(viewerScale * 100)}%`;
  }

  function viewerArrows() {
    const { list, index, loading } = viewing;
    viewerPrev.disabled = loading || (list.page === 1 && index === 0);
    viewerNext.disabled = loading || (list.page >= list.last && index >= list.items.length - 1);
    get("gallery-viewer-position").textContent = `第 ${list.page} / ${list.last} 页 · ${index + 1} / ${list.items.length} 张`;
  }

  async function showViewerImage() {
    const { list, index } = viewing;
    const item = list.items[index];
    if (!item) { viewer.close(); return; }
    const version = ++viewerVersion;
    zoomViewer(1);
    viewerImage.hidden = true;
    viewerImage.removeAttribute("src");
    viewerImage.alt = item.asset_id ? controlAssetTitle(item) : imageLabel(item);
    protectPreview(viewerMedia, item);
    viewerStatus.textContent = "正在读取原图…";
    viewerArrows();
    try {
      const kind = item.asset_id ? "controls" : "images";
      const {src} = await readResourcePreview(item, kind, item.state || list.state, true);
      if (version !== viewerVersion || !viewer.open) return;
      viewerImage.src = src;
      viewerImage.hidden = false;
      viewerStatus.textContent = "";
    } catch (error) {
      if (version === viewerVersion && viewer.open) viewerStatus.textContent = error.message;
    }
  }

  async function stepViewer(direction) {
    if (!viewing || viewing.loading) return;
    const current = viewing;
    const {list} = current;
    const next = current.index + direction;
    if (list.items[next]) current.index = next;
    else {
      const page = list.page + direction;
      if (page < 1 || page > list.last) return;
      current.loading = true;
      viewerArrows();
      viewerStatus.textContent = "正在翻页…";
      const previousPage = list.page;
      if (list === controlList) await loadControlGallery(page);
      else await refreshList(list, page, {keepPreview: true});
      if (viewing !== current || !viewer.open) return;
      current.loading = false;
      if (list.page === previousPage) {
        viewerStatus.textContent = "无法读取这一页，请重试。";
        viewerArrows();
        return;
      }
      current.index = direction < 0 ? Math.max(0, list.items.length - 1) : 0;
    }
    showViewerImage();
  }

  function startViewer(list, item) {
    if (list.loading) { notify("图片正在加载，请稍后再试。"); return; }
    const index = item ? list.items.findIndex(row => row.id === item.id) : 0;
    if (!list.items[index]) {
      notify(item ? "图片已不在当前列表中。" : "当前没有可观赏的图片。");
      return;
    }
    viewing = {list, index, loading: false};
    viewer.showModal();
    showViewerImage();
  }

  function viewerButton(list, item) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "review-view-from";
    button.title = "从此处开始观赏";
    button.setAttribute("aria-label", button.title);
    button.onclick = event => {
      event.stopPropagation();
      startViewer(list, item);
    };
    return button;
  }

  for (const [button, list] of [["observe-image-review", pendingList], ["observe-image-gallery", galleryList],
                                ["observe-control-gallery", controlList]]) {
    get(button).onclick = () => startViewer(list);
  }
  const rotateViewer = () => {
    const rotated = viewer.classList.toggle("rotate-image");
    viewerRotate.textContent = rotated ? "竖屏" : "横屏";
    viewerRotate.setAttribute("aria-pressed", String(rotated));
    zoomViewer(1);
  };
  get("gallery-viewer-close").onclick = () => viewer.close();
  viewerRotate.onclick = rotateViewer;
  viewerPrev.onclick = () => stepViewer(-1);
  viewerNext.onclick = () => stepViewer(1);
  get("gallery-viewer-reset").onclick = () => zoomViewer(1);
  get("gallery-viewer-in").onclick = () => zoomViewer(viewerScale * 1.3);
  get("gallery-viewer-out").onclick = () => zoomViewer(viewerScale / 1.3);
  viewer.addEventListener("keydown", event => {
    if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
      event.preventDefault();
      stepViewer(event.key === "ArrowLeft" ? -1 : 1);
    }
  });
  viewer.addEventListener("close", () => {
    if (viewer.open) return;
    viewing = undefined;
    viewerVersion++;
    viewerPointers.clear();
    viewerImage.removeAttribute("src");
    protectPreview(viewerMedia);
    if (viewer.classList.contains("rotate-image")) rotateViewer();
  });
  viewerMedia.addEventListener("wheel", event => {
    event.preventDefault();
    zoomViewer(viewerScale * Math.exp(-event.deltaY / 500));
  }, {passive: false});
  viewerMedia.addEventListener("pointerdown", event => {
    if (event.target.closest("button") || event.button !== 0) return;
    viewerPointers.set(event.pointerId, [event.clientX, event.clientY]);
    viewerMedia.setPointerCapture(event.pointerId);
  });
  viewerMedia.addEventListener("pointermove", event => {
    const previous = viewerPointers.get(event.pointerId);
    if (!previous) return;
    const next = [event.clientX, event.clientY];
    viewerPointers.set(event.pointerId, next);
    const other = [...viewerPointers].find(([id]) => id !== event.pointerId)?.[1];
    if (other) {
      const distance = point => Math.hypot(point[0] - other[0], point[1] - other[1]);
      if (distance(previous)) zoomViewer(viewerScale * distance(next) / distance(previous));
    } else if (viewerScale > 1) {
      const dx = next[0] - previous[0], dy = next[1] - previous[1];
      const rotated = viewer.classList.contains("rotate-image");
      viewerX += rotated ? dy : dx;
      viewerY += rotated ? -dx : dy;
      zoomViewer(viewerScale);
    }
  });
  for (const event of ["pointerup", "pointercancel", "lostpointercapture"]) {
    viewerMedia.addEventListener(event, pointer => viewerPointers.delete(pointer.pointerId));
  }
  const traceButton = document.createElement("button"); traceButton.type = "button"; traceButton.textContent = "溯源";
  traceButton.className = "image-trace-button"; traceButton.title = "查看图片来源及后续修复链"; downloadOriginal.after(traceButton);
  const traceDialog = document.createElement("dialog"); traceDialog.className = "image-lineage-dialog";
  traceDialog.setAttribute("aria-label", "图片溯源");
  const traceHeader = document.createElement("div"); traceHeader.className = "panel-heading";
  const traceTitle = document.createElement("h2"); traceTitle.textContent = "图片溯源";
  const traceClose = document.createElement("button"); traceClose.type = "button"; traceClose.textContent = "关闭";
  traceClose.onclick = () => traceDialog.close(); traceHeader.append(traceTitle, traceClose);
  const traceContent = document.createElement("div"); traceContent.setAttribute("role", "status");
  traceDialog.append(traceHeader, traceContent); document.body.append(traceDialog);
  let traceVersion = 0;
  traceDialog.addEventListener("close", () => { traceVersion++; });
  traceButton.onclick = async () => {
    if (!openedImage) return;
    const version = ++traceVersion;
    traceContent.textContent = "正在读取真实来源与后续修复记录…"; traceDialog.showModal();
    try {
      const data = await bridge.apiGet("studio/images/lineage", {id: openedImage.item.id});
      if (!traceDialog.open || version !== traceVersion) return;
      traceContent.replaceChildren();
      const labels = new Map(data.nodes.map((node, index) => [node.id, `图 ${index + 1}`]));
      const edges = document.createElement("div"); edges.className = "image-lineage-edges";
      for (const edge of data.edges) {
        const text = document.createElement("p");
        text.textContent = `${labels.get(edge.source)} → ${labels.get(edge.target)}${edge.active ? "" : " · 历史关系（已解除）"}`;
        edges.append(text);
      }
      if (!data.edges.length) edges.textContent = "没有已记录的修复关联。";
      traceContent.append(edges);
      for (const node of data.nodes) {
        const details = document.createElement("details"); details.open = node.id === data.root;
        const title = document.createElement("summary");
        title.textContent = `${labels.get(node.id)}${node.id === data.root ? " · 当前图片" : ""} · ${node.image.generation?.workflow ? workflowTitle(node.image.generation.workflow) : node.image.name || "原图（信息未记录）"}`;
        const fields = document.createElement("dl"); fields.className = "image-generation-info";
        for (const [label, value] of generationFields(node.image)) {
          const name = document.createElement("dt"); name.textContent = label;
          const text = document.createElement("dd"); text.textContent = value; fields.append(name, text);
        }
        details.append(title, fields); traceContent.append(details);
      }
      if (data.truncated) {
        const note = document.createElement("p"); note.textContent = "记录较多，当前仅展示部分关联。"; traceContent.append(note);
      }
    } catch (error) { if (traceDialog.open && version === traceVersion) traceContent.textContent = error.message; }
  };
  let imageToDelete;
  let referencePage = 1;
  let referenceVersion = 0;
  let sourceVersion = 0;
  let referenceLabel = "";
  let referenceOrigin;
  let chooseFavourite;
  let mask = null;

  const {galleryThumbnail, decodeThumbnail, prefetch} = galleryLoader(bridge);
  document.addEventListener("wb-restored", () => {
    if (!galleryList.panel.hidden) void refreshList(galleryList, galleryList.page);
  });

  const previews = new IntersectionObserver((entries) => {
    for (const { target, isIntersecting } of entries) {
      const virtual = target.dataset.virtual === "1";
      if (!isIntersecting) {
        if (virtual) {
          target.removeAttribute("src");
          delete target.dataset.visible;
        }
        continue;
      }
      if (virtual) target.dataset.visible = "1";
      else previews.unobserve(target);
      const {image, state, controlAsset} = target.dataset;
      const request = () => controlAsset
        ? bridge.apiGet("studio/control-assets/preview", {id: image, ...(state ? {state} : {})})
        : galleryThumbnail(image, state);
      target.decoding = "async";
      request()
        .catch(async error => {
          await new Promise(resolve => setTimeout(resolve, 650));
          if (!target.isConnected || target.dataset.image !== image) throw error;
          return request();
        })
        .then(({ src }) => { if (target.dataset.image === image && (!virtual || target.dataset.visible)) target.src = src; })
        .catch(() => { target.alt += "（缩略图不可用）"; });
    }
  }, { rootMargin: "120px" });

  let showAllNsfw = false;
  const nsfwExceptions = new Map();
  const nsfwPreviews = new WeakMap();
  const nsfwGlobalToggles = document.querySelectorAll(".nsfw-global-toggle");

  function updateNsfwPreviews(id) {
    for (const frame of document.querySelectorAll("[data-nsfw-image]")) {
      if (id === undefined || frame.dataset.nsfwImage === id) nsfwPreviews.get(frame)();
    }
  }

  for (const button of nsfwGlobalToggles) {
    button.onclick = () => {
      showAllNsfw = !showAllNsfw;
      nsfwExceptions.clear();
      for (const toggle of nsfwGlobalToggles) toggle.textContent = showAllNsfw ? "模糊全部 NSFW" : "显示全部 NSFW";
      updateNsfwPreviews();
    };
  }

  function protectPreview(frame, item, action) {
    const id = item?.rating === "NSFW" ? item.id : undefined;
    if (frame.dataset.nsfwImage === id) {
      nsfwPreviews.get(frame)?.();
      return;
    }
    frame.querySelector(":scope > .nsfw-cover")?.remove();
    if (id === undefined) {
      delete frame.dataset.nsfwImage;
      frame.classList.remove("nsfw-preview", "is-blurred");
      nsfwPreviews.delete(frame);
      return;
    }
    frame.dataset.nsfwImage = id;
    frame.classList.add("nsfw-preview");
    const cover = document.createElement("div");
    cover.className = "nsfw-cover";
    const label = document.createElement("span");
    label.className = "nsfw-cover-label";
    label.textContent = "NSFW";
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "nsfw-toggle";
    toggle.onclick = () => {
      const reveal = frame.classList.contains("is-blurred");
      if (reveal === showAllNsfw) nsfwExceptions.delete(id);
      else nsfwExceptions.set(id, reveal);
      updateNsfwPreviews(id);
    };
    cover.append(label, toggle);
    frame.append(cover);
    const update = () => {
      const shown = nsfwExceptions.get(id) ?? showAllNsfw;
      frame.classList.toggle("is-blurred", !shown);
      label.hidden = shown;
      toggle.textContent = shown ? "模糊" : "显示";
      toggle.setAttribute("aria-label", shown ? "模糊此 NSFW 图片" : "显示此 NSFW 图片");
      if (action) action.inert = !shown;
    };
    nsfwPreviews.set(frame, update);
    update();
  }

  function protectThumbnail(action, item, image) {
    if (image) {
      const media = document.createElement("span");
      media.className = "resource-thumbnail";
      image.replaceWith(media);
      media.append(image);
    }
    if (item.rating !== "NSFW") return action;
    const frame = document.createElement("div");
    if (image) frame.className = "nsfw-resource-entry";
    frame.append(action);
    protectPreview(frame, item, action);
    return frame;
  }

  function loraLabel(name) {
    return name.split("/").at(-1).replace(/\.safetensors$/i, "");
  }

  function mountFilters(prefix, filterContext, reloadFiltered) {
    const getFilter = (id) => get(prefix + id);
    const panel = getFilter("image-filter-dialog");
    const trigger = getFilter("image-filter-open");
    const filterOptions = getFilter("image-filter-options");
    const filterSearch = getFilter("image-filter-search");
    const loraMatch = getFilter("image-lora-match");
    const filterLabels = { preset: "提示词预设", workflow: "工作流", config: "工作流配置预设", lora: "LoRA", model: "底模", tag: "标签" };
    const selectedFilters = Object.fromEntries(Object.keys(filterLabels).map(key => [key, new Set()]));
    selectedFilters.keyword = new Set();
    selectedFilters.annotated = new Set();
    const annotated = getFilter("image-manual-match");
    annotated.onchange = () => {
      selectedFilters.annotated = new Set(annotated.checked ? ["1"] : []);
      renderFilterCount();
      reloadFiltered();
    };
    const selectedLabels = new Map();
    let facets = {};
    let facetRequest = 0;
    const filterMissing = { preset: "未使用预设 / 无记录", workflow: "未记录工作流",
      config: "未使用工作流配置 / 无记录", lora: "未使用 LoRA / 无记录", model: "未标注模型", tag: "无标签" };

    function filterQuery() {
      const active = Object.entries(selectedFilters)
        .filter(([, values]) => values.size)
        .map(([key, values]) => [key, [...values]]);
      return {
        ...(active.length ? { filters: JSON.stringify(Object.fromEntries(active)) } : {}),
        ...(loraMatch.checked ? { lora_match: "all" } : {}),
      };
    }

    function filterLabel(key, row) {
      if (!row.id) return row.label;
      if (key === "workflow") return workflowTitle(row.label);
      return key === "lora" ? loraLabel(row.label) : row.label;
    }

    function renderFilterCount() {
      const count = Object.values(selectedFilters).reduce((sum, values) => sum + values.size, 0);
      const badge = getFilter("image-filter-count");
      badge.textContent = count;
      badge.hidden = count === 0;
      getFilter("image-filter-clear").disabled = count === 0 && !loraMatch.checked;
    }

    function renderFilters() {
      renderFilterCount();
      const query = filterSearch.value.trim().toLowerCase();
      const focused = document.activeElement?.dataset;
      const focusKey = focused?.filterKey;
      const focusValue = focused?.filterValue;
      const scroll = Array.from(filterOptions.querySelectorAll(".image-filter-values"), (group) => group.scrollTop);
      filterOptions.replaceChildren();
      const active = [...selectedFilters.keyword][0];
      for (const word of new Set([active, filterSearch.value.trim()])) {
        if (!word || word.length > 1024) continue;
        const button = document.createElement("button");
        button.type = "button";
        button.className = "image-keyword";
        button.textContent = word === active ? `包含「${word}」 ×` : `搜索包含「${word}」的图片`;
        button.onclick = () => {
          selectedFilters.keyword.clear();
          if (word !== active) selectedFilters.keyword.add(word);
          renderFilters();
          reloadFiltered();
        };
        filterOptions.append(button);
      }
      for (const [key, title] of Object.entries(filterLabels)) {
        const options = new Map((facets[key] ?? [{ id: "", label: filterMissing[key] }]).map((row) => [row.id, row]));
        const labels = new Map();
        for (const row of options.values()) {
          const label = filterLabel(key, row);
          labels.set(label, (labels.get(label) ?? 0) + 1);
        }
        for (const id of selectedFilters[key]) {
          if (!options.has(id)) options.set(id, { id, label: selectedLabels.get(id) ?? id });
        }
        const section = document.createElement("fieldset");
        const legend = document.createElement("legend");
        legend.textContent = title;
        const group = document.createElement("div");
        group.className = "image-filter-values";
        for (const row of options.values()) {
          const title = filterLabel(key, row);
          const label = key === "lora" && labels.get(title) > 1 ? row.label : title;
          const selected = selectedFilters[key].has(row.id);
          if (query && !selected && !label.toLowerCase().includes(query) && !row.label.toLowerCase().includes(query)) continue;
          const button = document.createElement("button");
          button.type = "button";
          button.textContent = label;
          if (key === "lora") button.title = row.label;
          button.dataset.filterKey = key;
          button.dataset.filterValue = row.id;
          button.setAttribute("aria-pressed", String(selected));
          button.addEventListener("click", () => {
            if (selectedFilters[key].has(row.id)) selectedFilters[key].delete(row.id);
            else {
              selectedFilters[key].add(row.id);
              selectedLabels.set(row.id, row.label);
            }
            button.setAttribute("aria-pressed", String(selectedFilters[key].has(row.id)));
            renderFilterCount();
            reloadFiltered();
          });
          group.append(button);
        }
        if (!group.children.length) group.textContent = "暂无匹配项";
        section.append(legend, group);
        filterOptions.append(section);
        group.scrollTop = scroll.shift() ?? 0;
        for (const button of group.children) {
          if (button.dataset.filterKey === focusKey && button.dataset.filterValue === focusValue) {
            button.focus({ preventScroll: true });
          }
        }
      }
    }

    async function loadFacets() {
      const query = filterContext();
      if (!panel.open || !query) return;
      const version = ++facetRequest;
      const status = getFilter("image-filter-status");
      if (!Object.keys(facets).length) {
        status.textContent = "正在读取筛选项…";
        status.hidden = false;
      }
      try {
        const data = await bridge.apiGet("studio/images", { ...query, facets: "1" });
        if (version !== facetRequest || !panel.open || !filterContext()) return;
        facets = data.facets;
        status.hidden = true;
        renderFilters();
      } catch (error) {
        if (version === facetRequest && panel.open) {
          status.textContent = error.message;
          status.hidden = false;
        }
      }
    }

    trigger.addEventListener("click", () => {
      panel.showModal();
      loadFacets();
    });
    getFilter("image-filter-close").onclick = () => panel.close();
    panel.addEventListener("close", () => { if (!panel.open) facetRequest++; });
    filterSearch.addEventListener("input", renderFilters);
    filterSearch.addEventListener("keydown", event => {
      if (event.key !== "Enter" || event.isComposing) return;
      event.preventDefault();
      const word = filterSearch.value.trim();
      if (word && !selectedFilters.keyword.has(word)) [...filterOptions.querySelectorAll(".image-keyword")].at(-1)?.click();
    });
    loraMatch.addEventListener("change", () => {
      renderFilterCount();
      reloadFiltered();
    });
    getFilter("image-filter-clear").addEventListener("click", () => {
      for (const values of Object.values(selectedFilters)) values.clear();
      selectedLabels.clear();
      filterSearch.value = "";
      loraMatch.checked = annotated.checked = false;
      renderFilters();
      reloadFiltered();
    });

    return {
      query: filterQuery,
      load: loadFacets,
      close() { if (panel.open) panel.close(); },
      report(text) {
        if (!panel.open) return;
        const status = getFilter("image-filter-status");
        status.textContent = text;
        status.hidden = !text;
      },
      resetOptions() {
        facetRequest++;
        facets = {};
        getFilter("image-filter-status").hidden = true;
        renderFilters();
        loadFacets();
      },
    };
  }

  const filters = get("image-filters");
  const pickerFilters = filters.cloneNode(true);
  pickerFilters.id = "picker-image-filters";
  for (const element of pickerFilters.querySelectorAll("[id]")) element.id = "picker-" + element.id;
  get("task-resource-filters").append(pickerFilters);
  document.body.append(filters.querySelector("dialog"), pickerFilters.querySelector("dialog"));

  const galleryFilters = mountFilters("", () => {
    if (!pending.hidden) return { state: "review", family: get("image-review-family").value };
    if (!gallery.hidden) return { state: galleryList.state, rating: get("image-gallery-rating").value };
  }, () => {
    if (!pending.hidden) refreshList(pendingList, undefined, {filtering: true});
    else if (!gallery.hidden) refreshList(galleryList, undefined, {filtering: true});
  });
  const { query: filterQuery, load: loadFacets } = galleryFilters;
  const resourceFilters = mountFilters("picker-", () => {
    if (!resourcePicker.open || resourceRequest?.source === "input") return;
    const [kind, state] = splitGallerySource(resourceGallery.value);
    if (kind === "images") return { state, rating: resourceRating(state), group_sources: "1" };
  }, () => loadResources());

  function resourceRating(state) {
    return state === "unevaluate" ? "" : get("task-resource-rating").value;
  }

  function placeFilters(slot) {
    get(slot).append(filters);
    galleryFilters.resetOptions();
  }

  function generationFields(item) {
    const info = displayGeneration(item);
    if (!info) return [["生成信息", "未记录"]];
    const loras = info.loras?.map(row => row.model === row.clip
      ? `${row.name} × ${row.model}` : `${row.name}（模型 ${row.model}，CLIP ${row.clip}）`);
    return [
      ["工作流", info.workflow ? workflowTitle(info.workflow) : "无记录", "workflow"],
      ["工作流配置", info.workflow_config || "—", "workflow_config"],
      ["提示词预设", info.preset?.name || "—", "preset"],
      ["LoRA", loras?.length ? loras.join(" · ") : "—", "loras"],
      ["底模", info.model, "model"], ["种子", info.seed, "seed"],
      ["标签", info.tags?.join(" · "), "tags"], ["备注", info.note, "note"],
    ].filter(([,value,key]) => value || Object.hasOwn(item.manual ?? {}, key))
      .map(([label,value,key]) => [label, value || "—", Object.hasOwn(item.manual ?? {}, key), key]);
  }

  function imageLabel(item) {
    return `${item.rating} · ${item.name || `图 ${item.index}`}`;
  }

  function renderReferenceStatus() {
    get("queue-reference-status").textContent = mask ? `${referenceLabel} · 已应用遮罩` : referenceLabel;
    removeMask.hidden = !mask;
  }

  function updateReference(label, preview, {silent = false, savedMask = null} = {}) {
    const version = ++sourceVersion;
    referenceLabel = label;
    mask = savedMask;
    editReference.textContent = "编辑遮罩";
    editReference.disabled = !label || referenceFile.files.length > 1;
    get("queue-count").disabled = referenceFile.files.length > 1;
    if (referenceFile.files.length > 1) get("queue-count").value = "1";
    renderReferenceStatus();
    const file = referenceFile.files[0];
    const single = referenceFile.files.length <= 1;
    const selected = single && Boolean(label);
    selectedReference.show(single ? preview || file : null, label, selected, selected, referenceOrigins.get(file));
    for (const image of batchPreview.querySelectorAll("img")) setTaskImagePreview(image, null);
    batchPreview.replaceChildren();
    if (referenceFile.files.length > 1) {
      for (const [index, file] of [...referenceFile.files].entries()) {
        const frame = document.createElement("article");
        const image = document.createElement("img");
        const selection = mountSelectedImage(image, () => {
          const next = new DataTransfer();
          [...referenceFile.files].filter((_, position) => position !== index).forEach(current => next.items.add(current));
          referenceFile.files = next.files;
          updateReference(referenceFilesLabel());
          get("queue-reference-upload").focus();
        }, magnify);
        selection.show(file, file.name, true, true, referenceOrigins.get(file));
        const caption = document.createElement("small"); caption.textContent = file.name;
        frame.append(selection.frame, caption); batchPreview.append(frame);
      }
    }
    if (!preview && referenceId.value) {
      bridge.apiGet("studio/images/file", { id: referenceId.value, state: "favourite" }).then(({ src }) => {
        if (version === sourceVersion) selectedReference.show(src, label, true, true, {id: referenceId.value, state: "favourite"});
      }).catch(() => {});
    }
    if (!silent) onReferenceChange?.();
    if (label && !silent) notify(label);
  }

  function referenceFilesLabel() {
    const {files} = referenceFile;
    if (files.length === 1) return files[0].name;
    return files.length ? `已选择 ${files.length} 张图片，每张一个任务` : "";
  }

  async function loadReferences(page) {
    const key = pageKey("legacy-reference", {rating: get("queue-reference-rating").value});
    page ??= readPage(key);
    const version = ++referenceVersion;
    const note = get("queue-reference-note");
    note.textContent = "正在读取收藏图集…";
    referencePrev.disabled = referenceNext.disabled = true;
    for (const image of referenceGrid.querySelectorAll("img")) previews.unobserve(image);
    referenceGrid.replaceChildren();
    try {
      const data = await bridge.apiGet("studio/images", {
        state: "favourite", rating: get("queue-reference-rating").value, page,
      });
      if (!referencePicker.open || version !== referenceVersion) return;
      const last = Math.max(1, Math.ceil(data.total / data.page_size));
      if (page > last) return loadReferences(last);
      for (const item of data.images) {
        const label = imageLabel(item);
        const button = document.createElement("button");
        button.type = "button";
        button.className = "review-preview";
        button.setAttribute("aria-label", `选择图片 · ${label}`);
        const image = document.createElement("img");
        image.alt = label;
        image.dataset.image = item.id;
        image.decoding = "async";
        button.append(image);
        button.addEventListener("click", () => {
          referencePicker.close();
          chooseFavourite(item, image.getAttribute("src"));
        });
        referenceGrid.append(protectThumbnail(button, item));
        previews.observe(image);
      }
      referencePage = page;
      savePage(key, page);
      note.textContent = data.images.length ? `第 ${page} 页 · 点击缩略图选择` : "这一页没有收藏图片。";
      referencePrev.disabled = page <= 1;
      referenceNext.disabled = !data.has_more;
    } catch (error) {
      if (referencePicker.open && version === referenceVersion) {
        note.textContent = error.message;
        referencePage = page;
        referencePrev.disabled = page <= 1;
      }
    }
  }

  function pickFavourite(title, onSelect) {
    chooseFavourite = onSelect;
    get("queue-reference-title").textContent = title;
    referencePicker.showModal();
    loadReferences();
  }

  get("queue-reference-open").addEventListener("click", () => {
    pickResource("gallery", async (selection) => {
      const version = ++sourceVersion;
      const buttons = [get("queue-add"), get("remote-command-send"), get("queue-reference-open")];
      const disabled = buttons.map(button => button.disabled);
      buttons.forEach(button => { button.disabled = true; });
      try {
        const files = new DataTransfer();
        for (const {entry, kind, state, label} of Array.isArray(selection) ? selection : [selection]) {
          const {src, asset, sha256} = await readResourcePreview(entry, kind, state, true, {digest: true});
          if (version !== sourceVersion) return;
          const match = /^data:(image\/(?:png|jpeg|webp|gif));base64,([A-Za-z0-9+/=\r\n]+)$/.exec(src);
          if (!match) throw new Error("图集原图格式无效。");
          const suffix = {"image/png":"png","image/jpeg":"jpg","image/webp":"webp","image/gif":"gif"}[match[1]];
          const bytes = Uint8Array.from(atob(match[2]), value => value.charCodeAt(0));
          const name = kind === "controls" ? controlAssetTitle(asset ?? entry) : entry.name || label;
          const filename = /\.(?:png|jpe?g|webp|gif)$/i.test(name) ? name : `${name}.${suffix}`;
          const file = new File([bytes], filename, {type: match[1]});
          files.items.add(file);
          if (kind === "images") referenceOrigins.set(file, {id: entry.id, state, rating: entry.rating, sha256});
        }
        referenceFile.files = files.files;
        referenceOrigin = null;
        referenceId.value = "";
        updateReference(referenceFilesLabel());
      } catch (error) { notify(error.message, true); }
      finally { buttons.forEach((button, index) => { button.disabled = disabled[index]; }); }
    }, {useControls: true, gallery: "images/favourite", galleryScope: "reference", title: "从图集选择参考图（支持多选）", multiple: true});
  });
  get("queue-reference-close").addEventListener("click", () => referencePicker.close());
  get("queue-reference-rating").addEventListener("change", () => loadReferences());
  referencePrev.addEventListener("click", () => loadReferences(referencePage - 1));
  referenceNext.addEventListener("click", () => loadReferences(referencePage + 1));
  get("queue-reference-upload").addEventListener("click", () => referenceFile.click());
  referenceFile.addEventListener("change", () => {
    if (!referenceFile.files.length) return;
    referenceId.value = "";
    updateReference(referenceFilesLabel());
  });
  removeMask.addEventListener("click", () => {
    mask = null;
    renderReferenceStatus();
    onReferenceChange?.();
    notify("已移除本次遮罩编辑。");
  });
  editReference.addEventListener("click", async () => {
    const version = sourceVersion;
    editReference.disabled = true;
    editReference.textContent = "正在打开…";
    try {
      const file = referenceFile.files[0];
      const [{ editMask }, source] = await Promise.all([
        import("./mask_editor.js"),
        file || bridge.apiGet("studio/images/file", { id: referenceId.value, original: "1" }).then(({ src }) => src),
      ]);
      if (version !== sourceVersion || get("create-task").hidden || get("queue-reference").hidden) return;
      const result = await editMask(source, mask);
      if (!result || version !== sourceVersion) return;
      mask = result;
      renderReferenceStatus();
      onReferenceChange?.();
      notify("已应用遮罩。");
    } catch (error) {
      if (version === sourceVersion) message(error.message, true);
    } finally {
      if (version === sourceVersion) {
        editReference.textContent = "编辑遮罩";
        editReference.disabled = false;
      }
    }
  });

  function makePager(id, selectPage, showSteps = true) {
    const nav = get(id);
    nav.append(get("image-page-controls").content.cloneNode(true));
    const previous = nav.querySelector('[data-page-step="-1"]');
    const next = nav.querySelector('[data-page-step="1"]');
    const numbers = nav.querySelector("[data-page-numbers]");
    const form = nav.querySelector("form");
    const input = form.querySelector("input");
    const jump = form.querySelector("button");
    let page = 0;
    let last = 0;
    previous.hidden = next.hidden = !showSteps;
    previous.addEventListener("click", () => selectPage(page - 1));
    next.addEventListener("click", () => selectPage(page + 1));
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      const requested = input.valueAsNumber;
      if (!jump.disabled && Number.isInteger(requested) && requested >= 1 && requested <= last && requested !== page) {
        selectPage(requested);
      }
    });
    return (current, total, loading) => {
      nav.hidden = !total;
      nav.setAttribute("aria-busy", String(loading));
      if (page !== current || last !== total) {
        page = current;
        last = total;
        const counter = document.createElement("small");
        counter.textContent = `第 ${page} / ${last} 页`;
        numbers.replaceChildren(counter);
        if (last > 1) {
          const start = Math.max(1, Math.min(page - 1, last - 2));
          for (let value = start; value <= Math.min(last, start + 2); value++) {
            const button = document.createElement("button");
            button.type = "button";
            button.textContent = value;
            button.setAttribute("aria-label", `第 ${value} 页`);
            if (value === page) button.setAttribute("aria-current", "page");
            button.addEventListener("click", () => selectPage(value));
            numbers.append(button);
          }
        }
        input.value = "";
        input.max = last;
        input.placeholder = page;
      }
      form.hidden = last <= 1;
      jump.disabled = input.disabled = loading;
      previous.disabled = loading || page <= 1;
      next.disabled = loading || page >= last;
      for (const button of numbers.querySelectorAll("button")) {
        button.disabled = loading || button.hasAttribute("aria-current");
      }
    };
  }

  function imageList(state, panel, pagerId) {
    const sortInput = get(state === "review" ? "image-review-sort" : "image-gallery-sort");
    const list = {
      state, panel, sortInput, page: 1, last: 0, items: [], version: 0, loading: false, navigating: false,
      snapshot: "", sort: "", orderNeighbors: {}, orderSaving: false,
    };
    list.pager = makePager(pagerId, page => refreshList(list, page));
    list.dragging = mountImageReorder(panel, {
      canMove: () => canReorder(list) && !list.loading && !list.orderSaving,
      boundary(element) {
        const node = element.closest("[data-page-step]");
        if (!node || node.disabled || node.parentElement !== get(pagerId)) return null;
        const previous = node.dataset.pageStep === "-1";
        const identity = list.orderNeighbors[previous ? "previous" : "next"];
        return identity ? {
          node, id: identity, placement: previous ? "before" : "after",
          page: list.page + (previous ? -1 : 1),
        } : null;
      },
      move: (id, destination) => saveImageOrder(list, id, destination),
    });
    return list;
  }

  function canReorder(list) {
    return list.sort === "custom" && list.sortInput.value === "custom" && !list.panel.hidden
      && !(batch.active && batch.list === list);
  }

  function syncOrderHandles(list) {
    if (!list.sortInput) return;
    const allowed = canReorder(list);
    list.panel.querySelector(".image-order-hint").hidden = !allowed || !list.items.length;
    for (const handle of list.panel.querySelectorAll("[data-order-handle]")) {
      setImageReorderEnabled(handle, allowed);
    }
  }

  async function saveImageOrder(list, id, destination) {
    if (list.orderSaving || !canReorder(list)) return;
    const state = list.state;
    list.orderSaving = true;
    try {
      await bridge.apiPost("studio/images/order", {state, id, anchor: destination.id, placement: destination.placement});
      if (!list.panel.hidden && list.state === state) {
        await refreshList(list, destination.page ?? list.page, {filtering: true});
      }
      notify("图集顺序已保存。");
    } catch (error) {
      message(error.message, true);
    } finally {
      list.orderSaving = false;
    }
  }

  function showBatchContext(list) {
    if (batch.list !== list || batch.state !== list.state) {
      batch.list.panel.classList.remove("is-image-batch");
      batch.list = list;
      batch.state = list.state;
      batch.active = false;
      batch.selected.clear();
    }
    list.panel.querySelector("[data-image-batch-slot]").append(batchToolbar);
    batchToolbar.hidden = list === pendingList;
    renderBatch();
  }

  get("wb-compare").onclick = () => {
    if (batch.list === galleryList && batch.selected.size === 2) compare([...batch.selected.keys()], batch.state);
  };

  function renderBatch() {
    const {list, active, selected} = batch;
    get("wb-compare").hidden = list !== galleryList;
    get("wb-compare").disabled = selected.size !== 2 || list.loading;
    list.panel.classList.toggle("is-image-batch", active);
    syncOrderHandles(list);
    batchToggle.setAttribute("aria-expanded", String(active));
    batchToggle.textContent = active ? "退出批量选择" : "批量选择";
    get("image-batch-actions").hidden = !active;
    get("image-batch-count").textContent = `已选 ${selected.size} 张`;
    batchPage.textContent = list.items.length && list.items.every(({id}) => selected.has(id)) ? "取消本页" : "全选本页";
    batchPage.disabled = list.loading || !list.items.length;
    for (const action of ["clear", "move", "delete"]) get(`image-batch-${action}`).disabled = !selected.size;
    for (const checkbox of list.panel.querySelectorAll(".image-batch-check input")) {
      checkbox.parentElement.hidden = !active;
      checkbox.checked = active && selected.has(checkbox.value);
      checkbox.closest(".review-card").classList.toggle("is-selected", checkbox.checked);
    }
  }

  function selectBatchItem(item) {
    if (batch.selected.has(item.id)) batch.selected.delete(item.id);
    else if (batch.selected.size < batchLimit) batch.selected.set(item.id, item);
    else notify(`每次最多选择 ${batchLimit} 张图片。`, true);
    renderBatch();
  }

  function addBatchCheckbox(frame, item, label) {
    const box = document.createElement("label");
    box.className = "image-batch-check";
    box.hidden = true;
    const input = document.createElement("input");
    input.type = "checkbox";
    input.value = item.id;
    input.setAttribute("aria-label", `选择 ${label}`);
    input.onchange = () => selectBatchItem(item);
    box.append(input);
    frame.append(box);
  }

  batchToggle.onclick = () => {
    batch.active = !batch.active;
    if (!batch.active) batch.selected.clear();
    renderBatch();
  };
  batchPage.onclick = () => {
    const items = batch.list.items;
    if (items.every(({id}) => batch.selected.has(id))) {
      for (const {id} of items) batch.selected.delete(id);
    } else {
      for (const item of items) {
        if (batch.selected.size >= batchLimit) {
          notify(`每次最多选择 ${batchLimit} 张图片。`, true);
          break;
        }
        batch.selected.set(item.id, item);
      }
    }
    renderBatch();
  };
  get("image-batch-clear").onclick = () => { batch.selected.clear(); renderBatch(); };
  get("image-batch-move").onclick = event => openMove([...batch.selected.values()], batch.state, batch.list, event.currentTarget, true);
  get("image-batch-delete").onclick = () => openDeletion([...batch.selected.values()], batch.state, batch.list, true);

  function clearResourcePreview() {
    resourcePreviewVersion++;
    resourcePicker.removeAttribute("data-preview");
    resourceExit.textContent = "关闭";
    if (resourceRequest) resourceRequest.entry = null;
    resourceVersions.replaceChildren();
    resourcePreview.hidden = resourceZoom.hidden = true;
    resourceChoose.hidden = !resourceRequest?.multiple;
    resourceChoose.disabled = !resourceRequest?.selected?.size;
    resourceImage.removeAttribute("src");
    protectPreview(resourceZoom.parentElement);
    resourceZoom.inert = false;
    resourceList.hidden = false;
  }

  function enterResourcePreview(trigger) {
    resourceRequest.returnTo = {trigger, scroll: resourcePicker.scrollTop};
    resourcePicker.setAttribute("data-preview", "");
    resourceExit.textContent = "返回列表";
    resourceChoose.hidden = false;
    resourcePreview.hidden = false;
    resourceList.hidden = true;
    resourcePicker.scrollTop = 0;
    resourceExit.focus({preventScroll: true});
    return ++resourcePreviewVersion;
  }

  function backToResourceList() {
    const {trigger, scroll} = resourceRequest.returnTo;
    clearResourcePreview();
    trigger.focus({preventScroll: true});
    resourcePicker.scrollTop = scroll;
  }

  function drawResourcePath() {
    const pathBar = get("task-resource-path");
    pathBar.hidden = resourceRequest.source !== "input";
    pathBar.replaceChildren();
    if (pathBar.hidden) return;
    for (const [index, step] of resourceRequest.path.entries()) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = step.name;
      if (index === resourceRequest.path.length - 1) button.setAttribute("aria-current", "location");
      button.addEventListener("click", () => {
        resourceRequest.path.splice(index + 1);
        loadResources();
      });
      pathBar.append(button);
    }
  }

  async function loadResources(page, order) {
    const version = ++resourceVersion;
    const request = resourceRequest;
    const isInput = request.source === "input";
    const status = get("task-resource-status");
    const [kind, state] = isInput ? ["input"] : splitGallerySource(resourceGallery.value);
    const query = isInput ? {directory: request.path.at(-1).id} : {
      state, ...(kind === "controls" ? {type: request.type} : {rating: resourceRating(state), group_sources: "1", ...resourceFilters.query()}),
    };
    clearResourcePreview();
    drawResourcePath();
    resourceList.inert = true;
    resourceList.setAttribute("aria-busy", "true");
    resourcePager(request.page ?? 1, request.last ?? 0, true);
    if (!resourceList.childElementCount) status.textContent = "正在读取素材…";
    try {
      const defaultKey = pageKey(`resources/${kind}`, query);
      if (kind === "images") {
        order ??= await readImageOrder(state);
        if (version !== resourceVersion || !resourcePicker.open) return;
        query.sort = order.sort;
      }
      const key = order?.revision ? pageKey(`resources/${kind}`, query) : defaultKey;
      page ??= readPage(key);
      const data = isInput
        ? await bridge.apiGet("studio/input", {...query, page})
        : await bridge.apiGet(kind === "controls" ? "studio/control-assets" : "studio/images", {...query, page});
      if (version !== resourceVersion || !resourcePicker.open) return;
      const last = Math.max(1, Math.ceil(data.total / data.page_size));
      if (page > last) return loadResources(last, order);
      const entries = data.entries ?? data.assets ?? data.images ?? data.jobs.flatMap((job) => job.images);
      const thumbnails = [];
      const next = document.createDocumentFragment();
      for (const entry of entries) {
        if (isInput && entry.kind === "file") {
          const label = document.createElement("small");
          label.className = "resource-entry";
          label.textContent = `${entry.name} · 文件`;
          next.append(label);
          continue;
        }
        const button = document.createElement("button");
        button.type = "button";
        button.className = "resource-entry";
        button.textContent = resourceLabel(entry, kind);
        const chosen = request.selected.get(`${kind}/${state}/${entry.id}`);
        if (entry.variants?.length && chosen) {
          const label = document.createElement("small"); label.className = "resource-dimensions";
          label.textContent = `已选：${chosen.entry.name}`; button.append(label);
        }
        if (entry.width && entry.height) {
          const dimensions = document.createElement("small"); dimensions.textContent = `${entry.width} × ${entry.height}`;
          dimensions.className = "resource-dimensions"; button.append(dimensions);
        }
        if (isInput && entry.kind === "directory") button.textContent = `目录 · ${entry.name}`;
        button.addEventListener("click", () => {
          if (isInput && entry.kind === "directory") {
            request.path.push(entry);
            loadResources();
          } else if (entry.variants?.length > 1) {
            chooseResourceVersion(entry, kind, state, button);
          } else if (request.multiple) {
            const key = `${kind}/${state}/${entry.id}`;
            if (request.selected.has(key)) request.selected.delete(key);
            else {
              if (request.selected.size >= 32) { status.textContent = "每次最多选择 32 张图片，请分批添加。"; return; }
              request.selected.set(key, {entry, kind, state, label: resourceLabel(entry, kind)});
            }
            button.setAttribute("aria-pressed", String(request.selected.has(key)));
            resourceChoose.disabled = !request.selected.size;
            resourceChoose.textContent = "确认";
            resourceChoose.setAttribute("aria-label", `确认选择 ${request.selected.size} 张图片`);
          } else previewResource(entry, kind, state, button);
        });
        if (request.multiple) {
          button.setAttribute("aria-pressed", String(request.selected.has(`${kind}/${state}/${entry.id}`)));
        }
        let cell;
        if (request.multiple) {
          const preview = document.createElement("button"); preview.type = "button"; preview.textContent = "放大预览";
          preview.onclick = async () => {
            preview.disabled = true;
            try {
              const {src} = await readResourcePreview(entry, kind, state, true);
              if (version === resourceVersion && resourcePicker.open) magnify(src, resourceDetails(entry, kind, state));
            } catch (error) { status.textContent = error.message; }
            finally { preview.disabled = false; }
          };
          cell = document.createElement("div"); cell.className = "resource-selection"; cell.append(preview);
        }
        let thumbnail;
        if (!isInput || entry.kind === "image") {
          thumbnail = document.createElement("img");
          thumbnail.alt = "";
          thumbnail.hidden = true;
          button.prepend(thumbnail);
          thumbnails.push({ entry, thumbnail });
        }
        const tile = protectThumbnail(button, entry, thumbnail);
        if (cell) cell.prepend(tile);
        next.append(cell || tile);
      }
      const display = async ({entry, thumbnail}, prepare = false) => {
        const {src} = await readResourcePreview(entry, kind, state);
        if (version !== resourceVersion || !resourcePicker.open) return;
        thumbnail.src = src;
        thumbnail.hidden = false;
        if (prepare) await thumbnail.decode?.().catch(() => {});
      };
      const visible = resourceList.childElementCount ? 6 : 0;
      if (visible) await prepareFirstTiles(thumbnails.slice(0, visible).map(row => display(row, true)));
      if (version !== resourceVersion || !resourcePicker.open) return;
      resourceList.replaceChildren(next);
      resourceFilters.report("");
      resourceList.inert = false;
      resourceList.removeAttribute("aria-busy");
      status.textContent = entries.length ? "" : {
        input: "此目录没有素材。", controls: "此图集没有匹配控制类型的图片。", images: "此图集暂无图片。",
      }[kind];
      request.page = data.page;
      request.orderRevision = order?.revision;
      request.sort = order?.sort;
      savePage(key, request.page);
      request.last = Math.max(1, Math.ceil(data.total / data.page_size));
      resourcePager(request.page, request.last, false);
      for (let start = visible; start < thumbnails.length && version === resourceVersion && resourcePicker.open; start += 4) {
        await Promise.allSettled(thumbnails.slice(start, start + 4).map(row => display(row)));
      }
    } catch (error) {
      if (version === resourceVersion && resourcePicker.open) {
        resourceList.inert = false;
        resourceList.removeAttribute("aria-busy");
        resourcePager(request.page ?? 1, request.last ?? 0, false);
        status.textContent = error.message;
        resourceFilters.report(error.message);
      }
    }
  }

  function resourceLabel(entry, kind) {
    if (kind === "input") return entry.name;
    return kind === "controls" ? controlAssetTitle(entry)
      : `${entry.refinement_source ? "修复前原图 · " : ""}${imageLabel(entry)}`;
  }

  function resourceDetails(entry, kind, state) {
    if (kind === "images") return {...entry, state};
    if (kind === "controls") return {...entry, asset_id: controlAssetId(entry)};
    return {...entry, id: null};
  }

  function readResourcePreview(entry, kind, state, original = false, {digest = false} = {}) {
    if (kind === "input") return bridge.apiGet("studio/input/preview", {id: entry.id});
    const format = original ? {original: "1"} : {};
    if (kind === "controls") return bridge.apiGet("studio/control-assets/preview", {id: controlAssetId(entry), ...format});
    if (!original) return galleryThumbnail(entry.id, state);
    return bridge.apiGet("studio/images/file", {id: entry.id, state, ...format, ...(digest ? {digest: "1"} : {})});
  }

  const resourceVersions = document.createElement("div"); resourceVersions.className = "resource-versions";
  resourcePreview.prepend(resourceVersions);
  function chooseResourceVersion(group, kind, state, trigger) {
    const version = enterResourcePreview(trigger);
    const request = resourceRequest;
    resourceVersions.replaceChildren();
    resourceChoose.disabled = request.multiple ? !request.selected.size : true;
    get("task-resource-preview-status").textContent = "请选择此图片的版本";
    const key = `${kind}/${state}/${group.id}`;
    for (const variant of group.variants) {
      const entry = {...variant, rating: variant.rating ?? group.rating};
      const button = document.createElement("button"); button.type = "button"; button.className = "resource-entry";
      button.setAttribute("aria-pressed", String(request.selected.get(key)?.entry.id === entry.id));
      const image = document.createElement("img"); image.alt = variant.name;
      const title = document.createElement("strong"); title.textContent = variant.name;
      const dimensions = document.createElement("small"); dimensions.className = "resource-dimensions";
      dimensions.textContent = entry.width && entry.height ? `${entry.width} × ${entry.height}` : "尺寸未知";
      button.append(image, title, dimensions);
      resourceVersions.append(protectThumbnail(button, entry, image));
      readResourcePreview(entry, kind, state).then(({src}) => {
        if (version !== resourcePreviewVersion || !resourcePicker.open) return;
        image.src = src;
        if (request.entry?.entry.id === entry.id) request.entry.src = src;
      }).catch(error => { if (version === resourcePreviewVersion) get("task-resource-preview-status").textContent = error.message; });
      button.onclick = () => {
        const selection = {entry, kind, state, src: image.getAttribute("src"), label: `${imageLabel(group)} · ${variant.name}`};
        if (request.multiple) {
          if (!request.selected.has(key) && request.selected.size >= 32) { notify("每次最多选择 32 张图片。", true); return; }
          if (request.selected.get(key)?.entry.id === entry.id) request.selected.delete(key);
          else request.selected.set(key, selection);
          resourceChoose.setAttribute("aria-label", `确认选择 ${request.selected.size} 张图片`);
          loadResources(request.page);
        } else {
          request.entry = selection; resourceChoose.disabled = false;
          for (const sibling of resourceVersions.querySelectorAll(".resource-entry")) sibling.setAttribute("aria-pressed", String(sibling === button));
          get("task-resource-preview-status").textContent = `已选择${variant.name}，点击右上角确认`;
        }
      };
    }
  }

  async function previewResource(entry, kind, state, trigger) {
    const version = enterResourcePreview(trigger);
    const request = resourceRequest;
    const status = get("task-resource-preview-status");
    resourceChoose.disabled = true;
    status.textContent = "正在读取预览…";
    try {
      const {src, asset} = await readResourcePreview(entry, kind, state);
      if (version !== resourcePreviewVersion || !resourcePicker.open) return;
      entry = kind === "controls" ? asset ?? entry : entry;
      const label = resourceLabel(entry, kind);
      protectPreview(resourceZoom.parentElement, entry, resourceZoom);
      resourceImage.src = src;
      resourceImage.alt = label;
      resourceZoom.hidden = false;
      request.entry = {entry, kind, state, src, label};
      resourceChoose.disabled = false;
      status.textContent = label;
    } catch (error) {
      if (version === resourcePreviewVersion && resourcePicker.open) status.textContent = error.message;
    }
  }

  resourceZoom.onclick = async () => {
    const version = resourcePreviewVersion;
    const {entry, kind, state, src} = resourceRequest.entry;
    let image = src;
    try { image = (await readResourcePreview(entry, kind, state, true)).src; }
    catch { /* The list preview is available. */ }
    if (version === resourcePreviewVersion && resourcePicker.open) magnify(image, resourceDetails(entry, kind, state));
  };

  function pickResource(source, select, { type, useControls = false, title, gallery, galleryScope, multiple = false } = {}) {
    resourceList.replaceChildren();
    resourceRequest = { source, select, type, galleryScope, multiple, selected: new Map(), path: [{ name: "ComfyUI input", id: "" }] };
    resourceChoose.textContent = "确认";
    resourceChoose.setAttribute("aria-label", multiple ? "确认选择图片" : "确认使用此图");
    get("task-resource-title").textContent = title || (source === "input" ? "浏览 ComfyUI input" : "从图集选择控制图");
    get("task-resource-gallery-field").hidden = source === "input";
    get("task-resource-control-galleries").disabled = !useControls;
    if (source === "gallery") {
      restoreGallerySelection(galleryScope, resourceGallery, gallery || (useControls ? "controls/favourite" : "images/favourite"));
    }
    resourcePicker.showModal();
    changeResourceGallery();
  }

  function changeResourceGallery() {
    const [kind, state] = splitGallerySource(resourceGallery.value);
    const showImageFilters = resourceRequest.source !== "input" && kind === "images";
    get("task-resource-filters").hidden = !showImageFilters;
    get("task-resource-nsfw-toggle").hidden = !showImageFilters;
    get("task-resource-rating-field").hidden = state === "unevaluate";
    resourceFilters.resetOptions();
    loadResources();
  }

  resourceGallery.addEventListener("change", () => {
    saveGallerySelection(resourceRequest.galleryScope, resourceGallery.value);
    changeResourceGallery();
  });
  get("task-resource-rating").addEventListener("change", changeResourceGallery);
  resourceExit.onclick = () => {
    if (resourcePreview.hidden) resourcePicker.close();
    else backToResourceList();
  };
  resourcePicker.addEventListener("cancel", event => {
    if (!resourcePreview.hidden) {
      event.preventDefault();
      backToResourceList();
    }
  });
  resourceChoose.addEventListener("click", () => {
    if (resourceRequest?.multiple) {
      if (!resourceRequest.selected.size) return;
      resourceRequest.select([...resourceRequest.selected.values()]); resourcePicker.close(); return;
    }
    if (!resourceRequest?.entry) return;
    resourceRequest.select(resourceRequest.entry);
    resourcePicker.close();
  });
  resourcePicker.addEventListener("close", () => {
    if (!resourcePicker.open) {
      resourceVersion++;
      resourceFilters.close();
      clearResourcePreview();
    }
  });

  async function loadControlGallery(page) {
    const version = ++controlGalleryVersion;
    const state = get("control-gallery-state").value;
    const key = pageKey("control-gallery", {state});
    page ??= readPage(key);
    const status = get("control-gallery-status");
    const grid = get("control-gallery-grid");
    if (controlList.state !== state) {
      controlList.state = state;
      controlList.items = [];
      for (const image of grid.querySelectorAll("img")) previews.unobserve(image);
      grid.replaceChildren();
    }
    showBatchContext(controlList);
    controlList.loading = true;
    renderBatch();
    controlPager(page, controlLastPage, true);
    status.textContent = "正在读取控制图集…";
    try {
      const data = await bridge.apiGet("studio/control-assets", { state, page });
      if (version !== controlGalleryVersion || controlGallery.hidden) return;
      controlLastPage = Math.max(1, Math.ceil(data.total / data.page_size));
      if (page > controlLastPage) {
        await loadControlGallery(controlLastPage);
        return;
      }
      controlPage = data.page;
      controlList.page = controlPage;
      controlList.last = controlLastPage;
      savePage(key, controlPage);
      for (const image of grid.querySelectorAll("img")) previews.unobserve(image);
      const fragment = document.createDocumentFragment();
      controlList.items = data.assets.map(asset => ({...asset, id: controlAssetId(asset)}));
      for (const asset of controlList.items) {
        fragment.append(controlCard(asset, controlList));
      }
      const top = window.scrollY;
      grid.replaceChildren(fragment);
      window.scrollTo({top, behavior: "instant"});
      status.textContent = data.assets.length ? "" : "该状态暂无控制图。";
    } catch (error) {
      if (version === controlGalleryVersion && !controlGallery.hidden) status.textContent = error.message;
    } finally {
      if (version === controlGalleryVersion) {
        controlList.loading = false;
        controlPager(controlPage, controlLastPage, false);
        if (batch.list === controlList) renderBatch();
      }
    }
  }

  function familyBadge(family) {
    const badge = document.createElement("span");
    badge.className = "review-card-family";
    badge.dataset.family = family;
    badge.textContent = familyTitles[family];
    return badge;
  }

  function controlCard(asset, list) {
    const frame = document.createElement("article");
    frame.className = "review-card";
    const button = document.createElement("button");
    button.type = "button";
    button.className = "review-preview";
    const image = document.createElement("img");
    image.alt = controlAssetTitle(asset);
    image.dataset.image = controlAssetId(asset);
    image.dataset.controlAsset = "1";
    image.decoding = "async";
    button.append(image);
    button.onclick = () => {
      if (batch.active && batch.list === list) return selectBatchItem(asset);
      controlPreviewAsset.replaceChildren();
      controlPreview.showModal();
      showControlAsset(asset, controlPreviewAsset, () => controlPreview.open);
    };
    const footer = document.createElement("div");
    footer.className = "review-card-footer";
    const label = document.createElement("strong");
    label.className = "review-card-title";
    label.textContent = controlAssetTitle(asset);
    if (list === pendingList) footer.append(familyBadge("control"));
    footer.append(label);
    if (list === pendingList) {
      const actions = document.createElement("div");
      actions.className = "review-card-actions";
      for (const destination of ["favourite", "pass"]) {
        const action = document.createElement("button");
        action.type = "button";
        action.textContent = controlStates[destination];
        action.onclick = async () => {
          for (const child of actions.children) child.disabled = true;
          try {
            await bridge.apiPost("studio/control-assets", {id: asset.id, state: destination});
            await refreshList(pendingList, pendingList.page);
          } catch (error) { message(error.message, true); }
          finally { for (const child of actions.children) child.disabled = false; }
        };
        actions.append(action);
      }
      footer.append(actions);
    }
    frame.append(button, footer, viewerButton(list, asset));
    if (list === controlList) addBatchCheckbox(frame, asset, image.alt);
    previews.observe(image);
    return frame;
  }

  function downloadImage(src, name, button) {
    const format = /^data:image\/(png|jpeg|webp|gif);base64,/.exec(src)?.[1];
    if (!format) return;
    const extension = format === "jpeg" ? "jpg" : format;
    const filename = name.replace(/[<>:"/\\|?*\u0000-\u001f]/g, "_");
    const stem = filename.replace(/\.(?:png|jpe?g|webp|gif)$/i, "").slice(0, 160);
    const link = document.createElement("a");
    link.href = src;
    link.download = `${stem || "image"}.${extension}`;
    button.closest("dialog").append(link);
    link.click();
    link.remove();
  }

  async function showControlAsset(link, container, isCurrent) {
    const id = controlAssetId(link);
    const frame = document.createElement("article");
    frame.className = "image-preview-card";
    const title = document.createElement("h3");
    title.textContent = controlAssetTitle(link);
    const heading = document.createElement("div");
    heading.className = "image-preview-heading";
    heading.append(title);
    const image = document.createElement("img");
    image.hidden = true;
    image.alt = title.textContent;
    const media = document.createElement("div");
    media.className = "image-preview-media";
    media.append(image);
    const state = document.createElement("small");
    const status = document.createElement("p");
    status.setAttribute("role", "status");
    status.textContent = "正在读取控制图…";
    const actions = document.createElement("div");
    actions.className = "row-actions";
    frame.append(heading, media, state, status, actions);
    container.append(frame);
    const visible = () => isCurrent() && container.contains(frame);

    function renderState(value) {
      state.textContent = controlStates[value] || "";
      for (const button of actions.children) {
        const selected = button.value === value;
        button.setAttribute("aria-pressed", String(selected));
        button.disabled = selected;
      }
    }

    try {
      const { src, asset } = await bridge.apiGet("studio/control-assets/preview", { id, original: "1" });
      if (!visible()) return;
      image.src = src;
      image.hidden = false;
      const download = document.createElement("button");
      download.type = "button";
      download.className = "image-download";
      download.title = "下载控制图原图";
      download.setAttribute("aria-label", download.title);
      download.addEventListener("click", () => downloadImage(src, `control-${id}`, download));
      heading.append(download);
      status.textContent = "";
      for (const [target, label] of Object.entries(controlStates)) {
        const button = document.createElement("button");
        button.type = "button";
        button.value = target;
        button.textContent = target === "unevaluated" ? "移回待评价" : label;
        button.addEventListener("click", async () => {
          if (controlWrites.has(id)) return;
          controlWrites.add(id);
          for (const action of actions.children) action.disabled = true;
          status.textContent = "正在保存控制图评价…";
          try {
            await bridge.apiPost("studio/control-assets", { id, state: target });
            asset.state = target;
            if (visible()) status.textContent = "控制图评价已保存。";
            if (!controlGallery.hidden) loadControlGallery();
            if (!pending.hidden) refreshList(pendingList, pendingList.page);
          } catch (error) {
            if (visible()) status.textContent = error.message;
          } finally {
            controlWrites.delete(id);
            if (visible()) renderState(asset.state);
          }
        });
        actions.append(button);
      }
      const name = document.createElement("input");
      name.value = asset.name || "";
      name.placeholder = "输入控制图名称";
      name.maxLength = 128;
      name.setAttribute("aria-label", "控制图名称");
      const nameField = document.createElement("label");
      nameField.className = "field";
      nameField.append("控制图名称", name);
      frame.insertBefore(nameField, actions);
      for (const [text, deleting] of [["重命名", false], ["删除", true]]) {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = text;
        button.addEventListener("click", async () => {
          if (controlWrites.has(id)) return;
          if (deleting && !confirm("删除这张控制图原文件？关联的生成结果会保留。")) return;
          controlWrites.add(id);
          for (const action of actions.children) action.disabled = true;
          try {
            const result = await bridge.apiPost("studio/control-assets", deleting ? {id, delete: true} : {id, name: name.value});
            if (deleting) {
              frame.replaceChildren(document.createTextNode("控制图已删除。"));
            } else {
              Object.assign(asset, result.asset);
              name.value = asset.name;
              title.textContent = controlAssetTitle(asset);
              status.textContent = "控制图已重命名。";
            }
            if (!controlGallery.hidden) loadControlGallery();
            if (!pending.hidden) refreshList(pendingList, pendingList.page);
          } catch (error) { status.textContent = error.message; }
          finally { controlWrites.delete(id); if (!deleting || frame.contains(actions)) renderState(asset.state); }
        });
        actions.append(button);
      }
      renderState(asset.state);
    } catch (error) {
      if (visible()) status.textContent = error.message;
    }
  }

  for (const tab of get("gallery-list").querySelectorAll("[data-control-gallery]")) {
    tab.onclick = () => {
      if (!canOpen()) return;
      get("control-gallery-state").value = tab.dataset.controlGallery;
      showPanel("control-gallery", tab);
      message("");
      loadControlGallery();
    };
  }
  get("control-gallery-refresh").addEventListener("click", () => loadControlGallery());
  get("control-gallery-state").addEventListener("change", event => {
    saveGallerySelection("control-library", event.target.value);
    loadControlGallery();
  });

  function renderOriginalControls() {
    if (!openedImage) return;
    const { item, state, list, loading, reviewing, readOnly } = openedImage;
    downloadOriginal.hidden = loading || original.hidden;
    moveOriginal.hidden = deleteOriginal.hidden = readOnly;
    favouriteOriginal.hidden = readOnly || state?.endsWith("favourite");
    passOriginal.hidden = readOnly || state?.endsWith("pass");
    weakCopy.hidden = copyOriginal.hidden = replayOriginal.hidden = readOnly || item.id.startsWith("manual:");
    const busy = reviewing || Boolean(list?.navigating);
    inheritOriginal.hidden = readOnly || !(openedImage.canInherit || openedImage.inheritance?.length);
    inheritOriginal.textContent = openedImage.inheritance?.length ? "已继承" : "继承";
    inheritOriginal.disabled = busy || loading || Boolean(openedImage.inheritance?.length);
    weakCopy.disabled = copyOriginal.disabled = replayOriginal.disabled = moveOriginal.disabled = deleteOriginal.disabled =
      favouriteOriginal.disabled = passOriginal.disabled = busy || loading;
    originalNav.hidden = !list;
    if (!list) return;
    const index = list.items.findIndex(({ id }) => id === item.id);
    const position = index < 0 ? openedImage.removedIndex : index;
    originalPrev.disabled = busy || (list.page <= 1 && position <= 0);
    originalNext.disabled = busy || (list.page >= list.last && position >= list.items.length - (index >= 0));
    get("image-original-position").textContent = index < 0
      ? "当前图片已移出此列表"
      : `第 ${index + 1} / ${list.items.length} 张`;
    originalPageToggle.hidden = list.last < 2;
    originalPageToggle.disabled = busy;
    originalPager(list.page, list.last, busy);
  }

  copyOriginal.onclick = () => copyFromImage("strong");
  weakCopy.onclick = () => copyFromImage("weak");
  function copyFromImage(mode) {
    if (!dialog.open || !openedImage || copyOriginal.hidden || copyOriginal.disabled) return;
    const { item, state, list } = openedImage;
    const tab = list === pendingList ? get("open-pending-reviews")
      : get("gallery-menu").querySelector("[aria-current]");
    const top = window.scrollY;
    dialog.close();
    copyTask({ query: {id: item.id, state}, mode, back() {
      if (tab && list) {
        showPanel(list.panel.id, tab);
        window.scrollTo(0, top);
      }
      openOriginal(item, state, {list});
    }});
  }

  inheritOriginal.addEventListener("click", async () => {
    const preview = openedImage;
    if (!dialog.open || !preview || inheritOriginal.hidden || inheritOriginal.disabled) return;
    const {item, state, list} = preview;
    preview.reviewing = true;
    renderOriginalControls();
    inheritStatus.hidden = false;
    inheritStatus.classList.remove("error");
    inheritStatus.textContent = "正在保存各轮生成记录…";
    try {
      const {stages, metadata} = await bridge.apiPost("studio/images/inherit", {id: item.id, state});
      const written = metadata === "written" || metadata === "existing";
      const incomplete = "继承已保存到图集，原图元数据写入未完成。";
      if (dialog.open && openedImage === preview) {
        preview.inheritance = stages;
        inheritStatus.hidden = written;
        inheritStatus.textContent = written ? "" : incomplete;
        inheritStatus.classList.toggle("error", !written);
        renderInheritedStages(preview);
      }
      notify(written ? `已继承 ${stages.length} 轮生成记录并保存到原图。` : incomplete, !written);
      if (list && !list.panel.hidden && list.state === state) {
        await refreshList(list, list.page, {keepPreview: true});
        loadFacets();
      }
    } catch (error) {
      if (dialog.open && openedImage === preview) {
        inheritStatus.textContent = error.message;
        inheritStatus.classList.add("error");
        notify(error.message, true);
      }
    } finally {
      preview.reviewing = false;
      if (openedImage === preview) renderOriginalControls();
    }
  });

  function inheritedStageTitle(stage, index) {
    return `第 ${index + 1} 轮 · ${stage.workflow ? workflowTitle(stage.workflow) : stage.name || "参考图"}`;
  }

  function renderReplaySeedInput() {
    const custom = replayMode.value === "custom";
    get("image-replay-custom").hidden = !custom;
    replaySeed.disabled = !custom || replayConfirm.disabled;
    const originalSeed = get("image-replay-original-seed");
    const seed = replayStage.value ? openedImage?.inheritance?.[Number(replayStage.value) - 1]?.seed : openedImage?.seed;
    originalSeed.hidden = seed == null;
    originalSeed.textContent = seed == null ? "" : `原种子 · ${seed}`;
  }

  replayOriginal.addEventListener("click", () => {
    if (!dialog.open || !openedImage || replayOriginal.hidden || replayOriginal.disabled) return;
    replayForm.reset();
    const stages = openedImage.inheritance ?? [];
    replayStage.replaceChildren(new Option("当前图片", ""), ...stages.map((stage, index) => {
      const label = inheritedStageTitle(stage, index);
      const option = new Option(stage.replayable ? label : `${label}（缺少执行记录）`, String(index + 1));
      option.disabled = !stage.replayable;
      return option;
    }));
    get("image-replay-stage-field").hidden = !stages.some(stage => stage.replayable);
    renderReplaySeedInput();
    replayStatus.hidden = true;
    replayDialog.showModal();
  });
  replayMode.addEventListener("change", renderReplaySeedInput);
  replayStage.addEventListener("change", renderReplaySeedInput);
  replayCancel.addEventListener("click", () => replayDialog.close());
  replayDialog.addEventListener("cancel", event => {
    if (replayConfirm.disabled) event.preventDefault();
  });
  replayForm.addEventListener("submit", async event => {
    event.preventDefault();
    const preview = openedImage;
    if (!replayDialog.open || !dialog.open || !preview || preview.reviewing) return;
    const seed = replayMode.value === "custom" ? replaySeed.value : replayMode.value;
    const stage = replayStage.value ? Number(replayStage.value) : null;
    preview.reviewing = true;
    replayStage.disabled = replayMode.disabled = replayCancel.disabled = replayConfirm.disabled = true;
    renderReplaySeedInput();
    replayStatus.textContent = "正在检查原任务并加入队列…";
    replayStatus.hidden = false;
    replayStatus.classList.remove("error");
    renderOriginalControls();
    try {
      const {job} = await bridge.apiPost("studio/images/replay", {
        id: preview.item.id, state: preview.state, seed, ...(stage === null ? {} : {stage}),
      });
      replayDialog.close();
      if (dialog.open && openedImage === preview) {
        dialog.close();
        openQueue();
      }
      notify(`复现任务已加入队列 · ${job.id.slice(0, 8)}`);
    } catch (error) {
      if (replayDialog.open) {
        replayStatus.textContent = error.message;
        replayStatus.classList.add("error");
      }
    } finally {
      preview.reviewing = false;
      replayStage.disabled = replayMode.disabled = replayCancel.disabled = replayConfirm.disabled = false;
      renderReplaySeedInput();
      if (openedImage === preview) renderOriginalControls();
    }
  });

  function browseOriginalPage(page, pick) {
    if (dialog.open && openedImage?.list && !openedImage.reviewing) {
      refreshList(openedImage.list, page, { pick });
    }
  }

  function stepOriginal(direction) {
    if (!dialog.open || !openedImage?.list || openedImage.reviewing) return;
    const { item, list } = openedImage;
    if (list.navigating) return;
    const index = list.items.findIndex(({ id }) => id === item.id);
    const neighbor = index >= 0 ? index + direction : openedImage.removedIndex - (direction < 0 ? 1 : 0);
    const adjacent = list.items[neighbor];
    if (adjacent) openListItem(adjacent, list);
    else if (list.page + direction >= 1 && list.page + direction <= list.last) {
      browseOriginalPage(list.page + direction, direction < 0 ? "last" : "first");
    }
  }

  async function showRefinementInput(item, container, isCurrent) {
    const frame = document.createElement("article"); frame.className = "image-preview-card";
    const heading = document.createElement("div"); heading.className = "image-preview-heading";
    const title = document.createElement("h3"); title.textContent = "输入原图 · 修复前";
    const download = document.createElement("button"); download.type = "button"; download.className = "image-download";
    download.setAttribute("aria-label", "下载细化输入原图"); download.title = "下载细化输入原图"; download.hidden = true;
    heading.append(title, download);
    const media = document.createElement("div"); media.className = "image-preview-media";
    const image = document.createElement("img"); image.alt = "细化输入原图"; image.hidden = true; media.append(image);
    image.style.cursor = "zoom-in";
    const status = document.createElement("p"); status.setAttribute("role", "status"); status.textContent = "正在读取细化原图…";
    const metadata = document.createElement("dl"); metadata.className = "image-generation-info";
    frame.append(heading, media, status, metadata); container.append(frame);
    const hidden = Boolean(item.generation.refinement.preview_hidden);
    media.hidden = hidden;
    if (!openedImage?.readOnly) {
      const visibility = document.createElement("button"); visibility.type = "button";
      visibility.textContent = hidden ? "显示参考图" : "仅隐藏预览";
      visibility.onclick = async () => {
        const preview = openedImage;
        if (!isCurrent() || preview?.reviewing || !container.contains(frame)) return;
        preview.reviewing = true;
        visibility.disabled = true;
        renderOriginalControls();
        try {
          await bridge.apiPost("studio/images/refinement/detach", {id: item.id, state: preview.state, preview_hidden: !hidden});
          item.generation.refinement.preview_hidden = !hidden;
          if (isCurrent()) {
            frame.remove();
            await showRefinementInput(item, container, isCurrent);
          }
        } catch (error) {
          if (isCurrent()) status.textContent = error.message;
        } finally {
          preview.reviewing = false;
          visibility.disabled = false;
          if (openedImage === preview) renderOriginalControls();
        }
      };
      frame.append(visibility);
      const detach = document.createElement("button"); detach.type = "button"; detach.textContent = "解除关联";
      detach.onclick = async () => {
        const preview = openedImage;
        if (!isCurrent() || preview?.reviewing || preview?.loading || preview?.list?.navigating) return;
        if (!confirm("解除当前结果与输入原图的关联？原图会保留，两张图可独立管理；其他结果的关联不变。")) return;
        preview.reviewing = true; detach.disabled = true; renderOriginalControls();
        status.textContent = "正在解除关联并保留原图…";
        try {
          await bridge.apiPost("studio/images/refinement/detach", {id: item.id, state: preview.state});
          delete item.generation.refinement;
          notify("已解除关联，原图已保留。高清结果可单独删除。");
          if (isCurrent()) {
            if (preview.list) await refreshList(preview.list, preview.list.page, {keepPreview: true});
            if (openedImage === preview) await openOriginal(item, preview.state, {readOnly: preview.readOnly, list: preview.list});
            loadFacets();
          }
        } catch (error) { if (isCurrent()) status.textContent = error.message; }
        finally {
          preview.reviewing = false;
          if (openedImage === preview) { detach.disabled = false; renderOriginalControls(); }
        }
      };
      frame.append(detach);
    }
    if (hidden) {
      status.textContent = "参考图预览已隐藏";
      return;
    }
    try {
      const {src, image: sourceInfo} = await bridge.apiGet("studio/images/refinement", {id: item.id, original: "1"});
      if (!isCurrent() || !container.contains(frame)) return;
      const source = sourceInfo?.rating ? sourceInfo : {id: `${item.id}/refinement`, rating: item.rating};
      protectPreview(media, source);
      image.onclick = () => magnify(image.src, {...source, state: "hd"});
      image.src = src; image.hidden = download.hidden = false;
      status.textContent = sourceInfo?.source_missing ? "原图已删除，可查看历史参考" : "与本次修复结果关联保存";
      for (const [label, value] of generationFields(sourceInfo || {})) {
        const name = document.createElement("dt"); name.textContent = label;
        const text = document.createElement("dd"); text.textContent = value; metadata.append(name, text);
      }
      download.onclick = () => downloadImage(src, `detailer-input-${item.id}`, download);
    } catch (error) { if (isCurrent()) status.textContent = error.message; }
  }

  const imageDate = new Intl.DateTimeFormat("zh-CN", {dateStyle: "medium", timeStyle: "medium"});
  const cardDate = new Intl.DateTimeFormat("zh-CN", {month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit"});
  function formatImageTime(seconds) {
    const date = new Date(seconds * 1000);
    return Number.isFinite(date.getTime()) ? imageDate.format(date) : "";
  }

  function appendFields(target, fields) {
    for (const [label, value, manual] of fields) {
      if (value == null || value === "") continue;
      const term = document.createElement("dt");
      const description = document.createElement("dd");
      term.textContent = label;
      description.textContent = value;
      if (manual) markManual(description);
      target.append(term, description);
    }
  }

  function renderGeneration(target, item) {
    target.replaceChildren();
    const info = displayGeneration(item);
    const title = get("image-detail-workflow");
    title.textContent = info?.workflow ? workflowTitle(info.workflow) : "";
    if (Object.keys(item.manual ?? {}).length) markManual(title);
    const fields = generationFields(item);
    for (const [label, value, manual, key] of fields) {
      const name = document.createElement("dt");
      name.textContent = label;
      const text = document.createElement("dd");
      const preset = info?.preset;
      if (label === "提示词预设" && preset?.account && preset.id) {
        const link = document.createElement("button");
        link.type = "button";
        link.className = "image-preset-link";
        link.textContent = value;
        link.addEventListener("click", () => {
          dialog.close();
          openPreset(preset.account, preset.id);
        });
        text.append(link);
      } else if ((key === "loras" && info.loras?.length) || (key === "tags" && info.tags?.length)) {
        const rows = key === "loras" ? info.loras : info.tags;
        for (const row of rows) {
          const chip = document.createElement("span");
          chip.className = "image-info-chip";
          chip.textContent = key === "tags" ? row : row.name + (row.model === row.clip
            ? ` × ${row.model}` : ` · 模型 ${row.model} / CLIP ${row.clip}`);
          if (manual && (key === "tags" || !item.generation?.loras?.some(old =>
            old.name === row.name && old.model === row.model && old.clip === row.clip))) markManual(chip);
          text.append(chip);
        }
      } else text.textContent = value;
      if (manual && !text.querySelector("sup")) markManual(text);
      target.append(name, text);
    }
  }

  function appendPrompts(target, prompts) {
    for (const [key, label] of [["positive", "正向提示词"], ["negative", "负向提示词"], ["historical", "历史提示词（节点文本）"]]) {
      const texts = prompts?.[key];
      if (!texts?.length) continue;
      const section = document.createElement("details");
      section.className = "image-detail-section";
      const title = document.createElement("summary");
      title.textContent = label;
      const pre = document.createElement("pre");
      pre.textContent = texts.join("\n\n");
      section.append(title, pre);
      target.append(section);
    }
  }

  function renderInheritedStages(preview) {
    inherited.replaceChildren();
    const portable = !preview.inheritance?.length;
    const stages = portable ? preview.portableStages : preview.inheritance;
    for (const [index, entry] of stages.entries()) {
      const stage = portable ? entry.summary : entry;
      const section = document.createElement("details");
      section.className = "image-detail-section";
      const title = document.createElement("summary");
      title.textContent = inheritedStageTitle(stage, index);
      const fields = document.createElement("dl");
      fields.className = "image-generation-info";
      appendFields(fields, generationFields({generation: stage}));
      const body = document.createElement("div");
      section.append(title, fields, body);
      if (portable) {
        renderInheritedParameters(body, entry, stage);
        inherited.append(section);
        continue;
      }
      let loaded = false;
      section.addEventListener("toggle", async () => {
        if (!section.open || loaded) return;
        loaded = true;
        body.textContent = "正在读取本轮参数…";
        try {
          const data = await bridge.apiGet("studio/images/inherit", {
            id: preview.item.id, state: preview.state, stage: index + 1,
          });
          if (openedImage !== preview || !dialog.open) return;
          body.replaceChildren();
          renderInheritedParameters(body, data);
        } catch (error) {
          body.textContent = error.message;
          loaded = false;
        }
      });
      inherited.append(section);
    }
  }

  function renderInheritedParameters(body, data, generation = null) {
    appendPrompts(body, data.prompts);
    const features = optionalFeatures(generation?.task_features ?? data.task_features);
    const sampling = samplingDetails(generation);
    if (features) body.append(features);
    if (sampling) body.append(sampling);
    const stored = generation ? data.parameters?.nodes : data.parameters;
    if (!stored) {
      const note = document.createElement("p");
      note.textContent = "这一轮只保留了已记录的信息。";
      body.append(note);
      return;
    }
    const parameters = document.createElement("details");
    parameters.className = "image-detail-section";
    const heading = document.createElement("summary");
    heading.textContent = generation ? "已保存的节点参数" : "全部节点参数";
    const text = document.createElement("pre");
    text.textContent = generation ? JSON.stringify(data.parameters, null, 2) : data.parameters;
    parameters.append(heading, text);
    body.append(parameters);
  }

  function optionalFeatures(rows) {
    const features = Array.isArray(rows) ? rows.filter(row => typeof row?.title === "string") : [];
    if (!features.length) return null;
    const section = document.createElement("details");
    section.className = "image-detail-section";
    const title = document.createElement("summary");
    title.textContent = "本次可选功能";
    section.append(title);
    const branches = features.filter(row => !row.control).map(row => row.title);
    if (branches.length) {
      const fields = document.createElement("dl");
      fields.className = "image-generation-info";
      appendFields(fields, [["启用分支", branches.join("、")]]);
      section.append(fields);
    }
    const percent = new Intl.NumberFormat("zh-CN", {style: "percent", maximumFractionDigits: 8});
    for (const {title, control} of features) {
      if (!control) continue;
      const group = document.createElement("div");
      group.className = "image-task-control";
      const heading = document.createElement("h3");
      heading.textContent = title;
      const fields = document.createElement("dl");
      fields.className = "image-generation-info";
      appendFields(fields, [
        ["类型", control.type ? controlTypeTitle(control.type) : null],
        ["预设", control.profile],
        ["模型", control.model],
        ["强度", control.strength],
        ["开始比例", Number.isFinite(control.start_percent) ? percent.format(control.start_percent) : null],
        ["结束比例", Number.isFinite(control.end_percent) ? percent.format(control.end_percent) : null],
        ["处理方式", {direct: "直接使用控制图", preprocess: "预处理参考图"}[control.mode]],
        ["预处理器", control.preprocessor],
        ["预处理分辨率", control.resolution],
        ...[["detect_body", "身体检测"], ["detect_hand", "手部检测"], ["detect_face", "面部检测"]]
          .map(([key, label]) => [label, {enable: "开启", disable: "关闭"}[control[key]]]),
      ]);
      group.append(heading, fields);
      section.append(group);
    }
    return section;
  }

  function samplingDetails(info) {
    if (!info?.samplers?.length && !info?.models?.length) return null;
    const section = document.createElement("details");
    section.className = "image-detail-section";
    const title = document.createElement("summary");
    title.textContent = "采样与模型";
    section.append(title);
    for (const [index, row] of (info.samplers ?? []).entries()) {
      const group = document.createElement("div");
      group.className = "image-task-control";
      const heading = document.createElement("h3");
      heading.textContent = [row.type || "采样", row.node ? "#" + row.node : "", (info.samplers.length > 1 ? "· 第 " + (index + 1) + " 阶段" : "")].filter(Boolean).join(" ");
      const fields = document.createElement("dl");
      fields.className = "image-generation-info";
      appendFields(fields, [
        ["种子", row.seed], ["步数", row.steps], ["采样器", row.sampler], ["调度器", row.scheduler],
        ["CFG", row.cfg], ["降噪", row.denoise], ["起始步", row.start_at_step], ["结束步", row.end_at_step],
      ]);
      group.append(heading, fields);
      section.append(group);
    }
    const labels = {checkpoints: "Checkpoint", diffusion_models: "扩散模型", text_encoders: "文本编码器",
      vae: "VAE", controlnet: "ControlNet", upscale_models: "放大模型"};
    const models = document.createElement("dl");
    models.className = "image-generation-info";
    appendFields(models, (info.models ?? []).map(row => [labels[row.kind] ?? "模型", row.name]));
    if (models.childElementCount) section.append(models);
    return section;
  }

  function imageOperationLabel(item, list) {
    return list === controlList ? controlAssetTitle(item) : imageLabel(item);
  }

  function openDeletion(items, state, list, multiple) {
    if (!items.length) return;
    imageToDelete = {items, state, list, multiple};
    const control = list === controlList || Boolean(items[0].asset_id);
    get("wb-delete-tip").textContent = control ? "删除控制图后无法恢复。" : "图片将移入当前账号的回收站，可在图集恢复。";
    get("image-delete-name").textContent = multiple ? `将删除 ${items.length} 张图片` : imageOperationLabel(items[0], list);
    deleteStatus.textContent = "";
    deleteDialog.showModal();
  }

  function confirmImageDeletion(item, state, list = activeImageList()) {
    openDeletion([item], state, list, false);
  }

  function openListItem(item, list) {
    if (item.asset_id) {
      if (dialog.open) dialog.close();
      controlPreviewAsset.replaceChildren();
      controlPreview.showModal();
      showControlAsset(item, controlPreviewAsset, () => controlPreview.open);
    } else {
      openOriginal(item, item.state || list.state, {list});
    }
  }

  async function openOriginal(item, state, { readOnly = false, list = null } = {}) {
    const version = ++originalVersion;
    openedImage = { item, state, list, readOnly, loading: true, reviewing: false, seed: item.generation?.seed };
    if (!dialog.open) generationSection.open = !compactDetail.matches;
    detailScroll.scrollTop = 0;
    originalPageToggle.setAttribute("aria-expanded", "false");
    renderOriginalControls();
    original.hidden = true;
    original.removeAttribute("src");
    protectPreview(originalMedia);
    let mediaItem = item;
    original.onclick = () => { if (original.src) magnify(original.src, {...mediaItem, state}); };
    originalStatus.textContent = "正在加载原图…";
    const generation = get("image-generation-info");
    const overview = get("image-detail-summary");
    const extra = get("image-detail-extra");
    const editor = get("image-annotation-editor");
    editor.replaceChildren();
    generation.hidden = false;
    renderGeneration(generation, item);
    overview.replaceChildren();
    extra.replaceChildren();
    inherited.replaceChildren();
    inheritStatus.hidden = true;
    const query = { id: item.id, ...(state ? {state} : {}) };
    const detailsRequest = bridge.apiGet("studio/images/details", query).then(detail => {
      if (version !== originalVersion || !dialog.open) return;
      openedImage.seed ??= detail.generation?.seed;
      openedImage.canInherit = detail.can_inherit;
      openedImage.inheritance = detail.inheritance;
      openedImage.portableStages = detail.inherited_stages;
      renderOriginalControls();
      if (detail.rating && detail.rating !== mediaItem.rating) {
        mediaItem = {...item, rating: detail.rating};
        if (!original.hidden) protectPreview(originalMedia, mediaItem);
      }
      if (!item.generation && detail.generation) renderLinkedImages(detail);
      const showInfo = () => {
        generation.hidden = false;
        renderGeneration(generation, detail);
        if (readOnly || !state) return;
        const edit = document.createElement("button");
        edit.type = "button";
        edit.className = "image-edit-info";
        edit.textContent = "编辑信息";
        editor.replaceChildren();
        if (Object.keys(detail.manual ?? {}).length) {
          const raw = document.createElement("details");
          const summary = document.createElement("summary");
          summary.textContent = "查看原始记录";
          const dl = document.createElement("dl");
          dl.className = "image-generation-info";
          appendFields(dl, generationFields({generation:detail.generation}));
          raw.append(summary, dl);
          editor.append(raw);
        }
        editor.append(edit);
        edit.onclick = () => {
          generation.hidden = true;
          editAnnotations({container:editor, detail, state, bridge, workflows:workflows(), loadPresetAccounts,
            cancel:showInfo, saved(result) {
              galleryFilters.resetOptions();
              resourceFilters.resetOptions();
              if (version === originalVersion && dialog.open) {
                Object.assign(detail, result);
                showInfo();
                notify("图片信息已保存");
              }
              if (list && !list.panel.hidden) void refreshList(list, list.page, {keepPreview:true});
            },
          });
        };
      };
      showInfo();
      const time = detail.created ?? detail.file_modified;
      for (const [label, value] of [
        ...(Number.isFinite(time) ? [[detail.created == null ? "文件修改时间" : "生成时间", formatImageTime(time)]] : []),
        ["分辨率", [detail.width, detail.height].filter(Boolean).join(" × ")],
        ["格式与大小", [detail.format, Number.isFinite(detail.size) ? (detail.size / 1048576).toFixed(2) + " MB" : ""].filter(Boolean).join(" · ")],
      ]) {
        if (!value) continue;
        const metric = document.createElement("div");
        appendFields(metric, [[label, value]]);
        overview.append(metric);
      }
      const facts = document.createElement("dl");
      facts.className = "image-generation-info image-technical-info";
      appendFields(facts, [
        ["文件名", detail.name],
        ["任务编号", detail.generation && !detail.id?.startsWith("manual:") ? detail.id : detail.original_task],
        ["SHA-256", detail.sha256],
      ]);
      appendPrompts(extra, detail.prompts);
      const sampling = samplingDetails(detail.generation);
      if (sampling) extra.append(sampling);
      const features = optionalFeatures(detail.generation?.task_features);
      if (features) extra.append(features);
      if (facts.childElementCount) {
        const section = document.createElement("details");
        section.className = "image-detail-section";
        const title = document.createElement("summary");
        title.textContent = "文件信息";
        section.append(title, facts);
        extra.append(section);
      }
      if (openedImage.inheritance?.length || openedImage.portableStages?.length) {
        renderInheritedStages(openedImage);
        return;
      }
      for (const [index, source] of (detail.generation?.inherited ?? []).entries()) {
        const section = document.createElement("details");
        section.className = "image-detail-section";
        const title = document.createElement("summary");
        title.textContent = index ? "上游生成信息" : "参考图生成信息";
        const fields = document.createElement("dl");
        fields.className = "image-generation-info";
        appendFields(fields, generationFields({generation: source}));
        section.append(title, fields);
        inherited.append(section);
      }
    }).catch(error => {
      if (version === originalVersion && dialog.open) extra.textContent = error.message;
    });
    if (!dialog.open) dialog.showModal();
    function renderLinkedImages(image) {
      const controls = image.generation?.controlnets ?? [];
      const refinement = image.generation?.refinement;
      const current = () => dialog.open && version === originalVersion;
      originalControls.replaceChildren();
      originalControls.hidden = !controls.length && !refinement;
      originalControls.parentElement.classList.toggle("has-control-pair", !originalControls.hidden);
      get("image-original-title").textContent = refinement ? "图片详情 · 细化与原图" : controls.length ? "图片详情 · 生成图与控制图" : "图片详情";
      if (refinement) showRefinementInput(image, originalControls, current);
      if (!controls.length) return;
      const panel = document.createElement("div");
      originalControls.append(panel);
      let index = 0;
      const previous = document.createElement("button");
      const next = document.createElement("button");
      const count = document.createElement("span");
      if (controls.length > 1) {
        const navigation = document.createElement("nav");
        navigation.className = "control-image-pages";
        navigation.setAttribute("aria-label", "控制图翻页");
        count.setAttribute("aria-live", "polite");
        previous.type = next.type = "button";
        previous.textContent = "上一张";
        next.textContent = "下一张";
        previous.onclick = () => render(index - 1);
        next.onclick = () => render(index + 1);
        navigation.append(previous, count, next);
        originalControls.insertBefore(navigation, panel);
      }
      function render(page) {
        index = page;
        previous.disabled = page === 0;
        next.disabled = page === controls.length - 1;
        count.textContent = `${page + 1} / ${controls.length}`;
        panel.replaceChildren();
        showControlAsset(controls[page], panel, current);
      }
      render(0);
    }
    renderLinkedImages(item);
    try {
      const { src } = await bridge.apiGet("studio/images/file", { ...query, original: "1" });
      if (readOnly && item.rating !== "SFW" && item.rating !== "NSFW") await detailsRequest;
      if (version !== originalVersion || !dialog.open) return;
      protectPreview(originalMedia, mediaItem);
      original.src = src;
      original.alt = imageLabel(mediaItem);
      original.hidden = false;
      if (originalStatus.textContent === "正在加载原图…") originalStatus.textContent = "";
    } catch (error) {
      if (version === originalVersion && dialog.open && originalStatus.textContent === "正在加载原图…") {
        originalStatus.textContent = error.message;
      }
    } finally {
      if (version === originalVersion && dialog.open) {
        openedImage.loading = false;
        renderOriginalControls();
      }
    }
  }

  function card(item, list) {
    const state = item.state || list.state;
    const key = `${state}:${item.id}`;
    const existing = cards.get(key);
    if (existing && existing.dataset.list === list.state &&
        existing.dataset.rating === item.rating && existing.dataset.generation === JSON.stringify(item.generation ?? null)) {
      const media = existing.firstElementChild;
      nsfwPreviews.get(media)?.();
      return existing;
    }
    if (existing) previews.unobserve(existing.querySelector("img"));
    const frame = document.createElement("article");
    frame.className = "review-card";
    frame.dataset.list = list.state;
    frame.dataset.orderItem = item.id;
    frame.dataset.generation = JSON.stringify(item.generation ?? null);
    frame.dataset.rating = item.rating;
    const preview = document.createElement("button");
    preview.type = "button";
    preview.className = "review-preview";
    preview.title = imageLabel(item);
    preview.setAttribute("aria-label", `查看${item.generation ? `第 ${item.index} 张图片` : (item.name || "图片")}的详情`);
    const image = document.createElement("img");
    image.alt = "";
    image.dataset.image = item.id;
    image.dataset.state = state;
    image.draggable = false;
    image.decoding = "async";
    preview.append(image);
    preview.addEventListener("click", () => {
      if (batch.active && batch.list === list) selectBatchItem(item);
      else openOriginal(item, state, { list });
    });
    const footer = document.createElement("div");
    footer.className = "review-card-footer";
    const caption = document.createElement("div");
    caption.className = "review-card-caption";
    const label = document.createElement("span");
    label.className = "review-card-rating";
    label.dataset.rating = item.rating;
    label.textContent = item.rating;
    caption.append(label);
    if (item.family) caption.append(familyBadge(item.family));
    const date = new Date((item.created ?? item.file_modified) * 1000);
    if (Number.isFinite(date.getTime())) {
      const time = document.createElement("time");
      time.dateTime = date.toISOString();
      time.title = `${item.created == null ? "文件修改时间" : "生成时间"} ${formatImageTime(date.getTime() / 1000)}`;
      time.textContent = cardDate.format(date);
      caption.append(time);
    }
    footer.append(caption);
    const info = item.generation;
    const title = document.createElement("strong");
    title.className = "review-card-title";
    title.textContent = info?.workflow ? workflowTitle(info.workflow) : (item.name || `图 ${item.index}`);
    title.title = item.name || title.textContent;
    footer.append(title);
    const summary = [info?.preset?.name, info?.workflow_config, ...(info?.loras ?? []).map(row => loraLabel(row.name))]
      .filter(Boolean);
    if (summary.length) {
      const line = document.createElement("small");
      line.className = "image-generation-summary";
      line.textContent = [...new Set(summary)].join(" · ");
      line.title = line.textContent;
      footer.append(line);
    }
    const actions = document.createElement("div");
    if (item.generation?.refinement) {
      const badge = document.createElement("small"); badge.className = "pill";
      badge.textContent = "已关联原图"; footer.append(badge);
    }
    actions.className = "review-card-actions";
    for (const [name, title] of [["favourite", "收藏"], ["pass", "Pass"]]) {
      const destination = imageDestination(state, name);
      if (state === destination) continue;
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = title;
      button.classList.toggle("primary", name === "favourite" && state.endsWith("unevaluate"));
      button.addEventListener("click", async () => {
        for (const action of actions.children) action.disabled = true;
        try {
          await bridge.apiPost("studio/images", {id: item.id, source: state, state: destination});
          notify(name === "favourite" ? "图片已收藏。" : "图片已移到 Pass。");
          await refreshAfterRemoval([item], state, {list});
        } catch (error) {
          message(error.message, true);
        } finally {
          for (const action of actions.children) action.disabled = false;
        }
      });
      actions.append(button);
    }
    const move = document.createElement("button");
    move.type = "button";
    move.textContent = "移动…";
    move.onclick = () => openResourceMove(item, state, move, list);
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "image-delete-action";
    remove.textContent = "删除";
    remove.onclick = () => confirmImageDeletion(item, state, list);
    actions.append(move, remove);
    footer.append(actions);
    const media = protectThumbnail(preview, item);
    media.dataset.orderHandle = "";
    frame.append(media, footer, viewerButton(list, item));
    addBatchCheckbox(frame, item, item.name || imageLabel(item));
    cards.set(key, frame);
    image.dataset.virtual = "1";
    previews.observe(image);
    return frame;
  }

  function discardOldCards(items, state) {
    const wanted = new Set(items.map((item) => `${item.state || state}:${item.id}`));
    for (const [key, frame] of cards) {
      if (wanted.has(key)) continue;
      previews.unobserve(frame.querySelector("img"));
      cards.delete(key);
    }
  }

  function showList(list, data) {
    discardOldCards(list.items, list.state);
    if (list === galleryList) {
      get("image-gallery-count").textContent = `${data.total ?? list.items.length} 张图片`;
      get("image-gallery-grid").replaceChildren(...list.items.map((item) => card(item, list)));
      get("image-gallery-empty").hidden = list.items.length !== 0;
      return;
    }
    if (data.images) {
      get("image-review-count").textContent = `${data.total ?? list.items.length} 张图片`;
      const grid = document.createElement("div");
      grid.className = "review-grid";
      for (const image of get("image-review-jobs").querySelectorAll("[data-control-asset]")) previews.unobserve(image);
      grid.append(...list.items.map(item => item.asset_id ? controlCard(item, list) : card(item, list)));
      get("image-review-jobs").replaceChildren(grid);
      get("image-review-empty").hidden = Boolean(list.items.length);
      return;
    }
    get("image-review-count").textContent = `${data.total ?? data.jobs.length} 项任务`;
    const groups = data.jobs.map((job) => {
      const group = document.createElement("section");
      group.className = "review-group";
      const title = document.createElement("h3");
      title.textContent = job.id ? workflowTitle(job.workflow) : job.workflow;
      if (job.id) {
        const tag = document.createElement("span");
        tag.className = "review-group-id";
        tag.textContent = `ID ${job.id}`;
        title.append(tag);
      }
      const count = document.createElement("span");
      count.className = "review-group-count";
      count.textContent = `${job.images.length} 张`;
      title.append(count);
      const grid = document.createElement("div");
      grid.className = "review-grid";
      grid.append(...job.images.map((item) => card(item, list)));
      group.append(title, grid);
      return group;
    });
    get("image-review-jobs").replaceChildren(...groups);
    get("image-review-empty").hidden = groups.length !== 0;
  }

  const readImageOrder = (state) => bridge.apiGet("studio/images/order", {state});

  async function refreshList(list, next, { background = false, pick, keepPreview = false, filtering = false, order } = {}) {
    const previewing = () => dialog.open && openedImage?.list === list;
    if (list.panel.hidden || (background && (list.loading || list.orderSaving || list.dragging() || previewing() || viewing?.list === list))) return false;
    const version = ++list.version;
    const preview = openedImage;
    const query = { state: list.state, ...filterQuery() };
    if (list === pendingList) {
      query.family = get("image-review-family").value;
      if (query.family === "control") delete query.filters;
    }
    if (list === galleryList) {
      query.rating = get("image-gallery-rating").value;
      if (query.state === "unevaluate") query.flat = "1";
    }
    list.loading = true;
    list.navigating = !background;
    list.pager(list.page, list.last, list.navigating);
    if (batch.list === list && batch.active) renderBatch();
    if (preview?.list === list) renderOriginalControls();
    try {
      order ??= list === pendingList ? {sort: list.sortInput.value} : await readImageOrder(query.state);
      if (version !== list.version || list.panel.hidden || (background && previewing())) return false;
      query.sort = order.sort;
      const key = pageKey("images", query);
      next ??= readPage(key);
      if (pick) originalStatus.textContent = `正在读取第 ${next} 页…`;
      let data;
      let last;
      for (;;) {
        data = await bridge.apiGet("studio/images", { ...query, page: next });
        if (version !== list.version || list.panel.hidden || (background && previewing())) return false;
        last = data.page_size > 0
          ? Math.max(1, Math.ceil(data.total / data.page_size))
          : data.has_more ? next + 1 : next;
        if (next <= last) break;
        next = last;
      }
      const oldPage = list.page;
      const oldItems = list.items;
      const snapshot = JSON.stringify(data);
      const items = data.images ?? data.jobs.flatMap((job) => job.images);
      if (filtering && snapshot !== list.snapshot && oldItems.length) {
        await prepareFirstTiles(items.filter(item => !item.asset_id).slice(0, 6).map(async item => {
          const {src} = await galleryThumbnail(item.id, item.state || query.state);
          await decodeThumbnail(src);
        }));
        if (version !== list.version || list.panel.hidden) return false;
      }
      list.page = data.page ?? next;
      savePage(key, list.page);
      list.last = last;
      list.sort = query.sort;
      list.sortInput.value = list.sort;
      list.orderRevision = order.revision;
      list.orderNeighbors = data.order_neighbors ?? {};
      if (list === galleryList && !background) {
        const adjacent = list.page < oldPage ? list.page - 1 : list.page + 1;
        prefetch(query, adjacent >= 1 && adjacent <= last ? adjacent : 0,
          () => list.version === version && !list.panel.hidden && !batch.active);
      }
      if (snapshot !== list.snapshot) {
        list.snapshot = snapshot;
        list.items = items;
        const top = window.scrollY;
        showList(list, data);
        window.scrollTo({top, behavior: "instant"});
      }

      if (!keepPreview && dialog.open && openedImage?.list === list) {
        const current = openedImage.item;
        const previousIndex = oldItems.findIndex(({ id }) => id === current.id);
        const staysOnPage = oldPage === list.page;
        const same = staysOnPage && list.items.find(({ id }) => id === current.id);
        const nearby = list.items[Math.min(Math.max(0, previousIndex), list.items.length - 1)];
        const item = pick && preview === openedImage
          ? (pick === "last" ? list.items.at(-1) : list.items[0])
          : same || (staysOnPage ? nearby : list.items.at(-1));
        if (!item) dialog.close();
        else if (pick || JSON.stringify(item) !== JSON.stringify(current)) {
          openListItem(item, list);
        }
      }
      if (!background) message("");
      if (filtering) galleryFilters.report("");
      return true;
    } catch (error) {
      if (version === list.version && !list.panel.hidden && !background) {
        if (pick && dialog.open && openedImage === preview) originalStatus.textContent = error.message;
        else message(error.message, true);
        if (filtering) galleryFilters.report(error.message);
      }
      return false;
    } finally {
      if (version === list.version) {
        list.loading = list.navigating = false;
        list.pager(list.page, list.last, false);
        if (batch.list === list) renderBatch();
        else syncOrderHandles(list);
        if (dialog.open && openedImage?.list === list) renderOriginalControls();
      }
    }
  }

  get("open-pending-reviews").addEventListener("click", () => {
    if (!canOpen()) return;
    showPanel("image-review", get("open-pending-reviews"));
    placeFilters("image-review-filter-slot");
    showBatchContext(pendingList);
    message("");
    pendingList.snapshot = "";
    refreshList(pendingList);
  });
  get("image-review-family").onchange = () => { loadFacets(); refreshList(pendingList, undefined, {filtering: true}); };
  function openImageGallery(state, title, tab) {
    if (galleryList.state !== state) {
      get("image-gallery-grid").replaceChildren();
      get("image-gallery-empty").hidden = true;
      get("image-gallery-thumbnail-status").textContent = "";
      galleryList.page = 1;
      galleryList.last = 0;
      galleryList.items = [];
      galleryList.sort = galleryList.sortInput.value = "newest";
    }
    galleryList.state = state;
    galleryList.snapshot = "";
    get("image-gallery-title").textContent = title;
    get("image-gallery-empty").textContent = `${title}暂无图片。`;
    showPanel("image-gallery", tab);
    placeFilters("image-gallery-filter-slot");
    showBatchContext(galleryList);
    message("");
    refreshList(galleryList);
  }

  for (const tab of get("gallery-list").querySelectorAll("[data-image-gallery]")) {
    const state = tab.dataset.imageGallery;
    const family = state.startsWith("real/") ? "Real" : "Animes";
    tab.onclick = () => { if (canOpen()) openImageGallery(state, `${family} · ${tab.textContent.trim()}`, tab); };
  }
  get("open-repair-gallery").onclick = event => {
    if (canOpen()) openImageGallery("repair", "待修复图集", event.currentTarget);
  };
  for (const tab of resourceTabs) {
    tab.addEventListener("click", () => {
      if (!canOpen()) return;
      const title = `${get("gallery-resource-label").textContent} · ${tab.textContent.trim()}`;
      openImageGallery(tab.dataset.videoResource, title, tab);
    });
  }
  get("image-review-refresh").addEventListener("click", () => {
    loadFacets();
    refreshList(pendingList);
  });
  get("image-gallery-thumbnails").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    const status = get("image-gallery-thumbnail-status");
    const state = galleryList.state;
    button.disabled = true;
    status.textContent = "正在扫描图集并生成缺失缩略图…";
    try {
      const { created, existing, failed } = await bridge.apiPost("studio/images/thumbnails", { state });
      if (state !== galleryList.state) return;
      status.textContent = `新生成 ${created} 张，已有 ${existing} 张，失败 ${failed} 张。`;
      notify(status.textContent);
      if (!gallery.hidden) {
        discardOldCards([], state);
        galleryList.snapshot = "";
        await refreshList(galleryList);
      }
    } catch (error) {
      if (state !== galleryList.state) return;
      status.textContent = error.message;
      if (!gallery.hidden) message(error.message, true);
    } finally {
      button.disabled = false;
    }
  });
  const backfillButton = get("image-gallery-backfill");
  const backfillStatus = get("image-gallery-backfill-status");
  let checkingBackfill = false;
  async function checkMetadataBackfill(start = false) {
    if (checkingBackfill) return;
    checkingBackfill = true;
    backfillButton.disabled = true;
    try {
      let progress = start
        ? await bridge.apiPost("studio/images/metadata-backfill", {})
        : await bridge.apiGet("studio/images/metadata-backfill");
      if (!progress.running && progress.total == null) return;
      const refreshAfter = start || progress.running;
      while (true) {
        const {running, total, written, existing, unavailable, failed, error} = progress;
        const done = written + existing + unavailable + failed;
        backfillStatus.hidden = false;
        backfillStatus.textContent = running && !total ? "正在扫描全部图片图集…"
          : `${running ? `已检查 ${done}/${total} 张` : "补写结束"} · 写入 ${written} · 已有 ${existing} · 跳过 ${unavailable} · 失败 ${failed}${error ? " · " + error : ""}`;
        if (!running) break;
        await new Promise(resolve => setTimeout(resolve, 1500));
        progress = await bridge.apiGet("studio/images/metadata-backfill");
      }
      if (refreshAfter) {
        notify(backfillStatus.textContent, Boolean(progress.error));
        const list = gallery.hidden ? pendingList : galleryList;
        if (!list.panel.hidden) {
          list.snapshot = "";
          discardOldCards([], list.state);
          await refreshList(list, list.page);
        }
        loadFacets();
      }
    } catch (error) {
      backfillStatus.hidden = false;
      backfillStatus.textContent = error.message;
      if (start) notify(error.message, true);
    } finally {
      checkingBackfill = backfillButton.disabled = false;
    }
  }
  get("image-gallery-maintenance").addEventListener("toggle", event => {
    if (event.currentTarget.open) void checkMetadataBackfill();
  });
  backfillButton.addEventListener("click", () => {
    if (confirm("为全部图片图集的旧原图补写元数据？")) void checkMetadataBackfill(true);
  });
  const storageReport = get("image-storage-report");
  const storageStatus = get("image-storage-status");
  const storageScan = get("image-storage-scan");
  const storageMerge = get("image-storage-merge");
  const storageCleanup = get("image-storage-cleanup");
  let storageScanId;
  const storageSize = bytes => `${(bytes / 1048576).toFixed(1)} MiB`;
  async function updateImageStorage(action) {
    storageReport.hidden = false;
    storageMerge.hidden = storageCleanup.hidden = true;
    storageScan.disabled = true;
    storageStatus.textContent = action === "scan" ? "正在检查参考图及引用记录…" : "正在维护图片存储…";
    try {
      let report = await bridge.apiPost("studio/images/storage", {action, scan_id: storageScanId});
      while (report.running) {
        await new Promise(resolve => setTimeout(resolve, 1500));
        report = await bridge.apiGet("studio/images/storage");
      }
      storageScanId = report.scan_id;
      if (report.error) throw new Error(report.error);
      if (action === "scan") {
        storageMerge.hidden = !(report.duplicates || report.snapshots || report.unindexed);
        storageCleanup.hidden = !report.unused;
        storageStatus.textContent = [
          `重复上传 ${report.duplicates} 个，预计释放 ${storageSize(report.duplicate_bytes)}`,
          `旧快照 ${report.snapshots} 个，原占用 ${storageSize(report.snapshot_bytes)}`,
          report.cleanup_error || `无引用素材 ${report.unused} 个，占用 ${storageSize(report.unused_bytes)}`,
        ].join(" · ");
      } else if (action === "merge") {
        const failures = report.failed + report.index_failed + report.snapshot_failed;
        storageStatus.textContent = `已归并 ${report.merged} 个旧文件，释放 ${storageSize(report.released)}。迁移 ${report.snapshots} 个快照，旧目录减少 ${storageSize(report.snapshot_bytes)}。${failures ? ` 失败 ${failures} 项。` : ""}`;
      } else {
        storageStatus.textContent = `已清理 ${report.removed} 个无引用素材，释放 ${storageSize(report.released)}。${report.failed ? ` 失败 ${report.failed} 项。` : ""}`;
      }
    } catch (error) {
      storageStatus.textContent = error.message;
    } finally {
      storageScan.disabled = false;
    }
  }
  storageScan.onclick = () => updateImageStorage("scan");
  storageMerge.onclick = () => {
    if (confirm("归并重复上传并迁移旧参考图快照？旧任务的文件名会保留。")) void updateImageStorage("merge");
  };
  storageCleanup.onclick = () => {
    if (confirm("清理本次扫描中已确认无引用的素材？")) void updateImageStorage("cleanup");
  };
  pendingList.sortInput.onchange = () => refreshList(pendingList, undefined, {filtering: true});
  for (const list of [galleryList]) {
    list.sortInput.addEventListener("change", async () => {
      const {state, sortInput} = list;
      if (list.orderSaving) {
        sortInput.value = list.sort;
        return;
      }
      sortInput.disabled = list.orderSaving = true;
      syncOrderHandles(list);
      try {
        await bridge.apiPost("studio/images/order", {state, sort: sortInput.value});
        if (list.state === state && !list.panel.hidden) await refreshList(list, undefined, {filtering: true});
      } catch (error) {
        if (list.state === state && !list.panel.hidden) message(error.message, true);
      } finally {
        sortInput.disabled = list.orderSaving = false;
        sortInput.value = list.sort || (list === pendingList ? "oldest" : "newest");
        syncOrderHandles(list);
      }
    });
  }
  get("image-gallery-rating").addEventListener("change", () => {
    loadFacets();
    refreshList(galleryList, undefined, {filtering: true});
  });
  function activeImageList() { return pending.hidden ? galleryList : pendingList; }

  async function refreshAfterRemoval(items, state, {
    list = activeImageList(), top = window.scrollY,
  } = {}) {
    if (list.panel.hidden || (list !== pendingList && list.state !== state)) return;
    if (list === controlList) {
      await loadControlGallery(controlPage);
    } else {
      const refreshed = await refreshList(list, list.page);
      if (!refreshed && !list.loading && !list.panel.hidden && (list === pendingList || list.state === state)) {
        for (const {id} of items) cards.get(`${state}:${id}`)?.remove();
        list.snapshot = "";
        if (dialog.open && openedImage?.list === list && items.some(({id}) => id === openedImage.item.id)) dialog.close();
      }
      loadFacets();
    }
    if (!list.panel.hidden && (list === pendingList || list.state === state)) window.scrollTo({top, behavior: "instant"});
  }

  async function changeImages({items, state, list, multiple}, action, destination) {
    if (multiple) {
      return bridge.apiPost("studio/images/batch", {
        kind: list === controlList ? "controls" : "images", ids: items.map(({id}) => id),
        source: state, action, ...(destination ? {destination} : {}),
      });
    }
    const id = items[0].id;
    if (action === "delete") {
      await bridge.apiPost("studio/images/delete", {id, state});
    } else {
      const rating = destination.startsWith("rating:") ? destination.slice(7) : null;
      await bridge.apiPost("studio/images", {
        id, source: state, state: rating ? state : destination, ...(rating ? {rating} : {}),
      });
    }
    return {completed: [id], failed: []};
  }

  async function finishImageChange(operation, action, {completed, failed}, modal, status) {
    const {items, state, list, multiple} = operation;
    const top = window.scrollY;
    const changed = items.filter(({id}) => completed.includes(id));
    const verb = action === "delete" ? "删除" : "移动";
    if (!failed.length) {
      modal.close();
      if (action === "move" && dialog.open && openedImage?.state === state &&
          changed.some(({id}) => id === openedImage.item.id)) dialog.close();
      notify(multiple ? `已${verb} ${changed.length} 张图片。` : `图片已${verb}。`);
    } else {
      const failures = new Map(failed.map(({id, message}) => [id, message]));
      operation.items = items.filter(({id}) => failures.has(id));
      status.textContent = [
        `已${verb} ${changed.length} 张，${failed.length} 张失败。再次确认可重试失败项。`,
        ...operation.items.slice(0, 5).map(item => `${imageOperationLabel(item, list)}：${failures.get(item.id)}`),
        ...(failed.length > 5 ? [`另有 ${failed.length - 5} 张失败。`] : []),
      ].join("\n");
      if (action === "delete") get("image-delete-name").textContent = `将重试 ${operation.items.length} 张图片`;
      else get("video-resource-move-title").textContent = `移动 ${operation.items.length} 张图片`;
    }
    if (multiple && batch.list === list && batch.state === state) {
      for (const {id} of changed) batch.selected.delete(id);
      renderBatch();
    }
    if (changed.length) await refreshAfterRemoval(changed, state, {list, top});
  }

  deleteDialog.addEventListener("cancel", (event) => {
    if (deleteConfirm.disabled) event.preventDefault();
  });
  deleteConfirm.addEventListener("click", async () => {
    if (deleteConfirm.disabled || !imageToDelete) return;
    deleteConfirm.disabled = deleteCancel.disabled = true;
    deleteStatus.textContent = "正在删除…";
    try {
      const result = await changeImages(imageToDelete, "delete");
      await finishImageChange(imageToDelete, "delete", result, deleteDialog, deleteStatus);
    } catch (error) {
      deleteStatus.textContent = error.message;
    } finally {
      deleteConfirm.disabled = deleteCancel.disabled = false;
    }
  });

  let imageToMove;
  function openMove(items, state, list, button, multiple) {
    if (!items.length) return;
    imageToMove = {items, state, list, button, multiple};
    const targets = list === controlList ? [
      ["unevaluated", "待评价控制图"], ["favourite", "收藏控制图"], ["pass", "Pass 控制图"],
    ] : [
      ...["SFW", "NSFW"].filter(rating => items.some(item => item.rating !== rating))
        .map(rating => [`rating:${rating}`, `当前图集 · 转为 ${rating}`]),
      ...[...get("gallery-list").querySelectorAll("[data-image-gallery]")].map(tab => [tab.dataset.imageGallery,
        `${tab.dataset.imageGallery.startsWith("real/") ? "Real" : "Animes"} · ${tab.textContent.trim()}`]),
      ["repair", "待修复"], ...resourceTabs.map(tab => [tab.dataset.videoResource, "视频资源 · " + tab.textContent]),
    ];
    get("video-resource-move-title").textContent = multiple ? `移动 ${items.length} 张图片` : "移动图片";
    resourceDestination.replaceChildren(new Option("请选择", ""), ...targets
      .filter(([destination]) => destination !== state).map(([destination, label]) => new Option(label, destination)));
    resourceMoveStatus.textContent = "";
    resourceMove.showModal();
    resourceDestination.focus({preventScroll: true});
  }

  function openResourceMove(item, state, button, list = activeImageList()) {
    openMove([item], state, list, button, false);
  }

  resourceMoveCancel.addEventListener("click", () => resourceMove.close());
  resourceMove.addEventListener("cancel", (event) => {
    if (resourceMoveConfirm.disabled) event.preventDefault();
  });
  get("video-resource-move-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const destination = resourceDestination.value;
    if (!imageToMove || !destination || resourceMoveConfirm.disabled) return;
    const operation = imageToMove;
    resourceMoveConfirm.disabled = resourceMoveCancel.disabled = resourceDestination.disabled = true;
    resourceMoveStatus.textContent = "正在移动…";
    try {
      const result = await changeImages(operation, "move", destination);
      await finishImageChange(operation, "move", result, resourceMove, resourceMoveStatus);
    } catch (error) {
      resourceMoveStatus.textContent = error.message;
    } finally {
      resourceMoveConfirm.disabled = resourceMoveCancel.disabled = resourceDestination.disabled = false;
      if (operation.button.isConnected && !resourceMove.open) operation.button.focus({preventScroll: true});
    }
  });
  moveOriginal.addEventListener("click", () => {
    if (openedImage && !openedImage.readOnly) openResourceMove(openedImage.item, openedImage.state, moveOriginal);
  });
  deleteOriginal.addEventListener("click", () => {
    if (openedImage && !openedImage.readOnly) confirmImageDeletion(openedImage.item, openedImage.state);
  });
  async function reviewOriginal(state) {
    const preview = openedImage;
    if (!dialog.open || !preview || preview.readOnly || preview.reviewing || preview.loading || preview.list?.navigating) return;
    const { item, state: source } = preview;
    preview.reviewing = true;
    renderOriginalControls();
    originalStatus.textContent = "正在更新图片…";
    try {
      const destination = imageDestination(source, state);
      await bridge.apiPost("studio/images", { id: item.id, state: destination, source });
      if (state === "hd") notify("成品已移入高清图集。");
      else if (source?.endsWith("unevaluate")) notify(state === "favourite" ? "图片已收藏。" : "图片已跳过。");
      else notify(state === "favourite" ? "图片已移到收藏。" : "图片已移到 Pass 图集。");
      if (dialog.open && openedImage === preview && (item.generation?.controlnets?.length || item.generation?.refinement)) {
        preview.removedIndex ??= Math.max(0, preview.list?.items.findIndex(({ id }) => id === item.id) ?? 0);
        preview.state = destination;
        originalStatus.textContent = state === "hd" ? "成品已移入高清图集。" : state === "favourite" ? "生成图已收藏。" : "生成图已移到 Pass。";
        if (preview.list) await refreshList(preview.list, preview.list.page, { keepPreview: true });
        loadFacets();
      } else await refreshAfterRemoval([item], source, {list: preview.list ?? activeImageList()});
    } catch (error) {
      if (dialog.open && openedImage === preview) originalStatus.textContent = error.message;
      else if (preview.list && !preview.list.panel.hidden) message(error.message, true);
    } finally {
      if (dialog.open && openedImage === preview) {
        preview.reviewing = false;
        renderOriginalControls();
      }
    }
  }
  favouriteOriginal.addEventListener("click", () => reviewOriginal("favourite"));
  passOriginal.addEventListener("click", () => reviewOriginal("pass"));
  downloadOriginal.addEventListener("click", () => {
    if (openedImage && !original.hidden) {
      const { item } = openedImage;
      downloadImage(original.src, item.name || item.id, downloadOriginal);
    }
  });
  originalPrev.addEventListener("click", () => stepOriginal(-1));
  originalNext.addEventListener("click", () => stepOriginal(1));
  originalPageToggle.addEventListener("click", () => {
    originalPageToggle.setAttribute("aria-expanded", String(originalPageToggle.getAttribute("aria-expanded") === "false"));
  });
  compactDetail.addEventListener("change", () => {
    generationSection.open = !compactDetail.matches;
    originalPageToggle.setAttribute("aria-expanded", "false");
  });
  dialog.addEventListener("keydown", (event) => {
    if (!openedImage?.list || event.altKey || event.ctrlKey || event.metaKey || event.target.closest("input, select, textarea")) return;
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    stepOriginal(event.key === "ArrowLeft" ? -1 : 1);
  });
  dialog.addEventListener("close", () => {
    if (dialog.open) return;
    originalVersion++;
    openedImage = undefined;
    original.removeAttribute("src");
    protectPreview(originalMedia);
    originalControls.replaceChildren();
  });
  controlPreview.addEventListener("close", () => {
    if (!controlPreview.open) controlPreviewAsset.replaceChildren();
  });
  let checkingOrder = false;
  async function syncVisibleImageOrder() {
    if (!canOpen() || document.hidden || checkingOrder) return;
    checkingOrder = true;
    try {
      if (resourcePicker.open) {
        const request = resourceRequest;
        const source = resourceGallery.value;
        const [kind, state] = splitGallerySource(source);
        const version = resourceVersion;
        if (request && request.source !== "input" && kind === "images" && !resourceList.inert
            && resourcePreview.hidden && !lightbox.open) {
          const order = await readImageOrder(state);
          if (version === resourceVersion && resourcePicker.open && resourcePreview.hidden && !lightbox.open
              && source === resourceGallery.value && order.revision !== request.orderRevision) {
            await loadResources(order.sort === request.sort ? request.page : undefined, order);
          }
        }
      } else if (!pending.hidden || !gallery.hidden) {
        const list = pending.hidden ? galleryList : pendingList;
        const {state, version} = list;
        if (list.loading || list.orderSaving || list.dragging() || dialog.open) return;
        const order = await readImageOrder(state);
        if (version !== list.version || list.panel.hidden || state !== list.state || resourcePicker.open
            || list.loading || list.orderSaving || list.dragging() || dialog.open) return;
        if (list === pendingList || order.revision !== list.orderRevision) {
          await refreshList(list, order.sort === list.sort ? list.page : undefined, {background: true, filtering: true, order});
        }
      }
    } catch { /* A background check can retry on the next interval. */ }
    finally { checkingOrder = false; }
  }
  setInterval(syncVisibleImageOrder, 5000);
  window.addEventListener("focus", syncVisibleImageOrder);
  document.addEventListener("visibilitychange", syncVisibleImageOrder);
  return { mask: () => mask, pickFavourite, pickResource, openOriginal, previews, magnify,
    referenceDraft() {
      return {id: referenceId.value, label: referenceLabel, mask, files: [...referenceFile.files].map(file => ({
        file, origin: referenceOrigins.get(file),
      }))};
    },
    restoreReference(draft) {
      const files = new DataTransfer();
      for (const {file, origin} of draft?.files ?? []) {
        files.items.add(file);
        if (origin) referenceOrigins.set(file, origin);
      }
      referenceFile.files = files.files;
      referenceId.value = draft?.id ?? "";
      referenceOrigin = null;
      updateReference(draft?.label ?? "", null, {silent: true, savedMask: draft?.mask ?? null});
    },
    referenceOrigin(file = referenceFile.files[0]) {
      const origin = referenceOrigins.get(file) ?? (referenceOrigin?.file === file ? referenceOrigin : null);
      return origin ? {id: origin.id, state: origin.state, ...(origin.sha256 ? {sha256: origin.sha256} : {})} : null;
    } };
}
