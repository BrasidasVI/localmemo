// The text "Copy question + memo" puts on the clipboard, for pasting into any chat app.
// Zero imports, so node --test can run it directly (app/web/tests/copy-text.test.mjs).

export const COPY_INSTRUCTION =
  "Answer using only the quoted provisions; ask for any provision you need by its reference.";

export interface CopySource {
  question: string;
  /** The first memo. */
  memo: string;
  /** Each follow-up's added memo section, in order. */
  followups?: { section_md: string }[];
}

export function buildCopyText(src: CopySource): string {
  const parts = [
    COPY_INSTRUCTION,
    "",
    "## Client's question",
    "",
    src.question.trim(),
    "",
    src.memo.trim(),
  ];
  for (const f of src.followups ?? []) {
    if (f.section_md && f.section_md.trim()) parts.push("", f.section_md.trim());
  }
  return parts.join("\n") + "\n";
}
