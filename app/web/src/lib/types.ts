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
  /** Demo items only: the worked example's title and one-line summary. */
  title?: string;
  summary?: string;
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

/** One follow-up in a chat: what the user asked and the memo section the local pipeline added. */
export interface FollowUp {
  n: number;
  message: string;
  kind: "fetch" | "research" | "documents";
  requests: string[];
  section_md: string;
  /** The map this follow-up's line numbers belong to (client matters). */
  map_hash?: string;
  created: string;
  chars_sent: number;
}

export interface ItemDetail {
  run: string;
  model: string;
  id: string;
  question: string;
  doc: DocId;
  doc_title?: string;
  doc_chars: number | null;
  /** "chat": your own local chat. "evaluation": a recorded run with AI-reader rounds (read-only). */
  kind?: "chat" | "evaluation";
  /** The first memo, without follow-ups. */
  memo: string;
  /** memo.md with every follow-up appended (what "Copy question + memo" copies). */
  memo_full?: string;
  build: BuildStats;
  units: UnitStats;
  /** Recorded evaluation readers only. Never present for a chat. */
  readers: Record<string, ReaderDetail>;
  followups?: FollowUp[];
  /** A follow-up job still running for this chat (reconnect to its events). */
  active_job?: string | null;
  /** Characters that left this computer for this item: 0 for a chat. */
  sent_total?: number;
  followup_hint?: string;
  /** A chat over a client matter: the one approved redacted map that was sent to Savant. Fields are
   * null when not recorded (chats from before this was kept). */
  egress?: { kind: "matter"; outbound_chars: number | null; mapped_at: string | null };
  /** The map the first memo's line numbers belong to (client matters). */
  map_hash?: string;
}

/** Lines of one file, numbered from 1 in that file. */
export interface DocumentWindow {
  key: string;
  title: string;
  section_label: string;
  first: number;
  last: number;
  total: number;
  section: [number, number];
  map_hash: string | null;
  lines: string[];
}

/** Opens a citation: its section, the cited lines, the map the memo was written from, and where the quote starts
 * in the first line and ends in the last. */
export type OpenSource = (key: string, lines?: [number, number], mapHash?: string, cols?: [number, number]) => void;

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

export interface Recommendation {
  model: string | null;
  reason: string;
  accelerator: string;
  memory_gb: number | null;
}

export interface EnvironmentInfo {
  /** The model the server uses when the browser has not picked one. */
  default_model: string;
  recommendation: Recommendation;
  model_sizes_gb: Record<string, number>;
  ollama: "running" | "not_running";
  local_models: string[];
  documents: { ready: boolean; missing: string[] };
  /** A SubQ Savant API key is saved (only needed to map client matters). Never the key itself. */
  savant: boolean;
  /** A model download still running (reconnect to its events). */
  active_pull_job: string | null;
  /** An OCR install still running (reconnect to its events). */
  active_ocr_job?: string | null;
  docs: EnvDoc[];
  /** True when the committed demo bundle is present and valid. */
  demo_available?: boolean;
  /** LocalMemo's code changed after this server started. Missing: the server is older than this page. */
  restart_needed?: boolean;
}

export interface AskJobPayload {
  doc: DocId;
  question: string;
  /** Left out to use the server's default model. */
  model?: string;
}

export interface JobEvent {
  t: number;
  kind: "stage" | "log" | "egress" | "done" | "error" | "followup" | "progress";
  stage?: string;
  route?: "fetch" | "research" | "documents";
  reader?: string;
  chars?: number;
  text?: string;
  run?: string;
  model?: string;
  id?: string;
  entry?: FollowUp;
  status?: string;
  total?: number;
  completed?: number;
  /** OCR install: the packages are in, but LocalMemo must restart to load them. */
  restartRequired?: boolean;
}

/** Demo: what each reader finally said about one question, with its grade. */
export interface DemoReaderAnswer {
  label: string;
  grade: "pass" | "partial" | "fail" | null;
  answer: string;
}

export interface DemoQuestion {
  id: string;
  doc: DocId;
  title: string;
  question: string;
  answer_key: string;
  readers: Record<string, DemoReaderAnswer>;
}

export interface DemoAnswers {
  questions: DemoQuestion[];
}
