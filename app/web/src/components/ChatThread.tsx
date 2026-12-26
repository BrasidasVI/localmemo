import * as React from "react";
import {
  ArrowUpIcon,
  ArrowUpRightIcon,
  ChevronDownIcon,
  ChevronRightIcon,
  CopyIcon,
  ScaleIcon,
  CornerDownRightIcon,
  CpuIcon,
  FileCheck2Icon,
  FileTextIcon,
  GlobeIcon,
  Loader2Icon,
  LockIcon,
  MessageSquarePlusIcon,
  PlusIcon,
  ShieldCheckIcon,
} from "lucide-react";
import { toast } from "sonner";
import { LegalMarkdown } from "@/components/LegalMarkdown";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import {
  docShortName,
  formatDuration,
  formatModelName,
  formatNumber,
  readerName,
  startFollowUp,
} from "@/lib/api";
import { CitationButton, linkCitationsInText } from "@/lib/citations";
import { buildCopyText } from "@/lib/copyText";
import type { ItemDetail, JobEvent, OpenSource, ReaderId, ReaderRound } from "@/lib/types";
import { cn } from "@/lib/utils";

interface ChatThreadProps {
  item?: ItemDetail;
  isLoading: boolean;
  error: Error | null;
  activeReader: ReaderId | null;
  memoPct: string | null;
  sentTotal: number;
  onOpenSource: OpenSource;
  onOpenMemo: () => void;
  onOpenEgress: () => void;
  /** Opens the full list of overrides recorded for this document or matter. */
  onOpenOverrides?: () => void;
  onNewResearch: () => void;
  /** Label for the bottom button: "New research", or "Demo examples" in demo scope. */
  newResearchLabel?: string;
  /** Your own chats take follow-ups; demo items and recorded evaluation runs are read-only. */
  canFollowUp?: boolean;
  /** Reload the item (after a follow-up finishes). */
  onRefresh?: () => void;
}

interface ProgressLine {
  kind: JobEvent["kind"];
  text: string;
}

/** Ask the local model a follow-up, and follow its job until it ends. */
function useFollowUp(item: ItemDetail | undefined, onRefresh?: () => void) {
  const [running, setRunning] = React.useState(false);
  const [pending, setPending] = React.useState<string | null>(null);
  const [lines, setLines] = React.useState<ProgressLine[]>([]);
  const esRef = React.useRef<EventSource | null>(null);

  const follow = React.useCallback(
    (job: string) => {
      esRef.current?.close();
      setRunning(true);
      const es = new EventSource(`/api/jobs/${encodeURIComponent(job)}/events`);
      esRef.current = es;
      es.onmessage = (evt) => {
        const data = JSON.parse(evt.data) as JobEvent;
        if (data.kind === "done") {
          es.close();
          setRunning(false);
          setPending(null);
          setLines([]);
          onRefresh?.();
        } else if (data.kind === "error") {
          es.close();
          setRunning(false);
          setLines((prev) => [...prev, { kind: "error", text: data.text || "The follow-up failed" }]);
        } else if (data.text) {
          setLines((prev) => [...prev, { kind: data.kind, text: data.text as string }]);
        }
      };
      es.onerror = () => {
        if (es.readyState === EventSource.CLOSED) setRunning(false);
      };
    },
    [onRefresh]
  );

  // A different chat: drop the old one's job. Declared first, so that when an item loads, its reset runs
  // before the reconnect below rather than closing the stream the reconnect just opened.
  React.useEffect(() => {
    esRef.current?.close();
    esRef.current = null;
    setRunning(false);
    setPending(null);
    setLines([]);
  }, [item?.run, item?.model, item?.id]);

  // After a reload, pick up a follow-up that is still running.
  React.useEffect(() => {
    if (item?.active_job && !esRef.current) follow(item.active_job);
  }, [item?.active_job, follow]);

  React.useEffect(() => () => esRef.current?.close(), []);

  const send = React.useCallback(
    async (message: string) => {
      if (!item) return;
      setPending(message);
      setLines([]);
      try {
        const { job } = await startFollowUp(item.run, item.model, item.id, message);
        follow(job);
      } catch (err) {
        setPending(null);
        toast.error(err instanceof Error ? err.message : "Could not start the follow-up");
      }
    },
    [item, follow]
  );

  return { running, pending, lines, send };
}

