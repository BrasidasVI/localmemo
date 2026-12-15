import * as React from "react";

export interface DictationStatus {
  state: "loading" | "ready" | "unavailable" | "off" | "unknown";
  model: string;
  reason: string;
}

// One shared source for every component that shows dictation status.
let current: DictationStatus = { state: "unknown", model: "", reason: "" };
const subscribers = new Set<() => void>();
let poll: ReturnType<typeof setTimeout> | null = null;
let inflight = false;

function publish(next: DictationStatus) {
  current = next;
  subscribers.forEach((f) => f());
}

export async function refreshDictationStatus(): Promise<DictationStatus> {
  if (inflight) return current;
  inflight = true;
  try {
    const res = await fetch("/api/dictation/status");
    if (!res.ok) throw new Error(String(res.status));
    const d = (await res.json()) as Partial<DictationStatus>;
    const known = ["loading", "ready", "unavailable", "off"];
    publish({
      state: known.includes(d.state ?? "") ? (d.state as DictationStatus["state"]) : "unavailable",
      model: d.model ?? "",
      reason: d.reason ?? "",
    });
  } catch {
    // An older server has no such route: treat as not offered.
    publish({ state: "unavailable", model: "", reason: "dictation is not available on this server" });
  } finally {
    inflight = false;
  }
  schedule();
  return current;
}

function schedule() {
  if (poll) clearTimeout(poll);
  poll = null;
  if (subscribers.size > 0 && current.state === "loading") {
    poll = setTimeout(() => void refreshDictationStatus(), 2000);
  }
}

function subscribe(f: () => void) {
  subscribers.add(f);
  if (current.state === "unknown") void refreshDictationStatus();
  else schedule();
  return () => {
    subscribers.delete(f);
    if (subscribers.size === 0 && poll) {
      clearTimeout(poll);
      poll = null;
    }
  };
}

export function useDictationStatus(): DictationStatus {
  return React.useSyncExternalStore(subscribe, () => current);
}
