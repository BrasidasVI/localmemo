import * as React from "react";
import {
  AlertTriangleIcon,
  ArrowRightIcon,
  BookOpenIcon,
  CheckCircle2Icon,
  FileTextIcon,
  FolderIcon,
  GlobeIcon,
  Loader2Icon,
  LockIcon,
  PlusIcon,
  RefreshCwIcon,
  ScaleIcon,
  SearchCheckIcon,
  SendIcon,
  ShieldIcon,
  Trash2Icon,
  UploadIcon,
  XIcon,
} from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { OverrideExplorer } from "@/components/OverrideExplorer";
import { ReviewDialog } from "@/components/ReviewDialog";
import { formatNumber } from "@/lib/api";
import {
  ENTITY_KINDS,
  formatBytes,
  formatWhen,
  reportUploads,
  type EntityKind,
  type MapProgress,
  type Matter,
  type RedactionEntity,
  type UploadResult,
} from "@/lib/matters";
import type { RunItemSummary } from "@/lib/types";

interface MatterDetailViewProps {
  matter: Matter;
  relatedItems: RunItemSummary[];
  progress?: MapProgress;
  onAddFiles: (matterId: string, files: File[]) => Promise<UploadResult[]>;
  onRemoveFile: (matterId: string, fileId: string) => Promise<void>;
  onUpdateMatter: (
    matterId: string,
    patch: { entities?: RedactionEntity[] }
  ) => Promise<Matter>;
  onDeleteMatter: (matterId: string) => Promise<void>;
  onRemap: (matterId: string) => Promise<void>;
  onApprove: (matterId: string, reviewId: string) => Promise<void>;
  onDiscardReview: (matterId: string) => Promise<void>;
  onStartResearchInMatter: (matter: Matter) => void;
  onSelectItem: (item: RunItemSummary) => void;
}

function errorText(e: unknown, fallback: string): string {
  return e instanceof Error && e.message ? e.message : fallback;
}

