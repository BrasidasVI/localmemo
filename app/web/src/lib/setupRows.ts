// What the Setup card shows, worked out from /api/env. Zero imports, so node --test can run it directly
// (app/web/tests/setup-rows.test.mjs). The types mirror the parts of EnvironmentInfo it reads.

export type RowState = "ok" | "missing" | "working" | "optional";

export interface SetupRow {
  id: "ollama" | "model" | "documents" | "savant";
  state: RowState;
  title: string;
  detail: string;
  /** Missing and needed for live research. The Savant key never is. */
  blocking: boolean;
}

export interface SetupEnv {
  default_model: string;
  recommendation: { model: string | null; reason: string };
  model_sizes_gb: Record<string, number>;
  ollama: "running" | "not_running";
  local_models: string[];
  documents: { ready: boolean; missing: string[] };
  savant: boolean;
  active_pull_job: string | null;
}

export function hasModel(localModels: string[], model: string): boolean {
  return localModels.includes(model) || localModels.includes(`${model}:latest`);
}

/** The model a new question will use: the one picked in Settings, else the server's default. */
export function activeModel(env: SetupEnv, picked: string): string {
  return picked || env.default_model;
}

export function setupRows(env: SetupEnv, picked = ""): SetupRow[] {
  const model = activeModel(env, picked);
  const running = env.ollama === "running";
  const size = env.model_sizes_gb[model];
  const rows: SetupRow[] = [];
  rows.push(
    running
      ? { id: "ollama", state: "ok", title: "Ollama is running", detail: "Runs the local model on this computer.", blocking: false }
      : {
          id: "ollama",
          state: "missing",
          title: "Ollama is not running",
          detail: "Install Ollama from ollama.com/download (or start it), then reload this page.",
          blocking: true,
        }
  );
  if (env.active_pull_job) {
    rows.push({ id: "model", state: "working", title: `Downloading ${model}`, detail: "You can leave this page; the download continues.", blocking: true });
  } else if (running && hasModel(env.local_models, model)) {
    rows.push({ id: "model", state: "ok", title: `Local model ${model} is installed`, detail: env.recommendation.reason, blocking: false });
  } else {
    rows.push({
      id: "model",
      state: "missing",
      title: `Local model ${model} is not installed`,
      detail:
        (env.recommendation.model
          ? `Recommended for this computer: ${env.recommendation.model} (${env.recommendation.reason}).`
          : `${env.recommendation.reason}.`) + (size ? ` Download size ${size} GB.` : ""),
      blocking: true,
    });
  }
  rows.push(
    env.documents.ready
      ? { id: "documents", state: "ok", title: "Public-law documents are ready", detail: "FAR, CAA 2021 and the Corporations Act.", blocking: false }
      : {
          id: "documents",
          state: "missing",
          title: "Public-law text is missing",
          detail: `Missing: ${env.documents.missing.join(", ")}. It is committed in documents/.extracted/: check your clone.`,
          blocking: true,
        }
  );
  rows.push(
    env.savant
      ? { id: "savant", state: "ok", title: "Savant API key saved", detail: "Used only to map your own client documents, after you review the redacted text.", blocking: false }
      : {
          id: "savant",
          state: "optional",
          title: "Savant API key (optional)",
          detail: "Only needed to map your own client documents. Research on the included public law works without it.",
          blocking: false,
        }
  );
  return rows;
}

/** True when a live question can be asked. */
export function liveReady(env: SetupEnv, picked = ""): boolean {
  return setupRows(env, picked).every((r) => !r.blocking);
}
