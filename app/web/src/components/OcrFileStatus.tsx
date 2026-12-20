import { useQuery } from "@tanstack/react-query";
import { AlertTriangleIcon, ExternalLinkIcon, Loader2Icon, ScanTextIcon } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { CaseFileItem } from "@/lib/matters";
import { fetchOcrLines, rawFileUrl } from "@/lib/ocr";

const OCR_TOOLTIP =
  "Text was recognised from page images. Quotes from this file come from that text, not the original.";

/** A case file's reading state: OCR progress, its failure, or the OCR badge with lines to check. */
export function OcrFileStatus({ file, onCheck }: { file: CaseFileItem; onCheck: () => void }) {
  if (file.textStatus === "reading") {
    const o = file.ocr;
    const total = o?.pagesOcr ?? 0;
    const page = Math.min((o?.done ?? 0) + 1, Math.max(total, 1));
    return (
      <span className="flex items-center gap-1 text-[11px] text-egress">
        <Loader2Icon className="size-3 animate-spin" />
        {total > 1 ? `Reading (OCR) page ${page} of ${total}` : "Reading (OCR)…"}
      </span>
    );
  }
  if (file.textStatus === "failed") {
    return (
      <span className="flex items-start gap-1 text-[11px] text-destructive">
        <AlertTriangleIcon className="mt-0.5 size-3 shrink-0" />
        {file.textError || "This file could not be read."} Remove it to map the matter.
      </span>
    );
  }
  if (!file.ocr) return null;
  const { flagged, check } = file.ocr;
  const label =
    flagged > 0 ? `OCR · ${flagged} line${flagged === 1 ? "" : "s"} to check` : check === "pending" ? "OCR · checking…" : "OCR";
  const badge = (
    <Badge
      variant="outline"
      className={
        flagged > 0
          ? "h-5 gap-1 border-egress-border bg-egress-subtle px-1.5 text-[10px] text-egress"
          : "h-5 gap-1 px-1.5 text-[10px] text-muted-foreground"
      }
    >
      <ScanTextIcon className="size-3" />
      {label}
    </Badge>
  );
  return (
    <Tooltip>
      <TooltipTrigger
        render={
          flagged > 0 ? (
            <button type="button" onClick={onCheck} className="cursor-pointer" aria-label={`${label}: show them`} />
          ) : (
            <span />
          )
        }
      >
        {badge}
      </TooltipTrigger>
      <TooltipContent side="bottom" className="max-w-64">
        {OCR_TOOLTIP}
        {check === "skipped" && file.ocr.checkReason
          ? ` The local model's check was skipped (${file.ocr.checkReason}).`
          : ""}
      </TooltipContent>
    </Tooltip>
  );
}

/** The lines of an OCR'd file to compare with the original. */
export function OcrLinesDialog({
  matterId,
  file,
  onClose,
}: {
  matterId: string;
  file: CaseFileItem | null;
  onClose: () => void;
}) {
  const lines = useQuery({
    queryKey: ["ocr-lines", matterId, file?.id],
    queryFn: () => fetchOcrLines(matterId, file!.id),
    enabled: Boolean(file),
  });
  return (
    <Dialog open={Boolean(file)} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>Lines to check</DialogTitle>
          <DialogDescription>
            {file?.name}: OCR was unsure of these lines, or the local model thought they look garbled.
            The text is used as read; compare it with the original.
          </DialogDescription>
        </DialogHeader>
        {file && (
          <a
            href={rawFileUrl(matterId, file.id)}
            target="_blank"
            rel="noopener noreferrer"
            className="flex w-fit items-center gap-1 text-xs font-medium text-citation hover:underline"
          >
            <ExternalLinkIcon className="size-3.5" />
            Open original
          </a>
        )}
        <div className="max-h-[50vh] overflow-y-auto rounded-lg border border-border">
          {lines.isLoading && <p className="p-3 text-xs text-muted-foreground">Loading…</p>}
          {lines.error && (
            <p className="p-3 text-xs text-destructive">
              {lines.error instanceof Error ? lines.error.message : "Could not load the lines."}
            </p>
          )}
          {lines.data?.lines.length === 0 && (
            <p className="p-3 text-xs text-muted-foreground">No lines to check.</p>
          )}
          <ul className="divide-y divide-border">
            {lines.data?.lines.map((ln) => (
              <li key={`${ln.page}-${ln.line}`} className="flex flex-col gap-0.5 px-3 py-2 text-xs">
                <span className="font-mono text-[13px] text-foreground">{ln.text}</span>
                <span className="text-[11px] text-muted-foreground">
                  Page {ln.page}, line {ln.line} · confidence {Math.round(ln.score * 100)}%
                  {ln.flags.includes("model_check")
                    ? ` · the local model suspects ${ln.suspect ? `"${ln.suspect}"` : "a misread word"}`
                    : ""}
                  {ln.flags.includes("low_confidence") ? " · low confidence" : ""}
                </span>
              </li>
            ))}
          </ul>
        </div>
      </DialogContent>
    </Dialog>
  );
}
