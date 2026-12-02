export function mountImageReorder(container, {canMove, move, boundary}) {
  let source;
  let target;

  function clearTarget() {
    if (target) delete target.node.dataset.dropPlacement;
    target = null;
  }

  function finish() {
    source?.classList.remove("image-order-moving");
    source = null;
    clearTarget();
  }

  function destination(event) {
    if (!source || !canMove()) return null;
    const tile = event.target.closest("[data-order-item]");
    if (!tile) return boundary?.(event.target);
    if (tile === source) return null;
    const rect = tile.getBoundingClientRect();
    return {
      node: tile, id: tile.dataset.orderItem,
      placement: event.clientX < rect.left + rect.width / 2 ? "before" : "after",
    };
  }

  container.addEventListener("dragstart", event => {
    if (!event.target.matches("[data-order-handle]")) return;
    if (!canMove()) { event.preventDefault(); return; }
    finish();
    source = event.target.closest("[data-order-item]");
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer.setData("text/plain", "image");
    source.classList.add("image-order-moving");
  });

  container.addEventListener("dragover", event => {
    const next = destination(event);
    if (target?.node !== next?.node || target?.placement !== next?.placement) {
      clearTarget();
      if (next) next.node.dataset.dropPlacement = next.placement;
      target = next;
    }
    if (!next) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "move";
  });

  container.addEventListener("dragleave", event => {
    if (target && !target.node.contains(event.relatedTarget)) clearTarget();
  });

  container.addEventListener("drop", event => {
    const next = destination(event);
    const id = source?.dataset.orderItem;
    finish();
    if (!next || !id) return;
    event.preventDefault();
    move(id, next);
  });

  container.addEventListener("dragend", finish);
  return () => Boolean(source);
}
