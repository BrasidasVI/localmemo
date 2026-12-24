// Run (Node >= 22.18, which runs TypeScript directly):  node --test app/web/tests/reviewSelection.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { cellOffset, exactTextOk, rightToOriginal, selectedText, toUtf16 } from "../src/lib/reviewSelection.ts";

const t = (s) => ({ nodeType: 3, textContent: s, childNodes: [] });
const el = (...kids) => ({ nodeType: 1, textContent: kids.map((k) => k.textContent).join(""), childNodes: kids });

test("offsets in a cell, across nested spans", () => {
  const inner = t("Acme");
  const mark = el(inner);
  const last = t(" now");
  const cell = el(t("Buy "), mark, last);
  assert.equal(cellOffset(cell, inner, 2, 12), 6);
  assert.equal(cellOffset(cell, last, 1, 12), 9);
  assert.equal(cellOffset(cell, cell, 2, 12), 8);
  assert.equal(cellOffset(cell, mark, 0, 12), 4);
  assert.equal(cellOffset(cell, t("other"), 1, 12), null);
});

test("the space drawn for an empty line counts as nothing", () => {
  const space = t(" ");
  assert.equal(cellOffset(el(space), space, 1, 0), 0);
});

//               0123456789012345678901234567
const original = "Buy from Acme Ltd, call Jo.\nEnd";
const redacted = "Buy from [PARTY_1], call [PERSON_1].\nEnd";
const left = [[9, 17, "[PARTY_1]"], [24, 26, "[PERSON_1]"]];
const right = [[9, 18, "[PARTY_1]"], [25, 35, "[PERSON_1]"]];

test("a range of the redacted text maps to the original", () => {
  const map = (a, b) => original.slice(...rightToOriginal(a, b, left, right));
  assert.equal(map(0, 3), "Buy");
  assert.equal(map(4, 12), "from Acme Ltd");
  assert.equal(map(20, 24), "call");
  assert.equal(map(20, 27), "call Jo");
  assert.equal(map(37, 40), "End");
  assert.equal(map(12, 30), "Acme Ltd, call Jo");
  assert.equal(redacted.slice(37, 40), "End");
});

test("what a selection redacts", () => {
  const sel = (side, a, b) => selectedText(side, a, b, original, left, right);
  assert.equal(sel("o", 0, 9), "Buy from");
  assert.equal(sel("o", 19, 31), "call Jo.\nEnd");
  assert.equal(sel("o", 10, 13), null); // already redacted
  assert.equal(sel("r", 10, 14), null); // inside a placeholder
  assert.equal(sel("r", 5, 12), "rom Acme Ltd");
  assert.equal(sel("o", 5, 5), null);
  assert.equal(sel("o", 17, 19), null); // punctuation only
});

test("the server's offsets with emoji before them", () => {
  const text = "a\u{1F600}b\u{1F600}cd";
  const at = toUtf16(text);
  assert.equal(text.slice(at(2), at(3)), "b");
  assert.equal(text.slice(at(4), at(6)), "cd");
  assert.equal(at(1), 1);
  assert.equal(toUtf16("plain")(3), 3);
});

test("which text can be redacted as it is written", () => {
  for (const ok of ["ab", " é1 ", "a\nb", "x".repeat(5000), "\u{1F600}a".repeat(2500)]) assert.equal(exactTextOk(ok), true);
  for (const bad of ["a", " a ", "...", "", "x".repeat(5001)]) assert.equal(exactTextOk(bad), false);
});
