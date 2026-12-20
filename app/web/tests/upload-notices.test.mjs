// Run (Node >= 22.18):  node --test app/web/tests/upload-notices.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { pathToFileURL, fileURLToPath } from "node:url";
import path from "node:path";

const here = path.dirname(fileURLToPath(import.meta.url));
const n = await import(pathToFileURL(path.join(here, "../src/lib/uploadNotices.ts")).href);

const scanned = { name: "scan.pdf", ok: false, status: 422, code: "ocr_required", error: "This PDF has no readable text." };

test("success and duplicates need no notice", () => {
  assert.equal(n.noticeFor({ name: "a.txt", ok: true }), null);
  assert.equal(n.noticeFor({ name: "a.txt", ok: true, duplicate: true }), null);
});

test("each kind of failure gets a plain reason", () => {
  assert.deepEqual(n.noticeFor(scanned), { name: "scan.pdf", reason: "This PDF has no readable text.", needsOcr: true });
  assert.match(n.noticeFor({ name: "x.png", ok: false, status: 415, error: "unsupported file type .png" }).reason, /not supported/);
  assert.match(n.noticeFor({ name: "big.pdf", ok: false, status: 413, error: "too large" }).reason, /50 MB/);
  assert.equal(n.noticeFor({ name: "y", ok: false, status: 500, error: "boom" }).reason, "boom");
  assert.equal(n.noticeFor({ name: "y", ok: false }).reason, "The upload failed.");
});

test("notices are kept per matter, replaced by name, removed on later success, and dismissed", () => {
  let calls = 0;
  const off = n.subscribe(() => calls++);
  n.record("m1", [scanned, { name: "ok.txt", ok: true }]);
  assert.deepEqual(n.get("m1").map((x) => x.name), ["scan.pdf"]);
  assert.equal(calls, 1);
  const first = n.get("m1");
  n.record("m1", [{ name: "ok2.txt", ok: true }]);              // nothing to add or remove
  assert.strictEqual(n.get("m1"), first);                        // same snapshot: no re-render
  n.record("m1", [{ ...scanned, error: "no extractable text again" }, { name: "t.png", ok: false, status: 415, error: "x" }]);
  assert.deepEqual(n.get("m1").map((x) => x.name).sort(), ["scan.pdf", "t.png"]);
  assert.deepEqual(n.get("m2"), []);
  n.record("m1", [{ name: "scan.pdf", ok: true }]);
  assert.deepEqual(n.get("m1").map((x) => x.name), ["t.png"]);
  n.record("m2", [scanned]);
  n.dismissAll("m1");
  assert.deepEqual(n.get("m1"), []);
  assert.equal(n.get("m2").length, 1);
  n.clear("m2");
  assert.deepEqual(n.get("m2"), []);
  off();
});
