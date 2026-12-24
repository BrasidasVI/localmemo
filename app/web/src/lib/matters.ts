import * as React from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { openOcrSettings } from "./ocr";
import { toUtf16 } from "./reviewSelection";
import type { DocId } from "./types";
import * as uploadNotices from "./uploadNotices";

export type MatterKind = "public_authority" | "client_matter";
export type MapStatus =
  | "pending"
  | "needs_remap"
  | "mapping"
  | "awaiting_review"
  | "sending"
  | "mapped"
  | "failed";
export type EntityKind = "PERSON" | "PARTY" | "PLACE" | "MATTER_REF" | "OTHER";

export const CATEGORIES = [
  "Statute / Regulation",
  "Contract / Agreement",
  "Pleadings & Motions",
  "Discovery / Exhibits",
  "Research & Authorities",
  "Client's Statement of Facts",
] as const;
export type FileCategory = (typeof CATEGORIES)[number];

export const ENTITY_KINDS: { value: EntityKind; label: string }[] = [
  { value: "PERSON", label: "Person" },
  { value: "PARTY", label: "Party" },
  { value: "PLACE", label: "Place" },
  { value: "MATTER_REF", label: "Matter ref" },
  { value: "OTHER", label: "Other" },
];

export interface RedactionEntity {
  name: string;
  kind: EntityKind;
  aliases: string[];
}

/** OCR progress and results for a file read from page images. */
export interface FileOcr {
  pagesOcr: number;
  pagesTotal: number | null;
  done: number;
  lowConfidence: number;
  /** Lines still to check: low confidence, or flagged by the local model. */
  flagged: number;
  /** Flagged lines the user has confirmed or corrected. */
  reviewed?: number;
  check: "pending" | "done" | "skipped" | null;
  checkReason?: string | null;
}

export type TextStatus = "ready" | "reading" | "failed";

export interface CaseFileItem {
  id: string;
  name: string;
  sizeBytes: number;
  category: FileCategory;
  ext?: string;
  chars?: number;
  addedAt: string;
  /** True when the file is sent to Savant exactly as it is, with no redaction. */
  skipRedaction?: boolean;
  /** Made from the answers to the opening questions: always redacted, changed only through them. */
  intake?: boolean;
  /** "reading": OCR is running or queued. Missing for public authorities (always ready). */
  textStatus?: TextStatus;
  textError?: string | null;
  ocr?: FileOcr | null;
}

/** A redaction prepared on this machine and waiting for the user's approval. */
export interface ReviewSummary {
  reviewId: string;
  createdAt: string;
  replacements: number;
  files: number;
  outboundChars: number;
  estimatedTokens: number;
  warnings: string[];
  skippedFiles?: number;
  skippedFileNames?: string[];
  /** Terms the user keeps as written (never redacted). */
  kept?: string[];
  /** The final check found text that must be redacted before this can be sent. */
  blocked?: boolean;
  /** How many places that is. */
  problems?: number;
  /** How many places the final check redacted by itself. */
  repaired?: number;
  /** Set when Savant goes on from where it stopped: how much of the text it has not read yet. */
  newChars?: number | null;
}

export interface ReviewFileMeta {
  id: string;
  name: string;
  category: FileCategory;
  replacements: number;
  chars: number;
  redacted_chars: number;
  /** False when the file is sent as is. Missing (older reviews) means true. */
  redacted?: boolean;
}

export interface ReviewRow {
  l: number | null;
  r: number | null;
  op: "equal" | "change" | "left" | "right";
}

export interface ReviewMark {
  placeholder: string;
  canonical: string;
  kind: string;
  /** Where the identifier came from. "pattern", "matter_number" and "repaired" (widened by the final check, or an
   * exact redaction joined with its neighbour) cannot be edited; "exact" is text the user chose. */
  source?: "pattern" | "matter_number" | "list" | "model" | "exact" | "repaired";
  count: number;
  surfaces: string[];
}

