import * as React from "react";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangleIcon,
  ArrowLeftIcon,
  ArrowRightIcon,
  CheckCircle2Icon,
  ChevronDownIcon,
  ChevronUpIcon,
  EllipsisIcon,
  FileTextIcon,
  Loader2Icon,
  SearchIcon,
  SendIcon,
  ShieldIcon,
  ShieldOffIcon,
  Undo2Icon,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { formatNumber } from "@/lib/api";
import {
  ENTITY_KINDS,
  countExact,
  fetchReview,
  fetchReviewFile,
  searchReview,
  type EntityKind,
  type Matter,
  type ReviewEditOp,
  type ReviewEditResult,
  type ReviewFile,
  type ReviewMark,
  type ReviewPlace,
  type ReviewProblem,
  type ReviewRow,
} from "@/lib/matters";
import { cellOffset, selectedText, toUtf16 } from "@/lib/reviewSelection";
import { cn } from "@/lib/utils";

const ROW_H = 20;
const WRAP_MAX_ROWS = 2000;
const OVERSCAN = 30;

interface ReviewDialogProps {
  matter: Matter;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onApprove: (reviewId: string) => Promise<void>;
  /** Add a term to the matter's redaction list and prepare again (used only when edits cannot be re-applied). */
  onAddTerm: (term: string, kind: EntityKind) => Promise<void>;
  /** Re-apply edits to this review on this machine; the result is a new review to approve. */
  onEdit: (ops: ReviewEditOp[]) => Promise<ReviewEditResult>;
}

const EDIT_KINDS: { value: EntityKind; label: string }[] = ENTITY_KINDS.filter((k) => k.value !== "MATTER_REF");

/** Same matching as the server: tokens escaped, any whitespace between them, case-insensitive. */
function searchRegex(q: string): RegExp | null {
  const t = q.trim();
  if (t.length < 2 || t.length > 200) return null;
  const body = t
    .split(/\s+/)
    .map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"))
    .join("\\s+");
  return new RegExp(body, "gi");
}

function findAll(text: string, rx: RegExp | null): [number, number][] {
  if (!rx) return [];
  const out: [number, number][] = [];
  rx.lastIndex = 0;
  let m: RegExpExecArray | null;
  while ((m = rx.exec(text)) !== null) {
    if (m[0].length === 0) {
      rx.lastIndex++;
      continue;
    }
    out.push([m.index, m.index + m[0].length]);
  }
  return out;
}

function lineStarts(text: string): number[] {
  const out = [0];
  for (let i = 0; i < text.length; i++) if (text.charCodeAt(i) === 10) out.push(i + 1);
  return out;
}

/** Index of the line (0-based) containing offset. */
function lineOf(starts: number[], offset: number): number {
  let lo = 0;
  let hi = starts.length - 1;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (starts[mid] <= offset) lo = mid;
    else hi = mid - 1;
  }
  return lo;
}

interface Range {
  s: number;
  e: number;
  cls: string;
  title?: string;
}

/** Ranges bucketed by the (0-based) lines they touch. */
function bucket(starts: number[], ranges: Range[]): Map<number, Range[]> {
  const out = new Map<number, Range[]>();
  for (const r of ranges) {
    const a = lineOf(starts, r.s);
    const b = lineOf(starts, Math.max(r.s, r.e - 1));
    for (let ln = a; ln <= b; ln++) {
      const list = out.get(ln);
      if (list) list.push(r);
      else out.set(ln, [r]);
    }
  }
  return out;
}

function LineText({
  text,
  start,
  ranges,
}: {
  text: string;
  start: number;
  ranges: Range[] | undefined;
}) {
  if (!ranges || ranges.length === 0) return <>{text || " "}</>;
  const end = start + text.length;
  const cuts = new Set<number>([start, end]);
  for (const r of ranges) {
    cuts.add(Math.max(start, Math.min(end, r.s)));
    cuts.add(Math.max(start, Math.min(end, r.e)));
  }
  const points = [...cuts].sort((a, b) => a - b);
  const parts: React.ReactNode[] = [];
  for (let i = 0; i < points.length - 1; i++) {
    const a = points[i];
    const b = points[i + 1];
    if (a === b) continue;
    const over = ranges.filter((r) => r.s < b && r.e > a);
    const seg = text.slice(a - start, b - start);
    if (over.length === 0) parts.push(seg);
    else
      parts.push(
        <span
          key={a}
          className={cn(over.map((r) => r.cls))}
          title={over.find((r) => r.title)?.title}
        >
          {seg}
        </span>
      );
  }
  return <>{parts.length ? parts : " "}</>;
}

interface Prepared {
  oLines: string[];
  rLines: string[];
  oStarts: number[];
  rStarts: number[];
  leftBuckets: Map<number, Range[]>;
  rightBuckets: Map<number, Range[]>;
  rowOfL: Map<number, number>;
  rowOfR: Map<number, number>;
  maxChars: number;
}

/** A place to show in the comparison. `n` changes on each request, so that asking again scrolls again. */
interface Jump {
  place: ReviewPlace;
  n: number;
}

/** JavaScript offsets of a place in the original text, or null when it has none. */
function placeRange(place: ReviewPlace | undefined, original: string): [number, number] | null {
  if (place?.start == null || place.end == null) return null;
  const at = toUtf16(original);
  return [at(place.start), at(place.end)];
}

