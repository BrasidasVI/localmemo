import * as React from "react";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangleIcon,
  ArrowLeftIcon,
  ArrowRightIcon,
  CheckCircle2Icon,
  CopyIcon,
  FileSearchIcon,
  Loader2Icon,
  SearchIcon,
} from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { formatNumber } from "@/lib/api";
import {
  GROUPS,
  fetchContext,
  useExplorer,
  type ContextReason,
  type OverrideGroup,
  type Pair,
  type Side,
} from "@/lib/explorer";
import type { Matter } from "@/lib/matters";
import { cn } from "@/lib/utils";

const PAGE = 50;

const GROUP_STYLE: Record<OverrideGroup, string> = {
  override: "border-destructive/50 text-destructive",
  limit: "border-egress-border text-egress",
  delay: "border-sky-500/50 text-sky-600 dark:text-sky-400",
  other: "border-border text-muted-foreground",
};
const GROUP_DOT: Record<OverrideGroup, string> = {
  override: "bg-destructive",
  limit: "bg-egress",
  delay: "bg-sky-500",
  other: "bg-muted-foreground",
};

const REASONS: Record<ContextReason, string> = {
  no_offset: "This quote's position was not recorded in the map.",
  source_missing: "The source text is not on this machine; see README setup.",
  not_found: "The quote was not found in the current source text.",
};

function kindLabel(p: Pair): string {
  const k = p.kind?.replace(/_/g, " ") ?? "other";
  return k.charAt(0).toUpperCase() + k.slice(1);
}

function locationText(side: Side, isPublic: boolean): string {
  const w = side.where;
  if (w?.file) {
    const more = side.matches && side.matches > 1 ? ` (+${side.matches - 1} more)` : "";
    return `${w.file}, line ${w.line ?? "?"}${more}`;
  }
  if (isPublic) {
    const parts = [w?.label, w?.ref].filter(Boolean) as string[];
    if (parts.length === 0) return "Position not recorded";
    return parts.join(" · ") + (side.locatable ? "" : " (position not recorded)");
  }
  return side.ref ? `${side.ref} (quote not found in the current files)` : "Quote not found in the current files";
}

function haystack(p: Pair): string {
  return [p.topic, p.rule.ref, p.rule.text, p.rule.quote, p.mod.ref, p.mod.text, p.mod.quote, p.kind]
    .filter(Boolean)
    .join("\n")
    .toLowerCase();
}

function Toggle({
  on,
  onChange,
  label,
  hidden,
}: {
  on: boolean;
  onChange: (v: boolean) => void;
  label: string;
  hidden: number;
}) {
  return (
    <label
      className={cn(
        "flex cursor-pointer items-center gap-2 rounded-lg border px-3 py-1.5 text-xs",
        on ? "border-local-border bg-local-subtle text-foreground" : "border-border text-muted-foreground"
      )}
    >
      <input type="checkbox" checked={on} onChange={(e) => onChange(e.target.checked)} />
      {label}
      {on && hidden > 0 && (
        <span className="font-mono text-[11px] text-muted-foreground">hides {formatNumber(hidden)}</span>
      )}
    </label>
  );
}

function ProvisionBox({
  title,
  side,
  isPublic,
  accent,
}: {
  title: string;
  side: Side;
  isPublic: boolean;
  accent?: string;
}) {
  return (
    <div className={cn("min-w-0 flex-1 rounded-lg border bg-background/60 px-3 py-2.5", accent ?? "border-border/70")}>
      <p className="text-[11px] tracking-wide text-muted-foreground uppercase">{title}</p>
      <p className="mt-0.5 font-mono text-sm font-medium break-words text-foreground">
        {side.ref ?? "Unnamed provision"}
      </p>
      {side.text && <p className="mt-1 text-xs leading-relaxed text-muted-foreground">{side.text}</p>}
      <p className="mt-1.5 flex items-start gap-1 text-[11px] text-muted-foreground">
        {side.verified ? (
          <CheckCircle2Icon className="mt-0.5 size-3 shrink-0 text-local" aria-label="Quote found" />
        ) : (
          <AlertTriangleIcon className="mt-0.5 size-3 shrink-0 text-egress" aria-label="Quote not confirmed" />
        )}
        <span className="min-w-0 break-words">{locationText(side, isPublic)}</span>
      </p>
    </div>
  );
}

