// The logic of dictation that needs no browser: inserting text into a box, deciding where to cut the
// recording, when to stop it, and keeping pieces in order. No DOM, no imports, so it runs under
// `node --test` (see dictationCore.test.ts).

/** Insert dictated text at the selection, with one space on each side where needed. Never doubles spaces. */
export function insertDictated(
  value: string,
  selStart: number,
  selEnd: number,
  text: string,
): { value: string; caret: number } {
  const start = Math.max(0, Math.min(selStart, value.length));
  const end = Math.max(start, Math.min(selEnd, value.length));
  const piece = text.trim();
  if (!piece) return { value, caret: start };
  const before = value.slice(0, start);
  const after = value.slice(end);
  const lead = before.length > 0 && !/\s$/.test(before) ? " " : "";
  const trail = after.length > 0 && !/^\s/.test(after) ? " " : "";
  const head = before + lead + piece;
  return { value: head + trail + after, caret: head.length };
}

export interface SegmenterOptions {
  pieceSeconds: number; // cut at the first pause after this
  pieceMax: number; // cut here even without a pause
  pause: number; // seconds of quiet that count as a pause
  silence: number; // stop after this long without speech
  totalMax: number; // never record longer than this
  margin: number; // dB above the noise floor that counts as speech
  minLoud: number; // dB; below this is never speech
  floorRise: number; // dB the noise floor may rise per tick
}

export const DEFAULT_SEGMENTER: SegmenterOptions = {
  pieceSeconds: 20,
  pieceMax: 120,
  pause: 0.7,
  silence: 60,
  totalMax: 60 * 60,
  margin: 9,
  minLoud: -58,
  floorRise: 0.02,
};

export type SegmenterAction = "none" | "cut" | "autostop";

export interface Segmenter {
  /** One look at the microphone level (dB, or null when it cannot be read) at time `nowMs`. */
  tick(levelDb: number | null, nowMs: number): SegmenterAction;
  /** A piece came back with no words. Returns true when that makes the recording silent long enough to stop. */
  markEmptyPiece(pieceSeconds: number): boolean;
  /** A piece came back with words. */
  markWords(): void;
  /** Seconds of quiet so far, for the countdown. */
  quietSeconds(nowMs: number): number;
  /** Seconds since the recording started. */
  elapsedSeconds(nowMs: number): number;
  readonly floor: number;
}

export function createSegmenter(startMs: number, options: Partial<SegmenterOptions> = {}): Segmenter {
  const o = { ...DEFAULT_SEGMENTER, ...options };
  let floor = -50;
  let heard = startMs;
  let pieceStart = startMs;
  let wordless = 0;
  return {
    tick(levelDb, nowMs) {
      if (levelDb === null) {
        heard = nowMs; // cannot tell, so do not cut or stop
      } else {
        // The floor follows background noise: down at once, up slowly.
        floor = Math.min(floor + o.floorRise, levelDb);
        if (levelDb > Math.max(floor + o.margin, o.minLoud)) heard = nowMs;
      }
      const quiet = (nowMs - heard) / 1000;
      const piece = (nowMs - pieceStart) / 1000;
      if (quiet >= o.silence || (nowMs - startMs) / 1000 >= o.totalMax) return "autostop";
      if ((piece >= o.pieceSeconds && quiet >= o.pause) || piece >= o.pieceMax) {
        pieceStart = nowMs;
        return "cut";
      }
      return "none";
    },
    markEmptyPiece(pieceSeconds) {
      // Noise can hide silence from the level meter. Pieces without words cannot.
      wordless += pieceSeconds;
      return wordless >= o.silence;
    },
    markWords() {
      wordless = 0;
    },
    quietSeconds: (nowMs) => Math.max(0, Math.floor((nowMs - heard) / 1000)),
    elapsedSeconds: (nowMs) => Math.max(0, Math.floor((nowMs - startMs) / 1000)),
    get floor() {
      return floor;
    },
  };
}

export interface QueuedPiece<T> {
  gen: number;
  seq: number;
  item: T;
}

export interface PieceQueue<T> {
  readonly gen: number;
  /** Start a new generation: everything queued is dropped, and results of older generations are refused. */
  bump(): number;
  push(item: T): QueuedPiece<T>;
  /** The oldest queued piece, removed from the queue. */
  take(): QueuedPiece<T> | undefined;
  /**
   * A piece's text is back. Returns the texts that can now be delivered, in piece order: a result
   * that arrives before an earlier piece's waits for it. An old generation gets an empty list.
   */
  complete(gen: number, seq: number, text: string): string[];
  clear(): void;
  readonly pending: number;
}

export function createPieceQueue<T>(): PieceQueue<T> {
  let gen = 0;
  let nextSeq = 0;
  let nextOut = 0;
  let items: QueuedPiece<T>[] = [];
  let done = new Map<number, string>();
  return {
    get gen() {
      return gen;
    },
    bump() {
      gen += 1;
      nextSeq = 0;
      nextOut = 0;
      items = [];
      done = new Map();
      return gen;
    },
    push(item) {
      const q = { gen, seq: nextSeq++, item };
      items.push(q);
      return q;
    },
    take: () => items.shift(),
    complete(g, seq, text) {
      if (g !== gen) return [];
      done.set(seq, text);
      const out: string[] = [];
      while (done.has(nextOut)) {
        out.push(done.get(nextOut) as string);
        done.delete(nextOut);
        nextOut += 1;
      }
      return out;
    },
    clear() {
      items = [];
    },
    get pending() {
      return items.length;
    },
  };
}
