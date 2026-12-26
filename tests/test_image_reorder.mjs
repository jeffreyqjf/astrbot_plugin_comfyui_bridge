import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

const source = await readFile(new URL("../views/workbench/image_reorder.js", import.meta.url), "utf8");
const {mountImageReorder, setImageReorderEnabled} = await import(
  "data:text/javascript;base64," + Buffer.from(source).toString("base64")
);

function fixture(embedded) {
  const frames = new Map();
  const window = mock({AstrBotPluginView: embedded ? {} : null, innerWidth: 400, innerHeight: 500,
    requestAnimationFrame(callback) { frames.set(1, callback); return 1; },
    cancelAnimationFrame(id) { frames.delete(id); }});
  const page = {scrollTop: 0};
  let hit;
  const document = {defaultView: window, scrollingElement: page, elementFromPoint: () => hit};
  let captured = null;
  const container = mock({ownerDocument: document, scrollLeft: 0, scrollWidth: 800, clientWidth: 400,
    contains: node => Boolean(node?.within), getBoundingClientRect: () => ({left: 0, right: 400}),
    setPointerCapture(id) { captured = id; }, hasPointerCapture: id => captured === id,
    releasePointerCapture() { captured = null; }});
  function tile(id, left) {
    const classes = new Set();
    const card = {dataset: {orderItem: id}, isConnected: true, getBoundingClientRect: () => ({left, width: 100}),
      classList: {add: name => classes.add(name), remove: name => classes.delete(name)}, classes,
      contains: child => child?.closest("[data-order-item]") === card};
    const enabled = new Set();
    const handle = {ownerDocument: document, within: true, matches: selector => selector === "[data-order-handle]",
      toggleAttribute: (attribute, on) => on ? enabled.add(attribute) : enabled.delete(attribute),
      closest: selector => selector === "[data-order-item]" ? card : enabled.has("data-order-enabled") ? handle : null};
    setImageReorderEnabled(handle, true);
    return {card, handle};
  }
  const first = tile("first", 0), second = tile("second", 100);
  const next = {dataset: {}, within: true, closest: () => null, contains: () => false};
  let enabled = true;
  const moves = [];
  const active = mountImageReorder(container, {
    canMove: () => enabled,
    boundary: el => el === next ? {node: next, id: "next-page", placement: "after", page: 2} : null,
    move: (id, {id: anchor, placement, page}) => moves.push({id, anchor, placement, page}),
  });
  return {window, document, container, first, second, next, frames, active, moves,
    hit: tile => { hit = tile; }, enabled: value => { enabled = value; }};
}

function mock(properties) {
  const listeners = new Map();
  return {
    ...properties,
    addEventListener(name, handler) { listeners.set(name, handler); },
    dispatch(name, properties = {}) {
      const event = {
        button: 0, buttons: 1, pointerId: 1, isPrimary: true, pointerType: "mouse",
        clientX: 40, clientY: 90, detail: 1, dataTransfer: {setData() {}},
        preventDefault() { this.defaultPrevented = true; },
        stopImmediatePropagation() { this.propagationStopped = true; },
        ...properties,
      };
      listeners.get(name)?.(event);
      return event;
    },
  };
}

const embedded = fixture(true);
const {window, container, first, second, frames} = embedded;
assert.equal(first.handle.draggable, false);
container.dispatch("pointerdown", {target: first.handle});
window.dispatch("pointermove", {clientX: 42});
window.dispatch("pointerup", {buttons: 0});
assert.equal(container.dispatch("click").defaultPrevented, undefined, "small movement still opens the image");

container.dispatch("pointerdown", {target: first.handle});
embedded.hit(second.handle);
window.dispatch("pointermove", {clientX: 177});
assert.equal(embedded.active(), true);
assert.equal(container.hasPointerCapture(1), true);
assert.equal(second.card.dataset.dropPlacement, "after");
window.dispatch("pointerup", {buttons: 0, clientX: 122});
assert.deepEqual(embedded.moves[0], {id: "first", anchor: "second", placement: "before", page: undefined});
assert.equal(embedded.active(), false);
assert.equal(container.hasPointerCapture(1), false);
assert.equal(second.card.dataset.dropPlacement, undefined);
assert.equal(frames.size, 0);
assert.equal(container.dispatch("click", {detail: 0}).defaultPrevented, undefined, "keyboard activation is preserved");
assert.equal(container.dispatch("click").propagationStopped, true, "releasing a drag does not open the image");

container.dispatch("pointerdown", {target: second.handle});
embedded.hit(embedded.next);
window.dispatch("pointermove", {clientX: 397, clientY: 497});
frames.get(1)();
assert(container.scrollLeft > 0);
assert(embedded.document.scrollingElement.scrollTop > 0);
window.dispatch("pointerup", {buttons: 0, clientX: 397, clientY: 497});
assert.deepEqual(embedded.moves[1], {id: "second", anchor: "next-page", placement: "after", page: 2});

container.dispatch("pointerdown", {target: first.handle});
window.dispatch("pointermove", {clientX: 77});
window.dispatch("pointercancel");
assert.equal(embedded.active(), false);
assert.equal(first.card.classes.size, 0);
assert.equal(frames.size, 0);
assert.equal(embedded.moves.length, 2);

container.dispatch("pointerdown", {target: first.handle});
window.dispatch("pointermove", {clientX: 77});
window.dispatch("keydown", {key: "Escape"});
window.dispatch("pointerup", {buttons: 0});
assert.equal(embedded.active(), false);
assert.equal(embedded.moves.length, 2);

embedded.enabled(false);
container.dispatch("pointerdown", {target: first.handle});
window.dispatch("pointermove", {clientX: 120});
assert.equal(embedded.active(), false);

const standalone = fixture(false);
assert.equal(standalone.first.handle.draggable, true);
standalone.container.dispatch("dragstart", {target: standalone.first.handle});
standalone.container.dispatch("dragover", {target: standalone.second.handle, clientX: 110});
standalone.container.dispatch("drop", {target: standalone.second.handle, clientX: 110});
assert.deepEqual(standalone.moves[0], {id: "first", anchor: "second", placement: "before", page: undefined});
console.log("PASS: embedded pointer reorder, click preservation, edge scrolling, cross-page drops, and standalone drag");

{
  const {runInNewContext} = await import("node:vm");
  const review = await readFile(new URL("../views/workbench/image_review.js", import.meta.url), "utf8");
  const start = review.indexOf("  function startViewer(");
  const end = review.indexOf('  for (const [button, list] of [["observe-image-review"', start);
  assert.ok(start >= 0 && end > start);
  const shown = [], messages = [];
  const context = {
    document: {createElement: () => ({setAttribute() {}})},
    viewer: {showModal() {}}, viewing: null, notify: message => messages.push(message),
    showViewerImage() { shown.push(context.viewing.index); },
  };
  runInNewContext(review.slice(start, end), context);
  const list = {items: [{id: "a"}, {id: "b"}]};
  const button = context.viewerButton(list, list.items[1]);
  const click = () => button.onclick({stopPropagation() {}});
  click();
  list.items.reverse();
  click();
  list.items.shift();
  click();
  context.startViewer(list);
  list.loading = true;
  context.startViewer(list);
  assert.deepEqual(shown, [1, 0, 0]);
  assert.equal(messages.length, 2);
  console.log("PASS: viewer follows reordered image and rejects stale selections");
}
