import * as React from "react";
import type { DocId } from "./types";

export type MatterKind = "public_authority" | "client_matter";
export type MapStatus = "mapped" | "needs_remap" | "pending";

export interface CaseFileItem {
  id: string;
  name: string;
  sizeBytes: number;
  category: "Statute / Regulation" | "Contract / Agreement" | "Pleadings & Motions" | "Discovery / Exhibits" | "Research & Authorities";
  addedAt: string;
}

export interface Matter {
  id: string;
  name: string;
  matterNumber?: string;
  kind: MatterKind;
  /** Underlying public doc ID when backed by one of the pre-generated public authorities */
  docId?: DocId;
  description: string;
  mapStatus: MapStatus;
  estimatedTokens?: number;
  files: CaseFileItem[];
  updatedAt: string;
}

export const PUBLIC_AUTHORITIES: Matter[] = [
  {
    id: "far",
    name: "Federal Acquisition Regulation",
    kind: "public_authority",
    docId: "far",
    description: "48 CFR Chapter 1 (eCFR as of 2025-01-01) — Public authority mapped once by Savant.",
    mapStatus: "mapped",
    estimatedTokens: 1_639_769,
    files: [
      {
        id: "far-ecfr",
        name: "FAR_48_CFR_Ch1_2025.xml",
        sizeBytes: 6_559_076,
        category: "Statute / Regulation",
        addedAt: "Pre-mapped",
      },
    ],
    updatedAt: "Pre-mapped",
  },
  {
    id: "corporations_act",
    name: "Corporations Act 2001 (Cth)",
    kind: "public_authority",
    docId: "corporations_act",
    description: "Compilation No. 149, Volumes 1–7 — Australian federal statute mapped once by Savant.",
    mapStatus: "mapped",
    estimatedTokens: 1_980_000,
    files: [
      {
        id: "corps-act-vol1-7",
        name: "Corporations_Act_2001_Vol1-7.txt",
        sizeBytes: 7_920_000,
        category: "Statute / Regulation",
        addedAt: "Pre-mapped",
      },
    ],
    updatedAt: "Pre-mapped",
  },
  {
    id: "caa2021",
    name: "Consolidated Appropriations Act, 2021",
    kind: "public_authority",
    docId: "caa2021",
    description: "H.R. 133 / Pub. L. 116-260 (Enrolled Bill) — Public authority mapped once by Savant.",
    mapStatus: "mapped",
    estimatedTokens: 1_550_000,
    files: [
      {
        id: "caa2021-hr133",
        name: "HR133_CAA_2021_Enrolled.txt",
        sizeBytes: 6_200_000,
        category: "Statute / Regulation",
        addedAt: "Pre-mapped",
      },
    ],
    updatedAt: "Pre-mapped",
  },
];

const STORAGE_KEY = "savant-client-matters-v1";

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function inferCategory(fileName: string): CaseFileItem["category"] {
  const lower = fileName.toLowerCase();
  if (/(agreement|contract|msa|nda|lease|deed|schedule)/.test(lower)) {
    return "Contract / Agreement";
  }
  if (/(complaint|motion|order|pleading|brief|answer)/.test(lower)) {
    return "Pleadings & Motions";
  }
  if (/(exhibit|discovery|deposition|production|email|statement)/.test(lower)) {
    return "Discovery / Exhibits";
  }
  if (/(act|statute|code|cfr|reg|bill)/.test(lower)) {
    return "Statute / Regulation";
  }
  return "Research & Authorities";
}

function loadClientMatters(): Matter[] {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw) as Matter[];
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

export function useMattersStore() {
  const [clientMatters, setClientMatters] = React.useState<Matter[]>(() =>
    loadClientMatters()
  );

  React.useEffect(() => {
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(clientMatters));
    } catch {
      // ignore storage errors
    }
  }, [clientMatters]);

  const allMatters = React.useMemo(
    () => [...clientMatters, ...PUBLIC_AUTHORITIES],
    [clientMatters]
  );

  const createMatter = React.useCallback(
    (input: {
      name: string;
      matterNumber?: string;
      description?: string;
      files: File[];
    }): Matter => {
      const now = new Date().toLocaleDateString(undefined, {
        month: "short",
        day: "numeric",
      });
      const created: Matter = {
        id: `matter-${Date.now().toString(36)}`,
        name: input.name.trim(),
        matterNumber: input.matterNumber?.trim() || undefined,
        kind: "client_matter",
        description:
          input.description?.trim() ||
          "Private client matter — redacted locally before Savant mapping.",
        mapStatus: input.files.length > 0 ? "needs_remap" : "pending",
        files: input.files.map((f, idx) => ({
          id: `file-${Date.now()}-${idx}`,
          name: f.name,
          sizeBytes: f.size,
          category: inferCategory(f.name),
          addedAt: now,
        })),
        updatedAt: now,
      };
      setClientMatters((prev) => [created, ...prev]);
      return created;
    },
    []
  );

  const addFilesToMatter = React.useCallback(
    (matterId: string, files: File[]) => {
      if (!files.length) return;
      const now = new Date().toLocaleDateString(undefined, {
        month: "short",
        day: "numeric",
      });
      setClientMatters((prev) =>
        prev.map((m) => {
          if (m.id !== matterId) return m;
          const added: CaseFileItem[] = files.map((f, idx) => ({
            id: `file-${Date.now()}-${idx}`,
            name: f.name,
            sizeBytes: f.size,
            category: inferCategory(f.name),
            addedAt: now,
          }));
          return {
            ...m,
            files: [...m.files, ...added],
            mapStatus: "needs_remap",
            updatedAt: now,
          };
        })
      );
    },
    []
  );

  const removeFileFromMatter = React.useCallback(
    (matterId: string, fileId: string) => {
      setClientMatters((prev) =>
        prev.map((m) => {
          if (m.id !== matterId) return m;
          const nextFiles = m.files.filter((f) => f.id !== fileId);
          return {
            ...m,
            files: nextFiles,
            mapStatus: nextFiles.length > 0 ? "needs_remap" : "pending",
          };
        })
      );
    },
    []
  );

  return {
    publicAuthorities: PUBLIC_AUTHORITIES,
    clientMatters,
    allMatters,
    createMatter,
    addFilesToMatter,
    removeFileFromMatter,
  };
}
