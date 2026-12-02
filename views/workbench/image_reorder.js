const embeddedView = node => Boolean(node.ownerDocument.defaultView.AstrBotPluginView);

export function setImageReorderEnabled(handle, enabled) {
  handle.toggleAttribute("data-order-enabled", enabled);
  handle.draggable = enabled && !embeddedView(handle);
}

function edgeStep(position, start, end) {
  if (position < start || position >= end) return 0;
  const edge = Math.min(42, (end - start) / 3);
  const before = position - start;
  const after = end - position;
  if (before < edge) return -Math.ceil((edge - before) / 3);
  return after < edge ? Math.ceil((edge - after) / 3) : 0;
}

export function mountImageReorder(container, {canMove, move, boundary}) {
  let source;
  let target;

  function mark(next) {
    if (target?.node === next?.node && target?.placement === next?.placement) return;
    if (target) delete target.node.dataset.dropPlacement;
    if (next) next.node.dataset.dropPlacement = next.placement;
    target = next;
  }

  function finish() {
    source?.classList.remove("image-order-moving");
    source = null;
    mark(null);
  }

  function begin(tile) {
    finish();
    source = tile;
    source.classList.add("image-order-moving");
  }

  function destination(element, clientX) {
    if (!source || !canMove() || !element || !container.contains(element)) return null;
    const tile = element.closest("[data-order-item]");
    if (!tile) return boundary?.(element);
    if (tile === source) return null;
    const rect = tile.getBoundingClientRect();
    return {
      node: tile, id: tile.dataset.orderItem,
      placement: clientX < rect.left + rect.width / 2 ? "before" : "after",
    };
  }

  function drop(next) {
    const id = source?.dataset.orderItem;
    finish();
    if (next && id) move(id, next);
  }

  if (embeddedView(container)) {
    // The AstrBot view is a sandboxed iframe. Keep the gesture and its data in this document.
    const document = container.ownerDocument;
    const view = document.defaultView;
    let press;
    let frame = 0;
    let suppressClick = false;

    function endGesture() {
      const pointer = press?.id;
      press = null;
      if (frame) view.cancelAnimationFrame(frame);
      frame = 0;
      if (pointer !== undefined && container.hasPointerCapture(pointer)) container.releasePointerCapture(pointer);
    }

    function cancel() {
      endGesture();
      finish();
    }

    function scrollAtEdge() {
      frame = 0;
      if (!press || !canMove()) return;
      const page = document.scrollingElement;
      const bounds = container.getBoundingClientRect();
      const horizontal = container.scrollWidth > container.clientWidth
        ? edgeStep(press.x, Math.max(0, bounds.left), Math.min(view.innerWidth, bounds.right)) : 0;
      const vertical = edgeStep(press.y, 0, view.innerHeight);
      const x = container.scrollLeft;
      const y = page.scrollTop;
      if (horizontal) container.scrollLeft += horizontal;
      if (vertical) page.scrollTop += vertical;
      if (x !== container.scrollLeft || y !== page.scrollTop) {
        mark(destination(document.elementFromPoint(press.x, press.y), press.x));
        frame = view.requestAnimationFrame(scrollAtEdge);
      }
    }

    container.addEventListener("pointerdown", event => {
      if (!event.isPrimary || event.pointerType !== "mouse" || event.button !== 0) return;
      cancel();
      suppressClick = false;
      const handle = event.target.closest("[data-order-handle][data-order-enabled]");
      if (!handle || !canMove()) return;
      press = {id: event.pointerId, x: event.clientX, y: event.clientY, tile: handle.closest("[data-order-item]")};
    });

    view.addEventListener("pointermove", event => {
      if (event.pointerId !== press?.id) return;
      if (!(event.buttons & 1) || !canMove() || !press.tile.isConnected) { cancel(); return; }
      if (!source) {
        if (Math.hypot(event.clientX - press.x, event.clientY - press.y) < 6) return;
        container.setPointerCapture(event.pointerId);
        begin(press.tile);
        suppressClick = true;
      }
      press.x = event.clientX;
      press.y = event.clientY;
      event.preventDefault();
      mark(destination(document.elementFromPoint(press.x, press.y), press.x));
      if (!frame) frame = view.requestAnimationFrame(scrollAtEdge);
    }, true);

    view.addEventListener("pointerup", event => {
      if (event.pointerId !== press?.id || event.button !== 0) return;
      const next = destination(document.elementFromPoint(event.clientX, event.clientY), event.clientX);
      endGesture();
      drop(next);
    }, true);

    const cancelPointer = event => { if (event.pointerId === press?.id) cancel(); };
    view.addEventListener("pointercancel", cancelPointer);
    container.addEventListener("lostpointercapture", cancelPointer);
    view.addEventListener("blur", cancel);
    view.addEventListener("keydown", event => {
      if (event.key === "Escape" && source) cancel();
    });
    container.addEventListener("click", event => {
      if (!suppressClick || event.detail === 0) return;
      suppressClick = false;
      event.preventDefault();
      event.stopImmediatePropagation();
    }, true);
  } else {
    container.addEventListener("dragstart", event => {
      if (!event.target.matches("[data-order-handle]")) return;
      if (!canMove()) { event.preventDefault(); return; }
      begin(event.target.closest("[data-order-item]"));
      event.dataTransfer.effectAllowed = "move";
      event.dataTransfer.setData("text/plain", "image");
    });

    container.addEventListener("dragover", event => {
      const next = destination(event.target, event.clientX);
      mark(next);
      if (!next) return;
      event.preventDefault();
      event.dataTransfer.dropEffect = "move";
    });

    container.addEventListener("dragleave", event => {
      if (target && !target.node.contains(event.relatedTarget)) mark(null);
    });

    container.addEventListener("drop", event => {
      const next = destination(event.target, event.clientX);
      if (next) event.preventDefault();
      drop(next);
    });

    container.addEventListener("dragend", finish);
  }
  return () => Boolean(source);
}
