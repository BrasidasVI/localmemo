// The memo as the app renders it (react-markdown, rehype-sanitize, citation buttons).
// Run (Node >= 22.18):  node --test app/web/tests/legal-markdown.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import path from "node:path";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");

test("a citation link survives with no button inside; an older [key] is still a button", async (t) => {
  const vite = await createServer({ root, logLevel: "error", appType: "custom", server: { middlewareMode: true, hmr: false, ws: false }, optimizeDeps: { noDiscovery: true } });
  t.after(() => vite.close());
  const { LegalMarkdown } = await vite.ssrLoadModule("/src/components/LegalMarkdown.tsx");
  const html = renderToStaticMarkup(createElement(LegalMarkdown, {
    doc: "far", onOpenSource() {},
    content: "- Fees. [My\\_File \\[2\\], 52.204-25 Ban, lines 3–4](#src=52.204-25&lines=3-4)\n\nSee [52.204-21].",
  }));
  const link = html.match(/<a [^>]*href="#src=52\.204-25&amp;lines=3-4"[^>]*>(.*?)<\/a>/);
  assert.equal(link?.[1], "My_File [2], 52.204-25 Ban, lines 3–4");
  assert.match(html, /<button[^>]*data-ref-key="52\.204-21"/);
  assert.equal(html.match(/<button/g).length, 1);
});
