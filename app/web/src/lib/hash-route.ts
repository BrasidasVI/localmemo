// The page address (everything after "#") is the app's route, so any view can be linked to.
//
//   #                                                    workspace home
//   #ask   #settings                                     workspace Ask / Settings
//   #item=<run>/<model>/<id>&tab=<tab>&src=<key>         a past-research view
//   ...&src=<key>&lines=<a>-<b>                          the same, at the lines a citation names
//   #scope=demo                                          demo examples
//   #scope=demo&item=...&tab=...&src=...                 a demo view
//   #matter=<id>   #matter=<id>&overrides               a matter / its Override Explorer
//   #settings&scope=demo                                 Settings, while in demo
//
// Parameters may come in any order. Hashes without `scope` are workspace hashes, as before.
// This file has no imports, so Node can run its tests directly (app/web/tests/hash-route.test.mjs).

export type AppMode = "replay" | "ask" | "settings";
export type Scope = "workspace" | "demo";

export interface SelectedItemRef {
  run: string;
  model: string;
  id: string;
}

export interface HashState {
  scope: Scope;
  mode: AppMode;
  item: SelectedItemRef | null;
  tab: string | null;
  src: string | null;
  /** The cited lines of the open source, counted in its file. Only with `src`. */
  lines?: [number, number];
  /** Where the quote starts in the first of those lines and ends in the last. Only with `lines`. */
  cols?: [number, number];
  matter?: string | null;
  /** The matter's Override Explorer is open. */
  overrides?: boolean;
}

function decode(s: string): string {
  try {
    return decodeURIComponent(s);
  } catch {
    return s;
  }
}

/** "src=<key>&lines=<a>-<b>&cols=<c>-<d>", in a page address or a memo's link. Malformed numbers are ignored. */
export function parseSrcLink(s: string): { src: string; lines?: [number, number]; cols?: [number, number] } | null {
  const params = new Map(s.replace(/^#/, "").split("&").map((t) => {
    const eq = t.indexOf("=");
    return eq < 0 ? [t, ""] : [t.slice(0, eq), t.slice(eq + 1)];
  }) as [string, string][]);
  const src = params.get("src");
  if (!src) return null;
  const m = params.get("lines")?.match(/^(\d{1,9})(?:-(\d{1,9}))?$/);
  const a = m ? Number(m[1]) : 0;
  const b = m ? Number(m[2] ?? m[1]) : 0;
  if (a < 1 || a > b) return { src: decode(src) };
  const c = params.get("cols")?.match(/^(\d{1,9})-(\d{1,9})$/);
  const cols: [number, number] | null = c ? [Number(c[1]), Number(c[2])] : null;
  const good = cols !== null && cols[1] > 0 && (a < b || cols[0] < cols[1]);
  return { src: decode(src), lines: [a, b], ...(good ? { cols } : {}) };
}

export function parseHash(rawHash: string): HashState {
  const body = rawHash.replace(/^#/, "");
  const params = new Map<string, string>();
  const flags = new Set<string>();
  for (const token of body.split("&")) {
    if (!token) continue;
    const eq = token.indexOf("=");
    if (eq === -1) flags.add(token);
    else params.set(token.slice(0, eq), token.slice(eq + 1));
  }

  const scope: Scope = params.get("scope") === "demo" ? "demo" : "workspace";
  const none = { item: null, tab: null, src: null };

  // Ask has no demo form: it becomes the demo landing.
  if (flags.has("ask")) {
    return scope === "demo"
      ? { scope, mode: "replay", ...none }
      : { scope, mode: "ask", ...none };
  }
  if (flags.has("settings")) return { scope, mode: "settings", ...none };

  const matterParam = params.get("matter");
  if (matterParam && scope === "workspace") {
    return { scope, mode: "replay", ...none, matter: decode(matterParam), ...(flags.has("overrides") ? { overrides: true } : {}) };
  }

  const itemParam = params.get("item");
  if (itemParam) {
    const parts = itemParam.split("/");
    if (parts.length >= 3) {
      return {
        scope,
        mode: "replay",
        item: {
          run: decode(parts[0]),
          model: decode(parts[1]),
          id: decode(parts.slice(2).join("/")),
        },
        tab: params.has("tab") ? decode(params.get("tab")!) : null,
        src: null,
        ...parseSrcLink(body),
      };
    }
  }
  return { scope, mode: "replay", ...none };
}

export function buildHash(state: HashState): string {
  const demo = state.scope === "demo";
  if (state.mode === "ask") return demo ? "#scope=demo" : "#ask";
  if (state.mode === "settings") return demo ? "#settings&scope=demo" : "#settings";
  if (state.matter && !demo) {
    return `#matter=${encodeURIComponent(state.matter)}${state.overrides ? "&overrides" : ""}`;
  }
  if (!state.item) return demo ? "#scope=demo" : "";
  const { run, model, id } = state.item;
  let out = `#${demo ? "scope=demo&" : ""}item=${run}/${model}/${encodeURIComponent(id)}`;
  if (state.tab) {
    out += `&tab=${state.tab}`;
  }
  if (state.src) {
    out += `&src=${encodeURIComponent(state.src)}`;
    if (state.lines) out += `&lines=${state.lines[0]}-${state.lines[1]}`;
    if (state.lines && state.cols) out += `&cols=${state.cols[0]}-${state.cols[1]}`;
  }
  return out;
}

export function replaceHash(state: HashState): void {
  const next = buildHash(state);
  if (window.location.hash !== next) {
    window.history.replaceState(null, "", next || window.location.pathname);
  }
}
