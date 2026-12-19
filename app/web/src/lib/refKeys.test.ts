// Run with: node --test app/web/src/lib/refKeys.test.ts   (Node 22.18 or newer)
import assert from "node:assert/strict";
import { test } from "node:test";
import { BRACKET_REF, normalizeRefKey } from "./refKeys.ts";

const inners = (text: string) => [...text.matchAll(new RegExp(BRACKET_REF.source, "g"))].map((m) => m[1]);

test("client matter keys normalise", () => {
  for (const [inner, want] of [
    ["D1", "D1"], ["D1:9.1", "D1:9.1"], ["D2:Schedule 2", "D2:Schedule 2"],
    ["D1:9.1 (liability)", "D1:9.1"], ["D12:Annexure A", "D12:Annexure A"],
  ]) assert.equal(normalizeRefKey(inner), want, inner);
});

test("bundled keys are unchanged", () => {
  for (const [inner, want] of [["s 292A", "s 292A"], ["ss 292A", "s 292A"], ["52.204-25", "52.204-25"],
    ["EE:207", "EE:207"], ["A:736(a)", "A:736"]]) assert.equal(normalizeRefKey(inner), want, inner);
});

test("bracketed contract keys are found in a memo", () => {
  assert.deepEqual(inners("See [D1:9.1], [D2:Schedule 2] and [D3]; also [s 292A]."),
    ["D1:9.1", "D2:Schedule 2", "D3", "s 292A"]);
  assert.deepEqual(inners("[D1:9.1 | msa.txt]"), ["D1:9.1 | msa.txt"]);
  assert.deepEqual(inners("[Draft] [DX]"), []);
});
