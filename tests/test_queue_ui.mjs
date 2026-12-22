import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import {runInNewContext} from "node:vm";

const source = await readFile(new URL("../views/workbench/app.js", import.meta.url), "utf8");
const html = await readFile(new URL("../views/workbench/index.html", import.meta.url), "utf8");
const nodes = new Map();
function get(id) {
  assert.ok(html.includes('id="' + id + '"'), id);
  if (!nodes.has(id)) nodes.set(id, {
    value: "", open: true, addEventListener(name, handler) { this[name] = handler; },
    setAttribute() {}, removeAttribute() {},
  });
  return nodes.get(id);
}
function section(start, end) {
  const i = source.indexOf(start), j = source.indexOf(end, i);
  assert.ok(i >= 0 && j > i);
  return source.slice(i, j);
}
let visible;
const queueJobs = Array.from({length: 35}, (_, i) => ({
  id: String(i), workflow: "demo", seed: String(200 + i),
  state: i === 34 ? "running" : i === 2 ? "failed" : "completed",
  outputs: ["folder/file-" + i + ".png"],
}));
runInNewContext(section("const recentState =", "function updateQueueJobs"), {
  get, queueJobs, activeQueueJob: job => job.state === "running",
  renderQueueJobs: (_, jobs) => { visible = jobs; },
  workflowTitle: name => name, pageKey: x => x, savePage() {}, readPage: () => 1,
});
get("queue-recent-disclosure").toggle();
assert.equal(visible.length, 10);
assert.equal(visible[0].id, "33");
get("recent-next").onclick();
assert.equal(visible[0].id, "23");
get("recent-state").value = "failed";
get("recent-state").onchange();
assert.equal(visible[0].id, "2");
get("recent-search").value = "FILE-2.PNG";
get("recent-search").oninput();
assert.equal(visible.length, 1);
get("recent-search").value = "folder";
get("recent-search").oninput();
assert.equal(visible.length, 0);

let calls = 0, release;
runInNewContext(section("let preparingTask =", "async function submitTask"), {
  get, queueWriting: false, applyingQueuePreset: false, queueConfigError: "",
  queueWorkflow: {value: "demo", options: ["demo"]}, queueConfig: {value: "A"},
  submitTask() { calls++; return new Promise(resolve => { release = resolve; }); },
});
const event = {preventDefault() {}};
const first = get("queue-form").submit(event);
await get("queue-form").submit(event);
assert.equal(calls, 1);
assert.equal(get("queue-add").disabled, true);
release();
await first;
assert.equal(get("queue-add").disabled, false);
console.log("PASS: recent queue search, pagination, and duplicate submission guard");
