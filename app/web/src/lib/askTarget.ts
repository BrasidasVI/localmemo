// What the Ask view sends for a chosen matter, and what blocks it (no imports: tested with node --test).

export interface AskableMatter {
  id: string;
  kind: string;
  docId?: string;
  askable?: boolean;
  askableReason?: string | null;
}

export interface AskTarget {
  /** The server's document handle: a bundled doc id, or matter:<id> for a client matter. */
  handle: string | null;
  askable: boolean;
  reason: string | null;
}

export function askTarget(matter: AskableMatter | null | undefined): AskTarget {
  if (!matter) return { handle: null, askable: false, reason: null };
  if (matter.docId) return { handle: matter.docId, askable: true, reason: null };
  if (matter.kind !== "client_matter") return { handle: null, askable: false, reason: "Not available." };
  return matter.askable
    ? { handle: `matter:${matter.id}`, askable: true, reason: null }
    : { handle: `matter:${matter.id}`, askable: false, reason: matter.askableReason || "Not mapped yet." };
}

/** The handle a chat item made from this matter carries (for "Research memos in this matter"). */
export function matterHandle(matter: AskableMatter): string {
  return matter.docId ?? `matter:${matter.id}`;
}

/** Setup rows that block this question. A client matter does not need the bundled public-law text,
 * but still needs Ollama and the chosen local model. */
export function askBlockers<R extends { id: string; blocking: boolean }>(rows: R[], target: AskTarget): R[] {
  const forMatter = target.handle?.startsWith("matter:") ?? false;
  return rows.filter((r) => r.blocking && !(forMatter && r.id === "documents"));
}
