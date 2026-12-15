import * as React from "react";
import {
  ArrowRightIcon,
  BookOpenIcon,
  CheckCircle2Icon,
  FileTextIcon,
  FolderIcon,
  GlobeIcon,
  LockIcon,
  RefreshCwIcon,
  Trash2Icon,
  UploadIcon,
} from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { formatNumber } from "@/lib/api";
import { formatBytes, type Matter } from "@/lib/matters";
import type { RunItemSummary } from "@/lib/types";

interface MatterDetailViewProps {
  matter: Matter;
  relatedItems: RunItemSummary[];
  onAddFiles: (matterId: string, files: File[]) => void;
  onRemoveFile: (matterId: string, fileId: string) => void;
  onStartResearchInMatter: (matter: Matter) => void;
  onSelectItem: (item: RunItemSummary) => void;
}

export function MatterDetailView({
  matter,
  relatedItems,
  onAddFiles,
  onRemoveFile,
  onStartResearchInMatter,
  onSelectItem,
}: MatterDetailViewProps) {
  const fileInputRef = React.useRef<HTMLInputElement | null>(null);
  const isPrivate = matter.kind === "client_matter";

  const handleFilePick = (e: React.ChangeEvent<HTMLInputElement>) => {
    const picked = Array.from(e.target.files ?? []);
    if (picked.length > 0) {
      onAddFiles(matter.id, picked);
      toast.info(
        `Added ${picked.length} file${picked.length === 1 ? "" : "s"} — Savant will re-map this matter to include the new context.`
      );
    }
    e.target.value = "";
  };

  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto flex w-full max-w-[780px] flex-col gap-6 px-5 py-8">
        {/* Matter Header */}
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="flex flex-col gap-1.5">
            <div className="flex flex-wrap items-center gap-2">
              {isPrivate ? (
                <Badge
                  variant="outline"
                  className="gap-1 border-local-border bg-local-subtle text-[11px] text-local"
                >
                  <LockIcon className="size-3" />
                  Client Matter · Private
                </Badge>
              ) : (
                <Badge
                  variant="outline"
                  className="gap-1 text-[11px] text-muted-foreground"
                >
                  <GlobeIcon className="size-3" />
                  Public Authority · Pre-mapped
                </Badge>
              )}

              {matter.mapStatus === "mapped" && (
                <Badge
                  variant="outline"
                  className="gap-1 border-local-border bg-local-subtle text-[11px] text-local"
                >
                  <CheckCircle2Icon className="size-3" />
                  Mapped once
                  {matter.estimatedTokens
                    ? ` · ${formatNumber(matter.estimatedTokens)} tok`
                    : ""}
                </Badge>
              )}

              {matter.mapStatus === "needs_remap" && (
                <Badge
                  variant="outline"
                  className="gap-1 border-egress-border bg-egress-subtle text-[11px] text-egress"
                >
                  <RefreshCwIcon className="size-3" />
                  Updated — Savant will re-map
                </Badge>
              )}
            </div>

            <h2 className="font-serif text-2xl font-medium tracking-tight text-foreground">
              {matter.name}
            </h2>
            <p className="text-xs leading-relaxed text-muted-foreground">
              {matter.description}
            </p>
          </div>

          <Button
            type="button"
            onClick={() => onStartResearchInMatter(matter)}
            className="shrink-0"
          >
            New research in this matter
            <ArrowRightIcon data-icon="inline-end" />
          </Button>
        </div>

        {/* Case Files / Authorities Binder */}
        <section className="flex flex-col gap-3 rounded-xl border border-border bg-card p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              {isPrivate ? (
                <FolderIcon className="size-4 text-local" />
              ) : (
                <BookOpenIcon className="size-4 text-muted-foreground" />
              )}
              <h3 className="text-sm font-medium text-foreground">
                {isPrivate ? "Case files" : "Included authority"}
              </h3>
              <span className="font-mono text-xs text-muted-foreground">
                ({matter.files.length})
              </span>
            </div>

            {isPrivate && (
              <>
                <input
                  ref={fileInputRef}
                  type="file"
                  multiple
                  accept=".pdf,.txt,.md,.docx,.xml,.html"
                  onChange={handleFilePick}
                  className="hidden"
                />
                <Button
                  type="button"
                  variant="outline"
                  size="xs"
                  onClick={() => fileInputRef.current?.click()}
                >
                  <UploadIcon data-icon="inline-start" />
                  Import files
                </Button>
              </>
            )}
          </div>

          {matter.files.length === 0 ? (
            <div className="rounded-lg border border-dashed border-border p-6 text-center text-xs text-muted-foreground">
              No case files attached yet. Import contracts, pleadings, or
              discovery to build this matter&apos;s map.
            </div>
          ) : (
            <ul className="flex flex-col gap-1.5">
              {matter.files.map((f) => (
                <li
                  key={f.id}
                  className="flex items-center justify-between gap-3 rounded-lg border border-border/70 bg-background/60 px-3 py-2 text-xs"
                >
                  <div className="flex min-w-0 items-center gap-2.5">
                    <FileTextIcon className="size-4 shrink-0 text-muted-foreground" />
                    <div className="min-w-0">
                      <p className="truncate font-medium text-foreground">
                        {f.name}
                      </p>
                      <p className="text-[11px] text-muted-foreground">
                        {f.category} · {formatBytes(f.sizeBytes)} · {f.addedAt}
                      </p>
                    </div>
                  </div>
                  {isPrivate && (
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon-xs"
                      onClick={() => onRemoveFile(matter.id, f.id)}
                      aria-label={`Remove ${f.name}`}
                      className="text-muted-foreground hover:text-destructive"
                    >
                      <Trash2Icon />
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          )}

          {isPrivate && matter.mapStatus === "needs_remap" && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-egress-border bg-egress-subtle/50 px-3 py-2 text-xs">
              <span className="text-egress">
                Case files changed. Savant will re-map the redacted matter on
                the next build (backend wiring pending — see BACKEND_TODO.md).
              </span>
              <Button
                type="button"
                variant="outline"
                size="xs"
                onClick={() =>
                  toast.info(
                    "Re-mapping with Savant is queued for backend wiring (see app/web/BACKEND_TODO.md)."
                  )
                }
              >
                <RefreshCwIcon data-icon="inline-start" />
                Re-map with Savant
              </Button>
            </div>
          )}
        </section>

        {/* Prior research memos in this matter */}
        {relatedItems.length > 0 && (
          <section className="flex flex-col gap-2">
            <h3 className="text-xs font-medium text-muted-foreground">
              Research memos in this matter
            </h3>
            <div className="flex flex-col gap-1.5">
              {relatedItems.map((it) => (
                <button
                  key={`${it.run}/${it.model}/${it.id}`}
                  type="button"
                  onClick={() => onSelectItem(it)}
                  className="flex cursor-pointer items-center justify-between gap-3 rounded-xl border border-border bg-card/60 px-3.5 py-2.5 text-left text-xs transition-colors hover:border-ring/50 hover:bg-card"
                >
                  <span className="line-clamp-1 text-foreground">
                    {it.question}
                  </span>
                  <ArrowRightIcon className="size-3.5 shrink-0 text-muted-foreground" />
                </button>
              ))}
            </div>
          </section>
        )}
      </div>
    </div>
  );
}
