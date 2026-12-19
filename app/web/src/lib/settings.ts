import * as React from "react";

export interface LocalSettings {
  /** "" means "use the server's default" (the model install.py chose, or the hardware recommendation). */
  localModel: string;
  /** True only after the user picked a model in Settings. */
  localModelExplicit: boolean;
  contextWindow: number;
  monthlyBudgetUsd: number;
  strictRedactionCheck: boolean;
}

const STORAGE_KEY = "localmemo-settings-v2";
const OLD_KEY = "incamera-settings-v1";

const DEFAULT_SETTINGS: LocalSettings = {
  localModel: "",
  localModelExplicit: false,
  contextWindow: 65536,
  monthlyBudgetUsd: 50,
  strictRedactionCheck: true,
};

/**
 * Settings from an older version. v1 saved localModel "qwen3.5:4b" on first load whether or not the user
 * chose it, so a v1 "qwen3.5:4b" means "use the server default". v1's defaultReader is dropped: LocalMemo
 * has no cloud readers.
 */
export function migrate(raw: Record<string, unknown> | null, version: 1 | 2): LocalSettings {
  if (!raw) return { ...DEFAULT_SETTINGS };
  const out: LocalSettings = { ...DEFAULT_SETTINGS };
  if (typeof raw.contextWindow === "number") out.contextWindow = raw.contextWindow;
  if (typeof raw.monthlyBudgetUsd === "number") out.monthlyBudgetUsd = raw.monthlyBudgetUsd;
  if (typeof raw.strictRedactionCheck === "boolean") out.strictRedactionCheck = raw.strictRedactionCheck;
  const model = typeof raw.localModel === "string" ? raw.localModel : "";
  const explicit = version === 2 && raw.localModelExplicit === true;
  if (explicit && model) {
    out.localModel = model;
    out.localModelExplicit = true;
  } else if (version === 1 && model && model !== "qwen3.5:4b") {
    // A v1 value other than the old automatic default can only have been picked by the user.
    out.localModel = model;
    out.localModelExplicit = true;
  }
  return out;
}

function loadSettings(): LocalSettings {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (raw) return migrate(JSON.parse(raw) as Record<string, unknown>, 2);
    const old = window.localStorage.getItem(OLD_KEY);
    if (old) {
      window.localStorage.removeItem(OLD_KEY);
      return migrate(JSON.parse(old) as Record<string, unknown>, 1);
    }
  } catch {
    // ignore storage errors
  }
  return { ...DEFAULT_SETTINGS };
}

export function useLocalSettings() {
  const [settings, setSettings] = React.useState<LocalSettings>(() =>
    loadSettings()
  );

  React.useEffect(() => {
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(settings));
    } catch {
      // ignore storage errors
    }
  }, [settings]);

  const updateSettings = React.useCallback(
    (patch: Partial<LocalSettings>) => {
      setSettings((prev) => ({ ...prev, ...patch }));
    },
    []
  );

  return { settings, updateSettings };
}
