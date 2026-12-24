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
  ShieldOffIcon,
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
import { MapQuestions } from "@/components/MapQuestions";
import { DeleteMatterDialog } from "@/components/MatterActionDialogs";
import { IntakeForm } from "@/components/IntakeForm";
import { OcrFileStatus, OcrLinesDialog } from "@/components/OcrFileStatus";
import { OverrideExplorer } from "@/components/OverrideExplorer";
import { ReviewDialog } from "@/components/ReviewDialog";
import { formatNumber } from "@/lib/api";
import {
  ACCEPTED_FILES,
  ENTITY_KINDS,
  exportAnswersUrl,
  formatBytes,
  formatWhen,
  reportUploads,
  useUploadNotices,
  type CaseFileItem,
  type EntityKind,
  type ReviewEditOp,
  type ReviewEditResult,
  type MapProgress,
  type Matter,
  type RedactionEntity,
  type UploadResult,
} from "@/lib/matters";
import { openOcrSettings } from "@/lib/ocr";
import type { RunItemSummary } from "@/lib/types";

interface MatterDetailViewProps {
  matter: Matter;
  relatedItems: RunItemSummary[];
  /** The Override Explorer has its own address, so a memo can link to it. */
  explorer: boolean;
  onExplorer: (open: boolean) => void;
  onSaveIntake: (matterId: string, answers: Record<string, string>, skipped: string[]) => Promise<void>;
  onAnswerQuestions: (matterId: string, answers: Record<string, string>, skipped: string[]) => Promise<Matter>;
  progress?: MapProgress;
  onAddFiles: (matterId: string, files: File[]) => Promise<UploadResult[]>;
  onRemoveFile: (matterId: string, fileId: string) => Promise<void>;
  onUpdateMatter: (
    matterId: string,
    patch: { entities?: RedactionEntity[]; neverRedact?: string[]; exactRedactions?: string[] }
  ) => Promise<Matter>;
  onSetFileRedaction: (matterId: string, fileId: string, skipRedaction: boolean) => Promise<void>;
  onEditReview: (matterId: string, reviewId: string, ops: ReviewEditOp[]) => Promise<ReviewEditResult>;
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
  explorer,
  onExplorer: setExplorer,
  onSaveIntake,
  onAnswerQuestions,
  progress,
  onAddFiles,
  onRemoveFile,
  onUpdateMatter,
  onSetFileRedaction,
  onEditReview,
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
  const [reviewOpen, setReviewOpen] = React.useState(false);
  const [approving, setApproving] = React.useState(false);
  const [confirmSkip, setConfirmSkip] = React.useState<CaseFileItem | null>(null);
  const { notices, dismiss: dismissNotices } = useUploadNotices(matter.id);
  const mapping =
    matter.mapStatus === "mapping" || matter.mapStatus === "sending" || Boolean(progress?.running);
  const busy = mapping || uploading || approving;
  const [ocrFile, setOcrFile] = React.useState<CaseFileItem | null>(null);
  // OCR never sets busy (uploads, removals and edits stay open); it only holds back mapping.
  const mapBlocked = matter.files.some((f) => f.textStatus === "reading")
    ? "A file is still being read with OCR; mapping can start when it finishes."
    : matter.files.some((f) => f.textStatus === "failed")
      ? "Remove the file that could not be read first."
      : (matter.intake?.open.length ?? 0) > 0
        ? "Answer or skip the questions in About this matter first."
        : null;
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

  const handleSetRedaction = async (file: CaseFileItem, skip: boolean) => {
    try {
      await onSetFileRedaction(matter.id, file.id, skip);
      toast.success(
        skip
          ? `${file.name} will be sent as is. Prepare the matter again to apply it.`
          : `${file.name} will be redacted. Prepare the matter again to apply it.`
      );
    } catch (err) {
      toast.error(errorText(err, "Could not change the setting."));
    }
  };

  const handleRemap = async () => {
    try {
      await onRemap(matter.id);
    } catch (err) {
      toast.error(errorText(err, "Could not start mapping."));
    }
  };

