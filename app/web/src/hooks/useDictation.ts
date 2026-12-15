import * as React from "react";
import { createDictation, type Dictation, type DictationSnapshot } from "@/lib/dictation";
import { insertDictated } from "@/lib/dictationCore";

const IDLE: DictationSnapshot = { state: "idle", seconds: 0, silenceSeconds: 0 };

/** Ties dictation to a controlled textarea. Dictated text is only inserted, never sent. */
export function useDictation(
  textareaRef: React.RefObject<HTMLTextAreaElement | null>,
  getValue: () => string,
  setValue: (v: string) => void,
) {
  const [snap, setSnap] = React.useState<DictationSnapshot>(IDLE);
  const [error, setError] = React.useState<string | null>(null);
  const sel = React.useRef<{ start: number; end: number } | null>(null);
  const valueRef = React.useRef(getValue);
  valueRef.current = getValue;
  const setRef = React.useRef(setValue);
  setRef.current = setValue;
  const dRef = React.useRef<Dictation | null>(null);

  // Remember where the caret was, so text lands there even after focus moves to the mic button.
  React.useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    const save = () => {
      sel.current = { start: el.selectionStart, end: el.selectionEnd };
    };
    const events = ["select", "keyup", "click", "blur"] as const;
    events.forEach((e) => el.addEventListener(e, save));
    return () => events.forEach((e) => el.removeEventListener(e, save));
  }, [textareaRef]);

  if (!dRef.current) {
    dRef.current = createDictation({
      onState: setSnap,
      onError: setError,
      onText: (text) => {
        const value = valueRef.current();
        const s = sel.current ?? { start: value.length, end: value.length };
        const r = insertDictated(value, s.start, s.end, text);
        sel.current = { start: r.caret, end: r.caret };
        setRef.current(r.value);
      },
    });
  }

  React.useEffect(() => () => dRef.current?.stop({ discard: true }), []);

  const start = React.useCallback(async () => {
    setError(null);
    if (!sel.current) {
      const n = valueRef.current().length;
      sel.current = { start: n, end: n };
    }
    await dRef.current?.start();
  }, []);
  const stop = React.useCallback((discard = false) => dRef.current?.stop({ discard }), []);
  const toggle = React.useCallback(() => {
    if (dRef.current?.state === "idle") void start();
    else if (dRef.current?.state === "recording") stop(false);
  }, [start, stop]);

  return { snap, error, start, stop, toggle };
}
