import { useQuery } from "@tanstack/react-query";
import type { Scope } from "@/lib/hash-route";
import {
  ArrowLeftIcon,
  ArrowUpRightIcon,
  BookTextIcon,
  CopyIcon,
  CpuIcon,
  FileCheck2Icon,
  FileTextIcon,
  FileWarningIcon,
  GlobeIcon,
  LockIcon,
  ShieldCheckIcon,
  XIcon,
} from "lucide-react";
import { toast } from "sonner";
import { plainLinks } from "@/lib/copyText";
import { DocumentView } from "@/components/DocumentView";
import { LegalMarkdown } from "@/components/LegalMarkdown";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import {
  itemDocName,
  fetchSource,
  formatDuration,
  formatModelName,
  formatNumber,
  formatRunStamp,
  readerName,
} from "@/lib/api";
import type { ItemDetail, OpenSource } from "@/lib/types";
import { cn } from "@/lib/utils";

export type InspectorView = "overview" | "memo" | "egress";

interface InspectorPanelProps {
  item: ItemDetail;
  view: InspectorView;
  onViewChange: (view: InspectorView) => void;
  sourceKey: string | null;
  /** The cited lines, the map they belong to, and a count of clicks on citations. */
  sourceLines?: [number, number];
  sourceCols?: [number, number];
  sourceMapHash?: string;
  sourceClick: number;
  onOpenSource: OpenSource;
  onCloseSource: () => void;
  sentTotal: number;
  memoPct: string | null;
  /** Where source text is read from: the workspace, or the committed demo bundle. */
  scope?: Scope;
}

/** What left the computer for a chat over a client matter: one approved redacted map, nothing since. */
function matterEgressText(e: { outbound_chars: number | null; mapped_at: string | null }): string {
  const parts = [
    e.outbound_chars != null ? `${formatNumber(e.outbound_chars)} chars` : "",
    e.mapped_at ? new Date(e.mapped_at).toLocaleDateString() : "",
  ].filter(Boolean);
  return `One approved redacted map sent to Savant${parts.length ? ` (${parts.join(", ")})` : ""}. ` +
    "Questions and follow-ups: 0 chars sent.";
}

