import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const source = await readFile(new URL("../views/workbench/task_memory.js", import.meta.url), "utf8");
const {createTaskMemory} = await import(`data:text/javascript;base64,${Buffer.from(source).toString("base64")}`);
const inspector = await readFile(new URL("../views/workbench/task_inspect.js", import.meta.url), "utf8");
const {mountTaskPresetVariants, withOutfits} = await import(`data:text/javascript;base64,${Buffer.from(inspector).toString("base64")}`);

test("outfits preserve same-name account edits and never duplicate on import", () => {
  const builtin = withOutfits([]);
  assert.equal(builtin.length, 20);
  assert.equal(new Set(builtin.map(row => row.name)).size, 20);
  assert.ok(builtin.every(row => row.positive && typeof row.negative === "string"));
  const custom = {...builtin[0], positive: "my dress"};
  const result = withOutfits([custom]);
  assert.equal(result.length, 20);
  assert.equal(result[0], custom);
  assert.deepEqual(withOutfits(result), result);
});

test("failed workflow memory does not block other scopes or repeat the same warning", async () => {
  const saved = new Map();
  const warnings = [];
  let unavailable = true;
  const memory = createTaskMemory({
    async apiPost(path, {key, value}) {
      assert.equal(path, "studio/task-memory");
      if (key === "workflow:anima" && unavailable) throw new Error("暂时无法保存");
      saved.set(key, value);
    },
  }, message => warnings.push(message));

  memory.save("workflow:anima", {featureOverrides: {role_ref_kv: true}});
  memory.save("global", {mode: "simple"});
  await memory.flush();
  assert.deepEqual(saved.get("global"), {mode: "simple"});
  assert.deepEqual(warnings, ["任务记忆保存失败。暂时无法保存"]);

  await memory.flush();
  assert.equal(warnings.length, 1);

  unavailable = false;
  const latest = {featureOverrides: {role_ref_kv: false}, "lora-preset:test": "outline"};
  memory.save("workflow:anima", latest);
  await memory.flush();
  assert.deepEqual(saved.get("workflow:anima"), latest);
});

test("a new value arriving during a failed write is saved and stays current", async () => {
  let failFirst;
  const writes = [];
  const warnings = [];
  const memory = createTaskMemory({
    apiPost(_path, {value}) {
      writes.push(value);
      if (writes.length === 1) return new Promise((_resolve, reject) => { failFirst = reject; });
      return Promise.resolve();
    },
  }, message => warnings.push(message));

  memory.save("workflow:anima", {config: "previous"});
  const writing = memory.flush();
  memory.save("workflow:anima", {config: "current"});
  failFirst(new Error("connection interrupted"));
  await writing;
  await memory.flush();
  assert.deepEqual(writes, [{config: "previous"}, {config: "current"}]);
  assert.deepEqual(warnings, []);
});

test("secondary presets append or replace both fields without duplicating the prior preset after restoring", () => {
  globalThis.Option = class { constructor(label, value) { Object.assign(this, {label, value}); } };
  const container = {};
  const select = {replaceChildren() {}};
  const modes = [{value: "append", checked: false}, {value: "replace", checked: true}];
  const modeControl = {querySelectorAll: () => modes};
  const positive = {value: "portrait,", maxLength: 50};
  const negative = {value: "clutter\n", maxLength: 50};
  const rows = [
    {name: "A", positive: "sailor uniform", negative: "coat"},
    {name: "B", positive: "cardigan", negative: ""},
    {name: "Long", positive: "x".repeat(49), negative: ""},
  ];
  const errors = [];
  const presets = mountTaskPresetVariants({
    container, select, modeControl, positive, negative, onChange() {}, reportError: error => errors.push(error),
  });
  const choose = name => { select.value = name; select.onchange(); };
  presets.setRows(rows, true);
  presets.restore({mode: "append"});
  choose("A");
  assert.deepEqual([positive.value, negative.value], ["portrait, sailor uniform", "clutter\ncoat"]);
  const saved = presets.selection;
  presets.setRows([], false);
  presets.setRows(rows, true, saved);
  choose("B");
  assert.deepEqual([positive.value, negative.value], ["portrait, cardigan", "clutter\n"]);
  choose("Long");
  assert.equal(errors.length, 1);
  assert.equal(select.value, "B");
  choose("");
  assert.deepEqual([positive.value, negative.value], ["portrait,", "clutter\n"]);
  presets.restore({mode: "replace"});
  choose("B");
  assert.deepEqual([positive.value, negative.value], ["cardigan", ""]);
});
