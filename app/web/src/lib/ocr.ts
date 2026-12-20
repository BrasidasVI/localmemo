import { api } from "./matters";

/** Whether OCR can run on this computer (GET /api/setup/ocr). */
export interface OcrStatus {
  available: boolean;
  platform_supported: boolean;
  reason: string | null;
  /** An install still running (reconnect to its events after a reload). */
  active_job: string | null;
}

/** One line to check in an OCR'd file: low confidence, or flagged by the local model. 1-based. */
export interface OcrLine {
  page: number;
  line: number;
  text: string;
  score: number;
  flags: ("low_confidence" | "model_check")[];
  /** The word the local model thinks OCR misread, when it flagged the line. */
  suspect?: string;
}

export const fetchOcrStatus = () => api<OcrStatus>("/api/setup/ocr");

export const startOcrInstall = () =>
  api<{ job: string }>("/api/setup/ocr", { method: "POST" });

export const fetchOcrLines = (matterId: string, fileId: string) =>
  api<{ lines: OcrLine[] }>(
    `/api/matters/${encodeURIComponent(matterId)}/files/${encodeURIComponent(fileId)}/ocr`
  );

export const rawFileUrl = (matterId: string, fileId: string) =>
  `/api/matters/${encodeURIComponent(matterId)}/files/${encodeURIComponent(fileId)}/raw`;

export const OCR_SECTION_ID = "settings-ocr";
let pendingScroll = false;

/** Go to Settings and scroll to the OCR section (from an upload refused for want of OCR). Leaving a
 * matter's page and the hash change are App's; the scroll happens once Settings has mounted. */
export function openOcrSettings(): void {
  pendingScroll = true;
  if (window.location.hash === "#settings") {
    // Already on Settings underneath an open matter: hashchange would not fire, so fire it.
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  } else {
    window.location.hash = "#settings";
  }
}

/** True once after openOcrSettings(), for SettingsView to scroll to the OCR section. */
export function takePendingOcrScroll(): boolean {
  const was = pendingScroll;
  pendingScroll = false;
  return was;
}
