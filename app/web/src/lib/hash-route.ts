export type AppMode = "replay" | "ask" | "settings";

export interface SelectedItemRef {
  run: string;
  model: string;
  id: string;
}

export interface HashState {
  mode: AppMode;
  item: SelectedItemRef | null;
  tab: string | null;
  src: string | null;
}

export function parseHash(rawHash: string): HashState {
  const hash = rawHash.replace(/^#/, "");
  if (hash === "ask" || hash.startsWith("ask&")) {
    return { mode: "ask", item: null, tab: null, src: null };
  }
  if (hash === "settings" || hash.startsWith("settings&")) {
    return { mode: "settings", item: null, tab: null, src: null };
  }

  const m = hash.match(
    /item=([^/&]+)\/([^/&]+)\/([^&]+)(?:&tab=([^&]+))?(?:&src=([^&]+))?/
  );
  if (!m) {
    const params = new URLSearchParams(hash);
    const itemParam = params.get("item");
    if (itemParam) {
      const parts = itemParam.split("/");
      if (parts.length >= 3) {
        return {
          mode: "replay",
          item: {
            run: parts[0],
            model: parts[1],
            id: parts.slice(2).join("/"),
          },
          tab: params.get("tab"),
          src: params.get("src"),
        };
      }
    }
    return { mode: "replay", item: null, tab: null, src: null };
  }

  return {
    mode: "replay",
    item: {
      run: decodeURIComponent(m[1]),
      model: decodeURIComponent(m[2]),
      id: decodeURIComponent(m[3]),
    },
    tab: m[4] ? decodeURIComponent(m[4]) : null,
    src: m[5] ? decodeURIComponent(m[5]) : null,
  };
}

export function buildHash(state: HashState): string {
  if (state.mode === "ask") return "#ask";
  if (state.mode === "settings") return "#settings";
  if (!state.item) return "";
  const { run, model, id } = state.item;
  let out = `#item=${run}/${model}/${encodeURIComponent(id)}`;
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