export interface ReviewFile {
  reviewId: string;
  file: { id: string; name: string; category: FileCategory; replacements: number; redacted?: boolean };
  tooLarge?: boolean;
  original?: string;
  redacted?: string;
  rows?: ReviewRow[];
  spans?: { left: [number, number, string][]; right: [number, number, string][] };
  marks?: ReviewMark[];
}

export interface ReviewSearch {
  reviewId: string;
  q: string;
  files: { id: string; original: number; redacted: number; skipped?: boolean }[];
  totals: { original: number; redacted: number };
  /** Hits in files that are sent as is (not redacted). */
  asIsHits?: number;
  partialWord: boolean;
}

/** A place in a file's extracted text. Offsets count characters as the server does (see toUtf16). */
export interface ReviewPlace {
  fileId: string;
  file: string;
  reason: string;
  /** Missing when the check could not say where in the file it is. */
  start?: number;
  end?: number;
  /** Line number in the file's extracted text. */
  line?: number;
}

/** Text the final check found that may still identify someone. Nothing can be sent until it is redacted. */
export interface ReviewProblem extends ReviewPlace {
  original?: string;
  /** The same line as it would have been sent. */
  redacted?: string;
  /** The whole word, exactly as in the original. */
  term?: string;
  /** The whole line, exactly as in the original. */
  lineText?: string;
  /** What "Keep as written" keeps for this place. */
  keepText?: string;
}

export type ReviewDetail = Omit<ReviewSummary, "files" | "problems" | "repaired"> & {
  files: ReviewFileMeta[];
  problems: ReviewProblem[];
  /** Problems beyond the ones listed. */
  problemsMore: number;
  /** Places the final check redacted by itself, by widening. */
  repaired: ReviewPlace[];
  exact: string[];
};

/** The opening questions of a client matter. Each is answered or skipped before it can be mapped. */
export interface Intake {
  questions: { id: string; question: string; hint: string }[];
  answers: Record<string, string>;
  skipped: string[];
  /** Ids neither answered nor skipped. */
  open: string[];
  canExport: boolean;
}

/** A fact the last map needs and the documents do not settle. */
export interface MapQuestion {
  id: string;
  question: string;
  why: string;
  options: string[];
}

/** Downloads the matter's answers as "<matter name>.txt". */
export const exportAnswersUrl = (matterId: string) => `/api/matters/${encodeURIComponent(matterId)}/answers`;

/** Pinned first; the order is otherwise the server's (newest first). */
export function pinnedFirst(matters: Matter[]): Matter[] {
  return [...matters].sort((a, b) => Number(Boolean(b.pinned)) - Number(Boolean(a.pinned)));
}

export interface Matter {
  id: string;
  name: string;
  matterNumber?: string | null;
  kind: MatterKind;
  /** Underlying public doc ID when backed by one of the pre-generated public authorities */
  docId?: DocId;
  description: string;
  mapStatus: MapStatus;
  mapError?: string | null;
  mappedAt?: string | null;
  estimatedTokens?: number;
  outboundChars?: number | null;
  inputTokens?: number | null;
  activeJobId?: string | null;
  /** A file is being read with OCR (or its lines are being checked): the list refreshes itself. */
  ocrActive?: boolean;
  review?: ReviewSummary | null;
  /** True when a map is on disk (always true for public authorities), even if it is out of date. */
  hasMap: boolean;
  /** A question can be asked over it now (server-computed; always true for public authorities). */
  askable?: boolean;
  /** Why not, when askable is false: "Not mapped yet.", "Files changed since the map: map again." … */
  askableReason?: string | null;
  entities?: RedactionEntity[];
  /** Terms kept as written: the local model's findings are not redacted when they match. */
  neverRedact?: string[];
  /** Text redacted exactly as it is written, wherever it occurs. */
  exactRedactions?: string[];
  intake?: Intake;
  questions?: MapQuestion[];
  /** Savant stopped to ask before writing the map; it goes on once every question is answered or skipped. */
  paused?: boolean;
  pinned?: boolean;
  archived?: boolean;
  files: CaseFileItem[];
  createdAt?: string;
  updatedAt: string;
}

