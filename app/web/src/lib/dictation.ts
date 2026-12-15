// Browser shell for dictation: microphone, MediaRecorder, level meter, and posting pieces to the
// local server. All decisions (where to cut, when to stop, ordering) live in dictationCore.ts.
import { createPieceQueue, createSegmenter, type Segmenter } from "./dictationCore";

export type DictationState = "idle" | "starting" | "recording" | "transcribing";

export interface DictationSnapshot {
  state: DictationState;
  seconds: number;
  silenceSeconds: number;
}

export interface DictationHandlers {
  onText: (text: string) => void;
  onState: (s: DictationSnapshot) => void;
  onError: (message: string) => void;
}

export interface Dictation {
  start(): Promise<void>;
  stop(opts?: { discard?: boolean }): void;
  readonly state: DictationState;
}

const MSG_FAILED = "Couldn't transcribe that part; please try again";
const MSG_BUSY = "Dictation is busy; try again in a moment";
const MSG_MIC = "Couldn't use the microphone. Check that it is allowed and plugged in.";
const TICK_MS = 100;

function pickMime(): string | undefined {
  for (const m of ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"]) {
    if (typeof MediaRecorder !== "undefined" && MediaRecorder.isTypeSupported(m)) return m;
  }
  return undefined;
}

export function createDictation(h: DictationHandlers): Dictation {
  const queue = createPieceQueue<{ blob: Blob; seconds: number }>();
  let state: DictationState = "idle";
  let stream: MediaStream | null = null;
  let ctx: AudioContext | null = null;
  let analyser: AnalyserNode | null = null;
  let recorder: MediaRecorder | null = null;
  let seg: Segmenter | null = null;
  let timer: ReturnType<typeof setInterval> | null = null;
  let abort: AbortController | null = null;
  let pump = false;
  let pieceStartMs = 0;
  let recording = false;
  let starting = false;

  const emit = () => {
    const now = performance.now();
    h.onState({
      state,
      seconds: seg && recording ? seg.elapsedSeconds(now) : 0,
      silenceSeconds: seg && recording ? seg.quietSeconds(now) : 0,
    });
  };
  const setState = (s: DictationState) => {
    state = s;
    emit();
  };

  function level(): number | null {
    if (!analyser) return null;
    const buf = new Float32Array(analyser.fftSize);
    analyser.getFloatTimeDomainData(buf);
    let sum = 0;
    for (const v of buf) sum += v * v;
    const rms = Math.sqrt(sum / buf.length);
    if (!Number.isFinite(rms)) return null;
    return 20 * Math.log10(Math.max(rms, 1e-8));
  }

  function release() {
    if (timer) clearInterval(timer);
    timer = null;
    recording = false;
    stream?.getTracks().forEach((t) => t.stop());
    stream = null;
    void ctx?.close().catch(() => undefined);
    ctx = null;
    analyser = null;
    recorder = null;
  }

  function finishIfDone() {
    if (!recording && !pump && queue.pending === 0 && state !== "idle") {
      release();
      setState("idle");
    }
  }

  async function drain() {
    if (pump) return;
    pump = true;
    const gen = queue.gen;
    try {
      for (;;) {
        const piece = queue.take();
        if (!piece) break;
        if (piece.gen !== queue.gen) continue;
        if (!recording) setState("transcribing");
        let text = "";
        try {
          const res = await fetch("/api/dictation/transcribe", {
            method: "POST",
            headers: { "Content-Type": piece.item.blob.type.split(";")[0] || "audio/webm" },
            body: piece.item.blob,
            signal: abort?.signal,
          });
          if (!res.ok) {
            if (gen === queue.gen) fail(res.status === 503 ? MSG_BUSY : MSG_FAILED);
            return;
          }
          const data = (await res.json()) as { text?: string };
          text = (data.text ?? "").trim();
        } catch (err) {
          if ((err as { name?: string })?.name !== "AbortError" && gen === queue.gen) fail(MSG_FAILED);
          return;
        }
        for (const t of queue.complete(piece.gen, piece.seq, text)) {
          if (t) h.onText(t);
        }
        if (piece.gen === queue.gen) {
          if (text) seg?.markWords();
          else if (seg?.markEmptyPiece(piece.item.seconds) && recording) stopRecording();
        }
      }
    } finally {
      pump = false;
      finishIfDone();
    }
  }

  function fail(message: string) {
    discard();
    h.onError(message);
  }

  function discard() {
    abort?.abort();
    abort = null;
    queue.bump();
    try {
      if (recorder && recorder.state !== "inactive") {
        recorder.ondataavailable = null;
        recorder.onstop = null;
        recorder.stop();
      }
    } catch {
      /* already stopped */
    }
    release();
    setState("idle");
  }

  /** Close the current piece and start the next one; the browser needs a fresh recorder for a complete file. */
  function cutPiece(last: boolean) {
    const rec = recorder;
    if (!rec || rec.state === "inactive" || !stream) return;
    const gen = queue.gen;
    const started = pieceStartMs;
    const now = performance.now();
    pieceStartMs = now;
    const chunks: Blob[] = [];
    rec.ondataavailable = (e) => e.data.size > 0 && chunks.push(e.data);
    rec.onstop = () => {
      if (gen !== queue.gen) return;
      const blob = new Blob(chunks, { type: rec.mimeType || "audio/webm" });
      if (blob.size > 0) {
        queue.push({ blob, seconds: (now - started) / 1000 });
        void drain();
      } else finishIfDone();
    };
    rec.stop();
    if (!last) startRecorder();
  }

  function startRecorder() {
    if (!stream) return;
    const mime = pickMime();
    recorder = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
    recorder.start();
  }

  function stopRecording() {
    if (!recording) return;
    recording = false;
    if (timer) clearInterval(timer);
    timer = null;
    cutPiece(true);
    stream?.getTracks().forEach((t) => t.stop());
    void ctx?.close().catch(() => undefined);
    ctx = null;
    analyser = null;
    setState("transcribing");
  }

  return {
    get state() {
      return state;
    },
    async start() {
      if (state !== "idle" || starting) return;
      starting = true;
      setState("starting");
      queue.bump();
      abort = new AbortController();
      const gen = queue.gen;
      try {
        stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        if (gen !== queue.gen) {
          stream.getTracks().forEach((t) => t.stop());
          return;
        }
        ctx = new AudioContext();
        analyser = ctx.createAnalyser();
        analyser.fftSize = 2048;
        ctx.createMediaStreamSource(stream).connect(analyser);
        const now = performance.now();
        seg = createSegmenter(now);
        pieceStartMs = now;
        startRecorder();
        recording = true;
        setState("recording");
        timer = setInterval(() => {
          const t = performance.now();
          const action = seg ? seg.tick(level(), t) : "none";
          if (action === "cut") cutPiece(false);
          else if (action === "autostop") stopRecording();
          else emit();
        }, TICK_MS);
      } catch {
        release();
        setState("idle");
        h.onError(MSG_MIC);
      } finally {
        starting = false;
      }
    },
    stop(opts) {
      if (state === "idle") return;
      if (opts?.discard) discard();
      else stopRecording();
    },
  };
}