function QuoteBlock({
  title,
  side,
  isPublic,
  onSource,
}: {
  title: string;
  side: Side;
  isPublic: boolean;
  onSource: () => void;
}) {
  const copy = async () => {
    if (!side.quote) return;
    try {
      await navigator.clipboard.writeText(side.quote);
      toast.success("Quote copied.");
    } catch {
      toast.error("Could not copy the quote.");
    }
  };
  return (
    <div className="flex min-w-0 flex-1 flex-col gap-2 rounded-lg border border-border/70 bg-background/60 p-3">
      <div className="flex items-center justify-between gap-2">
        <p className="text-[11px] tracking-wide text-muted-foreground uppercase">{title}</p>
        <span className="font-mono text-xs">{side.ref}</span>
      </div>
      {side.quote ? (
        <blockquote className="border-l-2 border-border pl-3 font-serif text-sm leading-relaxed whitespace-pre-wrap">
          “{side.quote}”
        </blockquote>
      ) : (
        <p className="text-xs text-muted-foreground">Savant gave no quote for this provision.</p>
      )}
      <p className="text-[11px] text-muted-foreground">{locationText(side, isPublic)}</p>
      <div className="flex gap-1.5">
        <Button type="button" variant="outline" size="xs" onClick={onSource} disabled={!side.quote}>
          <FileSearchIcon data-icon="inline-start" />
          Show in source
        </Button>
        <Button type="button" variant="ghost" size="xs" onClick={copy} disabled={!side.quote}>
          <CopyIcon data-icon="inline-start" />
          Copy
        </Button>
      </div>
    </div>
  );
}

function Card({
  pair,
  isPublic,
  open,
  onToggle,
  onSource,
}: {
  pair: Pair;
  isPublic: boolean;
  open: boolean;
  onToggle: () => void;
  onSource: (side: "rule" | "mod") => void;
}) {
  return (
    <article className="flex flex-col gap-3 rounded-xl border border-border bg-card p-4">
      <div className="flex items-start justify-between gap-3">
        <h3 className="text-sm font-semibold text-foreground">{pair.topic ?? "Untitled entry"}</h3>
        <span
          className={cn(
            "flex shrink-0 items-center gap-1 font-mono text-[11px]",
            pair.verified ? "text-local" : "text-egress"
          )}
        >
          {pair.verified ? (
            <>
              <CheckCircle2Icon className="size-3" /> both quotes found
            </>
          ) : (
            <>
              <AlertTriangleIcon className="size-3" /> quote not confirmed
            </>
          )}
        </span>
      </div>
      <div className="flex flex-col items-stretch gap-3 md:flex-row">
        <ProvisionBox title="Affected provision" side={pair.rule} isPublic={isPublic} />
        <div className="flex shrink-0 flex-row items-center justify-center gap-2 md:w-36 md:flex-col">
          <span className="text-[11px] text-muted-foreground">is changed by</span>
          <Badge variant="outline" className={cn("gap-1.5 text-[11px] font-semibold", GROUP_STYLE[pair.group])}>
            <span className={cn("size-1.5 rounded-sm", GROUP_DOT[pair.group])} />
            {kindLabel(pair)}
          </Badge>
          <ArrowRightIcon className={cn("size-4 rotate-90 md:rotate-0", GROUP_STYLE[pair.group].split(" ")[1])} />
        </div>
        <ProvisionBox
          title="Overriding provision"
          side={pair.mod}
          isPublic={isPublic}
          accent={GROUP_STYLE[pair.group].split(" ")[0]}
        />
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2">
        {pair.silent ? (
          <Badge variant="outline" className="border-egress-border text-[11px] text-egress">
            Silent: does not name the rule
          </Badge>
        ) : (
          <span className="text-[11px] text-muted-foreground">Cites the rule it changes</span>
        )}
        <Button type="button" variant="ghost" size="xs" onClick={onToggle} aria-expanded={open}>
          {open ? "Hide quotes" : "View quotes"}
          <ArrowRightIcon data-icon="inline-end" className={open ? "rotate-90" : ""} />
        </Button>
      </div>
      {open && (
        <div className="flex flex-col gap-3 border-t border-border/60 pt-3 md:flex-row">
          <QuoteBlock title="Affected provision" side={pair.rule} isPublic={isPublic} onSource={() => onSource("rule")} />
          <QuoteBlock title="Overriding provision" side={pair.mod} isPublic={isPublic} onSource={() => onSource("mod")} />
        </div>
      )}
    </article>
  );
}

