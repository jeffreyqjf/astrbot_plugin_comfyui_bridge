import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const source = await readFile(new URL("../views/workbench/task_memory.js", import.meta.url), "utf8");
const {createTaskMemory} = await import(`data:text/javascript;base64,${Buffer.from(source).toString("base64")}`);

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