  const handleAnswers = async (answers: Record<string, string>, skipped: string[]) => {
    await onAnswerQuestions(matter.id, answers, skipped);
    const none = Object.keys(answers).length === 0;
    if (none && !matter.paused) {
      toast.success("Questions skipped. The current map is unchanged.");
    } else if (mapBlocked) {
      toast.info(`${none ? "Questions skipped" : "Answers added"}. ${mapBlocked}`);
    } else {
      toast.success(
        none ? "Questions skipped. Preparing to continue…" : "Answers added. Redacting them on this computer for your review…"
      );
      await handleRemap();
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
                  {matter.paused
                    ? (matter.questions?.length ?? 0) > 0
                      ? "Savant is waiting for your answers"
                      : "Ready to continue mapping"
                    : "Changed — needs re-map"}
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
                  {matter.review?.blocked ? "Needs fixing before it can be sent" : "Waiting for your approval"}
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

        {isPrivate && !mapping && (matter.questions?.length ?? 0) > 0 && (
          <MapQuestions
            key={matter.questions!.map((q) => q.id).join()}
            questions={matter.questions!}
            paused={Boolean(matter.paused)}
            disabled={busy}
            onSubmit={handleAnswers}
          />
        )}

        {isPrivate && (
          <IntakeForm
            key={`${matter.id}:${matter.intake?.questions.length ?? 0}`}
            matter={matter}
            disabled={busy}
            onSave={(answers, skipped) => onSaveIntake(matter.id, answers, skipped)}
          />
        )}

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
                  accept={ACCEPTED_FILES}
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
                      <p className="flex items-center gap-1.5 truncate font-medium text-foreground">
                        <span className="truncate">{f.name}</span>
                        {isPrivate && f.skipRedaction && (
                          <Badge variant="outline" className="shrink-0 border-egress-border text-egress">
                            <ShieldOffIcon className="size-3" />
                            Sent as is
                          </Badge>
                        )}
                      </p>
                      <p className="text-[11px] text-muted-foreground">
                        {f.category} · {formatBytes(f.sizeBytes)} · {formatWhen(f.addedAt)}
                      </p>
                      {isPrivate && !f.skipRedaction && f.category === "Statute / Regulation" && (
                        <p className="text-[11px] text-muted-foreground">
                          Public law? You can send it as is, with no redaction, so preparing is much faster.
                        </p>
                      )}
                      {isPrivate && (
                        <div className="mt-0.5">
                          <OcrFileStatus file={f} onCheck={() => setOcrFile(f)} />
                        </div>
                      )}
                    </div>
                  </div>
                  {isPrivate && f.intake && (
                    <span className="flex shrink-0 items-center gap-2 text-[11px] text-muted-foreground">
                      Always redacted
                      <a href={exportAnswersUrl(matter.id)} className="text-foreground underline underline-offset-2">
                        Export
                      </a>
                    </span>
                  )}
                  {isPrivate && !f.intake && (
                    <div className="flex shrink-0 items-center gap-1.5">
                      <select
                        value={f.skipRedaction ? "as_is" : "redact"}
                        onChange={(e) =>
                          e.target.value === "as_is"
                            ? setConfirmSkip(f)
                            : void handleSetRedaction(f, false)
                        }
                        aria-label={`Redaction for ${f.name}`}
                        disabled={busy}
                        className="h-7 rounded-md border border-input bg-transparent px-2 text-xs text-foreground"
                      >
                        <option value="redact">Redact</option>
                        <option value="as_is">Send as is</option>
                      </select>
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
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}

          {isPrivate && notices.length > 0 && (
            <div
              role="alert"
              className="flex flex-col gap-1.5 rounded-lg border border-destructive/40 bg-destructive/5 px-3 py-2 text-xs"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-medium text-destructive">
                  {notices.length} file{notices.length === 1 ? " was" : "s were"} not added
                </span>
                <Button type="button" variant="ghost" size="xs" onClick={dismissNotices}>
                  Dismiss
                </Button>
              </div>
              <ul className="flex flex-col gap-1 text-muted-foreground">
                {notices.map((n) => (
                  <li key={n.name}>
                    <span className="font-medium text-foreground">{n.name}</span>: {n.reason}
                    {n.needsOcr && (
                      <Button type="button" variant="link" size="xs" onClick={openOcrSettings}>
                        Open OCR settings
                      </Button>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {isPrivate && matter.files.length > 0 && (
            <MapPanel
              matter={matter}
              progress={progress}
              mapping={mapping}
              disabled={busy}
              blocked={mapBlocked}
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
        {isPrivate && (
          <KeptListEditor
            matter={matter}
            disabled={busy}
            onSave={(neverRedact) => onUpdateMatter(matter.id, { neverRedact })}
          />
        )}
        {isPrivate && (
          <ExactListEditor
            matter={matter}
            disabled={busy}
            onSave={(exactRedactions) => onUpdateMatter(matter.id, { exactRedactions })}
          />
        )}

        <Dialog open={confirmSkip !== null} onOpenChange={(open) => !open && setConfirmSkip(null)}>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>Send {confirmSkip?.name} as is?</DialogTitle>
              <DialogDescription>
                This file will go to Savant exactly as it is, with no names or details removed. Use this
                only for public text such as statutes, regulations and published decisions.
              </DialogDescription>
            </DialogHeader>
            <DialogFooter>
              <Button type="button" variant="ghost" onClick={() => setConfirmSkip(null)}>
                Keep redacting
              </Button>
              <Button
                type="button"
                onClick={() => {
                  const file = confirmSkip;
                  setConfirmSkip(null);
                  if (file) void handleSetRedaction(file, true);
                }}
              >
                Send as is
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>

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

      <OcrLinesDialog matterId={matter.id} file={ocrFile} onClose={() => setOcrFile(null)} />

      {review && (
        <ReviewDialog
          matter={matter}
          open={reviewOpen}
          onOpenChange={setReviewOpen}
          onApprove={handleApprove}
          onAddTerm={handleAddTerm}
          onEdit={(ops) => {
            const reviewId = matter.review?.reviewId;
            if (!reviewId) return Promise.reject(new Error("There is no redaction to edit."));
            return onEditReview(matter.id, reviewId, ops);
          }}
        />
      )}

      <DeleteMatterDialog
        matter={confirmDelete ? matter : null}
        onClose={() => setConfirmDelete(false)}
        onDelete={onDeleteMatter}
      />
    </div>
  );
}

function MapPanel({
  matter,
  progress,
  mapping,
  disabled,
  blocked,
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
  /** Why mapping cannot start yet (a file is being read with OCR, or failed), if so. */
  blocked: string | null;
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
  const toFix = review?.blocked ? review.problems ?? 0 : 0;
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
  } else if (awaiting && toFix > 0) {
    message = (
      <>
        <strong>Nothing was sent.</strong> The redaction is ready except for{" "}
        {toFix === 1 ? "1 place that needs" : `${toFix} places that need`} you.
      </>
    );
  } else if (awaiting && review) {
    message = (
      <>
        Redaction ready: {formatNumber(review.replacements)} replacements across {review.files} file
        {review.files === 1 ? "" : "s"}, {formatNumber(review.outboundChars)} characters would be sent.{" "}
        {review.newChars != null && (
          <>
            Savant goes on from where it stopped: it has read all but your answers (
            {formatNumber(review.newChars)} characters).{" "}
          </>
        )}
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
  } else if (matter.paused && (matter.questions?.length ?? 0) > 0) {
    message = "Savant has read the matter and is waiting. Answer or skip its questions above to continue.";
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
              {toFix > 0 ? "Fix in the document" : "Review redaction"}
            </Button>
            {toFix === 0 && (
              <Button type="button" variant="outline" size="xs" onClick={onApprove} disabled={disabled}>
                {approving ? (
                  <Loader2Icon data-icon="inline-start" className="animate-spin" />
                ) : (
                  <SendIcon data-icon="inline-start" />
                )}
                {failedWithReview ? "Retry send" : "Approve and send"}
              </Button>
            )}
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
            <Button
              type="button"
              variant="outline"
              size="xs"
              onClick={onRemap}
              disabled={disabled || Boolean(blocked) || (matter.paused && (matter.questions?.length ?? 0) > 0)}
              title={blocked ?? undefined}
            >
              <RefreshCwIcon data-icon="inline-start" />
              {status === "failed" ? "Retry" : status === "mapped" ? "Re-map" : "Redact and review"}
            </Button>
          </div>
        )}
      </div>
      {blocked && !mapping && !awaiting && !failedWithReview && (
        <p className="border-t border-border/60 pt-2 text-[11px] text-egress">{blocked}</p>
      )}
      {(awaiting || failedWithReview) && (review?.skippedFileNames?.length ?? 0) > 0 && (
        <p className="border-t border-border/60 pt-2 text-[11px] text-egress">
          <strong>Sent without redaction:</strong> {review?.skippedFileNames?.join(", ")}
        </p>
      )}
      {(awaiting || failedWithReview) && (review?.kept?.length ?? 0) > 0 && (
        <p className="text-[11px] text-muted-foreground">
          <strong>Kept as written by you:</strong> {review?.kept?.join(", ")}
        </p>
      )}
      {blocked && !mapping && !awaiting && !failedWithReview && (
        <p className="text-[11px] text-muted-foreground">{blocked}</p>
      )}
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

/** Text the user redacted exactly as it is written, from the review. Entries are only removed here. */
function ExactListEditor({
  matter,
  disabled,
  onSave,
}: {
  matter: Matter;
  disabled: boolean;
  onSave: (texts: string[]) => Promise<Matter>;
}) {
  const texts = matter.exactRedactions ?? [];
  const [saving, setSaving] = React.useState(false);

  const remove = async (text: string) => {
    setSaving(true);
    try {
      await onSave(texts.filter((x) => x !== text));
      toast.success("Exact redaction removed. Redact again to apply it.");
    } catch (err) {
      toast.error(errorText(err, "Could not save the list."));
    } finally {
      setSaving(false);
    }
  };

  if (texts.length === 0) return null;
  return (
    <section className="flex flex-col gap-3 rounded-xl border border-border bg-card p-4">
      <div className="flex items-center gap-2">
        <ShieldIcon className="size-4 text-local" />
        <h3 className="text-sm font-medium text-foreground">Exact redactions</h3>
        <span className="font-mono text-xs text-muted-foreground">({texts.length})</span>
      </div>
      <p className="text-[11px] leading-relaxed text-muted-foreground">
        Text you chose to redact while reviewing. Each is replaced exactly as written, in every redacted file.
      </p>
      <ol className="flex flex-col gap-1">
        {texts.map((t, i) => (
          <li
            key={t}
            className="flex items-center gap-2 rounded-md border border-border bg-background/60 py-0.5 pr-0.5 pl-2 text-xs"
          >
            <span className="shrink-0 font-mono text-[11px] text-muted-foreground">{i + 1}</span>
            <span className="min-w-0 flex-1 truncate" title={t.length > 300 ? `${t.slice(0, 300)}…` : t}>
              {t}
            </span>
            <Button
              type="button"
              variant="ghost"
              size="icon-xs"
              aria-label={`Stop redacting exact text ${i + 1}`}
              disabled={disabled || saving}
              onClick={() => void remove(t)}
              className="text-muted-foreground hover:text-destructive"
            >
              <XIcon />
            </Button>
          </li>
        ))}
      </ol>
    </section>
  );
}

function KeptListEditor({
  matter,
  disabled,
  onSave,
}: {
  matter: Matter;
  disabled: boolean;
  onSave: (terms: string[]) => Promise<Matter>;
}) {
  const terms = matter.neverRedact ?? [];
  const [draft, setDraft] = React.useState("");
  const [saving, setSaving] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  const save = async (next: string[], done: string) => {
    setSaving(true);
    setError(null);
    try {
      await onSave(next);
      toast.success(done);
      return true;
    } catch (err) {
      setError(errorText(err, "Could not save the list."));
      return false;
    } finally {
      setSaving(false);
    }
  };

  const add = async () => {
    const t = draft.trim();
    if (t.length < 2) return;
    if (await save([...terms, t], `"${t}" will be kept as written. Prepare again to apply it.`)) setDraft("");
  };

  return (
    <section className="flex flex-col gap-3 rounded-xl border border-border bg-card p-4">
      <div className="flex items-center gap-2">
        <ShieldOffIcon className="size-4 text-muted-foreground" />
        <h3 className="text-sm font-medium text-foreground">Kept as written</h3>
        <span className="font-mono text-xs text-muted-foreground">({terms.length})</span>
      </div>
      <p className="text-[11px] leading-relaxed text-muted-foreground">
        Anything that would otherwise be redacted but that you want Savant to see as written, such as an
        ordinary legal term, an amount or an address. It is left as it is wherever it appears as a whole. A name
        on the Redaction list above cannot also be kept.
      </p>
      {terms.length > 0 && (
        <ul className="flex flex-wrap gap-1.5">
          {terms.map((t) => (
            <li
              key={t}
              className="flex items-center gap-1 rounded-md border border-border bg-background/60 py-0.5 pr-0.5 pl-2 text-xs"
            >
              {t}
              <Button
                type="button"
                variant="ghost"
                size="icon-xs"
                aria-label={`Stop keeping ${t} as written`}
                disabled={disabled || saving}
                onClick={() =>
                  void save(
                    terms.filter((x) => x !== t),
                    `"${t}" will be redacted again. Prepare again to apply it.`
                  )
                }
                className="text-muted-foreground hover:text-destructive"
              >
                <XIcon />
              </Button>
            </li>
          ))}
        </ul>
      )}
      <form
        className="flex items-center gap-1.5"
        onSubmit={(e) => {
          e.preventDefault();
          void add();
        }}
      >
        <Input
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder="A word or phrase to keep as written"
          aria-label="Term to keep as written"
          className="h-7 min-w-40 flex-1 text-xs"
          disabled={disabled || saving}
        />
        <Button type="submit" variant="outline" size="xs" disabled={disabled || saving || draft.trim().length < 2}>
          <PlusIcon data-icon="inline-start" />
          Keep
        </Button>
      </form>
      {error && <p className="text-[11px] text-destructive">{error}</p>}
    </section>
  );
}