/** Live state of a map job, from its event stream. */
export interface MapProgress {
  running: boolean;
  last: string;
  outboundChars?: number;
  warnings: string[];
  error?: string;
  skipped?: boolean;
  canRetry?: boolean;
  reviewReady?: boolean;
}

export interface UploadResult {
  name: string;
  ok: boolean;
  duplicate?: boolean;
  /** Stored, and being read with OCR in the background. */
  queued?: boolean;
  status?: number;
  /** "ocr_required": refused because the file needs OCR, which is off or not available here. */
  code?: string;
  error?: string;
}

/** An API error: the server's message, HTTP status, and any extra fields it sent (code, ocr, job…). */
export type ApiError = Error & { status?: number; code?: string; data?: Record<string, unknown> };

/** File types that can be added to a matter; images and image-only PDFs are read with OCR. */
export const ACCEPTED_FILES = ".pdf,.txt,.md,.docx,.xml,.html,.png,.jpg,.jpeg,.tif,.tiff,.webp";

const LEGACY_STORAGE_KEY = "savant-client-matters-v1";

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/** "2026-12-16T05:41:00Z" -> "Dec 16"; anything else ("Pre-mapped") as is. */
export function formatWhen(value: string | null | undefined): string {
  if (!value) return "";
  const d = new Date(value);
  if (!/^\d{4}-\d{2}-\d{2}T/.test(value) || Number.isNaN(d.getTime())) return value;
  return d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

export async function api<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  let data: unknown = null;
  try {
    data = await res.json();
  } catch {
    // no JSON body
  }
  if (!res.ok) {
    const body = (data && typeof data === "object" ? data : {}) as Record<string, unknown>;
    const message =
      (typeof body.error === "string" && body.error) || res.statusText || `Request failed (${res.status})`;
    const err = new Error(message) as ApiError;
    err.status = res.status;
    err.data = body;
    if (typeof body.code === "string") err.code = body.code;
    throw err;
  }
  return data as T;
}

function jsonInit(method: string, body?: unknown): RequestInit {
  return {
    method,
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  };
}

const mpath = (id: string) => `/api/matters/${encodeURIComponent(id)}`;

export type ReviewEditOp =
  | { op: "keep"; term: string }
  | { op: "unkeep"; term: string }
  | { op: "add"; name: string; kind: EntityKind }
  | { op: "kind"; term: string; kind: EntityKind }
  | { op: "merge"; term: string; into: string }
  | { op: "exact"; text: string }
  | { op: "unexact"; text: string };

export interface ReviewEditResult {
  matter: Matter;
  review: ReviewSummary | null;
  /** Kept terms the local model never reported: un-keeping them does not redact them again. */
  unkeptUnredacted: string[];
}

/** Re-apply edits to the review on this machine (no local model). The result is a new review. */
export function editReviewRequest(matterId: string, reviewId: string, ops: ReviewEditOp[]) {
  return api<ReviewEditResult>(`${mpath(matterId)}/review/edit`, jsonInit("POST", { reviewId, ops }));
}

/** Failed uploads kept on the page for a matter until dismissed. */
export function useUploadNotices(matterId: string) {
  const snapshot = React.useSyncExternalStore(
    uploadNotices.subscribe,
    () => uploadNotices.get(matterId),
    () => uploadNotices.get(matterId)
  );
  return { notices: snapshot, dismiss: () => uploadNotices.dismissAll(matterId) };
}

export function fetchReview(matterId: string) {
  return api<ReviewDetail>(`${mpath(matterId)}/review`);
}

