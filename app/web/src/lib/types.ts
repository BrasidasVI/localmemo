export type DocId = "caa2021" | "corporations_act" | "far" | (string & {});
export type ReaderId = "sonnet" | "savant" | "opus" | (string & {});
export type QuestionSet = "live" | "fresh" | "original" | (string & {});

export interface RunItemSummary {
  run: string;
  model: string;
  id: string;
  doc: DocId;
  question: string;
  set: QuestionSet;
  readers: ReaderId[];
}

export interface RunGroup {
  run: string;
  items: RunItemSummary[];
}

export interface ResolvedRequest {
  request: string;
  resolved?: string[];
  searched?: string[];
}

export interface ReaderRound {
  round: number;
  prompt_chars?: number;
  requests: string[];
  resolved: ResolvedRequest[];
  reply: string;
}

export interface ReaderDetail {
  markdown: string;
  rounds: ReaderRound[];
}

export interface BuildStats {
  listing?: boolean;
  seconds?: number;
  calls?: number;
  sections_read?: number;
  timed_out?: boolean;
}

export interface UnitStats {
  units?: number;
  relevant?: number;
  sections?: number;
}

export interface ItemDetail {
  run: string;
  model: string;
  id: string;
  question: string;
  doc: DocId;
  doc_title?: string;
  doc_chars: number | null;
  memo: string;
  build: BuildStats;
  units: UnitStats;
  readers: Record<string, ReaderDetail>;
}

export interface SourceText {
  key: string;
  label: string;
  where: string;
  text: string;
  truncated: boolean;
}

export interface EnvDoc {
  id: DocId;
  title: string;
}

export interface EnvironmentInfo {
  local_models: string[];
  savant: boolean;
  claude_cli: boolean;
  docs: EnvDoc[];
}

export interface AskJobPayload {
  doc: DocId;
  question: string;
  readers: ReaderId[];
  model?: string;
}

export interface JobEvent {
  t: number;
  kind: "stage" | "log" | "egress" | "done" | "error";
  stage?: string;
  reader?: string;
  chars?: number;
  text?: string;
  run?: string;
  model?: string;
  id?: string;
}
