import * as React from "react";
import {
  ArrowUpIcon,
  ArrowUpRightIcon,
  BookOpenIcon,
  CheckIcon,
  ChevronDownIcon,
  FileTextIcon,
  FolderIcon,
  FolderPlusIcon,
  Loader2Icon,
  LockIcon,
  MicIcon,
  SettingsIcon,
  SquareIcon,
  UploadIcon,
  XIcon,
} from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { LocalMemoLogo } from "@/components/LocalMemoLogo";
import { useDictation } from "@/hooks/useDictation";
import { refreshDictationStatus, useDictationStatus } from "@/hooks/useDictationStatus";
import { startAskJob } from "@/lib/api";
import { formatBytes, type Matter } from "@/lib/matters";
import { askBlockers, askTarget } from "@/lib/askTarget";
import { setupRows } from "@/lib/setupRows";
import type { EnvironmentInfo, JobEvent, RunItemSummary } from "@/lib/types";
import { cn } from "@/lib/utils";

interface AskChatViewProps {
  env?: EnvironmentInfo;
  localModel?: string;
  clientMatters: Matter[];
  publicAuthorities: Matter[];
  selectedMatterId: string | null;
  onSelectMatterId: (id: string | null) => void;
  onOpenNewMatter: (prefillFiles?: File[]) => void;
  sampleItems: RunItemSummary[];
  onSelectSample: (item: RunItemSummary) => void;
  onJobDone: (run: string, model: string, id: string) => void;
  /** Opens Settings at the Setup card. */
  onOpenSetup?: () => void;
  /** Opens a client matter's page (to prepare, review and map it). */
  onOpenMatter?: (id: string) => void;
  /** The server refused the question (e.g. the matter changed since its map): reload the matters. */
  onAskRefused?: () => void;
}

interface LogEntry {
  elapsedSec: number;
  kind: JobEvent["kind"];
  text: string;
}

