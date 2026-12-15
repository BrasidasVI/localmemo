import * as React from "react";

export interface LocalSettings {
  localModel: string;
  contextWindow: number;
  monthlyBudgetUsd: number;
  defaultReader: "sonnet" | "savant";
  strictRedactionCheck: boolean;
}

const STORAGE_KEY = "incamera-settings-v1";

const DEFAULT_SETTINGS: LocalSettings = {
  localModel: "qwen3.5:4b",
  contextWindow: 65536,
  monthlyBudgetUsd: 50,
  defaultReader: "sonnet",
  strictRedactionCheck: true,
};

function loadSettings(): LocalSettings {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return DEFAULT_SETTINGS;
    return { ...DEFAULT_SETTINGS, ...(JSON.parse(raw) as Partial<LocalSettings>) };
  } catch {
    return DEFAULT_SETTINGS;
  }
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
