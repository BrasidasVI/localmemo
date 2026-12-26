import * as React from "react";
import { ArrowLeftIcon, BookTextIcon, CopyIcon, FileWarningIcon, InfoIcon, XIcon } from "lucide-react";
import { toast } from "sonner";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { fetchDocument, isMatterDoc, RequestError } from "@/lib/api";
import { checkLines, linesLabel, windowAround, WINDOW, type Lines } from "@/lib/sourceLines";
import type { DocId, DocumentWindow } from "@/lib/types";
import { cn } from "@/lib/utils";

interface DocumentViewProps {
  doc: DocId;
  docName: string;
  sourceKey: string;
  /** The cited lines, counted in the section's file. */
  lines?: Lines;
  /** Where the quote starts in the first of them and ends in the last, when they hold other words too. */
  cols?: Lines;
  /** The map the memo was written from: its line numbers hold only for that one. */
  memoHash?: string;
  /** Goes up on every click on a citation, so the same one scrolls again. */
  click: number;
  onClose: () => void;
}

/** The part of a file that is loaded. */
interface Loaded {
  id: string;
  first: number;
  total: number;
  lines: string[];
}

/** What the panel points at. */
interface Target {
  key: string;
  title: string;
  label: string;
  /** Highlighted; null when the click named no lines or they no longer hold. */
  cited: Lines | null;
  cols: Lines | null;
  section: Lines;
  changed: boolean;
}

/** "D3" for any section of a client matter's third file; a public authority is one file. */
function fileId(doc: DocId, key: string, hash: string | null): string {
  return `${doc} ${isMatterDoc(doc) ? key.split(":")[0] : ""} ${hash ?? ""}`;
}

const lastOf = (x: Loaded) => x.first + x.lines.length - 1;