function OverridesButton({ onClick }: { onClick: () => void }) {
  return (
    <Button type="button" variant="outline" size="sm" onClick={onClick} className="w-fit">
      <ScaleIcon data-icon="inline-start" />
      See all recorded overrides
    </Button>
  );
}

export function ChatThread({
  item,
  isLoading,
  error,
  activeReader,
  memoPct,
  sentTotal,
  onOpenSource,
  onOpenMemo,
  onOpenEgress,
  onOpenOverrides,
  onNewResearch,
  newResearchLabel = "New research",
  canFollowUp = false,
  onRefresh,
}: ChatThreadProps) {
  const [questionExpanded, setQuestionExpanded] = React.useState(false);
  const [traceExpanded, setTraceExpanded] = React.useState(false);
  const [draft, setDraft] = React.useState("");
  const followUp = useFollowUp(item, onRefresh);

  // Reset collapse states when switching threads
  React.useEffect(() => {
    setQuestionExpanded(false);
    setTraceExpanded(false);
  }, [item?.run, item?.model, item?.id]);

  if (isLoading) {
    return (
      <div className="mx-auto flex w-full max-w-[760px] flex-col gap-6 px-5 py-8">
        <div className="ml-auto flex w-3/4 flex-col gap-2 rounded-2xl bg-bubble p-4">
          <Skeleton className="h-4 w-full" />
          <Skeleton className="h-4 w-4/5" />
        </div>
        <Skeleton className="h-5 w-80" />
        <div className="flex flex-col gap-3">
          <Skeleton className="h-4 w-full" />
          <Skeleton className="h-4 w-11/12" />
          <Skeleton className="h-4 w-4/5" />
          <Skeleton className="h-4 w-9/12" />
        </div>
      </div>
    );
  }

  if (error || !item) {
    return (
      <div className="mx-auto flex w-full max-w-[760px] flex-col items-center justify-center px-6 py-20 text-center">
        <p className="text-sm text-destructive">
          {error ? error.message : "Could not load this research thread."}
        </p>
      </div>
    );
  }

  const isLongQuestion = item.question.length > 420;
  const readerKey =
    activeReader && item.readers[activeReader]
      ? activeReader
      : Object.keys(item.readers)[0];
  const readerDetail = readerKey ? item.readers[readerKey] : null;
  const rounds: ReaderRound[] = readerDetail
    ? readerDetail.rounds.length > 0
      ? readerDetail.rounds
      : [{ round: 1, reply: readerDetail.markdown, requests: [], resolved: [] }]
    : [];

  const b = item.build || {};
  const u = item.units || {};
  const estTokens = item.doc_chars ? Math.round(item.doc_chars / 4) : null;
  const isChat = item.kind === "chat" || Object.keys(item.readers).length === 0;
  const local = sentTotal === 0;
  const followups = item.followups ?? [];

  const copy = async (text: string, what: string) => {
    try {
      await navigator.clipboard.writeText(text);
      toast.success(`${what} copied`);
    } catch {
      toast.error(`Could not copy ${what.toLowerCase()}`);
    }
  };
  const handleCopyAnswer = (text: string) => copy(text, "Answer");
  const copyQuestionAndMemo = () =>
    copy(buildCopyText({ question: item.question, memo: item.memo, followups }), "Question and memo");

  const submitFollowUp = (e?: React.FormEvent) => {
    e?.preventDefault();
    const text = draft.trim();
    if (!text || followUp.running) return;
    setDraft("");
    void followUp.send(text);
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {/* Scrollable chat stream */}
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto flex w-full max-w-[760px] flex-col gap-6 px-5 pt-7 pb-12">
          {/* Turn 1: User question bubble (Claude Code / ChatGPT / Mistral style) */}
          <div className="flex flex-col items-end gap-1.5">
            <div className="relative w-full max-w-[88%] rounded-2xl bg-bubble px-4 py-3 text-[14.5px] leading-relaxed text-foreground">
              <div
                className={cn(
                  "whitespace-pre-wrap",
                  isLongQuestion && !questionExpanded && "max-h-36 overflow-hidden"
                )}
              >
                {item.question}
              </div>

              {isLongQuestion && !questionExpanded && (
                <div className="pointer-events-none absolute inset-x-0 bottom-8 h-12 bg-gradient-to-t from-bubble to-transparent" />
              )}

              {isLongQuestion && (
                <button
                  type="button"
                  onClick={() => setQuestionExpanded((v) => !v)}
                  className="mt-2 inline-flex cursor-pointer items-center gap-1 text-xs font-medium text-muted-foreground hover:text-foreground"
                >
                  {questionExpanded ? "Show less" : "Show more"}
                  <ChevronDownIcon
                    className={cn(
                      "size-3.5 transition-transform",
                      questionExpanded && "rotate-180"
                    )}
                  />
                </button>
              )}
            </div>
            <span className="px-1 text-[11px] text-muted-foreground">
              {item.doc_title || docShortName(item.doc)}
            </span>
          </div>

          {/* Inline Local Research Trace (Claude Code activity trace style) */}
          <div className="flex flex-col gap-2">
            <button
              type="button"
              onClick={() => setTraceExpanded((v) => !v)}
              className="group flex w-fit max-w-full cursor-pointer items-center gap-2 rounded-lg py-1 text-left text-xs text-muted-foreground transition-colors hover:text-foreground"
            >
              <LockIcon className="size-3.5 shrink-0 text-local" />
              <span className="truncate">
                Built verified memo locally ({formatModelName(item.model)} ·{" "}
                {formatNumber(u.units)} passages · {formatDuration(b.seconds)}) ·{" "}
                {local ? (
                  <span className="font-mono text-local">0 characters sent — nothing left this computer</span>
                ) : (
                  <>
                    <span className="font-mono text-egress">{formatNumber(sentTotal)} chars</span> sent to
                    evaluation readers
                  </>
                )}
              </span>
              <ChevronRightIcon
                className={cn(
                  "size-3.5 shrink-0 transition-transform",
                  traceExpanded && "rotate-90"
                )}
              />
            </button>

            {traceExpanded && (
              <div className="ml-1.5 flex flex-col gap-2.5 border-l border-border pl-4 text-xs">
                <div className="flex items-start gap-2.5">
                  <GlobeIcon className="mt-0.5 size-3.5 shrink-0 text-egress" />
                  <div>
                    <span className="font-medium text-foreground">
                      1. Mapped once by Savant
                    </span>
                    <span className="text-muted-foreground">
                      {" "}
                      — {estTokens ? `${formatNumber(estTokens)} tokens` : "full statute"} indexed for silent overrides &amp; links (public law)
                    </span>
                  </div>
                </div>

                <div className="flex items-start gap-2.5">
                  <CpuIcon className="mt-0.5 size-3.5 shrink-0 text-local" />
                  <div>
                    <span className="font-medium text-foreground">
                      2. Read locally on this computer
                    </span>
                    <span className="text-muted-foreground">
                      {" "}
                      — {formatNumber(u.units)} passages across{" "}
                      {formatNumber(u.sections)} sections ({formatNumber(b.calls)}{" "}
                      calls, {formatDuration(b.seconds)})
                    </span>
                  </div>
                </div>

                <div className="flex items-start gap-2.5">
                  <FileCheck2Icon className="mt-0.5 size-3.5 shrink-0 text-local" />
                  <div>
                    <span className="font-medium text-foreground">
                      3. Verified line-for-line by Python
                    </span>
                    <span className="text-muted-foreground">
                      {" "}
                      — {formatNumber(item.memo.length)} chars of verbatim quotes
                      &amp; checked topic labels{memoPct ? ` (${memoPct}% of the document)` : ""}
                    </span>
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2 pt-0.5">
                  <Button
                    type="button"
                    variant="outline"
                    size="xs"
                    onClick={onOpenMemo}
                    className="h-6 text-[11px]"
                  >
                    <FileTextIcon data-icon="inline-start" />
                    Read research memo
                  </Button>
                  <Button
                    type="button"
                    variant="outline"
                    size="xs"
                    onClick={onOpenEgress}
                    className="h-6 text-[11px]"
                  >
                    <ShieldCheckIcon data-icon="inline-start" />
                    {local
                      ? "Inspect what left (nothing)"
                      : `Inspect what left (${formatNumber(sentTotal)} chars)`}
                  </Button>
                </div>
              </div>
            )}
          </div>

          {/* Your chat: the memo, then each follow-up the local model answered */}
          {isChat && (
            <article className="flex flex-col gap-3">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
                <div className="flex items-center gap-2">
                  <span
                    aria-hidden="true"
                    className="flex size-5 items-center justify-center rounded-full border border-border bg-card font-serif text-[11px] font-semibold text-foreground"
                  >
                    §
                  </span>
                  <span className="font-medium text-foreground">Research memo</span>
                  <span>· {formatModelName(item.model)} on this computer</span>
                </div>
              </div>
              <LegalMarkdown content={item.memo} doc={item.doc} mapHash={item.map_hash} onOpenSource={onOpenSource} />
              {isChat && onOpenOverrides && <OverridesButton onClick={onOpenOverrides} />}
            </article>
          )}

          {isChat &&
            followups.map((f) => (
              <React.Fragment key={`followup-${f.n}`}>
                <div className="flex justify-end">
                  <div className="max-w-[88%] whitespace-pre-wrap rounded-2xl bg-bubble px-4 py-3 text-[14.5px] leading-relaxed text-foreground">
                    {f.message}
                  </div>
                </div>
                <article className="flex flex-col gap-3">
                  <div className="text-xs text-muted-foreground">
                    <span className="font-medium text-foreground">
                      {f.kind === "fetch"
                        ? "Fetched from the document"
                        : f.kind === "documents"
                          ? "Documents in this matter"
                          : "Researched locally"}
                    </span>{" "}
                    ·{" "}
                    {f.kind === "fetch"
                      ? "exact text, found by Python"
                      : f.kind === "documents"
                        ? "listed by Python"
                        : formatModelName(item.model)}
                  </div>
                  <LegalMarkdown content={f.section_md} doc={item.doc} mapHash={f.map_hash} onOpenSource={onOpenSource} />
                  {f.kind === "research" && onOpenOverrides && <OverridesButton onClick={onOpenOverrides} />}
                </article>
              </React.Fragment>
            ))}

          {isChat && followUp.pending && (
            <div className="flex justify-end">
              <div className="max-w-[88%] whitespace-pre-wrap rounded-2xl bg-bubble px-4 py-3 text-[14.5px] leading-relaxed text-foreground">
                {followUp.pending}
              </div>
            </div>
          )}
          {isChat && (followUp.running || followUp.lines.length > 0) && (
            <div className="flex flex-col gap-1.5" role="status" aria-live="polite">
              {followUp.running && (
                <div className="flex items-center gap-2 text-xs text-muted-foreground">
                  <Loader2Icon className="size-3.5 animate-spin text-local" />
                  Working on your follow-up locally…
                </div>
              )}
              <ol className="ml-1.5 flex flex-col gap-1 border-l border-border pl-4 font-mono text-xs">
                {followUp.lines.slice(-8).map((l, i) => (
                  <li key={i} className={cn(l.kind === "error" ? "text-destructive" : "text-muted-foreground")}>
                    {l.text}
                  </li>
                ))}
              </ol>
            </div>
          )}

          {isChat && (
            <div className="flex items-center gap-1">
              <Button
                type="button"
                variant="ghost"
                size="xs"
                onClick={copyQuestionAndMemo}
                className="h-7 gap-1.5 text-xs text-muted-foreground hover:text-foreground"
              >
                <CopyIcon data-icon="inline-start" />
                Copy question + memo
              </Button>
              <span className="text-[11px] text-muted-foreground">
                for a second opinion in any chat app you choose
              </span>
            </div>
          )}

          {/* Recorded evaluation: an AI reader (a stand-in for a lawyer) read the memo */}
          {rounds.map((round, idx) => {
            const hasRequests = (round.requests?.length ?? 0) > 0;
            const resolvedMap = new Map(
              (round.resolved || []).map((entry) => [entry.request, entry])
            );

            if (hasRequests) {
              return (
                <div
                  key={`req-round-${round.round ?? idx}`}
                  className="flex flex-col gap-2 rounded-xl border border-border bg-card/60 px-4 py-3"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                    <span className="inline-flex items-center gap-1.5 font-medium text-foreground">
                      <MessageSquarePlusIcon className="size-3.5 text-citation" />
                      Round {round.round ?? idx + 1} ·{" "}
                      Evaluation reader {readerKey ? readerName(readerKey) : ""} asked for{" "}
                      {round.requests.length} follow-up
                      {round.requests.length === 1 ? "" : "s"}
                    </span>
                    {round.prompt_chars != null && (
                      <span className="inline-flex items-center gap-1 font-mono text-[11px] tabular-nums text-egress">
                        <ArrowUpRightIcon className="size-3" />
                        {formatNumber(round.prompt_chars)} chars sent
                      </span>
                    )}
                  </div>

                  <ul className="flex flex-col gap-2 pt-0.5">
                    {round.requests.map((req, rIdx) => {
                      const res = resolvedMap.get(req);
                      const directHits = res?.resolved ?? [];
                      const searchHits = res?.searched ?? [];
                      const allHits = [
                        ...directHits.map((g) => ({
                          key: g.split("~")[0],
                          label: g.split("~")[0],
                        })),
                        ...searchHits.map((g) => ({
                          key: g.split("~")[0],
                          label: `${g.split("~")[0]} (search)`,
                        })),
                      ];

                      return (
                        <li
                          key={rIdx}
                          className="flex flex-col gap-1 border-t border-border/60 pt-2 text-[13px] first:border-t-0 first:pt-0"
                        >
                          <div className="text-foreground/90">
                            <span className="mr-1.5 font-mono text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">
                              REQUEST
                            </span>
                            {linkCitationsInText(
                              req,
                              item.doc,
                              onOpenSource,
                              `req-${idx}-${rIdx}`
                            )}
                          </div>
                          <div className="flex flex-wrap items-center gap-1 text-xs text-muted-foreground">
                            <CornerDownRightIcon className="size-3.5 shrink-0 text-local" />
                            {allHits.length > 0 ? (
                              <>
                                <span className="text-local">
                                  Python returned:
                                </span>
                                {allHits.map((hit, hIdx) => (
                                  <CitationButton
                                    key={`${hit.key}-${hIdx}`}
                                    refKey={hit.key}
                                    label={hit.label}
                                    onOpenSource={onOpenSource}
                                  />
                                ))}
                              </>
                            ) : (
                              <span className="italic">
                                Nothing matched in the document
                              </span>
                            )}
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                </div>
              );
            }

            const answerText = String(round.reply || "").replace(
              /^ANSWER\s*/i,
              ""
            );

            return (
              <article
                key={`ans-round-${round.round ?? idx}`}
                className="flex flex-col gap-3"
              >
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
                  <div className="flex items-center gap-2">
                    <span
                      aria-hidden="true"
                      className="flex size-5 items-center justify-center rounded-full border border-border bg-card font-serif text-[11px] font-semibold text-foreground"
                    >
                      §
                    </span>
                    <span className="font-medium text-foreground">
                      Evaluation reader: {readerKey ? readerName(readerKey) : "Reader"}
                    </span>
                    <span>· Round {round.round ?? idx + 1} · from memo alone</span>
                  </div>
                  {round.prompt_chars != null && (
                    <span className="font-mono text-[11px] tabular-nums text-muted-foreground">
                      {formatNumber(round.prompt_chars)} chars sent
                    </span>
                  )}
                </div>

                {/* Unboxed clean prose directly on the canvas */}
                <LegalMarkdown
                  content={answerText}
                  doc={item.doc}
                  onOpenSource={onOpenSource}
                />

                {/* ChatGPT / Gemini style minimal icon action strip */}
                <div className="flex items-center gap-1 pt-1">
                  <Tooltip>
                    <TooltipTrigger
                      render={
                        <Button
                          type="button"
                          variant="ghost"
                          size="icon-xs"
                          onClick={() => handleCopyAnswer(answerText)}
                          aria-label="Copy answer"
                          className="text-muted-foreground hover:text-foreground"
                        />
                      }
                    >
                      <CopyIcon />
                    </TooltipTrigger>
                    <TooltipContent side="bottom">Copy answer</TooltipContent>
                  </Tooltip>

                  <Tooltip>
                    <TooltipTrigger
                      render={
                        <Button
                          type="button"
                          variant="ghost"
                          size="xs"
                          onClick={onOpenMemo}
                          className="h-7 gap-1.5 text-xs text-muted-foreground hover:text-foreground"
                        />
                      }
                    >
                      <FileTextIcon data-icon="inline-start" />
                      Research memo
                    </TooltipTrigger>
                    <TooltipContent side="bottom">
                      View the verified quotes sent to this reader
                    </TooltipContent>
                  </Tooltip>

                  <Tooltip>
                    <TooltipTrigger
                      render={
                        <Button
                          type="button"
                          variant="ghost"
                          size="xs"
                          onClick={onOpenEgress}
                          className="h-7 gap-1.5 text-xs text-muted-foreground hover:text-foreground"
                        />
                      }
                    >
                      <ShieldCheckIcon
                        data-icon="inline-start"
                        className="text-local"
                      />
                      What left this computer
                    </TooltipTrigger>
                    <TooltipContent side="bottom">
                      Audit every byte sent off this machine
                    </TooltipContent>
                  </Tooltip>
                </div>
              </article>
            );
          })}
        </div>
      </div>

      {canFollowUp && isChat ? (
        <div className="shrink-0 px-4 pb-3 pt-1">
          <form
            onSubmit={submitFollowUp}
            className="mx-auto flex w-full max-w-[760px] flex-col gap-1.5 rounded-2xl border border-border bg-composer p-2.5 focus-within:border-ring"
          >
            <div className="flex items-end gap-2">
              <textarea
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
                    e.preventDefault();
                    submitFollowUp();
                  }
                }}
                rows={2}
                disabled={followUp.running}
                placeholder="Ask a follow-up"
                aria-label="Ask a follow-up"
                className="min-w-0 flex-1 resize-none bg-transparent px-1.5 py-1 text-sm leading-relaxed text-foreground placeholder:text-muted-foreground focus:outline-none disabled:opacity-60"
              />
              <Button
                type="submit"
                size="icon-sm"
                disabled={!draft.trim() || followUp.running}
                aria-label="Send follow-up"
                className="shrink-0 rounded-xl"
              >
                {followUp.running ? <Loader2Icon className="animate-spin" /> : <ArrowUpIcon />}
              </Button>
            </div>
            <div className="flex items-center justify-between gap-2 px-1.5 text-[11px] text-muted-foreground">
              <span className="flex min-w-0 items-center gap-1.5">
                <LockIcon className="size-3 shrink-0 text-local" />
                <span className="truncate">
                  {item.followup_hint ??
                    "Name a provision or put a term in quotes to fetch it; ask anything else to research it."}
                </span>
              </span>
              <button
                type="button"
                onClick={onNewResearch}
                className="shrink-0 cursor-pointer font-medium text-foreground hover:underline"
              >
                {newResearchLabel}
              </button>
            </div>
          </form>
        </div>
      ) : (
      <div className="shrink-0 px-4 pb-3 pt-1">
        <div className="mx-auto flex w-full max-w-[760px] items-center justify-between gap-3 rounded-2xl border border-border bg-composer px-4 py-2.5 text-xs text-muted-foreground">
          <div className="flex min-w-0 items-center gap-2">
            <LockIcon className="size-3.5 shrink-0 text-local" />
            <span className="truncate">
              {isChat
                ? "Click any highlighted citation to read the source provision locally"
                : "Recorded evaluation run · Click any highlighted citation to read the source provision locally"}
            </span>
          </div>
          <Button
            type="button"
            variant="secondary"
            size="xs"
            onClick={onNewResearch}
            className="h-7 shrink-0 rounded-xl px-3 text-xs"
          >
            <PlusIcon data-icon="inline-start" />
            {newResearchLabel}
          </Button>
        </div>
      </div>
      )}
    </div>
  );
}
