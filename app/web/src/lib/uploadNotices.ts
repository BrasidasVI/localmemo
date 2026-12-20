// Files that could not be added to a matter, kept on the page until the user dismisses them.
// Plain TypeScript with no imports, so `node --test` can load it directly. The React hook that reads
// this store lives in matters.ts.

export interface UploadResultLike {
  name: string;
  ok: boolean;
  duplicate?: boolean;
  status?: number;
  /** "ocr_required": the file needs OCR, which is off or not available here. */
  code?: string;
  error?: string;
}

export interface UploadNotice {
  name: string;
  reason: string;
  /** True when turning on OCR would let this file be read. */
  needsOcr?: boolean;
}

const EMPTY: readonly UploadNotice[] = Object.freeze([]);

/** The plain-language reason for a failed upload; null when nothing needs saying (added, or a duplicate). */
export function noticeFor(r: UploadResultLike): UploadNotice | null {
  if (r.ok || r.duplicate) return null;
  const err = r.error ?? "";
  let reason: string;
  if (r.code === "ocr_required") {
    return { name: r.name, reason: err || "This file needs OCR.", needsOcr: true };
  }
  if (r.status === 415) {
    reason = "This file type is not supported. Use PDF, Word, text, HTML or XML.";
  } else if (r.status === 413) {
    reason = "Too large (limit 50 MB).";
  } else {
    reason = err || "The upload failed.";
  }
  return { name: r.name, reason };
}

let notices = new Map<string, readonly UploadNotice[]>();
const listeners = new Set<() => void>();

function publish(next: Map<string, readonly UploadNotice[]>) {
  notices = next;
  listeners.forEach((l) => l());
}

/** Add the failures in `results`; a file that now uploaded fine (or is already there) loses its notice. */
export function record(matterId: string, results: UploadResultLike[]) {
  const before = notices.get(matterId) ?? EMPTY;
  const names = new Set(results.filter((r) => r.ok || r.duplicate).map((r) => r.name));
  const kept = before.filter((n) => !names.has(n.name));
  const fresh = results.map(noticeFor).filter((n): n is UploadNotice => n !== null);
  if (kept.length === before.length && fresh.length === 0) return;      // nothing changed
  const failedNow = new Set(fresh.map((n) => n.name));
  const merged = [...kept.filter((n) => !failedNow.has(n.name)), ...fresh];
  const next = new Map(notices);
  if (merged.length) next.set(matterId, Object.freeze(merged));
  else next.delete(matterId);
  publish(next);
}

export function dismissAll(matterId: string) {
  clear(matterId);
}

export function clear(matterId: string) {
  if (!notices.has(matterId)) return;
  const next = new Map(notices);
  next.delete(matterId);
  publish(next);
}

export function get(matterId: string): readonly UploadNotice[] {
  return notices.get(matterId) ?? EMPTY;
}

export function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}
