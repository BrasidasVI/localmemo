import { useQuery } from "@tanstack/react-query";
import { api, type Matter } from "./matters";

export type OverrideGroup = "override" | "limit" | "delay" | "other";

/** Where to find a quote: a structural label and provision for public law, a file and line for a matter. */
export interface Where {
  label: string | null;
  ref: string | null;
  file: string | null;
  line: number | null;
}

export interface Side {
  ref: string | null;
  quote: string | null;
  /** The rule's summary, or the modifier's effect. */
  text: string | null;
  verified: boolean;
  where: Where | null;
  locatable: boolean;
  /** Matches across the case files (client matters only). */
  matches: number | null;
}

export interface Pair {
  id: string;
  order: number;
  entryId: string | null;
  topic: string | null;
  keywords: string[];
  kind: string | null;
  group: OverrideGroup;
  silent: boolean;
  verified: boolean;
  rule: Side;
  mod: Side;
}

export interface ExplorerData {
  sourceId: string;
  title: string;
  builtAt: string | null;
  model: string | null;
  stale: boolean;
  stats: {
    entries: number;
    modifiers: number;
    silent: number;
    verifiedPairs: number;
    skipped: number;
    byGroup: Record<OverrideGroup, number>;
  };
  pairs: Pair[];
}

export type ContextReason = "no_offset" | "source_missing" | "not_found";

export type SourceContext =
  | {
      available: true;
      text: string;
      start: number;
      startLine: number;
      /** Relative to `text`: text.slice(matchStart, matchEnd) is the quote as written in the source. */
      matchStart: number;
      matchEnd: number;
      where: Where;
    }
  | { available: false; reason: ContextReason };

export const GROUPS: { value: OverrideGroup; label: string }[] = [
  { value: "override", label: "Overrides" },
  { value: "limit", label: "Limits" },
  { value: "delay", label: "Delays and extensions" },
  { value: "other", label: "Other" },
];

const sid = (id: string) => encodeURIComponent(id);

export function fetchContext(sourceId: string, pairId: string, side: "rule" | "mod") {
  return api<SourceContext>(
    `/api/explorer/${sid(sourceId)}/context?pair=${encodeURIComponent(pairId)}&side=${side}`
  );
}

/** A public authority's map never changes while the server runs; a matter's refetches on edit or re-map. */
export function useExplorer(matter: Matter, enabled: boolean) {
  const isPublic = matter.kind === "public_authority";
  return useQuery({
    queryKey: isPublic
      ? ["explorer", matter.id]
      : ["explorer", matter.id, matter.updatedAt, matter.mapStatus, matter.mappedAt],
    queryFn: () => api<ExplorerData>(`/api/explorer/${sid(matter.id)}`),
    enabled,
    staleTime: isPublic ? 10 * 60 * 1000 : 0,
    retry: false,
  });
}