function prepare(
  data: ReviewFile,
  hitsO: [number, number][],
  hitsR: [number, number][],
  current: { side: "o" | "r"; s: number } | null,
  marked: [number, number] | null
): Prepared {
  const original = data.original ?? "";
  const redacted = data.redacted ?? "";
  const oStarts = lineStarts(original);
  const rStarts = lineStarts(redacted);
  const canon = new Map((data.marks ?? []).map((m) => [m.placeholder, m]));
  const hit = "rounded-[2px] bg-yellow-300/70 text-black dark:bg-yellow-400/80";
  const currentCls = "outline outline-2 outline-offset-1 outline-yellow-500";
  const left: Range[] = (data.spans?.left ?? []).map(([s, e, ph]) => ({
    s,
    e,
    cls: "rounded-[2px] bg-destructive/15 text-destructive line-through decoration-destructive/70",
    title: `Replaced by ${ph}`,
  }));
  const right: Range[] = (data.spans?.right ?? []).map(([s, e, ph]) => {
    const m = canon.get(ph);
    return {
      s,
      e,
      cls: "rounded-[3px] bg-local-subtle px-0.5 font-medium text-local ring-1 ring-local-border",
      title: m ? `${ph} = ${m.canonical}${m.surfaces.length > 1 ? ` (as written: ${m.surfaces.join(" · ")})` : ""}` : ph,
    };
  });
  for (const [s, e] of hitsO)
    left.push({ s, e, cls: cn(hit, current?.side === "o" && current.s === s && currentCls) });
  for (const [s, e] of hitsR)
    right.push({ s, e, cls: cn(hit, current?.side === "r" && current.s === s && currentCls) });
  if (marked)
    left.push({ s: marked[0], e: marked[1], cls: "outline outline-2 outline-offset-1 outline-egress", title: "Selected place" });
  const rowOfL = new Map<number, number>();
  const rowOfR = new Map<number, number>();
  (data.rows ?? []).forEach((row, i) => {
    if (row.l != null && !rowOfL.has(row.l)) rowOfL.set(row.l, i);
    if (row.r != null && !rowOfR.has(row.r)) rowOfR.set(row.r, i);
  });
  const oLines = original.split("\n");
  const rLines = redacted.split("\n");
  let maxChars = 40;
  for (const l of oLines) if (l.length > maxChars) maxChars = l.length;
  for (const l of rLines) if (l.length > maxChars) maxChars = l.length;
  return {
    oLines,
    rLines,
    oStarts,
    rStarts,
    leftBuckets: bucket(oStarts, left),
    rightBuckets: bucket(rStarts, right),
    rowOfL,
    rowOfR,
    maxChars: Math.min(maxChars, 400),
  };
}

function DiffRow({ row, p, index, wrap }: { row: ReviewRow; p: Prepared; index: number; wrap: boolean }) {
  const tint =
    row.op === "equal"
      ? ""
      : row.op === "left"
        ? "bg-destructive/[0.06]"
        : "bg-egress-subtle/40";
  const cell = cn(
    "flex min-w-0 gap-2 px-2 font-mono text-[12px] leading-5",
    wrap ? "whitespace-pre-wrap break-words" : "whitespace-pre"
  );
  const num = "w-10 shrink-0 select-none text-right text-[11px] text-muted-foreground/70";
  return (
    <div data-row={index} className={cn("grid grid-cols-2 border-b border-border/30", tint)}>
      <div className={cn(cell, "border-r border-border/50")}>
        <span className={num}>{row.l ?? ""}</span>
        <span className="min-w-0 flex-1" data-side="o" data-line={row.l ?? undefined}>
          {row.l != null && (
            <LineText
              text={p.oLines[row.l - 1] ?? ""}
              start={p.oStarts[row.l - 1] ?? 0}
              ranges={p.leftBuckets.get(row.l - 1)}
            />
          )}
        </span>
      </div>
      <div className={cell}>
        <span className={num}>{row.r ?? ""}</span>
        <span className="min-w-0 flex-1" data-side="r" data-line={row.r ?? undefined}>
          {row.r != null && (
            <LineText
              text={p.rLines[row.r - 1] ?? ""}
              start={p.rStarts[row.r - 1] ?? 0}
              ranges={p.rightBuckets.get(row.r - 1)}
            />
          )}
        </span>
      </div>
    </div>
  );
}

/** The text to redact for the current selection in the comparison, or null. */
function readSelection(root: HTMLElement, data: ReviewFile, p: Prepared): string | null {
  const sel = window.getSelection();
  if (!sel || sel.isCollapsed || sel.rangeCount === 0) return null;
  const range = sel.getRangeAt(0);
  const cellOf = (node: Node) =>
    (node instanceof Element ? node : node.parentElement)?.closest<HTMLElement>("[data-line]") ?? null;
  const position = (cell: HTMLElement, node: Node, offset: number) => {
    const line = Number(cell.dataset.line) - 1;
    const [lines, starts] = cell.dataset.side === "r" ? [p.rLines, p.rStarts] : [p.oLines, p.oStarts];
    const at = cellOffset(cell, node, offset, lines[line]?.length ?? 0);
    return at == null ? null : starts[line] + at;
  };
  const from = cellOf(range.startContainer);
  if (!from || !root.contains(from)) return null;
  const side = from.dataset.side as "o" | "r";
  const a = position(from, range.startContainer, range.startOffset);
  const to = cellOf(range.endContainer);
  let b = to && root.contains(to) ? position(to, range.endContainer, range.endOffset) : null;
  if (to?.dataset.side !== side) {
    // A triple click selects up to the start of the next cell: that is the end of the last line on this side.
    const atStart = to
      ? b === (to.dataset.side === "r" ? p.rStarts : p.oStarts)[Number(to.dataset.line) - 1]
      : root.contains(range.endContainer);
    if (!atStart) return null;
    const cells = [...root.querySelectorAll<HTMLElement>(`[data-side="${side}"][data-line]`)];
    const last = cells.filter((c) => range.intersectsNode(c)).pop();
    if (!last) return null;
    b = position(last, last, last.childNodes.length);
  }
  if (a == null || b == null) return null;
  return selectedText(side, a, b, data.original ?? "", data.spans?.left ?? [], data.spans?.right ?? []);
}

/** Shown while text is selected in the comparison: redact exactly that. */
function SelectionBar({
  root,
  matterId,
  data,
  p,
  disabled,
  onRedact,
}: {
  root: React.RefObject<HTMLDivElement | null>;
  matterId: string;
  data: ReviewFile;
  p: Prepared;
  disabled: boolean;
  onRedact: (text: string) => void;
}) {
  const [text, setText] = React.useState<string | null>(null);
  React.useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    const read = () => {
      clearTimeout(timer);
      timer = setTimeout(() => setText(root.current ? readSelection(root.current, data, p) : null), 120);
    };
    document.addEventListener("selectionchange", read);
    return () => {
      clearTimeout(timer);
      document.removeEventListener("selectionchange", read);
    };
  }, [root, data, p]);
  const count = useQuery({
    queryKey: ["review-exact", matterId, data.reviewId, text],
    queryFn: ({ signal }) => countExact(matterId, text as string, signal),
    enabled: Boolean(text),
  });
  if (!text) return null;
  const n = count.data;
  return (
    <div className="absolute inset-x-0 bottom-3 z-10 mx-auto flex w-fit max-w-[90%] items-center gap-3 rounded-lg border border-border bg-popover px-3 py-2 text-xs text-popover-foreground shadow-md">
      <span className="min-w-0 truncate">
        “{text.length > 80 ? `${text.slice(0, 80)}…` : text}”
        {n != null && (
          <span className="ml-1.5 text-muted-foreground">
            {n === 1 ? "in 1 place" : `in ${n} places`} in this matter
          </span>
        )}
      </span>
      <Button
        type="button"
        size="xs"
        disabled={disabled || count.isLoading}
        onMouseDown={(e) => e.preventDefault()} // keeps the selection
        onClick={() => {
          onRedact(text);
          window.getSelection()?.removeAllRanges();
        }}
      >
        <ShieldIcon data-icon="inline-start" />
        {n != null && n > 1 ? "Redact all of them" : "Redact this text"}
      </Button>
    </div>
  );
}

