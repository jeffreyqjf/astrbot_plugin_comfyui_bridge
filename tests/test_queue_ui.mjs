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

{
  const versions = {
    replaceChildren(...rows) { this.rows = rows; },
    querySelectorAll() { return this.rows; },
    addEventListener(name, handler) { this[name] = handler; },
  };
  const project = {replaceChildren() {}};
  const entries = ["a", "b", "style"].map(id => ({
    id, category: id === "style" ? "S" : "C",
    versions: [{id: "100"}, {id: "200"}, {id: "300", registered: false}, {id: "400", trashed: true}],
  }));
  const context = {
    get, Option: function () {}, queueStepProject: project, queueStepVersions: versions,
    queueStepSelection: {id: "", versions: []}, queueLoraEntries: entries,
    queueLoras: new Map(entries.map(row => [row.id, {}])),
    trainingCheckbox: (v, checked) => ({value: v.id, checked}),
  };
  runInNewContext(section("function renderQueueStepSweep(", "let queueLoraReading;"), context);
  const selected = () => Array.from(context.queueStepSelection.versions);
  context.renderQueueStepSweep(true);
  assert.deepEqual(selected(), ["100", "200"]);
  versions.rows[0].checked = false;
  versions.change();
  context.renderQueueStepSweep(true);
  assert.deepEqual(selected(), ["200"]);
  get("queue-lora-step-all").onclick();
  get("queue-lora-step-all").onclick();
  context.renderQueueStepSweep(true);
  assert.deepEqual(selected(), []);
  project.value = "b";
  project.onchange();
  assert.deepEqual(selected(), ["100", "200"]);
  project.value = "style";
  project.onchange();
  assert.deepEqual(selected(), []);
  console.log("PASS: character step defaults, exclusions and manual changes");
}

{
  const copy = await readFile(new URL("../views/workbench/image_task_copy.js", import.meta.url), "utf8");
  const code = copy.slice(copy.indexOf("function fieldValue("), copy.indexOf("export function mountImageTaskCopy"))
    + copy.slice(copy.indexOf("  function changeRows("), copy.indexOf("  function renderChanges("));
  const {splitPreset, changeRows} = runInNewContext(code + "\n({splitPreset, changeRows})");
  const preset = {account:"a", id:"1", digest:"saved", positive:"old"};
  assert.equal(splitPreset("old, sky", "", preset, preset), "sky");
  assert.equal(splitPreset("prefix, old, sky", "", preset, preset), null);
  assert.equal(splitPreset("manual", "", preset, preset), null);
  assert.equal(splitPreset("old, sky", "", preset, {...preset, digest:"edited"}), null);
  const fields = new Map();
  for (const [key, kind, value] of [["seed", "INT", "9223372036854775807"], ["prompt", "STRING", "a\r\nb"],
    ["strength", "FLOAT", 0.75], ["lora", "select", "first"]]) {
    const original = kind === "select" ? "0" : String(value).replaceAll("\r", "");
    fields.set(key, {field: {kind, value, choices: ["first", "second"]}, original, undo: {},
      input: {value: original, valueAsNumber: Number(value)}});
  }
  assert.equal(changeRows({fields}).length, 0);
  fields.get("lora").input.value = "1";
  assert.deepEqual(Array.from(changeRows({fields}), row => [row.key, row.value]), [["lora", "second"]]);
  assert.equal(fields.get("strength").undo.hidden, true);
  console.log("PASS: preset replacement and single-field copy without seed or newline drift");
}
