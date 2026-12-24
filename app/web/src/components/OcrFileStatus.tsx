import * as React from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangleIcon, CheckIcon, ExternalLinkIcon, Loader2Icon, ScanTextIcon } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/textarea";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { CaseFileItem } from "@/lib/matters";
import { fetchOcrLines, ocrLineImageUrl, rawFileUrl, reviewOcrLine, type OcrLine } from "@/lib/ocr";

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
  const { flagged, check, reviewed = 0 } = file.ocr;
  const label =
    flagged > 0
      ? `OCR · ${flagged} line${flagged === 1 ? "" : "s"} to check`
      : check === "pending"
        ? "OCR · checking…"
        : reviewed > 0
          ? "OCR · checked"
          : "OCR";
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
          flagged + reviewed > 0 ? (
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

/** Why a line was flagged, in words. */
function reason(ln: OcrLine): string {
  const why: string[] = [];
  if (ln.flags.includes("low_confidence")) {
    const what = ln.weak ? `“${ln.weak}”` : "this line";
    why.push(`OCR was only ${Math.round(ln.score * 100)}% sure of ${what}.`);
  }
  if (ln.flags.includes("model_check")) {
    why.push(`The local model thinks ${ln.suspect ? `“${ln.suspect}”` : "a word"} was misread.`);
  }
  return why.join(" ");
}

/** One flagged line: where it is on the page, what was read, and the user's decision about it. */
function OcrLineCard({
  matterId,
  file,
  ln,
  onSaved,
}: {
  matterId: string;
  file: CaseFileItem;
  ln: OcrLine;
  onSaved: (lines: OcrLine[]) => void;
}) {
  const [text, setText] = React.useState(ln.text);
  const [editing, setEditing] = React.useState(false);
  const [saving, setSaving] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [noImage, setNoImage] = React.useState(false);
  const fieldId = React.useId();
  const open = !ln.reviewed || editing;
  const clean = text.trim().split(/\s+/).join(" ");
  const changed = clean !== ln.text;

  const save = async (value: string) => {
    setSaving(true);
    setError(null);
    try {
      const out = await reviewOcrLine(matterId, file.id, ln, value);
      setText(value);
      setEditing(false);
      onSaved(out.lines);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not save this line.");
    } finally {
      setSaving(false);
    }
  };

  const status =
    ln.ocrText === undefined
      ? "Confirmed"
      : ln.text === ""
        ? `Removed (OCR read “${ln.ocrText}”)`
        : `Corrected (OCR read “${ln.ocrText}”)`;

  if (!open) {
    return (
      <li className="flex items-center gap-3 px-3 py-2 text-xs">
        <CheckIcon className="size-3.5 shrink-0 text-muted-foreground" />
        <div className="min-w-0 flex-1">
          {ln.text && <p className="font-mono text-[13px] break-words text-foreground">{ln.text}</p>}
          <p className="text-[11px] break-words text-muted-foreground">
            Page {ln.page} · {status}
          </p>
        </div>
        <Button type="button" variant="ghost" size="sm" onClick={() => setEditing(true)}>
          Change
        </Button>
      </li>
    );
  }

  return (
    <li className="flex flex-col gap-2 p-3 text-xs">
      <div className="flex items-baseline justify-between gap-3">
        <p className="text-foreground">{reason(ln)}</p>
        <a
          href={`${rawFileUrl(matterId, file.id)}${file.ext === ".pdf" ? `#page=${ln.page}` : ""}`}
          target="_blank"
          rel="noopener noreferrer"
          className="flex shrink-0 items-center gap-1 font-medium text-citation hover:underline"
        >
          <ExternalLinkIcon className="size-3.5" />
          Open page {ln.page}
        </a>
      </div>
      {noImage ? (
        <p className="text-muted-foreground">
          No picture of this line is available. Open the page to compare it.
        </p>
      ) : (
        <img
          src={ocrLineImageUrl(matterId, file.id, ln)}
          alt={`Page ${ln.page} of the original, with the unclear part outlined`}
          loading="lazy"
          onError={() => setNoImage(true)}
          className="min-h-24 w-full rounded-md border border-border bg-white object-contain"
        />
      )}
      <div className="flex flex-col gap-1">
        <label htmlFor={fieldId} className="text-[11px] text-muted-foreground">
          {ln.reviewed ? "Text used for this line" : "OCR read the outlined line as"}
        </label>
        {ln.before && <p className="truncate font-mono text-[11px] text-muted-foreground">{ln.before}</p>}
        <Textarea
          id={fieldId}
          rows={1}
          value={text}
          disabled={saving}
          onChange={(e) => setText(e.target.value)}
          className="min-h-9 font-mono text-[13px]"
        />
        {ln.after && <p className="truncate font-mono text-[11px] text-muted-foreground">{ln.after}</p>}
      </div>
      {error && <p className="text-destructive">{error}</p>}
      <div className="flex flex-wrap items-center gap-2">
        {changed && clean ? (
          <Button type="button" size="sm" disabled={saving} onClick={() => save(clean)}>
            Save correction
          </Button>
        ) : (
          <Button type="button" size="sm" disabled={saving || !clean} onClick={() => save(ln.text)}>
            Text is correct
          </Button>
        )}
        {ln.text && (
          <Button type="button" variant="outline" size="sm" disabled={saving} onClick={() => save("")}>
            Not text, remove it
          </Button>
        )}
        {(editing || changed) && (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            disabled={saving}
            onClick={() => {
              setText(ln.text);
              setError(null);
              setEditing(false);
            }}
          >
            Cancel
          </Button>
        )}
      </div>
    </li>
  );
}

/** The lines of an OCR'd file to compare with the original, and confirm or correct. */
export function OcrLinesDialog({
  matterId,
  file,
  onClose,
}: {
  matterId: string;
  file: CaseFileItem | null;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const queryKey = ["ocr-lines", matterId, file?.id];
  const lines = useQuery({
    queryKey,
    queryFn: () => fetchOcrLines(matterId, file!.id),
    enabled: Boolean(file),
  });
  const saved = (next: OcrLine[]) => {
    queryClient.setQueryData(queryKey, { lines: next });
    // A correction changes the file's text: the matter may now need mapping again.
    void queryClient.invalidateQueries({ queryKey: ["matters"] });
    void queryClient.invalidateQueries({ queryKey: ["explorer"] });
  };
  return (
    <Dialog open={Boolean(file)} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Lines to check</DialogTitle>
          <DialogDescription>
            {file?.name}: compare the outlined part of each picture with the text OCR read, then confirm or
            correct it. Icons and logos are sometimes read as stray letters; remove those. If you change any
            text, map the matter again to use it.
          </DialogDescription>
        </DialogHeader>
        <div className="max-h-[65vh] overflow-y-auto rounded-lg border border-border">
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
            {file &&
              lines.data?.lines.map((ln) => (
                <OcrLineCard
                  key={`${file.id}-${ln.page}-${ln.line}`}
                  matterId={matterId}
                  file={file}
                  ln={ln}
                  onSaved={saved}
                />
              ))}
          </ul>
        </div>
      </DialogContent>
    </Dialog>
  );
}