function DiffView({
  matterId,
  data,
  rx,
  hitIndex,
  focus,
  jump,
  disabled,
  onRedact,
}: {
  matterId: string;
  data: ReviewFile;
  rx: RegExp | null;
  hitIndex: number;
  focus: "o" | "r";
  /** A place in this file to scroll to and outline. */
  jump: Jump | null;
  disabled: boolean;
  /** Redact this text exactly as it is written. */
  onRedact: (text: string) => void;
}) {
  const rows = data.rows ?? [];
  const canWrap = rows.length <= WRAP_MAX_ROWS;
  const [wrap, setWrap] = React.useState(canWrap);
  const scroller = React.useRef<HTMLDivElement | null>(null);
  const [view, setView] = React.useState({ top: 0, height: 600 });

  const hitsO = React.useMemo(() => findAll(data.original ?? "", rx), [data.original, rx]);
  const hitsR = React.useMemo(() => findAll(data.redacted ?? "", rx), [data.redacted, rx]);
  const hits = focus === "r" ? hitsR : hitsO;
  const current = hits.length ? { side: focus, s: hits[((hitIndex % hits.length) + hits.length) % hits.length][0] } : null;
  const marked = React.useMemo(() => placeRange(jump?.place, data.original ?? ""), [jump, data.original]);
  const p = React.useMemo(() => prepare(data, hitsO, hitsR, current, marked), [data, hitsO, hitsR, current?.side, current?.s, marked]); // eslint-disable-line react-hooks/exhaustive-deps

  const showRow = (row: number | undefined) => {
    if (row == null || !scroller.current) return;
    if (wrap) {
      scroller.current.querySelector(`[data-row="${row}"]`)?.scrollIntoView({ block: "center" });
    } else {
      scroller.current.scrollTop = Math.max(0, row * ROW_H - scroller.current.clientHeight / 2);
    }
  };

  // scroll the current hit into view
  React.useEffect(() => {
    if (!current || !scroller.current) return;
    const starts = current.side === "r" ? p.rStarts : p.oStarts;
    const line = lineOf(starts, current.s) + 1;
    showRow((current.side === "r" ? p.rowOfR : p.rowOfL).get(line));
    // Not the match's offset: an edit moves it, and the document must stay where the user left it.
  }, [rx, hitIndex, wrap]); // eslint-disable-line react-hooks/exhaustive-deps

  // scroll the place asked for into view
  React.useEffect(() => {
    if (jump?.place.line != null) showRow(p.rowOfL.get(jump.place.line));
  }, [jump, data, wrap]); // eslint-disable-line react-hooks/exhaustive-deps

  const onScroll = () => {
    const el = scroller.current;
    if (el) setView({ top: el.scrollTop, height: el.clientHeight });
  };
  React.useEffect(onScroll, [wrap]);

  const first = Math.max(0, Math.floor(view.top / ROW_H) - OVERSCAN);
  const last = Math.min(rows.length, Math.ceil((view.top + view.height) / ROW_H) + OVERSCAN);

  return (
    <div className="relative flex min-h-0 min-w-0 flex-1 flex-col">
      <div className="flex items-center justify-between gap-2 border-b border-border/60 px-2 py-1 text-[11px] text-muted-foreground">
        <div className="grid flex-1 grid-cols-2">
          <span className="pl-12">Original — stays on this machine</span>
          <span className="pl-12">Redacted — what Savant would receive</span>
        </div>
        <label
          className={cn("flex shrink-0 items-center gap-1.5", !canWrap && "opacity-50")}
          title={canWrap ? "" : `Wrapping is off for files over ${WRAP_MAX_ROWS.toLocaleString()} rows`}
        >
          <input
            type="checkbox"
            checked={wrap}
            disabled={!canWrap}
            onChange={(e) => setWrap(e.target.checked)}
          />
          Wrap lines
        </label>
      </div>
      <div
        ref={scroller}
        onScroll={wrap ? undefined : onScroll}
        onMouseDown={(e) => {
          // A selection stays on the side it starts on.
          const x = e.clientX - e.currentTarget.getBoundingClientRect().left + e.currentTarget.scrollLeft;
          e.currentTarget.dataset.selecting = x < e.currentTarget.scrollWidth / 2 ? "o" : "r";
        }}
        className="min-h-0 flex-1 overflow-auto data-[selecting=o]:[&_[data-side=r]]:select-none data-[selecting=r]:[&_[data-side=o]]:select-none"
      >
        {wrap ? (
          rows.map((row, i) => <DiffRow key={i} row={row} p={p} index={i} wrap />)
        ) : (
          <div
            className="relative"
            style={{ height: rows.length * ROW_H, minWidth: `calc(${2 * (p.maxChars + 8)}ch)` }}
          >
            {rows.slice(first, last).map((row, k) => {
              const i = first + k;
              return (
                <div key={i} className="absolute inset-x-0" style={{ top: i * ROW_H, height: ROW_H }}>
                  <DiffRow row={row} p={p} index={i} wrap={false} />
                </div>
              );
            })}
          </div>
        )}
      </div>
      {data.file.redacted !== false && (
        <SelectionBar root={scroller} matterId={matterId} data={data} p={p} disabled={disabled} onRedact={onRedact} />
      )}
    </div>
  );
}

