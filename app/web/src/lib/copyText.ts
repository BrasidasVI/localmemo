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

/** Links to provisions and to source lines only work inside the app: keep their text. */
export function plainLinks(md: string): string {
  return md.replace(/\[((?:\\.|[^\]\\])*)\]\(#([^)\s]*)\)/g, (_, text: string, to: string) =>
    // The names of provisions are in table cells, where an escaped "|" must stay escaped.
    text.replace(to.startsWith("src=") ? /\\([\\`*_[\]<>|#])/g : /\\([\\`*_[\]<>])/g, "$1"));
}

export function buildCopyText(src: CopySource): string {
  const parts = [
    COPY_INSTRUCTION,
    "",
    "## Client's question",
    "",
    src.question.trim(),
    "",
    plainLinks(src.memo.trim()),
  ];
  for (const f of src.followups ?? []) {
    if (f.section_md && f.section_md.trim()) parts.push("", plainLinks(f.section_md.trim()));
  }
  return parts.join("\n") + "\n";
}
