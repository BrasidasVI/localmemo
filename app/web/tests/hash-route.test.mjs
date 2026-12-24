// Run (Node >= 22.18, which runs TypeScript directly):  node --test app/web/tests/hash-route.test.mjs
// Set HASH_ROUTE to another module path to test a compiled copy instead.
import test from "node:test";
import assert from "node:assert/strict";
import { pathToFileURL, fileURLToPath } from "node:url";
import path from "node:path";

const here = path.dirname(fileURLToPath(import.meta.url));
const target = process.env.HASH_ROUTE
  ? pathToFileURL(path.resolve(process.env.HASH_ROUTE)).href
  : pathToFileURL(path.join(here, "../src/lib/hash-route.ts")).href;
const { parseHash, buildHash } = await import(target);

const ITEM = { run: "20261214T053422Z-memo-dialogue", model: "qwen3.5_4b", id: "X-opus-override" };
const none = { item: null, tab: null, src: null };

test("workspace hashes parse as before", () => {
  assert.deepEqual(parseHash(""), { scope: "workspace", mode: "replay", ...none });
  assert.deepEqual(parseHash("#ask"), { scope: "workspace", mode: "ask", ...none });
  assert.deepEqual(parseHash("#settings"), { scope: "workspace", mode: "settings", ...none });
  assert.deepEqual(parseHash("#ask&x=1"), { scope: "workspace", mode: "ask", ...none });
  assert.deepEqual(
    parseHash(`#item=${ITEM.run}/${ITEM.model}/${ITEM.id}&tab=reader:savant&src=s%20254WA`),
    { scope: "workspace", mode: "replay", item: ITEM, tab: "reader:savant", src: "s 254WA" }
  );
});

test("parameters may come in any order", () => {
  const a = parseHash(`#src=s%2012&tab=memo&item=${ITEM.run}/${ITEM.model}/${ITEM.id}`);
  assert.deepEqual(a.item, ITEM);
  assert.equal(a.tab, "memo");
  assert.equal(a.src, "s 12");
  const b = parseHash(`#item=${ITEM.run}/${ITEM.model}/${ITEM.id}&scope=demo&tab=memo`);
  assert.equal(b.scope, "demo");
  assert.equal(b.tab, "memo");
  assert.equal(parseHash("#scope=demo&settings").mode, "settings");
});

test("ids with slashes and plus signs survive", () => {
  const item = { ...ITEM, id: "a/b+c d" };
  const h = buildHash({ scope: "workspace", mode: "replay", item, tab: null, src: null });
  assert.deepEqual(parseHash(h).item, item);
});

test("demo landing and demo item", () => {
  assert.deepEqual(parseHash("#scope=demo"), { scope: "demo", mode: "replay", ...none });
  const s = { scope: "demo", mode: "replay", item: ITEM, tab: "reader:sonnet", src: "s 292A" };
  assert.equal(buildHash(s), `#scope=demo&item=${ITEM.run}/${ITEM.model}/${ITEM.id}&tab=reader:sonnet&src=s%20292A`);
});

test("round trip for every state, workspace and demo", () => {
  const states = [];
  for (const scope of ["workspace", "demo"]) {
    states.push({ scope, mode: "settings", ...none });
    states.push({ scope, mode: "replay", ...none });
    states.push({ scope, mode: "replay", item: ITEM, tab: null, src: null });
    states.push({ scope, mode: "replay", item: ITEM, tab: "memo", src: null });
    states.push({ scope, mode: "replay", item: ITEM, tab: "sent", src: "52.204-13" });
  }
  states.push({ scope: "workspace", mode: "ask", ...none });
  for (const s of states) assert.deepEqual(parseHash(buildHash(s)), s, buildHash(s));
});

test("workspace hashes are emitted exactly as before", () => {
  assert.equal(buildHash({ scope: "workspace", mode: "ask", ...none }), "#ask");
  assert.equal(buildHash({ scope: "workspace", mode: "settings", ...none }), "#settings");
  assert.equal(buildHash({ scope: "workspace", mode: "replay", ...none }), "");
  assert.equal(
    buildHash({ scope: "workspace", mode: "replay", item: ITEM, tab: "memo", src: null }),
    `#item=${ITEM.run}/${ITEM.model}/${ITEM.id}&tab=memo`
  );
});

test("demo settings and the ask coercion", () => {
  assert.equal(buildHash({ scope: "demo", mode: "settings", ...none }), "#settings&scope=demo");
  assert.deepEqual(parseHash("#settings&scope=demo"), { scope: "demo", mode: "settings", ...none });
  assert.deepEqual(parseHash("#scope=demo&ask"), { scope: "demo", mode: "replay", ...none });
  assert.equal(buildHash({ scope: "demo", mode: "ask", ...none }), "#scope=demo");
});

test("matter routes round trip in workspace", () => {
  const s = { scope: "workspace", mode: "replay", ...none, matter: "acme corp/1" };
  const h = buildHash(s);
  assert.equal(h, "#matter=acme%20corp%2F1");
  assert.deepEqual(parseHash(h), s);
});

test("a matter's Override Explorer has its own address", () => {
  const s = { scope: "workspace", mode: "replay", ...none, matter: "m-1", overrides: true };
  assert.equal(buildHash(s), "#matter=m-1&overrides");
  assert.deepEqual(parseHash("#matter=m-1&overrides"), s);
});