export function InspectorPanel({
  item,
  view,
  onViewChange,
  sourceKey,
  sourceLines,
  sourceCols,
  sourceMapHash,
  sourceClick,
  onOpenSource,
  onCloseSource,
  sentTotal,
  memoPct,
  scope = "workspace",
}: InspectorPanelProps) {
  const isSourceOpen = Boolean(sourceKey);
  const wide = isSourceOpen || view === "memo" || view === "egress";

  const sourceQuery = useQuery({
    queryKey: ["source", scope, item.doc, sourceKey],
    queryFn: () => fetchSource(item.doc, sourceKey!, scope),
    enabled: isSourceOpen && scope === "demo",   // the demo holds single sections, not whole documents
    retry: false,
  });

  // Collect provisions returned by Python across reader follow-ups for the Outputs list
  const returnedRefs = Array.from(
    new Set(
      Object.values(item.readers).flatMap((r) =>
        r.rounds.flatMap((round) =>
          (round.resolved || []).flatMap((entry) => [
            ...(entry.resolved || []).map((g) => g.split("~")[0]),
            ...(entry.searched || []).map((g) => g.split("~")[0]),
          ])
        )
      )
    )
  ).slice(0, 12);

  const b = item.build || {};
  const u = item.units || {};
  const estTokens = item.doc_chars ? Math.round(item.doc_chars / 4) : null;
  // Your own chats send nothing: the bars and the ledger then say so.
  const local = sentTotal === 0;
  const matterEgress = item?.egress?.kind === "matter" ? item.egress : null;
  const pctNum =
    !local && item.doc_chars && item.doc_chars > 0
      ? Math.min(100, (item.memo.length / item.doc_chars) * 100)
      : 0;
  const visualBarPct = pctNum > 0 ? Math.max(1.2, pctNum) : 0;

  const egressRows = Object.entries(item.readers).flatMap(([r, detail]) =>
    detail.rounds.map((round) => ({
      reader: readerName(r),
      round: round.round,
      what:
        round.round === 1
          ? "Instructions, question, memo"
          : "Same + requested provisions",
      chars: round.prompt_chars,
    }))
  );

  const handleCopy = async (text: string, label: string) => {
    try {
      await navigator.clipboard.writeText(text);
      toast.success(`${label} copied`);
    } catch {
      toast.error(`Could not copy ${label.toLowerCase()}`);
    }
  };

  const panel = cn(
    "flex h-full shrink-0 flex-col border-l border-border bg-sidebar",
    // A document scrolls to its lines as it opens: a width still changing would wrap them anew.
    !isSourceOpen && "transition-[width] duration-200",
    wide ? "w-[440px] xl:w-[500px]" : "w-[300px] xl:w-[320px]"
  );
  if (sourceKey && scope !== "demo") {
    return (
      <aside aria-label="Research inspector" className={panel}>
        <DocumentView
          doc={item.doc}
          docName={itemDocName(item)}
          sourceKey={sourceKey}
          lines={sourceLines}
          cols={sourceCols}
          memoHash={sourceMapHash}
          click={sourceClick}
          onClose={onCloseSource}
        />
      </aside>
    );
  }

  return (
    <aside aria-label="Research inspector" className={panel}>
      {/* Inspector Header */}
      {isSourceOpen ? (
        <div className="flex h-12 shrink-0 items-center justify-between gap-2 border-b border-border px-3">
          <div className="flex min-w-0 items-center gap-1.5">
            <Button
              type="button"
              variant="ghost"
              size="icon-xs"
              onClick={onCloseSource}
              aria-label="Back to inspector"
              className="text-muted-foreground hover:text-foreground"
            >
              <ArrowLeftIcon />
            </Button>
            <BookTextIcon className="size-3.5 shrink-0 text-citation" />
            <span className="truncate font-mono text-xs font-medium text-foreground">
              {sourceQuery.data?.key || sourceKey}
            </span>
          </div>
          <div className="flex items-center gap-1">
            {sourceQuery.data?.text && (
              <Button
                type="button"
                variant="ghost"
                size="icon-xs"
                onClick={() =>
                  handleCopy(sourceQuery.data!.text, sourceQuery.data!.key)
                }
                aria-label="Copy source text"
                className="text-muted-foreground hover:text-foreground"
              >
                <CopyIcon />
              </Button>
            )}
            <Button
              type="button"
              variant="ghost"
              size="icon-xs"
              onClick={onCloseSource}
              aria-label="Close source"
              className="text-muted-foreground hover:text-foreground"
            >
              <XIcon />
            </Button>
          </div>
        </div>
      ) : (
        <div className="flex h-12 shrink-0 items-center justify-between gap-2 border-b border-border px-3">
          <div
            role="tablist"
            aria-label="Inspector section"
            className="flex items-center gap-1"
          >
            {(
              [
                { id: "overview", label: "Overview" },
                { id: "memo", label: "Memo" },
                { id: "egress", label: "What left" },
              ] as const
            ).map((tab) => {
              const active = view === tab.id;
              return (
                <button
                  key={tab.id}
                  role="tab"
                  type="button"
                  aria-selected={active}
                  onClick={() => onViewChange(tab.id)}
                  className={cn(
                    "cursor-pointer rounded-md px-2.5 py-1 text-xs font-medium transition-colors",
                    active
                      ? "bg-sidebar-accent text-sidebar-accent-foreground"
                      : "text-muted-foreground hover:text-foreground"
                  )}
                >
                  {tab.label}
                </button>
              );
            })}
          </div>

          {view === "memo" && (
            <Button
              type="button"
              variant="ghost"
              size="icon-xs"
              onClick={() => handleCopy(plainLinks(item.memo), "Research memo")}
              aria-label="Copy memo"
              className="text-muted-foreground hover:text-foreground"
            >
              <CopyIcon />
            </Button>
          )}
        </div>
      )}

      {/* Inspector Body */}
      <ScrollArea className="min-h-0 flex-1">
        {isSourceOpen ? (
          <div className="flex flex-col gap-3 p-4">
            {sourceQuery.isLoading ? (
              <div className="flex flex-col gap-2">
                <Skeleton className="h-3.5 w-2/3" />
                <Skeleton className="h-5 w-4/5" />
                <Skeleton className="mt-2 h-4 w-full" />
                <Skeleton className="h-4 w-11/12" />
                <Skeleton className="h-4 w-5/6" />
              </div>
            ) : sourceQuery.error ? (
              <Alert variant="destructive">
                <FileWarningIcon className="size-4" />
                <AlertTitle>Provision not found</AlertTitle>
                <AlertDescription>
                  Could not locate{" "}
                  <span className="font-mono">{sourceKey}</span> in{" "}
                  {itemDocName(item)}.
                </AlertDescription>
              </Alert>
            ) : sourceQuery.data ? (
              <>
                <div className="flex flex-col gap-1.5 border-b border-border pb-3">
                  <p className="font-mono text-[11px] text-muted-foreground">
                    {sourceQuery.data.where || itemDocName(item)}
                  </p>
                  <h3 className="font-serif text-base font-semibold leading-snug text-foreground">
                    {sourceQuery.data.key}
                    {sourceQuery.data.label &&
                    !sourceQuery.data.label.startsWith(sourceQuery.data.key)
                      ? ` — ${sourceQuery.data.label.slice(0, 120)}`
                      : ""}
                  </h3>
                  <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                    <Badge
                      variant="outline"
                      className="h-4.5 border-local-border bg-local-subtle font-mono text-[10px] text-local"
                    >
                      Verified local corpus
                    </Badge>
                    {sourceQuery.data.truncated && (
                      <Badge variant="secondary" className="h-4.5 text-[10px]">
                        Truncated at 60,000 chars
                      </Badge>
                    )}
                  </div>
                </div>
                <pre className="font-serif text-[0.92rem] leading-relaxed whitespace-pre-wrap break-words text-foreground">
                  {sourceQuery.data.text}
                  {sourceQuery.data.truncated ? "\n\n…" : ""}
                </pre>
              </>
            ) : null}
          </div>
        ) : view === "overview" ? (
          <div className="flex flex-col gap-5 p-4 text-xs">
            {/* Section 1: Privacy / Context (Claude Code "Context" analogue) */}
            <section className="flex flex-col gap-2">
              <div className="flex items-center justify-between">
                <h3 className="font-medium text-foreground">Privacy boundary</h3>
                <button
                  type="button"
                  onClick={() => onViewChange("egress")}
                  className="cursor-pointer text-[11px] text-citation hover:underline"
                >
                  Full audit
                </button>
              </div>

              {item.doc_chars != null && item.doc_chars > 0 && (
                <div className="flex flex-col gap-1.5">
                  <div className="flex h-2 w-full overflow-hidden rounded-full bg-local-subtle ring-1 ring-local-border">
                    <div
                      className="h-full bg-egress"
                      style={{ width: `${visualBarPct}%` }}
                    />
                  </div>
                  <div className="flex items-center justify-between font-mono text-[11px] tabular-nums">
                    <span className="text-local">
                      {(100 - pctNum).toFixed(2)}% local
                    </span>
                    <span className="text-egress">
                      {local ? "0 characters sent" : `${memoPct}% sent`}
                    </span>
                  </div>
                </div>
              )}

              <div className="flex flex-col gap-1 pt-0.5 text-[12px] text-muted-foreground">
                <div className="flex justify-between gap-2">
                  <span>Full corpus (local)</span>
                  <span className="font-mono tabular-nums text-foreground">
                    {formatNumber(item.doc_chars)} chars
                  </span>
                </div>
                <div className="flex justify-between gap-2">
                  <span>Verified memo</span>
                  <span className="font-mono tabular-nums text-foreground">
                    {formatNumber(item.memo.length)} chars
                  </span>
                </div>
                <div className="flex justify-between gap-2">
                  <span>{local ? "Sent off this computer" : "Total sent to evaluation readers"}</span>
                  <span className={cn("font-mono tabular-nums", local ? "text-local" : "text-egress")}>
                    {formatNumber(sentTotal)} chars
                  </span>
                </div>
              </div>
            </section>

            <Separator />

            {/* Section 2: Pipeline (4 stages) */}
            <section className="flex flex-col gap-2.5">
              <h3 className="font-medium text-foreground">Pipeline</h3>
              <div className="flex flex-col gap-2 text-[12px]">
                <div className="flex items-start gap-2">
                  <GlobeIcon className="mt-0.5 size-3.5 shrink-0 text-egress" />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center justify-between gap-1">
                      <span className="font-medium text-foreground">1. Map</span>
                      <span className="font-mono text-[10px] text-egress">
                        {matterEgress ? "Redacted · Once" : "Public · Once"}
                      </span>
                    </div>
                    <p className="text-[11px] text-muted-foreground">
                      Savant · {estTokens ? `${formatNumber(estTokens)} tok` : "—"}
                    </p>
                  </div>
                </div>

                <div className="flex items-start gap-2">
                  <CpuIcon className="mt-0.5 size-3.5 shrink-0 text-local" />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center justify-between gap-1">
                      <span className="font-medium text-foreground">2. Read</span>
                      <span className="font-mono text-[10px] text-local">
                        Local
                      </span>
                    </div>
                    <p className="text-[11px] text-muted-foreground">
                      {formatNumber(u.units)} passages · {formatNumber(u.sections)}{" "}
                      sections · {formatDuration(b.seconds)}
                    </p>
                  </div>
                </div>

                <div className="flex items-start gap-2">
                  <FileCheck2Icon className="mt-0.5 size-3.5 shrink-0 text-local" />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center justify-between gap-1">
                      <span className="font-medium text-foreground">
                        3. Verify
                      </span>
                      <span className="font-mono text-[10px] text-local">
                        Python
                      </span>
                    </div>
                    <p className="text-[11px] text-muted-foreground">
                      Verbatim quotes checked word-for-word
                    </p>
                  </div>
                </div>

                {!local && (
                <div className="flex items-start gap-2">
                  <ArrowUpRightIcon className="mt-0.5 size-3.5 shrink-0 text-egress" />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center justify-between gap-1">
                      <span className="font-medium text-foreground">
                        4. Evaluation readers
                      </span>
                      <span className="font-mono text-[10px] text-egress">
                        Memo only
                      </span>
                    </div>
                    <p className="text-[11px] text-muted-foreground">
                      {Object.keys(item.readers).map(readerName).join(", ") || "—"}
                    </p>
                  </div>
                </div>
                )}
              </div>
            </section>

            <Separator />

            {/* Section 3: Outputs (Claude Code "Outputs" analogue) */}
            <section className="flex flex-col gap-1.5">
              <h3 className="font-medium text-foreground">Outputs</h3>
              <button
                type="button"
                onClick={() => onViewChange("memo")}
                className="flex cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 text-left transition-colors hover:bg-sidebar-accent"
              >
                <FileTextIcon className="size-3.5 shrink-0 text-muted-foreground" />
                <span className="min-w-0 flex-1 truncate text-foreground">
                  memo.md
                </span>
                <span className="font-mono text-[10px] tabular-nums text-muted-foreground">
                  {formatNumber(item.memo.length)}c
                </span>
              </button>

              <button
                type="button"
                onClick={() => onViewChange("egress")}
                className="flex cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 text-left transition-colors hover:bg-sidebar-accent"
              >
                <ShieldCheckIcon className="size-3.5 shrink-0 text-local" />
                <span className="min-w-0 flex-1 truncate text-foreground">
                  what-left-this-computer
                </span>
                <span className={cn("font-mono text-[10px] tabular-nums", local ? "text-local" : "text-egress")}>
                  {local ? "nothing" : `${egressRows.length} calls`}
                </span>
              </button>

              {returnedRefs.length > 0 && (
                <div className="mt-1 flex flex-col gap-1">
                  <span className="px-2 text-[11px] text-muted-foreground">
                    Returned provisions
                  </span>
                  {returnedRefs.map((ref) => (
                    <button
                      key={ref}
                      type="button"
                      onClick={() => onOpenSource(ref)}
                      className="flex cursor-pointer items-center gap-2 rounded-md px-2 py-1 text-left transition-colors hover:bg-sidebar-accent"
                    >
                      <BookTextIcon className="size-3.5 shrink-0 text-citation" />
                      <span className="truncate font-mono text-[11.5px] text-foreground">
                        {ref}
                      </span>
                    </button>
                  ))}
                </div>
              )}
            </section>

            <Separator />

            {/* Section 4: Environment */}
            <section className="flex flex-col gap-1.5 text-[11.5px] text-muted-foreground">
              <h3 className="text-xs font-medium text-foreground">Environment</h3>
              <div className="flex items-center gap-1.5">
                <LockIcon className="size-3 text-local" />
                <span className="truncate font-mono">
                  127.0.0.1 · {formatModelName(item.model)}
                </span>
              </div>
              <span className="truncate font-mono text-[11px]">
                {formatRunStamp(item.run)}
              </span>
            </section>
          </div>
        ) : view === "memo" ? (
          <div className="flex flex-col gap-3 p-4">
            <div className="flex items-center gap-2 rounded-lg border border-local-border bg-local-subtle/60 px-3 py-2 text-[11.5px]">
              <FileCheck2Icon className="size-3.5 shrink-0 text-local" />
              <span className="text-foreground">
                Verified quotes &amp; checked topic labels only — no local-model
                conclusions.
              </span>
            </div>
            <LegalMarkdown
              content={item.memo}
              doc={item.doc}
              mapHash={item.map_hash}
              onOpenSource={onOpenSource}
              className="text-[13.5px]"
            />
          </div>
        ) : (
          /* Egress Audit View */
          <div className="flex flex-col gap-4 p-4 text-xs">
            {/* Proportion bar */}
            {item.doc_chars != null && item.doc_chars > 0 && (
              <div className="flex flex-col gap-2 rounded-lg border border-border bg-card p-3.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium text-foreground">
                    Document exposure ratio
                  </span>
                  <span className="font-mono text-[11px] font-medium text-local">
                    {(100 - pctNum).toFixed(2)}% stayed local
                  </span>
                </div>
                <div className="flex h-2.5 w-full overflow-hidden rounded-full bg-local-subtle ring-1 ring-local-border">
                  <div
                    className="h-full bg-egress"
                    style={{ width: `${visualBarPct}%` }}
                  />
                </div>
                <div className="flex justify-between font-mono text-[10.5px] tabular-nums">
                  <span className="text-egress">
                    {local
                      ? "Sent: 0"
                      : `Memo: ${formatNumber(item.memo.length)} (${memoPct}%)`}
                  </span>
                  <span className="text-local">
                    Corpus: {formatNumber(item.doc_chars)}
                  </span>
                </div>
              </div>
            )}

            {/* Stayed vs Sent */}
            <div className="flex flex-col gap-2.5">
              <div className="rounded-lg border border-local-border bg-local-subtle/35 p-3">
                <div className="flex items-center gap-1.5 font-medium text-local">
                  <LockIcon className="size-3.5" />
                  Stayed on this computer
                </div>
                <ul className="mt-1.5 flex list-disc flex-col gap-1 pl-4 text-[11.5px] leading-relaxed text-foreground">
                  <li>
                    Full document ({formatNumber(item.doc_chars)} characters)
                  </li>
                  <li>
                    All local extraction forms ({formatNumber(u.units)} passages
                    in {formatNumber(u.sections)} sections)
                  </li>
                  <li>
                    For private matters: names, amounts, identifiers, and the
                    redaction lookup table
                  </li>
                </ul>
              </div>

              {local ? (
                <div className="rounded-lg border border-border bg-card p-3">
                  <div className="flex items-center gap-1.5 font-medium text-foreground">
                    <ArrowUpRightIcon className="size-3.5" />
                    {matterEgress ? "Sent off this computer by this chat: nothing" : "Sent off this computer: nothing"}
                  </div>
                  <ul className="mt-1.5 flex list-disc flex-col gap-1 pl-4 text-[11.5px] leading-relaxed text-foreground">
                    <li>
                      0 characters sent — nothing left this computer. The local
                      model wrote the memo and answers your follow-ups here.
                    </li>
                    {matterEgress ? (
                      <li>{matterEgressText(matterEgress)}</li>
                    ) : (
                      <li>
                        The map was built once, by Savant, from the public document,
                        before you asked. Your question was not sent.
                      </li>
                    )}
                  </ul>
                </div>
              ) : (
              <div className="rounded-lg border border-egress-border bg-egress-subtle/35 p-3">
                <div className="flex items-center gap-1.5 font-medium text-egress">
                  <ArrowUpRightIcon className="size-3.5" />
                  Sent to the evaluation readers
                </div>
                <ul className="mt-1.5 flex list-disc flex-col gap-1 pl-4 text-[11.5px] leading-relaxed text-foreground">
                  <li>
                    Question and verified research memo (
                    {formatNumber(item.memo.length)} chars
                    {memoPct ? `, ${memoPct}%` : ""})
                  </li>
                  <li>
                    Verbatim provisions requested in follow-up rounds
                  </li>
                  <li>
                    Map built once from public statute, not from client material
                  </li>
                </ul>
              </div>
              )}
            </div>

            {/* Transmission ledger */}
            <div className="overflow-hidden rounded-lg border border-border bg-card">
              <div className="flex items-center justify-between border-b border-border px-3 py-2">
                <span className="font-medium text-foreground">
                  Outbound transmission ledger
                </span>
                <span className="font-mono text-[11px] tabular-nums text-egress">
                  {formatNumber(sentTotal)} chars total
                </span>
              </div>
              <Table>
                <TableHeader>
                  <TableRow className="bg-muted/35 hover:bg-muted/35">
                    <TableHead className="h-8 pl-3 text-[11px]">Evaluation reader</TableHead>
                    <TableHead className="h-8 text-[11px]">Rd</TableHead>
                    <TableHead className="h-8 text-[11px]">Payload</TableHead>
                    <TableHead className="h-8 pr-3 text-right text-[11px]">
                      Chars
                    </TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {egressRows.length > 0 ? (
                    egressRows.map((row, idx) => (
                      <TableRow key={`${row.reader}-${row.round}-${idx}`}>
                        <TableCell className="py-2 pl-3 text-[11.5px] font-medium">
                          {row.reader}
                        </TableCell>
                        <TableCell className="py-2 font-mono text-[11px] text-muted-foreground">
                          R{row.round}
                        </TableCell>
                        <TableCell className="py-2 text-[11px] text-muted-foreground">
                          {row.what}
                        </TableCell>
                        <TableCell className="py-2 pr-3 text-right font-mono text-[11px] tabular-nums">
                          {formatNumber(row.chars)}
                        </TableCell>
                      </TableRow>
                    ))
                  ) : (
                    <TableRow>
                      <TableCell
                        colSpan={4}
                        className="py-4 text-center text-xs text-muted-foreground"
                      >
                        {local
                          ? "0 characters sent — nothing left this computer."
                          : "No reader rounds recorded."}
                      </TableCell>
                    </TableRow>
                  )}
                </TableBody>
              </Table>
            </div>
          </div>
        )}
      </ScrollArea>
    </aside>
  );
}