export function AskChatView({
  env,
  localModel,
  clientMatters,
  publicAuthorities,
  selectedMatterId,
  onSelectMatterId,
  onOpenNewMatter,
  sampleItems,
  onSelectSample,
  onJobDone,
  onOpenSetup,
  onOpenMatter,
  onAskRefused,
}: AskChatViewProps) {
  const [question, setQuestion] = React.useState("");
  const [attachedFiles, setAttachedFiles] = React.useState<File[]>([]);
  const [running, setRunning] = React.useState(false);
  const [submittedQuestion, setSubmittedQuestion] = React.useState<string | null>(
    null
  );
  const [logs, setLogs] = React.useState<LogEntry[]>([]);
  const esRef = React.useRef<EventSource | null>(null);
  const fileInputRef = React.useRef<HTMLInputElement | null>(null);
  const textareaRef = React.useRef<HTMLTextAreaElement | null>(null);
  const questionRef = React.useRef(question);
  questionRef.current = question;
  const dictStatus = useDictationStatus();
  const dictation = useDictation(textareaRef, () => questionRef.current, setQuestion);
  const dictating = dictation.snap.state;
  const stopDictation = dictation.stop;

  // A different matter is a different question: drop any dictation in progress.
  React.useEffect(() => {
    stopDictation(true);
  }, [selectedMatterId, stopDictation]);

  const allMatters = React.useMemo(
    () => [...clientMatters, ...publicAuthorities],
    [clientMatters, publicAuthorities]
  );

  const selectedMatter = React.useMemo(
    () => allMatters.find((m) => m.id === selectedMatterId) ?? null,
    [allMatters, selectedMatterId]
  );
  const target = askTarget(selectedMatter);
  // Only what this question needs: a missing Savant key never blocks one, and a client matter does
  // not need the bundled public-law text.
  const blockers = env ? askBlockers(setupRows(env, localModel ?? ""), target) : [];
  const ready = blockers.length === 0;

  React.useEffect(() => {
    return () => esRef.current?.close();
  }, []);

  const handleFilePick = (e: React.ChangeEvent<HTMLInputElement>) => {
    const picked = Array.from(e.target.files ?? []);
    if (picked.length > 0) {
      setAttachedFiles((prev) => [...prev, ...picked]);
    }
    e.target.value = "";
  };

  const handleRemoveAttached = (idx: number) => {
    setAttachedFiles((prev) => prev.filter((_, i) => i !== idx));
  };

  const handleSubmit = async (e?: React.FormEvent) => {
    e?.preventDefault();
    stopDictation(true);
    const trimmed = question.trim();
    if (!trimmed) return;

    if (!selectedMatter && attachedFiles.length === 0) {
      toast.error("Select a matter or attach case files first.");
      return;
    }

    // Ad-hoc attachments on a chat are not supported: they belong in a client matter.
    if (attachedFiles.length > 0) {
      toast.info(
        "Attachments on a chat are not supported yet. Create a client matter with these files; it is mapped locally and redacted."
      );
      return;
    }
    if (!selectedMatter || !target.handle) return;
    if (!target.askable) {
      // Also reached by Ctrl/Cmd+Enter, which bypasses the disabled send button.
      toast.info(target.reason ?? "This matter cannot be asked yet.", {
        action: onOpenMatter ? { label: "Open matter", onClick: () => onOpenMatter(selectedMatter.id) } : undefined,
      });
      return;
    }

    if (!ready) {
      toast.error(blockers[0]?.title ?? "Live research is not set up yet.", {
        action: onOpenSetup ? { label: "Set up", onClick: onOpenSetup } : undefined,
      });
      return;
    }

    esRef.current?.close();
    setSubmittedQuestion(trimmed);
    setLogs([]);
    setRunning(true);
    const started = Date.now();

    const push = (kind: JobEvent["kind"], text: string) => {
      setLogs((prev) => [
        ...prev,
        {
          elapsedSec: Math.round((Date.now() - started) / 1000),
          kind,
          text,
        },
      ]);
    };

    try {
      const { job } = await startAskJob({
        doc: target.handle,
        question: trimmed,
        // Empty means the server's default (the model install.py chose for this computer).
        ...(localModel ? { model: localModel } : {}),
      });

      const es = new EventSource(`/api/jobs/${encodeURIComponent(job)}/events`);
      esRef.current = es;

      es.onmessage = (evt) => {
        const data = JSON.parse(evt.data) as JobEvent;
        if (data.kind === "done" && data.run && data.model && data.id) {
          es.close();
          push("stage", "Finished. Opening your research memo…");
          setRunning(false);
          onJobDone(data.run, data.model, data.id);
        } else if (data.kind === "error") {
          es.close();
          push("error", data.text || "Job failed");
          setRunning(false);
        } else if (data.text) {
          push(data.kind, data.text);
        }
      };

      es.onerror = () => {
        if (es.readyState === EventSource.CLOSED) {
          setRunning(false);
        }
      };
    } catch (err) {
      push("error", err instanceof Error ? err.message : "Failed to start job");
      setRunning(false);
      onAskRefused?.();
    }
  };

  // Active streaming view
  if (submittedQuestion) {
    return (
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto">
        <div className="mx-auto flex w-full max-w-[760px] flex-col gap-6 px-5 py-8">
          <div className="flex justify-end">
            <div className="max-w-[85%] rounded-2xl bg-bubble px-4 py-3 text-[14.5px] leading-relaxed text-foreground">
              {submittedQuestion}
            </div>
          </div>

          <div className="flex flex-col gap-2">
            <div className="flex items-center gap-2 text-xs text-muted-foreground">
              {running ? (
                <Loader2Icon className="size-3.5 animate-spin text-local" />
              ) : (
                <LockIcon className="size-3.5 text-local" />
              )}
              <span>
                {running
                  ? "Building verified research memo locally…"
                  : "Research run ended"}
              </span>
            </div>

            <ol className="ml-1.5 flex flex-col gap-1.5 border-l border-border pl-4 font-mono text-xs">
              {logs.map((entry, idx) => (
                <li
                  key={idx}
                  className={cn(
                    "flex items-start gap-2.5 rounded-md px-2 py-1 leading-relaxed",
                    entry.kind === "egress" &&
                      "border border-egress-border bg-egress-subtle text-egress",
                    entry.kind === "stage" && "font-medium text-foreground",
                    entry.kind === "error" && "text-destructive",
                    entry.kind === "log" && "text-muted-foreground"
                  )}
                >
                  <span className="w-9 shrink-0 text-right tabular-nums opacity-60">
                    {entry.elapsedSec}s
                  </span>
                  <span className="min-w-0 flex-1 break-words">
                    {entry.kind === "egress" && (
                      <ArrowUpRightIcon className="mr-1 inline size-3.5 align-text-bottom" />
                    )}
                    {entry.text}
                  </span>
                </li>
              ))}
            </ol>

            {!running && (
              <div className="pt-2">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => setSubmittedQuestion(null)}
                >
                  Ask another question
                </Button>
              </div>
            )}
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col items-center justify-center overflow-y-auto px-5 py-10">
      <div className="flex w-full max-w-[700px] flex-col items-center gap-6">
        <div className="flex flex-col items-center gap-2 text-center">
          <LocalMemoLogo className="size-9 text-foreground" />
          <h2 className="font-serif text-2xl font-medium tracking-tight text-foreground sm:text-[1.75rem]">
            What would you like to research?
          </h2>
          <p className="max-w-md text-xs leading-relaxed text-muted-foreground">
            Choose a mapped document. The local model writes a memo of exact
            quotes and answers your follow-ups; nothing leaves this computer.
          </p>
        </div>

        {env && !ready && (
          <div
            role="status"
            className="flex w-full items-center justify-between gap-3 rounded-xl border border-border bg-card/70 px-3.5 py-2.5 text-xs"
          >
            <span className="min-w-0 text-muted-foreground">
              <span className="font-medium text-foreground">Live research needs setup:</span>{" "}
              {blockers.map((b) => b.title).join(" · ")}
            </span>
            {onOpenSetup && (
              <Button type="button" size="sm" variant="outline" onClick={onOpenSetup} className="shrink-0">
                <SettingsIcon /> Set up
              </Button>
            )}
          </div>
        )}

        {/* Hidden local file input */}
        <input
          ref={fileInputRef}
          type="file"
          multiple
          accept=".pdf,.txt,.md,.docx,.xml,.html"
          onChange={handleFilePick}
          className="hidden"
        />

        {/* Floating rounded chat composer */}
        <form
          onSubmit={handleSubmit}
          className="flex w-full flex-col gap-2.5 rounded-2xl border border-border bg-composer p-3 shadow-xs focus-within:border-ring"
        >
          {/* Attached ad-hoc files strip + nudge to save as a Matter */}
          {attachedFiles.length > 0 && (
            <div className="flex flex-col gap-1.5 border-b border-border/70 pb-2">
              <div className="flex flex-wrap items-center gap-1.5">
                {attachedFiles.map((f, idx) => (
                  <span
                    key={`${f.name}-${idx}`}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-background/70 px-2 py-1 text-xs text-foreground"
                  >
                    <FileTextIcon className="size-3 text-muted-foreground" />
                    <span className="max-w-44 truncate">{f.name}</span>
                    <span className="font-mono text-[10px] text-muted-foreground">
                      {formatBytes(f.size)}
                    </span>
                    <button
                      type="button"
                      onClick={() => handleRemoveAttached(idx)}
                      aria-label={`Remove ${f.name}`}
                      className="cursor-pointer rounded p-0.5 text-muted-foreground hover:text-foreground"
                    >
                      <XIcon className="size-3" />
                    </button>
                  </span>
                ))}
              </div>
              <div className="flex items-center justify-between gap-2 text-[11px] text-muted-foreground">
                <span>
                  Tip: save these files as a client matter so Savant maps them
                  once across future questions.
                </span>
                <button
                  type="button"
                  onClick={() => onOpenNewMatter(attachedFiles)}
                  className="shrink-0 cursor-pointer font-medium text-citation hover:underline"
                >
                  Save as matter
                </button>
              </div>
            </div>
          )}

          <textarea
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            ref={textareaRef}
            onKeyDown={(e) => {
              if (
                e.code === "KeyM" && e.altKey && !e.ctrlKey && !e.metaKey && !e.shiftKey && !e.repeat &&
                dictStatus.state === "ready"
              ) {
                e.preventDefault();
                dictation.toggle();
                return;
              }
              if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
                e.preventDefault();
                void handleSubmit();
              }
            }}
            rows={3}
            placeholder="Ask a legal question to receive a research memo"
            aria-label="Ask a legal question to receive a research memo"
            className="w-full resize-none bg-transparent px-1.5 py-1 text-sm leading-relaxed text-foreground placeholder:text-muted-foreground focus:outline-none"
          />

          <div className="flex items-center justify-between gap-2 pt-0.5">
            {/* Repurposed Context Dropdown: Import files OR select Matter / Public Authority */}
            <div className="flex min-w-0 items-center gap-1.5">
              <DropdownMenu>
                <DropdownMenuTrigger
                  render={
                    <button
                      type="button"
                      className="inline-flex h-8 max-w-full cursor-pointer items-center gap-1.5 rounded-xl border border-border bg-background/60 px-2.5 text-xs font-medium text-foreground transition-colors hover:bg-accent"
                    />
                  }
                >
                  {selectedMatter ? (
                    selectedMatter.kind === "client_matter" ? (
                      <FolderIcon className="size-3.5 shrink-0 text-local" />
                    ) : (
                      <BookOpenIcon className="size-3.5 shrink-0 text-muted-foreground" />
                    )
                  ) : (
                    <UploadIcon className="size-3.5 shrink-0 text-muted-foreground" />
                  )}
                  <span className="truncate">
                    {selectedMatter ? selectedMatter.name : "Import case files"}
                  </span>
                  <ChevronDownIcon className="size-3.5 shrink-0 text-muted-foreground" />
                </DropdownMenuTrigger>

                <DropdownMenuContent
                  side="top"
                  align="start"
                  className="w-72"
                >
                  <DropdownMenuGroup>
                    <DropdownMenuItem
                      onClick={() => fileInputRef.current?.click()}
                    >
                      <UploadIcon className="size-3.5 text-muted-foreground" />
                      <span>Import case files…</span>
                    </DropdownMenuItem>
                    <DropdownMenuItem onClick={() => onOpenNewMatter()}>
                      <FolderPlusIcon className="size-3.5 text-local" />
                      <span>New client matter…</span>
                    </DropdownMenuItem>
                  </DropdownMenuGroup>

                  {clientMatters.length > 0 && (
                    <>
                      <DropdownMenuSeparator />
                      <DropdownMenuGroup>
                        <DropdownMenuLabel>Client Matters</DropdownMenuLabel>
                        {clientMatters.map((m) => {
                          const t = askTarget(m);
                          // A matter that cannot be asked stays clickable (a disabled item blocks
                          // pointer events): it opens the matter's page, where it can be mapped.
                          return (
                            <DropdownMenuItem
                              key={m.id}
                              onClick={() =>
                                t.askable || !onOpenMatter ? onSelectMatterId(m.id) : onOpenMatter(m.id)
                              }
                              className={cn(!t.askable && "text-muted-foreground")}
                            >
                              <FolderIcon className={cn("size-3.5", t.askable ? "text-local" : "text-muted-foreground")} />
                              <span className="flex min-w-0 flex-1 flex-col">
                                <span className="truncate">{m.name}</span>
                                {!t.askable && t.reason && (
                                  <span className="truncate text-[11px] text-muted-foreground">{t.reason}</span>
                                )}
                              </span>
                              {selectedMatterId === m.id && (
                                <CheckIcon className="size-3.5 text-foreground" />
                              )}
                            </DropdownMenuItem>
                          );
                        })}
                      </DropdownMenuGroup>
                    </>
                  )}

                  <DropdownMenuSeparator />
                  <DropdownMenuGroup>
                    <DropdownMenuLabel>
                      Public Authorities (Pre-mapped)
                    </DropdownMenuLabel>
                    {publicAuthorities.map((auth) => (
                      <DropdownMenuItem
                        key={auth.id}
                        onClick={() => onSelectMatterId(auth.id)}
                      >
                        <BookOpenIcon className="size-3.5 text-muted-foreground" />
                        <span className="min-w-0 flex-1 truncate">
                          {auth.name}
                        </span>
                        {selectedMatterId === auth.id && (
                          <CheckIcon className="size-3.5 text-foreground" />
                        )}
                      </DropdownMenuItem>
                    ))}
                  </DropdownMenuGroup>
                </DropdownMenuContent>
              </DropdownMenu>

              {selectedMatter && (
                <button
                  type="button"
                  onClick={() => onSelectMatterId(null)}
                  aria-label="Clear selected matter"
                  className="cursor-pointer rounded-md p-1 text-muted-foreground hover:bg-accent hover:text-foreground"
                >
                  <XIcon className="size-3.5" />
                </button>
              )}
            </div>

            <div className="flex shrink-0 items-center gap-1.5">
            {dictStatus.state !== "off" && dictStatus.state !== "unknown" && (
              <Button
                type="button"
                size="icon-sm"
                variant={dictating === "recording" ? "destructive" : "ghost"}
                aria-label={dictating === "recording" ? "Stop dictation" : "Dictate"}
                aria-pressed={dictating === "recording"}
                aria-disabled={dictStatus.state !== "ready" || dictating === "transcribing" || dictating === "starting"}
                title={
                  dictStatus.state === "loading"
                    ? "Speech model is loading…"
                    : dictStatus.state === "unavailable"
                      ? `Dictation unavailable: ${dictStatus.reason}`
                      : dictating === "recording"
                        ? "Stop dictation (Alt+M)"
                        : "Dictate (Alt+M)"
                }
                className={cn(
                  "rounded-xl",
                  dictStatus.state !== "ready" && "opacity-50",
                  dictating === "recording" && "animate-pulse"
                )}
                onClick={async () => {
                  if (dictStatus.state !== "ready") {
                    const next = await refreshDictationStatus();
                    if (next.state === "ready") void dictation.start();
                    return;
                  }
                  dictation.toggle();
                }}
              >
                {dictating === "transcribing" || dictating === "starting" ? (
                  <Loader2Icon className="animate-spin" />
                ) : dictating === "recording" ? (
                  <SquareIcon />
                ) : (
                  <MicIcon />
                )}
              </Button>
            )}
            {dictating === "recording" && (
              <span className="font-mono text-[11px] text-muted-foreground">
                {Math.floor(dictation.snap.seconds / 60)}:{String(dictation.snap.seconds % 60).padStart(2, "0")}
                {dictation.snap.silenceSeconds >= 30 &&
                  ` · stops in ${Math.max(0, 60 - dictation.snap.silenceSeconds)}s`}
              </span>
            )}
            <Button
              type="submit"
              size="icon-sm"
              disabled={
                !question.trim() ||
                (!selectedMatter && attachedFiles.length === 0) ||
                (selectedMatter !== null && attachedFiles.length === 0 && !target.askable)
              }
              aria-label="Start research"
              className="shrink-0 rounded-xl"
            >
              <ArrowUpIcon />
            </Button>
            </div>
          </div>
          {selectedMatter && !target.askable && target.reason && (
            <p className="flex items-center justify-between gap-2 px-1.5 text-xs text-muted-foreground">
              <span>{target.reason}</span>
              {onOpenMatter && (
                <button
                  type="button"
                  onClick={() => onOpenMatter(selectedMatter.id)}
                  className="shrink-0 cursor-pointer font-medium text-citation hover:underline"
                >
                  Open matter
                </button>
              )}
            </p>
          )}
          <p
            role="status"
            aria-live="polite"
            className={cn(
              "px-1.5 text-xs text-muted-foreground",
              !dictation.error && "sr-only"
            )}
          >
            {dictation.error}
            <span className="sr-only">
              {dictating === "recording" ? "Dictation on" : dictating === "transcribing" ? "Transcribing" : ""}
            </span>
          </p>
        </form>

        {/* Subtle quick-open recent research threads */}
        {sampleItems.length > 0 && (
          <div className="flex w-full flex-col gap-2 pt-2">
            <span className="text-center text-[11px] text-muted-foreground">
              Or reopen a recent research memo
            </span>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
              {sampleItems.slice(0, 3).map((it) => (
                <button
                  key={`${it.run}/${it.model}/${it.id}`}
                  type="button"
                  onClick={() => onSelectSample(it)}
                  className="flex cursor-pointer flex-col gap-1 rounded-xl border border-border bg-card/60 p-3 text-left transition-colors hover:border-ring/50 hover:bg-card"
                >
                  <span className="line-clamp-2 text-xs leading-snug text-foreground">
                    {it.question}
                  </span>
                </button>
              ))}
            </div>
          </div>
        )}

        <p className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
          <LockIcon className="size-3 text-local" />
          Runs locally on 127.0.0.1 · Your questions and memos never leave this computer
        </p>
      </div>
    </div>
  );
}