function SourceDialog({
  matter,
  target,
  onClose,
}: {
  matter: Matter;
  target: { pair: Pair; side: "rule" | "mod" } | null;
  onClose: () => void;
}) {
  const ctx = useQuery({
    queryKey: ["explorer-context", matter.id, matter.updatedAt, matter.mappedAt, target?.pair.id, target?.side],
    queryFn: () => fetchContext(matter.id, target!.pair.id, target!.side),
    enabled: Boolean(target),
    retry: false,
  });
  const side = target ? target.pair[target.side] : null;
  const c = ctx.data;
  return (
    <Dialog open={Boolean(target)} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="flex max-h-[85vh] flex-col sm:max-w-3xl">
        <DialogHeader>
          <DialogTitle>{side?.ref ?? "Source"}</DialogTitle>
          <DialogDescription>
            {c?.available
              ? [c.where.label, c.where.file, c.where.line ? `line ${c.where.line}` : null].filter(Boolean).join(" · ")
              : "The quote in its source text"}
          </DialogDescription>
        </DialogHeader>
        <div className="min-h-0 flex-1 overflow-y-auto">
          {ctx.isLoading && (
            <p className="flex items-center gap-2 text-xs text-muted-foreground">
              <Loader2Icon className="size-4 animate-spin" /> Loading the source…
            </p>
          )}
          {ctx.error && (
            <p className="text-xs text-destructive">
              {ctx.error instanceof Error ? ctx.error.message : "Could not load the source."}
            </p>
          )}
          {c && !c.available && (
            <div className="flex flex-col gap-3">
              <p className="text-xs text-muted-foreground">{REASONS[c.reason]}</p>
              {side?.quote && (
                <blockquote className="border-l-2 border-border pl-3 font-serif text-sm whitespace-pre-wrap">
                  “{side.quote}”
                </blockquote>
              )}
            </div>
          )}
          {c?.available && (
            <pre className="font-mono text-xs leading-relaxed break-words whitespace-pre-wrap">
              {c.text.slice(0, c.matchStart)}
              <mark className="rounded-[2px] bg-yellow-300/80 text-black">{c.text.slice(c.matchStart, c.matchEnd)}</mark>
              {c.text.slice(c.matchEnd)}
            </pre>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}

export function OverrideExplorer({ matter, onBack }: { matter: Matter; onBack: () => void }) {
  const isPublic = matter.kind === "public_authority";
  const q = useExplorer(matter, true);
  // Nothing is hidden until the reader asks for it.
  const [silentOnly, setSilentOnly] = React.useState(false);
  const [foundOnly, setFoundOnly] = React.useState(false);
  const [group, setGroup] = React.useState<OverrideGroup | null>(null);
  const [search, setSearch] = React.useState("");
  const [sort, setSort] = React.useState<"order" | "kind">("order");
  const [shown, setShown] = React.useState(PAGE);
  const [open, setOpen] = React.useState<Set<string>>(new Set());
  const [source, setSource] = React.useState<{ pair: Pair; side: "rule" | "mod" } | null>(null);

  const data = q.data;
  const hay = React.useMemo(() => (data ? data.pairs.map(haystack) : []), [data]);
  const needle = search.trim().toLowerCase();

  React.useEffect(() => setShown(PAGE), [silentOnly, foundOnly, group, needle, sort, matter.id]);

  const view = React.useMemo(() => {
    if (!data) return null;
    const base = data.pairs.map((p, i) => ({ p, i })).filter(({ i }) => !needle || hay[i].includes(needle));
    const counts: Record<OverrideGroup, number> = { override: 0, limit: 0, delay: 0, other: 0 };
    let hiddenSilent = 0;
    let hiddenFound = 0;
    const list: Pair[] = [];
    for (const { p } of base) {
      const okFound = !foundOnly || p.verified;
      const okSilent = !silentOnly || p.silent;
      if (okFound && !okSilent && (!group || p.group === group)) hiddenSilent++;
      if (okSilent && !okFound && (!group || p.group === group)) hiddenFound++;
      if (okFound && okSilent) {
        counts[p.group]++;
        if (!group || p.group === group) list.push(p);
      }
    }
    if (sort === "kind") {
      const rank: Record<OverrideGroup, number> = { override: 0, limit: 1, delay: 2, other: 3 };
      list.sort((a, b) => rank[a.group] - rank[b.group] || (a.kind ?? "").localeCompare(b.kind ?? "") || a.order - b.order);
    }
    return { list, counts, hiddenSilent, hiddenFound };
  }, [data, hay, needle, silentOnly, foundOnly, group, sort]);

  const toggle = (id: string) =>
    setOpen((s) => {
      const n = new Set(s);
      if (n.has(id)) n.delete(id);
      else n.add(id);
      return n;
    });

  const err = q.error as (Error & { status?: number }) | null;
  const errText =
    err?.status === 409
      ? "This matter has no map yet. Map it first, then its overrides appear here."
      : err?.status === 422
        ? "The map file could not be read."
        : err?.status === 413
          ? "The map file is too large to show here."
          : err?.message;

  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto flex w-full max-w-[980px] flex-col gap-5 px-5 py-8">
        <button
          type="button"
          onClick={onBack}
          className="flex w-fit cursor-pointer items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
        >
          <ArrowLeftIcon className="size-3.5" /> Back to {matter.name}
        </button>
        <div className="flex flex-col gap-1.5">
          <h2 className="font-serif text-2xl font-medium tracking-tight text-foreground">Override Explorer</h2>
          <p className="max-w-[720px] text-xs leading-relaxed text-muted-foreground">
            Savant read the whole of {data?.title ?? matter.name} in one request and recorded the later
            provisions that change earlier ones. Each card shows both provisions and where to find their quotes, so
            you can check them against the source yourself.
          </p>
        </div>

        {q.isLoading && (
          <p className="flex items-center gap-2 text-xs text-muted-foreground">
            <Loader2Icon className="size-4 animate-spin" /> Loading the map…
          </p>
        )}
        {err && (
          <div className="rounded-lg border border-destructive/40 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            {errText}
          </div>
        )}

        {data && view && (
          <>
            {data.stale && (
              <div className="flex items-start gap-2 rounded-lg border border-egress-border bg-egress-subtle/50 px-3 py-2 text-xs text-egress">
                <AlertTriangleIcon className="mt-0.5 size-3.5 shrink-0" />
                This map is out of date: the files or the redaction list changed. Re-map to refresh it.
              </div>
            )}
            <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
              {[
                [formatNumber(data.stats.entries), "Mapped entries"],
                [formatNumber(data.stats.silent), `Silent changes of ${formatNumber(data.stats.modifiers)}`],
                [
                  data.stats.modifiers ? `${Math.round((100 * data.stats.verifiedPairs) / data.stats.modifiers)}%` : "–",
                  `Quotes found in the source (${formatNumber(data.stats.verifiedPairs)})`,
                ],
                [data.model ?? "–", "Map built by"],
              ].map(([n, l]) => (
                <div key={l} className="rounded-xl border border-border bg-card px-4 py-3">
                  <p className="truncate font-serif text-2xl">{n}</p>
                  <p className="text-[11px] text-muted-foreground">{l}</p>
                </div>
              ))}
            </div>

            <div className="flex flex-col gap-3">
              <div className="flex flex-wrap items-center gap-2">
                {GROUPS.map((g) => (
                  <button
                    key={g.value}
                    type="button"
                    aria-pressed={group === g.value}
                    onClick={() => setGroup(group === g.value ? null : g.value)}
                    className={cn(
                      "flex cursor-pointer items-center gap-2 rounded-lg border px-3 py-1.5 text-xs",
                      group === g.value ? "border-ring bg-muted" : "border-border hover:bg-muted/50"
                    )}
                  >
                    <span className={cn("size-2 rounded-sm", GROUP_DOT[g.value])} />
                    {g.label}
                    <span className="font-mono text-[11px] text-muted-foreground">{view.counts[g.value]}</span>
                  </button>
                ))}
                <Toggle on={silentOnly} onChange={setSilentOnly} label="Silent only" hidden={view.hiddenSilent} />
                <Toggle on={foundOnly} onChange={setFoundOnly} label="Quotes found only" hidden={view.hiddenFound} />
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <div className="relative min-w-60 flex-1">
                  <SearchIcon className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-muted-foreground" />
                  <Input
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    placeholder="Search provisions, topics and quotes"
                    aria-label="Search overrides"
                    className="h-8 pl-8 text-xs"
                  />
                </div>
                <select
                  value={sort}
                  onChange={(e) => setSort(e.target.value as "order" | "kind")}
                  aria-label="Sort"
                  className="h-8 rounded-md border border-input bg-transparent px-2 text-xs"
                >
                  <option value="order">Sort: document order</option>
                  <option value="kind">Sort: kind of change</option>
                </select>
              </div>
            </div>

            <p className="text-xs text-muted-foreground">
              Showing {formatNumber(Math.min(shown, view.list.length))} of {formatNumber(view.list.length)}
            </p>

            {view.list.length === 0 ? (
              <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-border p-8 text-center text-xs text-muted-foreground">
                {data.pairs.length === 0
                  ? "Savant recorded no overrides in this map."
                  : "Nothing matches these filters."}
                {data.pairs.length > 0 && (
                  <Button
                    type="button"
                    variant="outline"
                    size="xs"
                    onClick={() => {
                      setSilentOnly(false);
                      setFoundOnly(false);
                      setGroup(null);
                      setSearch("");
                    }}
                  >
                    Clear filters
                  </Button>
                )}
              </div>
            ) : (
              <div className="flex flex-col gap-3">
                {view.list.slice(0, shown).map((p) => (
                  <Card
                    key={p.id}
                    pair={p}
                    isPublic={isPublic}
                    open={open.has(p.id)}
                    onToggle={() => toggle(p.id)}
                    onSource={(side) => setSource({ pair: p, side })}
                  />
                ))}
                {shown < view.list.length && (
                  <Button type="button" variant="outline" onClick={() => setShown((n) => n + PAGE)}>
                    Show {Math.min(PAGE, view.list.length - shown)} more
                  </Button>
                )}
              </div>
            )}
          </>
        )}
      </div>
      <SourceDialog matter={matter} target={source} onClose={() => setSource(null)} />
    </div>
  );
}
