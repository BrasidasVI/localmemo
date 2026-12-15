// Run with: node --test app/web/src/lib/dictationCore.test.ts   (Node 22.18 or newer)
import assert from "node:assert/strict";
import { test } from "node:test";
import { createPieceQueue, createSegmenter, insertDictated } from "./dictationCore.ts";

test("insert into an empty box", () => {
  assert.deepEqual(insertDictated("", 0, 0, "  Does the rule apply?  "), { value: "Does the rule apply?", caret: 20 });
});

test("insert at the end adds one space", () => {
  assert.deepEqual(insertDictated("Hello", 5, 5, "world"), { value: "Hello world", caret: 11 });
});

test("insert in the middle gets a space on each side", () => {
  const r = insertDictated("ab cd", 2, 2, "XY");
  assert.equal(r.value, "ab XY cd");
  assert.equal(r.caret, 5);
});

test("no doubled spaces after an existing trailing space or before a leading one", () => {
  assert.equal(insertDictated("Hello ", 6, 6, "world").value, "Hello world");
  assert.equal(insertDictated("a b", 1, 1, "x").value, "a x b");
});

test("a selection is replaced", () => {
  assert.deepEqual(insertDictated("keep old keep", 5, 8, "new"), { value: "keep new keep", caret: 8 });
});

test("two pieces in a row land in order through the returned caret", () => {
  const first = insertDictated("Q:", 2, 2, "one");
  const second = insertDictated(first.value, first.caret, first.caret, "two");
  assert.equal(second.value, "Q: one two");
});

test("an empty piece changes nothing", () => {
  assert.deepEqual(insertDictated("abc", 1, 1, "   "), { value: "abc", caret: 1 });
});

test("out-of-range selections are clamped", () => {
  assert.equal(insertDictated("abc", 99, 120, "x").value, "abc x");
});

const LOUD = -30;
const QUIET = -75;

// Speech is not a steady tone: it dips between words. A tone that never changes is taken for noise.
function run(seg: ReturnType<typeof createSegmenter>, fromMs: number, toMs: number, level: number, stepMs = 100) {
  const actions: string[] = [];
  for (let t = fromMs; t <= toMs; t += stepMs) {
    const dip = level === LOUD && Math.round(t / stepMs) % 3 === 0;
    const a = seg.tick(dip ? -50 : level, t);
    if (a !== "none") {
      actions.push(`${a}@${Math.round(t / 1000)}`);
      if (a === "autostop") break;
    }
  }
  return actions;
}

test("no cut before 20 s, even in a pause", () => {
  const seg = createSegmenter(0);
  run(seg, 0, 10_000, LOUD);
  assert.deepEqual(run(seg, 10_100, 19_900, QUIET), []);
});

test("cut at the first pause after 20 s", () => {
  const seg = createSegmenter(0);
  assert.deepEqual(run(seg, 0, 21_000, LOUD), []); // talking: no pause, no cut
  const actions = run(seg, 21_100, 22_500, QUIET);
  assert.equal(actions[0], "cut@22"); // 0.7 s of quiet after 21 s of talking
});

test("forced cut at 120 s without a pause", () => {
  const seg = createSegmenter(0);
  const actions = run(seg, 0, 125_000, LOUD);
  assert.equal(actions[0], "cut@120");
});

test("the next piece counts from the cut", () => {
  const seg = createSegmenter(0);
  run(seg, 0, 120_000, LOUD);
  assert.deepEqual(run(seg, 120_100, 139_900, QUIET).filter((a) => a.startsWith("cut")), []);
});

test("automatic stop after 60 s of low level", () => {
  const seg = createSegmenter(0);
  const actions = run(seg, 0, 70_000, QUIET);
  assert.ok(actions.includes("autostop@60"), actions.join());
});

test("an unreadable level never stops the recording and only cuts at the 120 s limit", () => {
  const seg = createSegmenter(0);
  const seen: string[] = [];
  for (let t = 0; t <= 250_000; t += 100) {
    const a = seg.tick(null, t);
    if (a !== "none") seen.push(`${a}@${Math.round(t / 1000)}`);
  }
  assert.deepEqual(seen, ["cut@120", "cut@240"]);
});

test("a steady tone is taken for background noise, not speech", () => {
  const seg = createSegmenter(0);
  const seen: string[] = [];
  for (let t = 0; t <= 80_000; t += 100) {
    const a = seg.tick(-30, t);
    if (a !== "none") seen.push(`${a}@${Math.round(t / 1000)}`);
  }
  assert.ok(seen.length > 0);
});

test("pieces without words count towards the automatic stop", () => {
  const seg = createSegmenter(0);
  assert.equal(seg.markEmptyPiece(25), false);
  assert.equal(seg.markEmptyPiece(25), false);
  assert.equal(seg.markEmptyPiece(25), true);
  seg.markWords();
  assert.equal(seg.markEmptyPiece(25), false);
});

test("the noise floor drops at once and rises slowly", () => {
  const seg = createSegmenter(0);
  seg.tick(-80, 100);
  assert.equal(seg.floor, -80);
  seg.tick(-20, 200);
  assert.ok(Math.abs(seg.floor - -79.98) < 1e-9);
});

test("quiet seconds reach 30 for the countdown", () => {
  const seg = createSegmenter(0);
  run(seg, 0, 5_000, LOUD);
  run(seg, 5_100, 36_000, QUIET);
  assert.ok(seg.quietSeconds(36_000) >= 30);
});

test("queue delivers in order even when results arrive out of order", () => {
  const q = createPieceQueue<string>();
  q.bump();
  const a = q.push("a");
  const b = q.push("b");
  const c = q.push("c");
  assert.deepEqual(q.complete(q.gen, b.seq, "B"), []);
  assert.deepEqual(q.complete(q.gen, c.seq, "C"), []);
  assert.deepEqual(q.complete(q.gen, a.seq, "A"), ["A", "B", "C"]);
});

test("results from an old generation are refused after a bump", () => {
  const q = createPieceQueue<string>();
  const first = q.bump();
  const p = q.push("x");
  q.bump();
  assert.deepEqual(q.complete(first, p.seq, "STALE"), []);
  assert.equal(q.pending, 0);
});

test("take returns pieces oldest first", () => {
  const q = createPieceQueue<string>();
  q.bump();
  q.push("a");
  q.push("b");
  assert.equal(q.take()?.item, "a");
  assert.equal(q.take()?.item, "b");
  assert.equal(q.take(), undefined);
});