/** A file's comparison, with its spans in JavaScript's offsets. */
export async function fetchReviewFile(matterId: string, fileId: string) {
  const data = await api<ReviewFile>(`${mpath(matterId)}/review/${encodeURIComponent(fileId)}`);
  if (data.spans) {
    const move = (spans: [number, number, string][], text: string) => {
      const at = toUtf16(text);
      return spans.map(([s, e, ph]): [number, number, string] => [at(s), at(e), ph]);
    };
    data.spans = {
      left: move(data.spans.left, data.original ?? ""),
      right: move(data.spans.right, data.redacted ?? ""),
    };
  }
  return data;
}

export function searchReview(matterId: string, q: string, signal?: AbortSignal) {
  return api<ReviewSearch>(`${mpath(matterId)}/review/search?q=${encodeURIComponent(q)}`, { signal });
}

/** How many places in the redacted files hold this text exactly as it is written. */
export async function countExact(matterId: string, text: string, signal?: AbortSignal) {
  const out = await api<ReviewSearch>(
    `${mpath(matterId)}/review/search?exact=1&q=${encodeURIComponent(text)}`,
    { signal }
  );
  return out.files.reduce((n, f) => n + (f.skipped ? 0 : f.original), 0);
}

export function reportUploads(results: UploadResult[]) {
  // The summary goes first, so a refused file's toast (and its action) is on top of the stack.
  const added = results.filter((r) => r.ok && !r.duplicate && !r.queued).length;
  if (added > 0) {
    toast.success(
      `Added ${added} file${added === 1 ? "" : "s"}. Text was extracted on this machine; re-map to include ${added === 1 ? "it" : "them"}.`
    );
  }
  for (const r of results) {
    if (r.duplicate) toast.info(`${r.name}: already in this matter, not added again.`);
    else if (r.queued) toast.info(`Reading ${r.name} with OCR; this can take a few minutes.`);
    else if (!r.ok && r.code === "ocr_required")
      toast.error(`${r.name}: ${r.error ?? "this file needs OCR"}`, {
        action: { label: "Open OCR settings", onClick: openOcrSettings },
      });
    else if (!r.ok) toast.error(`${r.name}: ${r.error ?? "upload failed"}`);
  }
}

