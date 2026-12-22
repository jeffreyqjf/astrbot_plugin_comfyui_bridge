import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";

async function load(file) {
  const src = await readFile(new URL("../views/workbench/" + file, import.meta.url));
  return import("data:text/javascript;base64," + src.toString("base64"));
}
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
const {galleryLoader} = await load("gallery_loading.js");
let calls = 0;
const bridge = meter(Object.freeze({apiGet: async () => { calls++; return {src: "test"}; }}));
const loader = galleryLoader(bridge);
await Promise.all([loader.galleryThumbnail("a","pass"), loader.galleryThumbnail("a","pass")]);
assert.equal(calls, 1);
await loader.galleryThumbnail("a","favourite");
assert.equal(calls, 2);
console.log("PASS: comparison, task estimates, bridge timing and thumbnail coalescing");