/** A document around the lines a citation names. Only those lines are highlighted. */
export function DocumentView({ doc, docName, sourceKey, lines, cols, memoHash, click, onClose }: DocumentViewProps) {
  const [loaded, setLoaded] = React.useState<Loaded | null>(null);
  const [target, setTarget] = React.useState<Target | null>(null);
  const [error, setError] = React.useState<Error | null>(null);
  const [scrolls, setScrolls] = React.useState(0);
  const [loadingMore, setLoadingMore] = React.useState(false);
  const box = React.useRef<HTMLDivElement>(null);
  const heading = React.useRef<HTMLHeadingElement>(null);
  const heightBefore = React.useRef<number | null>(null);
  const [a, b] = lines ?? [undefined, undefined];
  const [c, d] = cols ?? [undefined, undefined];

  React.useEffect(() => {
    if (click > 0) heading.current?.focus({ preventScroll: true });
  }, [click]);

  React.useEffect(() => {
    let live = true;
    const cited: Lines | undefined = a !== undefined && b !== undefined ? [a, b] : undefined;
    const load = async () => {
      const want = cited && windowAround(cited);
      let got = await fetchDocument(doc, sourceKey, want?.from, want?.count);
      const state = checkLines({ isMatter: isMatterDoc(doc), lines: cited, memoHash, documentHash: got.map_hash });
      const use = state === "use" && cited && cited[0] <= got.total
        ? ([cited[0], Math.min(cited[1], got.total)] as Lines) : null;
      const at = use ? use[0] : got.section[0];
      if (at < got.first || at > got.last) got = await fetchDocument(doc, sourceKey);
      if (!live) return;
      setError(null);
      setTarget({ key: got.key, title: got.title, label: got.section_label, cited: use,
        cols: use && c !== undefined && d !== undefined ? [c, d] : null, section: got.section, changed: state === "changed" });
      setLoaded((prev) => {
        const id = fileId(doc, got.key, got.map_hash);
        const end = Math.min(use ? use[1] : at, got.last);
        // The same file is already open there: keep it, and only scroll.
        if (prev && prev.id === id && at >= prev.first && end <= lastOf(prev)) return prev;
        return { id, first: got.first, total: got.total, lines: got.lines };
      });
      setScrolls((n) => n + 1);
    };
    load().catch((e: unknown) => {
      if (!live) return;
      setLoaded(null);
      setTarget(null);
      setError(e instanceof Error ? e : new Error(String(e)));
    });
    return () => {
      live = false;
    };
  }, [doc, sourceKey, a, b, c, d, memoHash, click]);

  // Bring the cited lines to the middle; when they are taller than the panel, their start near its top.
  React.useLayoutEffect(() => {
    const view = box.current;
    if (!view || !target) return;
    const [from, to] = target.cited ?? [target.section[0], target.section[0]];
    const row = (n: number) =>
      view.querySelector<HTMLElement>(`[data-line="${n}"] mark`) ?? view.querySelector<HTMLElement>(`[data-line="${n}"]`);
    const start = row(from);
    if (!start) return;
    const top = start.getBoundingClientRect().top - view.getBoundingClientRect().top + view.scrollTop;
    const end = row(to) ?? start;
    const height = end.getBoundingClientRect().bottom - start.getBoundingClientRect().top;
    view.scrollTop = height > view.clientHeight * 0.8 ? top - 72 : top - (view.clientHeight - height) / 2;
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only when a citation was opened, not when lines are added
  }, [scrolls]);

  // Lines added above must not move what is on screen.
  React.useLayoutEffect(() => {
    if (box.current && heightBefore.current !== null) {
      box.current.scrollTop += box.current.scrollHeight - heightBefore.current;
    }
    heightBefore.current = null;
  }, [loaded]);

  const more = async (where: "earlier" | "later") => {
    if (!loaded || !target || loadingMore) return;
    const from = where === "earlier" ? Math.max(1, loaded.first - WINDOW) : lastOf(loaded) + 1;
    const count = where === "earlier" ? loaded.first - from : Math.min(WINDOW, loaded.total - from + 1);
    setLoadingMore(true);
    try {
      const got: DocumentWindow = await fetchDocument(doc, target.key, from, count);
      setLoaded((prev) => {
        // Another citation was opened meanwhile, or the matter was mapped again.
        if (!prev || prev.id !== fileId(doc, got.key, got.map_hash)) return prev;
        if (where === "earlier" && got.last === prev.first - 1) {
          heightBefore.current = box.current?.scrollHeight ?? null;
          return { ...prev, first: got.first, lines: [...got.lines, ...prev.lines] };
        }
        return where === "later" && got.first === lastOf(prev) + 1 ? { ...prev, lines: [...prev.lines, ...got.lines] } : prev;
      });
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Could not load more lines");
    } finally {
      setLoadingMore(false);
    }
  };

  const copy = async () => {
    if (!target) return;
    const [from, to] = target.cited ?? target.section;
    try {
      const out: string[] = [];
      while (out.length < to - from + 1) {
        const got = await fetchDocument(doc, target.key, from + out.length, Math.min(1000, to - from + 1 - out.length));
        if (got.first !== from + out.length) break;          // the file ends sooner
        out.push(...got.lines);
      }
      if (!out.length) throw new Error("no lines");
      await navigator.clipboard.writeText(out.join("\n"));
      toast.success(`${target.title}, ${linesLabel([from, to])} copied`);
    } catch {
      toast.error("Could not copy the text");
    }
  };

  const missing = error instanceof RequestError && error.status === 404 && error.error === "not_found";
  const shown = target && (target.cited ?? target.section);

  return (
    <>
      <div className="flex min-h-12 shrink-0 items-center justify-between gap-2 border-b border-border px-3 py-1.5">
        <div className="flex min-w-0 items-center gap-1.5">
          <Button
            type="button"
            variant="ghost"
            size="icon-xs"
            onClick={onClose}
            aria-label="Back to inspector"
            className="text-muted-foreground hover:text-foreground"
          >
            <ArrowLeftIcon />
          </Button>
          <BookTextIcon className="size-3.5 shrink-0 text-citation" />
          <h2 ref={heading} tabIndex={-1} className="flex min-w-0 flex-col text-xs outline-none">
            <span className="truncate font-medium text-foreground" title={target?.title}>
              {target?.title ?? sourceKey}
            </span>
            {shown && (
              <span className="truncate text-[11px] text-muted-foreground" title={target.label}>
                {[target.label, linesLabel(shown)].filter(Boolean).join(", ")}
              </span>
            )}
          </h2>
        </div>
        <div className="flex items-center gap-1">
          {target && (
            <Button
              type="button"
              variant="ghost"
              size="icon-xs"
              onClick={() => void copy()}
              aria-label="Copy the cited lines"
              className="text-muted-foreground hover:text-foreground"
            >
              <CopyIcon />
            </Button>
          )}
          <Button
            type="button"
            variant="ghost"
            size="icon-xs"
            onClick={onClose}
            aria-label="Close source"
            className="text-muted-foreground hover:text-foreground"
          >
            <XIcon />
          </Button>
        </div>
      </div>

      {target?.changed && (
        <Alert className="m-3 w-auto shrink-0">
          <InfoIcon className="size-4" />
          <AlertDescription>This matter has changed since this memo was written.</AlertDescription>
        </Alert>
      )}

      <div
        ref={box}
        tabIndex={0}
        role="region"
        aria-label="Document text"
        className="min-h-0 flex-1 overflow-y-auto py-3 [overflow-anchor:none] focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring"
      >
        {error ? (
          <Alert variant="destructive" className="mx-4 w-auto">
            <FileWarningIcon className="size-4" />
            <AlertTitle>{missing ? "Provision not found" : "Could not open the document"}</AlertTitle>
            <AlertDescription>
              {missing ? `Could not locate ${sourceKey} in ${docName}.` : error.message}
            </AlertDescription>
          </Alert>
        ) : !loaded || !target ? (
          <div className="flex flex-col gap-2 px-4">
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-4 w-11/12" />
            <Skeleton className="h-4 w-5/6" />
          </div>
        ) : (
          <>
            {loaded.first > 1 && (
              <MoreButton disabled={loadingMore} onClick={() => void more("earlier")}>
                Show earlier lines
              </MoreButton>
            )}
            <Rows first={loaded.first} lines={loaded.lines} cited={target.cited} cols={target.cols} />
            {lastOf(loaded) < loaded.total && (
              <MoreButton disabled={loadingMore} onClick={() => void more("later")}>
                Show later lines
              </MoreButton>
            )}
          </>
        )}
      </div>
    </>
  );
}

