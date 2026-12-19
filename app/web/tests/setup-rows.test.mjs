// Run (Node >= 22.18):  node --test app/web/tests/setup-rows.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { pathToFileURL, fileURLToPath } from "node:url";
import path from "node:path";

const here = path.dirname(fileURLToPath(import.meta.url));
const { setupRows, liveReady, activeModel, hasModel } = await import(
  pathToFileURL(path.join(here, "../src/lib/setupRows.ts")).href
);

const READY = {
  default_model: "qwen3.5:9b",
  recommendation: { model: "qwen3.5:9b", reason: "Apple Silicon with 16 GB of unified memory" },
  model_sizes_gb: { "qwen3.5:4b": 3.3, "qwen3.5:9b": 6.6 },
  ollama: "running",
  local_models: ["qwen3.5:9b"],
  documents: { ready: true, missing: [] },
  savant: false,
  active_pull_job: null,
};
const byId = (rows) => Object.fromEntries(rows.map((r) => [r.id, r]));

test("everything ready; a missing Savant key is never a blocker", () => {
  const rows = byId(setupRows(READY));
  assert.equal(rows.ollama.state, "ok");
  assert.equal(rows.model.state, "ok");
  assert.equal(rows.documents.state, "ok");
  assert.equal(rows.savant.state, "optional");
  assert.equal(rows.savant.blocking, false);
  assert.equal(liveReady(READY), true);
});

test("Ollama down blocks, and the model row is missing", () => {
  const env = { ...READY, ollama: "not_running", local_models: [] };
  const rows = byId(setupRows(env));
  assert.equal(rows.ollama.state, "missing");
  assert.equal(rows.ollama.blocking, true);
  assert.equal(rows.model.state, "missing");
  assert.equal(liveReady(env), false);
});

test("model missing shows the recommendation and its size", () => {
  const env = { ...READY, local_models: [] };
  const row = byId(setupRows(env)).model;
  assert.equal(row.state, "missing");
  assert.match(row.detail, /qwen3\.5:9b/);
  assert.match(row.detail, /6\.6 GB/);
});

test("a running pull shows as working", () => {
  const row = byId(setupRows({ ...READY, local_models: [], active_pull_job: "abc" })).model;
  assert.equal(row.state, "working");
});

test("documents missing blocks", () => {
  const env = { ...READY, documents: { ready: false, missing: ["far"] } };
  assert.equal(byId(setupRows(env)).documents.blocking, true);
  assert.equal(liveReady(env), false);
});

test("the model picked in Settings wins over the server default", () => {
  assert.equal(activeModel(READY, ""), "qwen3.5:9b");
  assert.equal(activeModel(READY, "qwen3.5:4b"), "qwen3.5:4b");
  assert.equal(byId(setupRows(READY, "qwen3.5:4b")).model.state, "missing");
  assert.equal(hasModel(["qwen3.5:4b:latest"], "qwen3.5:4b"), true);
});

test("saved key shows ok", () => {
  assert.equal(byId(setupRows({ ...READY, savant: true })).savant.state, "ok");
});