/** `enabled` is false in demo scope: no matters request is made and nothing is listed. */
export function useMattersStore(enabled = true) {
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: ["matters"],
    queryFn: () => api<{ public: Matter[]; client: Matter[] }>("/api/matters"),
    enabled,
    // While a file is read with OCR, refresh so its page progress and result show up.
    refetchInterval: (q) => (q.state.data?.client.some((m) => m.ocrActive) ? 1500 : false),
  });
  const [progress, setProgress] = React.useState<Record<string, MapProgress>>({});
  const streams = React.useRef<Record<string, EventSource>>({});

  React.useEffect(() => {
    try {
      window.localStorage.removeItem(LEGACY_STORAGE_KEY);
    } catch {
      // ignore storage errors
    }
    const open = streams.current;
    return () => {
      Object.values(open).forEach((es) => es.close());
    };
  }, []);

  const refresh = React.useCallback(
    () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: ["matters"] }),
        queryClient.invalidateQueries({ queryKey: ["explorer"] }),
      ]).then(() => undefined),
    [queryClient]
  );

  const follow = React.useCallback(
    (matterId: string, job: string) => {
      if (streams.current[matterId]) return;
      setProgress((p) => ({
        ...p,
        [matterId]: { running: true, last: "Starting…", warnings: [] },
      }));
      const es = new EventSource(`/api/jobs/${encodeURIComponent(job)}/events`);
      streams.current[matterId] = es;
      const finish = () => {
        es.close();
        delete streams.current[matterId];
        void refresh();
        void queryClient.invalidateQueries({ queryKey: ["env"] });       // is the server out of date?
      };
      es.onmessage = (msg) => {
        let ev: { kind: string; text?: string; chars?: number; skipped?: boolean; canRetry?: boolean; blocked?: boolean; problems?: number; questions?: number };
        try {
          ev = JSON.parse(msg.data);
        } catch {
          return;
        }
        setProgress((p) => {
          const cur = p[matterId] ?? { running: true, last: "", warnings: [] };
          const next: MapProgress = { ...cur };
          if (ev.text && ev.kind !== "warning") next.last = ev.text;
          if (ev.kind === "warning" && ev.text) next.warnings = [...cur.warnings, ev.text];
          if (ev.kind === "egress") next.outboundChars = ev.chars;
          if (ev.kind === "done") {
            next.running = false;
            next.skipped = Boolean(ev.skipped);
          }
          if (ev.kind === "error") {
            next.running = false;
            next.error = ev.text;
            next.canRetry = Boolean(ev.canRetry);
          }
          if (ev.kind === "review_ready") {
            next.running = false;
            next.reviewReady = true;
          }
          return { ...p, [matterId]: next };
        });
        if (ev.kind === "done") {
          if (ev.questions) toast.info(ev.text ?? "Savant has questions for you.");
          else toast.success(ev.text ?? "Matter mapped.");
          finish();
        } else if (ev.kind === "error") {
          toast.error(ev.text ?? "Mapping failed.");
          finish();
        } else if (ev.kind === "review_ready") {
          const n = ev.problems ?? 0;
          if (ev.blocked)
            toast.warning(`Redaction ready, but ${n} place${n === 1 ? " needs" : "s need"} fixing. Nothing was sent.`);
          else toast.info("Redaction ready. Nothing has been sent; review it and approve to send.");
          finish();
        }
      };
      es.onerror = () => {
        // The stream is gone (server restarted or job unknown): stop and re-read the matter.
        if (es.readyState === EventSource.CLOSED || es.readyState === EventSource.CONNECTING) {
          setProgress((p) => ({
            ...p,
            [matterId]: { ...(p[matterId] ?? { warnings: [], last: "" }), running: false },
          }));
          finish();
        }
      };
    },
    [refresh, queryClient]
  );

  const clientMatters = React.useMemo(
    () => (enabled ? query.data?.client ?? [] : []),
    [enabled, query.data]
  );
  const publicAuthorities = React.useMemo(
    () => (enabled ? query.data?.public ?? [] : []),
    [enabled, query.data]
  );

  // Reattach to a job that is still running (page reloaded mid-map).
  React.useEffect(() => {
    for (const m of clientMatters) {
      if (m.activeJobId && !streams.current[m.id]) follow(m.id, m.activeJobId);
    }
  }, [clientMatters, follow]);

  const allMatters = React.useMemo(
    () => [...clientMatters, ...publicAuthorities],
    [clientMatters, publicAuthorities]
  );

  const createMatter = React.useCallback(
    async (input: { name: string; matterNumber?: string; description?: string }) => {
      const created = await api<Matter>("/api/matters", jsonInit("POST", input));
      await refresh();
      return created;
    },
    [refresh]
  );

  const addFiles = React.useCallback(
    async (matterId: string, files: File[], onEach?: (done: number) => void) => {
      const results: UploadResult[] = [];
      for (const [i, f] of files.entries()) {
        try {
          const out = await api<{ duplicate: boolean; file?: CaseFileItem }>(
            `/api/matters/${encodeURIComponent(matterId)}/files?name=${encodeURIComponent(f.name)}`,
            { method: "POST", body: f }
          );
          results.push({
            name: f.name,
            ok: true,
            duplicate: out.duplicate,
            queued: !out.duplicate && out.file?.textStatus === "reading",
          });
        } catch (e) {
          const err = e as ApiError;
          results.push({ name: f.name, ok: false, status: err.status, code: err.code, error: err.message });
        }
        onEach?.(i + 1);
      }
      uploadNotices.record(matterId, results);
      await refresh();
      return results;
    },
    [refresh]
  );

  const removeFile = React.useCallback(
    async (matterId: string, fileId: string) => {
      await api(
        `/api/matters/${encodeURIComponent(matterId)}/files/${encodeURIComponent(fileId)}`,
        { method: "DELETE" }
      );
      await refresh();
    },
    [refresh]
  );

  const updateMatter = React.useCallback(
    async (
      matterId: string,
      patch: Partial<Pick<Matter, "name" | "matterNumber" | "description" | "entities" | "neverRedact" | "exactRedactions" | "pinned" | "archived">>
    ) => {
      const out = await api<Matter>(
        `/api/matters/${encodeURIComponent(matterId)}`,
        jsonInit("PATCH", patch)
      );
      await refresh();
      return out;
    },
    [refresh]
  );

  const saveIntake = React.useCallback(
    async (matterId: string, answers: Record<string, string>, skipped: string[]) => {
      await api<Matter>(`${mpath(matterId)}/intake`, jsonInit("POST", { answers, skipped }));
      await refresh();
    },
    [refresh]
  );

  const answerQuestions = React.useCallback(
    async (matterId: string, answers: Record<string, string>, skipped: string[]) => {
      try {
        return await api<Matter>(`${mpath(matterId)}/questions`, jsonInit("POST", { answers, skipped }));
      } finally {
        await refresh();
      }
    },
    [refresh]
  );

  const deleteMatter = React.useCallback(
    async (matterId: string) => {
      await api(`/api/matters/${encodeURIComponent(matterId)}`, { method: "DELETE" });
      uploadNotices.clear(matterId);
      await refresh();
    },
    [refresh]
  );

  const setFileRedaction = React.useCallback(
    async (matterId: string, fileId: string, skipRedaction: boolean) => {
      await api(`${mpath(matterId)}/files/${encodeURIComponent(fileId)}`, jsonInit("PATCH", { skipRedaction }));
      await refresh();
    },
    [refresh]
  );

  const editReview = React.useCallback(
    async (matterId: string, reviewId: string, ops: ReviewEditOp[]) => {
      try {
        const out = await editReviewRequest(matterId, reviewId, ops);
        await refresh();
        return out;
      } catch (e) {
        const err = e as Error & { status?: number };
        if (err.status === 404 || err.status === 409) await refresh();
        throw err;
      }
    },
    [refresh]
  );

  const remapMatter = React.useCallback(
    async (matterId: string) => {
      setProgress((p) => {
        const { [matterId]: _old, ...rest } = p;
        return rest;
      });
      const { job } = await api<{ job: string }>(
        `/api/matters/${encodeURIComponent(matterId)}/map`,
        { method: "POST" }
      );
      follow(matterId, job);
      await refresh();
    },
    [follow, refresh]
  );

  const approveMatter = React.useCallback(
    async (matterId: string, reviewId: string) => {
      setProgress((p) => {
        const { [matterId]: _old, ...rest } = p;
        return rest;
      });
      try {
        const { job } = await api<{ job: string }>(
          `${mpath(matterId)}/approve`,
          jsonInit("POST", { reviewId })
        );
        follow(matterId, job);
      } catch (e) {
        const err = e as Error & { status?: number };
        if (err.status === 409 || err.status === 404) {
          await refresh();
          throw new Error("The redaction changed since you opened it; review it again.");
        }
        throw err;
      }
      await refresh();
    },
    [follow, refresh]
  );

  const discardReview = React.useCallback(
    async (matterId: string) => {
      await api(`${mpath(matterId)}/review/discard`, { method: "POST" });
      setProgress((p) => {
        const { [matterId]: _old, ...rest } = p;
        return rest;
      });
      await refresh();
    },
    [refresh]
  );

  return {
    isLoading: query.isLoading,
    error: query.error instanceof Error ? query.error : null,
    publicAuthorities,
    clientMatters,
    allMatters,
    progress,
    createMatter,
    addFiles,
    removeFile,
    setFileRedaction,
    editReview,
    updateMatter,
    saveIntake,
    answerQuestions,
    deleteMatter,
    remapMatter,
    approveMatter,
    discardReview,
    refresh,
  };
}