export function MatterDetailView({
  matter,
  relatedItems,
  progress,
  onAddFiles,
  onRemoveFile,
  onUpdateMatter,
  onDeleteMatter,
  onRemap,
  onApprove,
  onDiscardReview,
  onStartResearchInMatter,
  onSelectItem,
}: MatterDetailViewProps) {
  const fileInputRef = React.useRef<HTMLInputElement | null>(null);
  const isPrivate = matter.kind === "client_matter";
  const [uploading, setUploading] = React.useState(false);
  const [confirmDelete, setConfirmDelete] = React.useState(false);
  const [explorer, setExplorer] = React.useState(false);
  const [reviewOpen, setReviewOpen] = React.useState(false);
  const [approving, setApproving] = React.useState(false);
  const mapping =
    matter.mapStatus === "mapping" || matter.mapStatus === "sending" || Boolean(progress?.running);
  const busy = mapping || uploading || approving;
  const review = matter.mapStatus === "awaiting_review" || matter.mapStatus === "failed" ? matter.review : null;
  React.useEffect(() => {
    if (!review) setReviewOpen(false);
  }, [review]);

  const handleFilePick = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const picked = Array.from(e.target.files ?? []);
    e.target.value = "";
    if (picked.length === 0) return;
    setUploading(true);
    try {
      reportUploads(await onAddFiles(matter.id, picked));
    } finally {
      setUploading(false);
    }
  };

  const handleRemove = async (fileId: string) => {
    try {
      await onRemoveFile(matter.id, fileId);
    } catch (err) {
      toast.error(errorText(err, "Could not remove the file."));
    }
  };

  const handleRemap = async () => {
    try {
      await onRemap(matter.id);
    } catch (err) {
      toast.error(errorText(err, "Could not start mapping."));
    }
  };

  const handleApprove = async (reviewId: string) => {
    if (approving) return;
    setApproving(true);
    try {
      await onApprove(matter.id, reviewId);
    } catch (err) {
      toast.error(errorText(err, "Could not send the redaction."));
      throw err;
    } finally {
      setApproving(false);
    }
  };

  const handleDiscard = async () => {
    try {
      await onDiscardReview(matter.id);
      toast.success("Redaction discarded. Nothing was sent.");
    } catch (err) {
      toast.error(errorText(err, "Could not discard the redaction."));
    }
  };

  const handleAddTerm = async (term: string, kind: EntityKind) => {
    const entities = [...(matter.entities ?? []), { name: term, kind, aliases: [] }];
    try {
      await onUpdateMatter(matter.id, { entities });
      await onRemap(matter.id);
      toast.success(`Added "${term}" to the redaction list. Redacting again…`);
    } catch (err) {
      toast.error(errorText(err, "Could not add the term."));
      throw err;
    }
  };

  const handleDelete = async () => {
    try {
      await onDeleteMatter(matter.id);
      setConfirmDelete(false);
      toast.success(`Deleted "${matter.name}" and its local files.`);
    } catch (err) {
      toast.error(errorText(err, "Could not delete the matter."));
    }
  };

  if (explorer && matter.hasMap) {
    return <OverrideExplorer matter={matter} onBack={() => setExplorer(false)} />;
  }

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

              {matter.mapStatus === "needs_remap" && !mapping && (
                <Badge
                  variant="outline"
                  className="gap-1 border-egress-border bg-egress-subtle text-[11px] text-egress"
                >
                  <RefreshCwIcon className="size-3" />
                  Changed — needs re-map
                </Badge>
              )}

              {mapping && (
                <Badge
                  variant="outline"
                  className="gap-1 border-egress-border bg-egress-subtle text-[11px] text-egress"
                >
                  <Loader2Icon className="size-3 animate-spin" />
                  {matter.mapStatus === "sending" ? "Sending to Savant…" : "Redacting…"}
                </Badge>
              )}

              {matter.mapStatus === "awaiting_review" && !mapping && (
                <Badge
                  variant="outline"
                  className="gap-1 border-egress-border bg-egress-subtle text-[11px] text-egress"
                >
                  <SearchCheckIcon className="size-3" />
                  Waiting for your approval
                </Badge>
              )}

              {matter.mapStatus === "failed" && !mapping && (
                <Badge
                  variant="outline"
                  className="gap-1 border-destructive/40 text-[11px] text-destructive"
                >
                  <AlertTriangleIcon className="size-3" />
                  Mapping failed
                </Badge>
              )}

              {matter.mapStatus === "pending" && isPrivate && (
                <Badge variant="outline" className="gap-1 text-[11px] text-muted-foreground">
                  No files yet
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

          <div className="flex shrink-0 items-center gap-2">
            {isPrivate && (
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                onClick={() => setConfirmDelete(true)}
                disabled={busy}
                aria-label="Delete matter"
                title="Delete matter"
                className="text-muted-foreground hover:text-destructive"
              >
                <Trash2Icon />
              </Button>
            )}
            {matter.hasMap && (
              <Button type="button" variant="outline" onClick={() => setExplorer(true)}>
                <ScaleIcon data-icon="inline-start" />
                Review overrides
              </Button>
            )}
            {matter.askable !== false ? (
              <Button
                type="button"
                onClick={() => onStartResearchInMatter(matter)}
                className="shrink-0"
              >
                New research in this matter
                <ArrowRightIcon data-icon="inline-end" />
              </Button>
            ) : (
              <span className="max-w-56 text-right text-xs text-muted-foreground">
                {matter.askableReason ?? "Not mapped yet."} Prepare the matter below, then approve the map
                to ask questions.
              </span>
            )}
          </div>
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
                  disabled={busy}
                >
                  {uploading ? (
                    <Loader2Icon data-icon="inline-start" className="animate-spin" />
                  ) : (
                    <UploadIcon data-icon="inline-start" />
                  )}
                  {uploading ? "Uploading…" : "Import files"}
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
                        {f.category} · {formatBytes(f.sizeBytes)} · {formatWhen(f.addedAt)}
                      </p>
                    </div>
                  </div>
                  {isPrivate && (
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon-xs"
                      onClick={() => handleRemove(f.id)}
                      disabled={busy}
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

          {isPrivate && matter.files.length > 0 && (
            <MapPanel
              matter={matter}
              progress={progress}
              mapping={mapping}
              disabled={busy}
              approving={approving}
              onRemap={handleRemap}
              onReview={() => setReviewOpen(true)}
              onOverrides={() => setExplorer(true)}
              onApprove={() => review && handleApprove(review.reviewId).catch(() => {})}
              onDiscard={handleDiscard}
            />
          )}
        </section>

        {isPrivate && (
          <RedactionListEditor
            matter={matter}
            disabled={busy}
            onSave={(entities) => onUpdateMatter(matter.id, { entities })}
          />
        )}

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

      {review && (
        <ReviewDialog
          matter={matter}
          open={reviewOpen}
          onOpenChange={setReviewOpen}
          onApprove={handleApprove}
          onAddTerm={handleAddTerm}
        />
      )}

      <Dialog open={confirmDelete} onOpenChange={setConfirmDelete}>
        <DialogContent className="sm:max-w-sm">
          <DialogHeader>
            <DialogTitle>Delete this matter?</DialogTitle>
            <DialogDescription>
              &ldquo;{matter.name}&rdquo;, its {matter.files.length} case file
              {matter.files.length === 1 ? "" : "s"}, redaction table and map
              will be removed from this machine. This cannot be undone.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={() => setConfirmDelete(false)}>
              Cancel
            </Button>
            <Button type="button" variant="destructive" onClick={handleDelete}>
              Delete matter
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

function MapPanel({
  matter,
  progress,
  mapping,
  disabled,
  approving,
  onRemap,
  onReview,
  onOverrides,
  onApprove,
  onDiscard,
}: {
  matter: Matter;
  progress?: MapProgress;
  mapping: boolean;
  disabled: boolean;
  approving: boolean;
  onRemap: () => void;
  onReview: () => void;
  onOverrides: () => void;
  onApprove: () => void;
  onDiscard: () => void;
}) {
  const status = matter.mapStatus;
  const review = matter.review;
  const awaiting = status === "awaiting_review" && !mapping && Boolean(review);
  const failedWithReview = status === "failed" && !mapping && Boolean(review);
  const outbound = progress?.outboundChars ?? matter.outboundChars ?? null;
  const warnings = (awaiting || failedWithReview ? review?.warnings : progress?.warnings) ?? [];
  const tone =
    status === "failed" && !mapping
      ? "border-destructive/40 bg-destructive/5"
      : status === "mapped" && !mapping
        ? "border-local-border bg-local-subtle/40"
        : "border-egress-border bg-egress-subtle/50";

  let message: React.ReactNode;
  if (mapping) {
    message =
      progress?.last ||
      (status === "sending" ? "Sending the approved redaction to Savant…" : "Redacting on this machine…");
  } else if (awaiting && review) {
    message = (
      <>
        Redaction ready: {formatNumber(review.replacements)} replacements across {review.files} file
        {review.files === 1 ? "" : "s"}, {formatNumber(review.outboundChars)} characters would be sent.{" "}
        <strong>Nothing has been sent yet.</strong> Review it, then approve.
      </>
    );
  } else if (status === "failed") {
    message = matter.mapError || progress?.error || "Mapping failed.";
  } else if (status === "mapped") {
    message = (
      <>
        Mapped {formatWhen(matter.mappedAt)}
        {outbound != null && <> · {formatNumber(outbound)} redacted characters sent</>}
        {matter.inputTokens != null && <> · {formatNumber(matter.inputTokens)} input tokens</>}
        . Re-mapping an unchanged matter is skipped.
      </>
    );
  } else {
    message =
      "Case files or the redaction list changed. The matter is redacted on this machine first, and you review and approve the redacted text before anything is sent.";
  }

  return (
    <div className={`flex flex-col gap-2 rounded-lg border px-3 py-2 text-xs ${tone}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span
          className={
            status === "failed" && !mapping
              ? "text-destructive"
              : status === "mapped" && !mapping
                ? "text-local"
                : "text-egress"
          }
        >
          {mapping && <Loader2Icon className="mr-1.5 inline size-3 animate-spin" />}
          {message}
          {mapping && outbound != null && (
            <span className="ml-1 font-mono">({formatNumber(outbound)} chars outbound)</span>
          )}
        </span>
        {awaiting || failedWithReview ? (
          <div className="flex flex-wrap gap-1.5">
            <Button type="button" size="xs" onClick={onReview} disabled={disabled}>
              <SearchCheckIcon data-icon="inline-start" />
              Review redaction
            </Button>
            <Button type="button" variant="outline" size="xs" onClick={onApprove} disabled={disabled}>
              {approving ? (
                <Loader2Icon data-icon="inline-start" className="animate-spin" />
              ) : (
                <SendIcon data-icon="inline-start" />
              )}
              {failedWithReview ? "Retry send" : "Approve and send"}
            </Button>
            <Button type="button" variant="ghost" size="xs" onClick={onDiscard} disabled={disabled}>
              Discard
            </Button>
          </div>
        ) : (
          <div className="flex flex-wrap gap-1.5">
            {status === "mapped" && !mapping && (
              <Button type="button" size="xs" onClick={onOverrides}>
                <ScaleIcon data-icon="inline-start" />
                Review overrides
              </Button>
            )}
            <Button type="button" variant="outline" size="xs" onClick={onRemap} disabled={disabled}>
              <RefreshCwIcon data-icon="inline-start" />
              {status === "failed" ? "Retry" : status === "mapped" ? "Re-map" : "Redact and review"}
            </Button>
          </div>
        )}
      </div>
      {warnings.length > 0 && (
        <ul className="flex flex-col gap-1 border-t border-border/60 pt-2 text-[11px] text-muted-foreground">
          {warnings.map((w) => (
            <li key={w} className="flex items-start gap-1.5">
              <AlertTriangleIcon className="mt-0.5 size-3 shrink-0 text-egress" />
              {w}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

interface EntityDraft {
  name: string;
  kind: EntityKind;
  aliases: string;
}

function toDrafts(entities: RedactionEntity[] | undefined): EntityDraft[] {
  return (entities ?? []).map((e) => ({
    name: e.name,
    kind: e.kind,
    aliases: e.aliases.join(", "),
  }));
}

function RedactionListEditor({
  matter,
  disabled,
  onSave,
}: {
  matter: Matter;
  disabled: boolean;
  onSave: (entities: RedactionEntity[]) => Promise<Matter>;
}) {
  const [drafts, setDrafts] = React.useState<EntityDraft[]>(() => toDrafts(matter.entities));
  const [saving, setSaving] = React.useState(false);
  const saved = JSON.stringify(toDrafts(matter.entities));
  React.useEffect(() => {
    setDrafts(JSON.parse(saved) as EntityDraft[]);
  }, [matter.id, saved]);
  const dirty = JSON.stringify(drafts) !== saved;

  const set = (i: number, patch: Partial<EntityDraft>) =>
    setDrafts((d) => d.map((x, j) => (j === i ? { ...x, ...patch } : x)));

  const save = async () => {
    const entities = drafts
      .filter((d) => d.name.trim())
      .map((d) => ({
        name: d.name.trim(),
        kind: d.kind,
        aliases: d.aliases
          .split(",")
          .map((a) => a.trim())
          .filter((a) => a.length >= 2),
      }));
    setSaving(true);
    try {
      await onSave(entities);
      toast.success("Redaction list saved. Re-map to apply it.");
    } catch (err) {
      toast.error(errorText(err, "Could not save the redaction list."));
    } finally {
      setSaving(false);
    }
  };

  return (
    <section className="flex flex-col gap-3 rounded-xl border border-border bg-card p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <ShieldIcon className="size-4 text-local" />
          <h3 className="text-sm font-medium text-foreground">Redaction list</h3>
          <span className="font-mono text-xs text-muted-foreground">({drafts.length})</span>
        </div>
        <Button
          type="button"
          variant="outline"
          size="xs"
          disabled={disabled}
          onClick={() => setDrafts((d) => [...d, { name: "", kind: "PARTY", aliases: "" }])}
        >
          <PlusIcon data-icon="inline-start" />
          Add name
        </Button>
      </div>
      <p className="text-[11px] leading-relaxed text-muted-foreground">
        Names the firm already knows: parties, people, places. Each is replaced with a placeholder
        before anything is sent; a local model also looks for names not on this list. The matter
        number is redacted automatically.
      </p>
      {drafts.length > 0 && (
        <ul className="flex flex-col gap-1.5">
          {drafts.map((d, i) => (
            <li key={i} className="flex flex-wrap items-center gap-1.5">
              <Input
                value={d.name}
                onChange={(e) => set(i, { name: e.target.value })}
                placeholder="Name, e.g. Acme Pty Ltd"
                aria-label="Name"
                className="h-7 min-w-40 flex-1 text-xs"
                disabled={disabled}
              />
              <select
                value={d.kind}
                onChange={(e) => set(i, { kind: e.target.value as EntityKind })}
                aria-label="Kind"
                disabled={disabled}
                className="h-7 rounded-md border border-input bg-transparent px-2 text-xs text-foreground"
              >
                {ENTITY_KINDS.map((k) => (
                  <option key={k.value} value={k.value}>
                    {k.label}
                  </option>
                ))}
              </select>
              <Input
                value={d.aliases}
                onChange={(e) => set(i, { aliases: e.target.value })}
                placeholder="Other names, comma-separated"
                aria-label="Other names"
                className="h-7 min-w-40 flex-1 text-xs"
                disabled={disabled}
              />
              <Button
                type="button"
                variant="ghost"
                size="icon-xs"
                aria-label={`Remove ${d.name || "name"}`}
                disabled={disabled}
                onClick={() => setDrafts((all) => all.filter((_, j) => j !== i))}
                className="text-muted-foreground hover:text-destructive"
              >
                <XIcon />
              </Button>
            </li>
          ))}
        </ul>
      )}
      {dirty && (
        <div className="flex justify-end gap-2">
          <Button
            type="button"
            variant="ghost"
            size="xs"
            onClick={() => setDrafts(JSON.parse(saved) as EntityDraft[])}
            disabled={saving}
          >
            Discard
          </Button>
          <Button type="button" size="xs" onClick={save} disabled={saving || disabled}>
            {saving ? "Saving…" : "Save list"}
          </Button>
        </div>
      )}
    </section>
  );
}