function MoreButton(props: { disabled: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <div className="flex justify-center py-2">
      <Button type="button" variant="outline" size="sm" disabled={props.disabled} onClick={props.onClick}>
        {props.children}
      </Button>
    </div>
  );
}

/** The line with only the quoted part of it marked. */
function quotedPart(text: string, from: number, to: number) {
  return (
    <>
      {text.slice(0, from)}
      <mark className="bg-citation-subtle text-foreground">{text.slice(from, to)}</mark>
      {text.slice(to)}
    </>
  );
}

const Rows = React.memo(function Rows(props: { first: number; lines: string[]; cited: Lines | null; cols: Lines | null }) {
  const { first, lines, cited, cols } = props;
  return (
    <div>
      {lines.map((text, k) => {
        const n = first + k;
        const on = cited !== null && n >= cited[0] && n <= cited[1];
        return (
          <div
            key={n}
            data-line={n}
            aria-current={cited !== null && n === cited[0] ? "location" : undefined}
            className={cn(
              "flex gap-3 border-l-3 border-transparent pr-4 font-serif text-[0.92rem] leading-relaxed text-foreground",
              on && "border-citation",
              on && !cols && "bg-citation-subtle"
            )}
          >
            <span aria-hidden className="w-12 shrink-0 select-none pt-[0.3em] text-right font-mono text-[10px] text-muted-foreground tabular-nums">
              {n}
            </span>
            <span className="min-h-[1.6em] min-w-0 flex-1 whitespace-pre-wrap break-words">
              {on && cols ? quotedPart(text, n === cited[0] ? cols[0] : 0, n === cited[1] ? cols[1] : text.length) : text}
            </span>
          </div>
        );
      })}
    </div>
  );
});
