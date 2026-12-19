// Run with: node --test app/web/src/lib/askTarget.test.ts   (Node 22.18 or newer)
import assert from "node:assert/strict";
import { test } from "node:test";
import { askBlockers, askTarget, matterHandle } from "./askTarget.ts";

const mapped = { id: "m-0123456789ab", kind: "client_matter", askable: true, askableReason: null };
const stale = { id: "m-0123456789ab", kind: "client_matter", askable: false, askableReason: "Files changed since the map: map again." };
const far = { id: "far", kind: "public_authority", docId: "far", askable: true };

test("handles", () => {
  assert.deepEqual(askTarget(mapped), { handle: "matter:m-0123456789ab", askable: true, reason: null });
  assert.deepEqual(askTarget(far), { handle: "far", askable: true, reason: null });
  assert.deepEqual(askTarget(null), { handle: null, askable: false, reason: null });
  assert.equal(matterHandle(mapped), "matter:m-0123456789ab");
  assert.equal(matterHandle(far), "far");
});

test("a matter that cannot be asked keeps its reason", () => {
  const t = askTarget(stale);
  assert.equal(t.askable, false);
  assert.equal(t.reason, "Files changed since the map: map again.");
  assert.equal(askTarget({ id: "m-x", kind: "client_matter" }).reason, "Not mapped yet.");
});

test("readiness is scoped to the target", () => {
  const rows = [
    { id: "ollama", blocking: false }, { id: "model", blocking: false },
    { id: "documents", blocking: true }, { id: "savant", blocking: false },
  ];
  assert.deepEqual(askBlockers(rows, askTarget(mapped)), []);
  assert.deepEqual(askBlockers(rows, askTarget(far)).map((r) => r.id), ["documents"]);
  const noOllama = rows.map((r) => (r.id === "ollama" ? { ...r, blocking: true } : r));
  assert.deepEqual(askBlockers(noOllama, askTarget(mapped)).map((r) => r.id), ["ollama"]);
});
