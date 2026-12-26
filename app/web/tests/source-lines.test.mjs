// Run (Node >= 22.18):  node --test app/web/tests/source-lines.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { pathToFileURL, fileURLToPath } from "node:url";
import path from "node:path";

const here = path.dirname(fileURLToPath(import.meta.url));
const load = (p) => import(pathToFileURL(path.join(here, "../src/lib", p)).href);
const { checkLines, windowAround, linesLabel } = await load("sourceLines.ts");
const { parseSrcLink, parseHash, buildHash } = await load("hash-route.ts");
const { plainLinks } = await load("copyText.ts");

test("a memo's lines hold only for the map it was written from", () => {
  const c = { isMatter: true, lines: [3, 4], memoHash: "a", documentHash: "a" };
  assert.equal(checkLines(c), "use");
  assert.equal(checkLines({ ...c, documentHash: "b" }), "changed");
  assert.equal(checkLines({ ...c, memoHash: undefined }), "changed");
  assert.equal(checkLines({ ...c, lines: undefined, documentHash: "b" }), "none");
  assert.equal(checkLines({ ...c, isMatter: false, memoHash: undefined, documentHash: null }), "use");
});

test("the window holds the cited lines and what is around them", () => {
  assert.deepEqual(windowAround([5, 6]), { from: 1, count: 400 });
  assert.deepEqual(windowAround([1000, 1500]), { from: 850, count: 801 });
  assert.equal(windowAround([1000, 9000]).count, 1000);
  assert.equal(linesLabel([4, 4]) + "; " + linesLabel([4, 6]), "line 4; lines 4–6");
});

test("a memo's link names a section and its lines", () => {
  assert.deepEqual(parseSrcLink("#src=D3%3A%C2%A7226&lines=12-47"), { src: "D3:§226", lines: [12, 47] });
  assert.deepEqual(parseSrcLink("#src=A%2F1&lines=12"), { src: "A/1", lines: [12, 12] });
  for (const bad of ["0-4", "9-4", "x", "4-", "-4", "4-5-6", ""]) {
    assert.deepEqual(parseSrcLink(`#src=a&lines=${bad}`), { src: "a" }, bad);
  }
  assert.equal(parseSrcLink("#lines=3-4"), null);
  assert.deepEqual(parseSrcLink("#src=a&lines=3-3&cols=5-9"), { src: "a", lines: [3, 3], cols: [5, 9] });
  assert.deepEqual(parseSrcLink("#src=a&lines=3-4&cols=50-9"), { src: "a", lines: [3, 4], cols: [50, 9] });
  for (const bad of ["9-5", "5", "x-1", "0-0"]) assert.deepEqual(parseSrcLink(`#src=a&lines=3-3&cols=${bad}`), { src: "a", lines: [3, 3] }, bad);
  assert.deepEqual(parseSrcLink("#src=a&cols=5-9"), { src: "a" });
});

test("the page address keeps the lines, only with a source", () => {
  const s = { scope: "workspace", mode: "replay", item: { run: "r", model: "m", id: "i" }, tab: null, src: "D1:2", lines: [3, 9], cols: [7, 2] };
  assert.equal(buildHash(s), "#item=r/m/i&src=D1%3A2&lines=3-9&cols=7-2");
  assert.deepEqual(parseHash(buildHash(s)), s);
  assert.deepEqual(parseHash("#item=r/m/i&lines=3-9"), { scope: "workspace", mode: "replay", item: s.item, tab: null, src: null });
});

test("copied text keeps a citation's words and drops its address", () => {
  assert.equal(plainLinks("“Pay.” [My\\_File \\[2\\] \\*x\\*.txt, lines 3–4](#src=D1%3A2&lines=3-4) end"), "“Pay.” [2]".replace("[2]", "My_File [2] *x*.txt, lines 3–4 end"));
  assert.equal(plainLinks("[\\#a\\|b](#src=x) | [c\\|d](#provision=1)"), "#a|b | c\\|d");
});
