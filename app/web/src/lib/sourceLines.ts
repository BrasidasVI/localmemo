// Which lines of a document a citation opens. Zero imports, so node --test can run it directly
// (app/web/tests/source-lines.test.mjs).

export type Lines = [number, number];

/** Lines around a citation that are loaded with it, and the most the server returns at once. */
const AROUND = 150;
export const WINDOW = 400;
const MAX_WINDOW = 1000;

/** The window to ask for so that the cited lines and the text around them are in it. */
export function windowAround([a, b]: Lines): { from: number; count: number } {
  const from = Math.max(1, a - AROUND);
  return { from, count: Math.min(MAX_WINDOW, Math.max(WINDOW, b - from + 1 + AROUND)) };
}

/**
 * Can a memo's line numbers be used? They count lines of the matter as it was when the memo was written, so
 * they are wrong once it has been mapped again. "none": the click carried no lines (an older memo).
 */
export function checkLines(args: {
  isMatter: boolean;
  lines: Lines | undefined;
  /** The map the memo was written from. */
  memoHash: string | null | undefined;
  /** The matter's map now. */
  documentHash: string | null | undefined;
}): "use" | "changed" | "none" {
  if (!args.lines) return "none";
  if (!args.isMatter) return "use";
  return args.memoHash && args.memoHash === args.documentHash ? "use" : "changed";
}

export function linesLabel([a, b]: Lines): string {
  return a === b ? `line ${a}` : `lines ${a}–${b}`;
}
