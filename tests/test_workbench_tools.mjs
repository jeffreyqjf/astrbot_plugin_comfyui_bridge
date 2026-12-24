import {runInNewContext} from "node:vm";
import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";

async function load(file) {
  const src = await readFile(new URL("../views/workbench/" + file, import.meta.url));
  return import("data:text/javascript;base64," + src.toString("base64"));
}
const {annotationChanges, displayGeneration} = await load("image_annotations.js");
const recorded = {seed:"1", preset:{name:"day", id:"a", account:"u"}, loras:[{name:"A", model:1, clip:0.5}]};
const changes = annotationChanges(recorded, {...recorded, seed:"18446744073709551615",
  tags:["spring"], loras:[{name:"B", model:0.7, clip:0.5}]});
assert.deepEqual(Object.keys(changes).sort(), ["loras","seed","tags"]);
assert.equal(displayGeneration({generation:recorded, manual:changes}).loras[0].name, "B");
assert.equal(recorded.loras[0].name, "A");
assert.deepEqual(annotationChanges(recorded, {...recorded, tags:[], note:""}), {});
assert.deepEqual(annotationChanges(recorded, {preset:null, loras:[]}), {preset:null, loras:[]});
const {taskLoraRows} = await load("h3_loras.js");
const style = {enabled:true, id:"MiniMaxH3/style", target:"both", strength:"0.9", clip:"0.5"};
assert.deepEqual(taskLoraRows([style, {...style, enabled:false}]), [
  {id:style.id, target:"both", strength:0.9, clip:0.5},
]);
assert.equal(taskLoraRows([{...style, target:"second"}])[0].clip, 0);
assert.throws(() => taskLoraRows([{...style, strength:""}]));
const {comparisonRows, taskSummary, meter} = await load("workbench_tools.js");
const rows = comparisonRows(
  {width: 4, height: 2, generation: {seed: "1"}, prompts: {positive: ["blue"]}},
  {width: 4, height: 2, generation: {seed: "2"}, prompts: {positive: ["red"]}}
);
assert.equal(rows.filter(([,a,b]) => a !== b).length, 2);
const inputs = {"queue-count": {valueAsNumber: 2}, "queue-features": {querySelectorAll: () => []}};
globalThis.document = {getElementById: id => inputs[id] || {selectedOptions: [], value:""}};
const summary = taskSummary({loras: new Map(), entries: [], steps: {versions:["a","b","c"]},
  mode: "steps", usesReference: false, caption: false, inputs:{}});
assert.equal(summary[2][1], "6 个");
const {galleryLoader, prepareFirstTiles} = await load("gallery_loading.js");
const review = await readFile(new URL("../views/workbench/image_review.js", import.meta.url), "utf8");
const start = review.indexOf("const display = async ({entry, thumbnail}");
const end = review.indexOf("const visible =", start);
assert.ok(start >= 0 && end > start);
const display = runInNewContext(review.slice(start, end) + "display", {
  readResourcePreview: async entry => ({src: entry}), kind: "images", state: "pass",
  version: 2, resourceVersion: 2, resourcePicker: {open: true},
});
const tiles = Array.from({length: 6}, (_, i) => ({
  entry: "thumb" + i, thumbnail: {hidden: true, decode: i ? async () => {} : async () => {throw Error("decode");}},
}));
await prepareFirstTiles(tiles.map(row => display(row, true)));
for (const {entry, thumbnail} of tiles) {
  assert.equal(thumbnail.src, entry);
  assert.equal(thumbnail.hidden, false);
}
let calls = 0;
const bridge = meter(Object.freeze({apiGet: async () => { calls++; return {src: "test"}; }}));
const loader = galleryLoader(bridge);
assert.equal(typeof loader.decodeThumbnail, "function");
await Promise.all([loader.galleryThumbnail("a","pass"), loader.galleryThumbnail("a","pass")]);
assert.equal(calls, 1);
await loader.galleryThumbnail("a","favourite");
assert.equal(calls, 2);
console.log("PASS: comparison, task estimates, bridge timing and thumbnail coalescing");
