// The page address (everything after "#") is the app's route, so any view can be linked to.
//
//   #                                                    workspace home
//   #ask   #settings                                     workspace Ask / Settings
//   #item=<run>/<model>/<id>&tab=<tab>&src=<key>         a past-research view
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
        src: params.has("src") ? decode(params.get("src")!) : null,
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
  }
  return out;
}

export function replaceHash(state: HashState): void {
  const next = buildHash(state);
  if (window.location.hash !== next) {
    window.history.replaceState(null, "", next || window.location.pathname);
  }
}