/** What the final check still finds, with the ways to fix each place; and what it already fixed by itself. */
function ProblemStrip({
  problems,
  more,
  repaired,
  cleared,
  disabled,
  current,
  onShow,
  onRedact,
  onKeep,
}: {
  problems: ReviewProblem[];
  more: number;
  repaired: ReviewPlace[];
  /** There were problems, and all are fixed. */
  cleared: boolean;
  disabled: boolean;
  current: ReviewPlace | null;
  onShow: (place: ReviewPlace) => void;
  onRedact: (text: string) => void;
  onKeep: (text: string) => void;
}) {
  const [confirm, setConfirm] = React.useState<ReviewProblem | null>(null);
  if (problems.length + more + repaired.length === 0 && !cleared) return null;
  const short = (t: string) => (t.length > 60 ? `${t.slice(0, 60)}…` : t);
  return (
    <div className="flex flex-col gap-1.5 text-xs">
      {problems.length + more > 0 && (
        <section
          aria-label="Needs fixing"
          className="rounded-lg border border-egress-border bg-egress-subtle/40"
        >
          <p className="px-3 py-1.5 text-egress">
            <strong>Needs fixing ({problems.length + more}).</strong> This text may still identify someone, so nothing
            can be sent yet. Redact each place here, select text in the document below, or keep it as written.
          </p>
          <ul className="max-h-44 divide-y divide-border/60 overflow-y-auto border-t border-border/60">
            {problems.map((x, i) => {
              const whole = x.lineText ?? x.term;
              return (
                <li key={i} className={cn("flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-1.5", current === x && "bg-muted/60")}>
                  <button
                    type="button"
                    onClick={() => onShow(x)}
                    className="flex min-w-60 flex-1 cursor-pointer flex-col text-left hover:underline"
                  >
                    <span className="font-medium">
                      {x.file}
                      {x.line != null && <span className="font-normal text-muted-foreground"> · line {x.line}</span>}
                    </span>
                    <span className="text-[11px] text-muted-foreground">{x.reason}</span>
                  </button>
                  <span className="flex flex-wrap gap-1.5">
                    {x.term && (
                      <Button
                        type="button"
                        size="xs"
                        className="h-auto min-h-6 max-w-96 whitespace-normal break-all"
                        disabled={disabled}
                        onClick={() => onRedact(x.term as string)}
                      >
                        Redact “{short(x.term)}”
                      </Button>
                    )}
                    {whole && whole !== x.term && (
                      <Button type="button" variant="outline" size="xs" disabled={disabled} onClick={() => onRedact(whole)}>
                        Redact the whole line
                      </Button>
                    )}
                    {x.keepText && (
                      <Button type="button" variant="ghost" size="xs" disabled={disabled} onClick={() => setConfirm(x)}>
                        Keep as written
                      </Button>
                    )}
                    {!whole && (
                      <span className="text-[11px] text-muted-foreground">Select text in the document to redact it</span>
                    )}
                  </span>
                  {confirm === x && x.keepText && (
                    <div className="flex w-full flex-wrap items-center justify-end gap-1.5 text-[11px]">
                      <span className="mr-auto break-all">
                        Keep <strong>“{short(x.keepText)}”</strong> as written? The final check flagged it, and it will be
                        sent to Savant wherever it appears in this matter.
                      </span>
                      <Button type="button" variant="ghost" size="xs" onClick={() => setConfirm(null)}>
                        Cancel
                      </Button>
                      <Button
                        type="button"
                        size="xs"
                        disabled={disabled}
                        onClick={() => {
                          setConfirm(null);
                          onKeep(x.keepText as string);
                        }}
                      >
                        Keep as written
                      </Button>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
          {more > 0 && (
            <p className="border-t border-border/60 px-3 py-1 text-[11px] text-muted-foreground">
              and {more} more, shown after these are fixed
            </p>
          )}
        </section>
      )}
      {cleared && problems.length + more === 0 && (
        <p role="status" className="flex items-center gap-1.5 font-medium text-local">
          <CheckCircle2Icon className="size-3.5" /> All clear. Check the redaction, then approve.
        </p>
      )}
      {repaired.length > 0 && (
        <details>
          <summary className="cursor-pointer text-muted-foreground">
            Widened automatically ({repaired.length}): the final check redacted a little more around these places
          </summary>
          <ul className="mt-1 flex max-h-32 flex-col overflow-y-auto">
            {repaired.map((x, i) => (
              <li key={i}>
                <button
                  type="button"
                  onClick={() => onShow(x)}
                  className={cn("cursor-pointer px-3 py-0.5 text-left hover:underline", current === x && "font-medium")}
                >
                  {x.file} · line {x.line} <span className="text-muted-foreground">{x.reason}</span>
                </button>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

/** Every value replaced in this file, with the placeholder that stands for it. */
function IdentifierPanel({
  marks,
  onCheck,
  onEdit,
  disabled,
}: {
  marks: ReviewMark[];
  onCheck: (term: string) => void;
  onEdit: (ops: ReviewEditOp[]) => void;
  disabled: boolean;
}) {
  const [filter, setFilter] = React.useState("");
  const [confirmKeep, setConfirmKeep] = React.useState<string | null>(null);
  const f = filter.trim().toLowerCase();
  const shown = marks.filter(
    (m) =>
      !f ||
      m.placeholder.toLowerCase().includes(f) ||
      m.canonical.toLowerCase().includes(f) ||
      m.surfaces.some((x) => x.toLowerCase().includes(f))
  );
  // Changing the type and merging make sense for names only; anything can be kept as written.
  const isName = (m: ReviewMark) => m.source === "model" || m.source === "list";
  return (
    <aside
      aria-label="Redacted identifiers"
      className="flex w-80 shrink-0 flex-col border-l border-border bg-card/40"
    >
      <div className="flex flex-col gap-1.5 border-b border-border/60 px-3 py-2">
        <div className="flex items-baseline justify-between text-xs font-medium">
          <span>Redacted identifiers</span>
          <span className="font-mono text-[11px] text-muted-foreground">{marks.length}</span>
        </div>
        <Input
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          placeholder="Filter the list"
          aria-label="Filter redacted identifiers"
          className="h-7 text-xs"
        />
        <p className="text-[10px] leading-snug text-muted-foreground">
          Edits apply to every file in this matter. Use the menu on a row to keep it as written, change its
          type, or merge it into another identifier.
        </p>
      </div>
      <ul className="min-h-0 flex-1 overflow-y-auto">
        {shown.length === 0 && (
          <li className="px-3 py-4 text-xs text-muted-foreground">
            {marks.length === 0 ? "Nothing was replaced in this file." : "No match."}
          </li>
        )}
        {shown.map((m) => (
          <li key={`${m.kind}:${m.canonical}`} className="border-b border-border/40">
            <div className="flex items-stretch">
              <button
                type="button"
                onClick={() => onCheck(m.canonical)}
                title="Search for this value"
                className="flex min-w-0 flex-1 cursor-pointer flex-col gap-0.5 px-3 py-1.5 text-left text-xs hover:bg-muted"
              >
                <span className="flex items-center gap-1.5">
                  <span className="min-w-0 flex-1 truncate font-medium">{m.canonical}</span>
                  <ArrowRightIcon className="size-3 shrink-0 text-muted-foreground" />
                  <span className="shrink-0 rounded bg-local-subtle px-1 font-mono text-[11px] text-local">
                    {m.placeholder}
                  </span>
                </span>
                <span className="truncate text-[11px] text-muted-foreground">
                  ×{m.count}
                  {m.surfaces.length > 1 && ` · also written: ${m.surfaces.filter((x) => x !== m.canonical).join(" · ")}`}
                </span>
              </button>
              {m.source !== "exact" ? (
                <DropdownMenu>
                  <DropdownMenuTrigger
                    render={
                      <button
                        type="button"
                        aria-label={`Edit ${m.canonical}`}
                        disabled={disabled}
                        className="flex w-7 shrink-0 cursor-pointer items-center justify-center text-muted-foreground hover:bg-muted hover:text-foreground disabled:cursor-not-allowed disabled:opacity-50"
                      />
                    }
                  >
                    <EllipsisIcon className="size-4" />
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="end" className="w-56">
                    <DropdownMenuGroup>
                      <DropdownMenuItem onClick={() => setConfirmKeep(m.canonical)}>
                        <ShieldOffIcon className="size-3.5 text-muted-foreground" />
                        Keep as written
                      </DropdownMenuItem>
                      {isName(m) && (
                        <>
                      <DropdownMenuSub>
                        <DropdownMenuSubTrigger>Change type</DropdownMenuSubTrigger>
                        <DropdownMenuSubContent>
                          {EDIT_KINDS.map((k) => (
                            <DropdownMenuItem
                              key={k.value}
                              disabled={k.value === m.kind}
                              onClick={() => onEdit([{ op: "kind", term: m.canonical, kind: k.value }])}
                            >
                              {k.label}
                            </DropdownMenuItem>
                          ))}
                        </DropdownMenuSubContent>
                      </DropdownMenuSub>
                      <DropdownMenuSub>
                        <DropdownMenuSubTrigger>Merge into…</DropdownMenuSubTrigger>
                        <DropdownMenuSubContent className="max-h-72 overflow-y-auto">
                          <DropdownMenuLabel>Treat “{m.canonical}” as the same as</DropdownMenuLabel>
                          {marks
                            .filter((o) => o.placeholder !== m.placeholder && isName(o))
                            .map((o) => (
                              <DropdownMenuItem
                                key={o.placeholder}
                                onClick={() => onEdit([{ op: "merge", term: m.canonical, into: o.canonical }])}
                              >
                                {o.canonical}
                              </DropdownMenuItem>
                            ))}
                        </DropdownMenuSubContent>
                      </DropdownMenuSub>
                        </>
                      )}
                    </DropdownMenuGroup>
                  </DropdownMenuContent>
                </DropdownMenu>
              ) : (
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-xs"
                  className="my-auto w-7 shrink-0 text-muted-foreground"
                  aria-label="Stop redacting this exact text"
                  title="Stop redacting this exact text"
                  disabled={disabled}
                  onClick={() => onEdit([{ op: "unexact", text: m.canonical }])}
                >
                  <Undo2Icon />
                </Button>
              )}
            </div>
            {confirmKeep === m.canonical && (
              <div className="flex flex-col gap-1.5 border-t border-border/40 bg-egress-subtle/40 px-3 py-2 text-[11px]">
                <span>
                  Keep <strong>“{m.canonical}”</strong> as written? It will be sent to Savant wherever it appears in this matter.
                </span>
                <div className="flex justify-end gap-1.5">
                  <Button type="button" variant="ghost" size="xs" onClick={() => setConfirmKeep(null)}>
                    Cancel
                  </Button>
                  <Button
                    type="button"
                    size="xs"
                    onClick={() => {
                      setConfirmKeep(null);
                      onEdit([{ op: "keep", term: m.canonical }]);
                    }}
                  >
                    Keep as written
                  </Button>
                </div>
              </div>
            )}
          </li>
        ))}
      </ul>
    </aside>
  );
}

export function ReviewDialog({ matter, open, onOpenChange, onApprove, onAddTerm, onEdit }: ReviewDialogProps) {
  const reviewId = matter.review?.reviewId;
  const summary = useQuery({
    queryKey: ["review", matter.id, reviewId],
    queryFn: () => fetchReview(matter.id),
    enabled: open && Boolean(reviewId),
    // An edit makes a new review id: keep showing the old version until the new one arrives, so nothing
    // unmounts and no scroll position is lost.
    placeholderData: (prev, prevQuery) => (prevQuery?.queryKey[1] === matter.id ? prev : undefined),
  });
  const files = summary.data?.files ?? [];
  const [selected, setSelected] = React.useState<string | null>(null);
  const [q, setQ] = React.useState("");
  const [debounced, setDebounced] = React.useState("");
  const [hitIndex, setHitIndex] = React.useState(0);
  const [approving, setApproving] = React.useState(false);
  const [adding, setAdding] = React.useState<EntityKind | null>(null);
  const [savingTerm, setSavingTerm] = React.useState(false);
  const [editing, setEditing] = React.useState(false);
  const [editNote, setEditNote] = React.useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const [jump, setJump] = React.useState<Jump | null>(null);
  const [hadProblems, setHadProblems] = React.useState(false);
  const searchRef = React.useRef<HTMLInputElement | null>(null);
  const problems = summary.data?.problems ?? [];
  const problemsMore = summary.data?.problemsMore ?? 0;
  const blocked = problems.length + problemsMore > 0 || (matter.review?.problems ?? 0) > 0;

  const show = (place: ReviewPlace) => {
    setSelected(place.fileId);
    setJump((j) => ({ place, n: (j?.n ?? 0) + 1 }));
  };

  React.useEffect(() => {
    if (open) {
      setQ("");
      setDebounced("");
      setAdding(null);
      setEditNote(null);
    }
    setJump(null);
    setHadProblems(false);
  }, [open]);
  React.useEffect(() => {
    // one file: straight into the comparison; several: the file list first. After an edit the same
    // file stays selected.
    // The summary is empty while the new review loads; leave the selection alone until it arrives.
    if (!summary.data) return;
    setSelected((prev) => (prev && files.some((f) => f.id === prev) ? prev : files.length === 1 ? files[0].id : null));
    setJump(null);
    if (open && problems.length > 0) {
      setHadProblems(true);
      show(problems[0]); // straight to what needs fixing; after an edit, to the next one
    }
  }, [summary.data?.reviewId, open]); // eslint-disable-line react-hooks/exhaustive-deps
  React.useEffect(() => {
    const t = setTimeout(() => setDebounced(q.trim()), 250);
    return () => clearTimeout(t);
  }, [q]);
  React.useEffect(() => setHitIndex(0), [debounced, selected]);

  const fileQuery = useQuery({
    queryKey: ["review-file", matter.id, reviewId, selected],
    queryFn: () => fetchReviewFile(matter.id, selected as string),
    enabled: open && Boolean(selected && reviewId),
    placeholderData: (prev, prevQuery) =>
      prevQuery?.queryKey[1] === matter.id && prevQuery.queryKey[3] === selected ? prev : undefined,
  });
  const searchOk = debounced.length >= 2 && debounced.length <= 200;
  const search = useQuery({
    queryKey: ["review-search", matter.id, reviewId, debounced],
    queryFn: ({ signal }) => searchReview(matter.id, debounced, signal),
    enabled: open && searchOk && Boolean(reviewId),
    placeholderData: (prev, prevQuery) =>
      prevQuery?.queryKey[1] === matter.id && prevQuery.queryKey[3] === debounced ? prev : undefined,
  });
  const rx = React.useMemo(() => (searchOk ? searchRegex(debounced) : null), [debounced, searchOk]);
  const settled = searchOk && search.data?.q === debounced && !search.isFetching;
  // Placeholder data is the previous version, shown only while the new one loads: not stale, but not
  // something to edit or approve either.
  const updating = summary.isPlaceholderData || fileQuery.isPlaceholderData;
  const stale =
    (summary.data && !summary.isPlaceholderData && summary.data.reviewId !== reviewId) ||
    (fileQuery.data && !fileQuery.isPlaceholderData && fileQuery.data.reviewId !== reviewId) ||
    (search.data && !search.isPlaceholderData && search.data.reviewId !== reviewId);
  const busy = editing || updating || approving || Boolean(stale);

  const thisFile = search.data?.files.find((f) => f.id === selected);
  const totalRedacted = search.data?.totals.redacted ?? 0;
  const focus: "o" | "r" = thisFile && thisFile.redacted > 0 && !thisFile.skipped ? "r" : "o";
  const hitsHere = thisFile ? (focus === "r" ? thisFile.redacted : thisFile.original) : 0;
  const nextFileWithHits = search.data?.files.find((f) => f.redacted > 0 && !f.skipped && f.id !== selected);

  const approve = async () => {
    if (!reviewId || approving) return;
    setApproving(true);
    try {
      await onApprove(reviewId);
      onOpenChange(false);
    } finally {
      setApproving(false);
    }
  };

  const runEdit = async (ops: ReviewEditOp[]) => {
    if (editing) return null;
    setEditing(true);
    setEditNote(null);
    setJump(null); // or the document would scroll back to the last place asked for
    try {
      const out = await onEdit(ops);
      const note =
        out.unkeptUnredacted.length > 0
          ? `No longer kept: ${out.unkeptUnredacted.join(", ")}. The local model never reported it, so add it to the Redaction list to redact it.`
          : out.review?.blocked
            ? "Updated on this machine."
            : "Updated on this machine. This is a new version of the review: approve it to send.";
      setEditNote({ tone: "ok", text: note });
      return out;
    } catch (err) {
      const text = err instanceof Error ? err.message : "Could not apply the edit.";
      setEditNote({
        tone: "error",
        text:
          text === "stale_review" || text === "matter_changed"
            ? "The redaction changed since this window opened. Nothing was changed; the review has been reloaded."
            : text === "prepare_again"
              ? "This review was made by an older version and cannot be edited. Redact the matter again."
              : text,
      });
      return err instanceof Error && err.message === "prepare_again" ? "prepare_again" : null;
    } finally {
      setEditing(false);
    }
  };

  const addTerm = async () => {
    if (!adding || !debounced) return;
    setSavingTerm(true);
    try {
      const out = await runEdit([{ op: "add", name: debounced, kind: adding }]);
      if (out === "prepare_again") {
        await onAddTerm(debounced, adding);          // an older review: fall back to preparing again
        onOpenChange(false);
      } else if (out) {
        setAdding(null);
      }
    } finally {
      setSavingTerm(false);
    }
  };

  const fileName = (id: string) => files.find((f) => f.id === id)?.name ?? id;

  return (
    <Dialog open={open} onOpenChange={(next) => !approving && onOpenChange(next)}>
      <DialogContent
        initialFocus={searchRef}
        className="flex h-[90vh] w-[95vw] max-w-[95vw] flex-col gap-0 overflow-hidden p-0 sm:max-w-[95vw]">
        {/* Header: title and the always-visible search */}
        <div className="flex flex-col gap-2 border-b border-border px-4 py-3 pr-12">
          <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
            <DialogTitle className="flex items-center gap-2 text-sm">
              <ShieldIcon className="size-4 text-local" />
              Review redaction
            </DialogTitle>
            <DialogDescription className="text-xs">
              Nothing has been sent. Check that every name and detail you want hidden is replaced on
              the right, then approve.
              {summary.data && (
                <>
                  {" "}
                  {formatNumber(summary.data.replacements)} replacements in {files.length} file
                  {files.length === 1 ? "" : "s"} · {formatNumber(summary.data.outboundChars)} characters
                  would be sent.
                </>
              )}
            </DialogDescription>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative min-w-64 flex-1">
              <SearchIcon className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-muted-foreground" />
              <Input
                ref={searchRef}
                value={q}
                onChange={(e) => setQ(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") setHitIndex((i) => i + (e.shiftKey ? -1 : 1));
                }}
                placeholder="Search for a name, number or term to check it is gone from the redacted text"
                aria-label="Search the original and redacted text"
                className="h-8 pl-8 text-xs"
              />
            </div>
            <Button
              type="button"
              variant="outline"
              size="icon-sm"
              aria-label="Previous match"
              disabled={!hitsHere}
              onClick={() => setHitIndex((i) => i - 1)}
            >
              <ChevronUpIcon />
            </Button>
            <Button
              type="button"
              variant="outline"
              size="icon-sm"
              aria-label="Next match"
              disabled={!hitsHere}
              onClick={() => setHitIndex((i) => i + 1)}
            >
              <ChevronDownIcon />
            </Button>
          </div>
          <div className="flex min-h-5 flex-wrap items-center gap-x-3 gap-y-1 text-xs" aria-live="polite">
            {q.trim().length > 0 && q.trim().length < 2 && (
              <span className="text-muted-foreground">Type at least 2 characters.</span>
            )}
            {searchOk && !settled && (
              <span className="flex items-center gap-1.5 text-muted-foreground">
                <Loader2Icon className="size-3 animate-spin" /> Searching…
              </span>
            )}
            {settled && search.data && (
              <>
                {selected && thisFile && (
                  <span className="font-mono text-muted-foreground">
                    This file — original: {thisFile.original} ·{" "}
                    {thisFile.skipped ? `sent as is: ${thisFile.redacted}` : `redacted: ${thisFile.redacted}`}
                  </span>
                )}
                <span className="font-mono text-muted-foreground">
                  All files — original: {search.data.totals.original} · redacted: {totalRedacted}
                </span>
                {(search.data.asIsHits ?? 0) > 0 && (
                  <span className="font-medium text-egress">
                    {search.data.asIsHits} time{search.data.asIsHits === 1 ? "" : "s"} in files sent as is (not redacted)
                  </span>
                )}
                {totalRedacted === 0 ? (
                  <span className="flex items-center gap-1 font-medium text-local">
                    <CheckCircle2Icon className="size-3.5" />
                    Not in the redacted text of any file
                  </span>
                ) : (
                  <span className="flex flex-wrap items-center gap-1.5 font-medium text-egress">
                    <AlertTriangleIcon className="size-3.5" />
                    Still in the redacted text {totalRedacted} time{totalRedacted === 1 ? "" : "s"}
                    {search.data.partialWord && " (part of a longer word: add the full word)"}
                    {nextFileWithHits && (
                      <button
                        type="button"
                        className="cursor-pointer underline underline-offset-2"
                        onClick={() => setSelected(nextFileWithHits.id)}
                      >
                        Go to {fileName(nextFileWithHits.id)}
                      </button>
                    )}
                    {!adding && (
                      <button
                        type="button"
                        className="cursor-pointer underline underline-offset-2"
                        onClick={() => setAdding("OTHER")}
                      >
                        Add “{debounced}” to the redaction list
                      </button>
                    )}
                  </span>
                )}
              </>
            )}
          </div>
          {adding && (
            <div className="flex flex-wrap items-center gap-2 rounded-lg border border-egress-border bg-egress-subtle/40 px-3 py-2 text-xs">
              <span>
                Add <strong>“{debounced}”</strong> as
              </span>
              <select
                value={adding}
                onChange={(e) => setAdding(e.target.value as EntityKind)}
                aria-label="Kind"
                className="h-7 rounded-md border border-input bg-background px-2 text-xs"
              >
                {ENTITY_KINDS.map((k) => (
                  <option key={k.value} value={k.value}>
                    {k.label}
                  </option>
                ))}
              </select>
              <span className="text-muted-foreground">
                Whole words only; values under 4 characters are not checked by the leak check. The review
                is updated on this machine and you approve the new version.
              </span>
              <div className="ml-auto flex gap-2">
                <Button type="button" variant="ghost" size="xs" onClick={() => setAdding(null)} disabled={savingTerm}>
                  Cancel
                </Button>
                <Button type="button" size="xs" onClick={addTerm} disabled={savingTerm || editing}>
                  {savingTerm ? "Updating…" : "Add to the redaction list"}
                </Button>
              </div>
            </div>
          )}
          <ProblemStrip
            problems={problems}
            more={problemsMore}
            repaired={summary.data?.repaired ?? []}
            cleared={hadProblems && Boolean(summary.data)}
            disabled={busy}
            current={jump?.place ?? null}
            onShow={show}
            onRedact={(text) => void runEdit([{ op: "exact", text }])}
            onKeep={(term) => void runEdit([{ op: "keep", term }])}
          />
          {stale && (
            <div className="text-xs text-destructive">
              The redaction changed since this window opened. Close it and review again.
            </div>
          )}
          {(editing || editNote) && (
            <div
              role="status"
              className={cn(
                "flex items-center gap-1.5 text-xs",
                editNote?.tone === "error" ? "text-destructive" : "text-muted-foreground"
              )}
            >
              {editing ? (
                <>
                  <Loader2Icon className="size-3 animate-spin" /> Updating the redaction on this machine…
                </>
              ) : (
                editNote?.text
              )}
            </div>
          )}
        </div>

        {/* Body: file rail (several files) + comparison */}
        <div className="flex min-h-0 flex-1">
          {files.length > 1 && selected && (
            <nav className="flex w-56 shrink-0 flex-col gap-1 overflow-y-auto border-r border-border p-2" aria-label="Files">
              {files.map((f) => {
                const s = search.data?.files.find((x) => x.id === f.id);
                return (
                  <button
                    key={f.id}
                    type="button"
                    onClick={() => setSelected(f.id)}
                    className={cn(
                      "flex cursor-pointer flex-col rounded-md px-2 py-1.5 text-left text-xs hover:bg-muted",
                      f.id === selected && "bg-muted"
                    )}
                  >
                    <span className="truncate font-medium">{f.name}</span>
                    <span className="text-[11px] text-muted-foreground">
                      {f.redacted === false ? "Sent as is" : `${f.replacements} replaced`}
                      {settled && s && f.redacted !== false && (
                        <span className={cn("ml-1", s.redacted > 0 ? "font-medium text-egress" : "text-local")}>
                          · {s.redacted} left
                        </span>
                      )}
                    </span>
                  </button>
                );
              })}
            </nav>
          )}

          <div className="flex min-h-0 min-w-0 flex-1 flex-col">
            {summary.isLoading && (
              <div className="flex flex-1 items-center justify-center text-xs text-muted-foreground">
                <Loader2Icon className="mr-2 size-4 animate-spin" /> Loading the redaction…
              </div>
            )}
            {summary.error && (
              <div className="p-4 text-xs text-destructive">
                {summary.error instanceof Error ? summary.error.message : "Could not load the redaction."}
              </div>
            )}

            {/* several files and none chosen: the file list */}
            {summary.data && files.length > 1 && !selected && (
              <div className="flex flex-col gap-2 overflow-y-auto p-4">
                <p className="text-xs text-muted-foreground">Choose a file to compare its original and redacted text.</p>
                {files.map((f) => {
                  const s = search.data?.files.find((x) => x.id === f.id);
                  return (
                    <button
                      key={f.id}
                      type="button"
                      onClick={() => setSelected(f.id)}
                      className="flex cursor-pointer items-center justify-between gap-3 rounded-lg border border-border bg-card px-3 py-2 text-left text-xs hover:border-ring/50"
                    >
                      <span className="flex min-w-0 items-center gap-2">
                        <FileTextIcon className="size-4 shrink-0 text-muted-foreground" />
                        <span className="min-w-0">
                          <span className="block truncate font-medium">{f.name}</span>
                          <span className="text-[11px] text-muted-foreground">
                            {f.category} · {f.redacted === false ? "sent as is, not redacted" : `${f.replacements} replacements`}
                          </span>
                        </span>
                      </span>
                      {settled && s && f.redacted !== false && (
                        <span className={cn("shrink-0 font-mono", s.redacted > 0 ? "text-egress" : "text-local")}>
                          {s.redacted > 0 ? `${s.redacted} still in redacted` : "not in redacted"}
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>
            )}

            {selected && (
              <>
                {files.length > 1 && (
                  <button
                    type="button"
                    onClick={() => setSelected(null)}
                    className="flex cursor-pointer items-center gap-1 border-b border-border/60 px-3 py-1 text-left text-[11px] text-muted-foreground hover:text-foreground"
                  >
                    <ArrowLeftIcon className="size-3" /> All files
                  </button>
                )}
                {fileQuery.isLoading && (
                  <div className="flex flex-1 items-center justify-center text-xs text-muted-foreground">
                    <Loader2Icon className="mr-2 size-4 animate-spin" /> Loading {fileName(selected)}…
                  </div>
                )}
                {fileQuery.data?.tooLarge && (
                  <div className="p-4 text-xs text-muted-foreground">
                    This file is too large to show side by side. Use the search above: its counts cover
                    the whole file.
                    {problems.some((x) => x.fileId === selected) && " Use the buttons above to redact what needs fixing."}
                  </div>
                )}
                {fileQuery.data && !fileQuery.data.tooLarge && (
                  <>
                    {fileQuery.data.file.redacted === false && (
                      <div className="flex items-center gap-1.5 border-b border-egress-border bg-egress-subtle/50 px-3 py-1.5 text-xs text-egress">
                        <ShieldOffIcon className="size-3.5" />
                        Not redacted. This file is sent exactly as it appears.
                      </div>
                    )}
                    <div className="flex min-h-0 flex-1">
                      <DiffView
                        key={selected}
                        matterId={matter.id}
                        data={fileQuery.data}
                        rx={rx}
                        hitIndex={hitIndex}
                        focus={focus}
                        jump={jump?.place.fileId === selected ? jump : null}
                        disabled={busy}
                        onRedact={(text) => void runEdit([{ op: "exact", text }])}
                      />
                      <IdentifierPanel
                        marks={fileQuery.data.marks ?? []}
                        onCheck={(term) => setQ(term.slice(0, 200))}
                        onEdit={(ops) => void runEdit(ops)}
                        disabled={busy}
                      />
                    </div>
                  </>
                )}
              </>
            )}
          </div>
        </div>

        {/* Footer */}
        <div className="flex flex-col gap-1.5 border-t border-border px-4 py-2.5">
          {(summary.data?.warnings?.length ?? 0) > 0 && (
            <ul className="flex flex-col gap-1 text-[11px] text-muted-foreground">
              {summary.data?.warnings.map((w) => (
                <li key={w} className="flex items-start gap-1.5">
                  <AlertTriangleIcon className="mt-0.5 size-3 shrink-0 text-egress" />
                  {w}
                </li>
              ))}
            </ul>
          )}
          {(summary.data?.skippedFileNames?.length ?? 0) > 0 && (
            <p className="text-[11px] text-egress">
              <strong>Sent without redaction:</strong> {summary.data?.skippedFileNames?.join(", ")}
            </p>
          )}
          {(summary.data?.kept?.length ?? 0) > 0 && (
            <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground">
              <strong>Kept as written by you:</strong>
              {summary.data?.kept?.map((t) => (
                <span
                  key={t}
                  className="flex items-center gap-0.5 rounded-md border border-border bg-background/60 py-0 pr-0.5 pl-1.5"
                >
                  <span className="max-w-80 truncate" title={t}>{t}</span>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-xs"
                    aria-label={`Redact ${t} again`}
                    title="Redact it again"
                    disabled={busy}
                    onClick={() => void runEdit([{ op: "unkeep", term: t }])}
                  >
                    <Undo2Icon />
                  </Button>
                </span>
              ))}
            </div>
          )}
          <div className="flex items-center justify-between gap-2">
            <span className="text-[11px] text-muted-foreground">
              {blocked ? (
                <strong className="text-egress">Fix the places listed above before you approve. </strong>
              ) : (
                "Select text in either column to redact it. "
              )}
              Approving sends exactly the text shown here.
              {(summary.data?.skippedFiles ?? 0) > 0 && " Files sent without redaction go to Savant exactly as shown."}{" "}
              Changing a file or the redaction list discards this review.
            </span>
            <div className="flex shrink-0 gap-2">
              <Button type="button" variant="ghost" onClick={() => onOpenChange(false)} disabled={approving}>
                Close
              </Button>
              <Button type="button" onClick={approve} disabled={approving || editing || !reviewId || !summary.data || updating || blocked || Boolean(stale)}>
                {approving ? <Loader2Icon className="animate-spin" data-icon="inline-start" /> : <SendIcon data-icon="inline-start" />}
                Approve and send
              </Button>
            </div>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
