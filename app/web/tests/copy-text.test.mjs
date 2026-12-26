// Run (Node >= 22.18):  node --test app/web/tests/copy-text.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { pathToFileURL, fileURLToPath } from "node:url";
import path from "node:path";

const here = path.dirname(fileURLToPath(import.meta.url));
const { buildCopyText, COPY_INSTRUCTION } = await import(
  pathToFileURL(path.join(here, "../src/lib/copyText.ts")).href
);

test("instruction, question, memo, then follow-ups in order", () => {
  const text = buildCopyText({
    question: "  Is the CFO right?  ",
    memo: "# Research memo — Act\n\n> \"quote\"\n",
    followups: [{ section_md: "## Follow-up 1: s 1707B\n\ntext\n" }, { section_md: "## Follow-up 2: x\n" }],
  });
  assert.ok(text.startsWith(COPY_INSTRUCTION + "\n"));
  const q = text.indexOf("Is the CFO right?");
  const m = text.indexOf("# Research memo");
  const f1 = text.indexOf("## Follow-up 1");
  const f2 = text.indexOf("## Follow-up 2");
  assert.ok(q > 0 && q < m && m < f1 && f1 < f2);
  assert.ok(text.endsWith("\n"));
});

test("no follow-ups and empty sections are fine", () => {
  const a = buildCopyText({ question: "Q", memo: "M" });
  const b = buildCopyText({ question: "Q", memo: "M", followups: [{ section_md: "  " }] });
  assert.equal(a, b);
  assert.ok(!a.includes("Follow-up"));
});

test("links inside the memo become plain text", () => {
  const text = buildCopyText({
    question: "q",
    memo: "| 1 | [**Rent \\[2020\\]**](#provision=1) | x |\n\n[site](https://example.com) [D1:2]",
  });
  assert.ok(text.includes("| 1 | **Rent [2020]** | x |"));
  assert.ok(text.includes("[site](https://example.com) [D1:2]"));
});
