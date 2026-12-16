import { ArrowRightIcon, BookOpenIcon } from "lucide-react";
import { docShortName } from "@/lib/api";
import type { RunItemSummary } from "@/lib/types";

interface DemoLandingProps {
  items: RunItemSummary[];
  isLoading: boolean;
  error: Error | null;
  onSelectItem: (item: RunItemSummary) => void;
}

/** The demo's home: three worked examples, in the order the bundle's manifest gives. */
export function DemoLanding({
  items,
  isLoading,
  error,
  onSelectItem,
}: DemoLandingProps) {
  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto flex w-full max-w-[760px] flex-col gap-6 px-5 py-8">
        <div>
          <h2 className="font-serif text-2xl font-medium tracking-tight">
            Demo examples
          </h2>
          <p className="text-xs text-muted-foreground">
            Three questions on public law, already researched. Open one to read
            the memo, follow each reader&apos;s rounds, and click any citation
            to read the source provision.
          </p>
        </div>

        {isLoading && (
          <p className="text-sm text-muted-foreground">Loading examples…</p>
        )}
        {error && (
          <p className="text-sm text-destructive">
            Could not load the demo: {error.message}
          </p>
        )}

        <div className="flex flex-col gap-3">
          {items.map((item) => (
            <button
              key={`${item.run}/${item.id}`}
              type="button"
              onClick={() => onSelectItem(item)}
              className="flex cursor-pointer flex-col gap-2 rounded-2xl border border-border bg-card p-5 text-left transition-colors hover:bg-accent focus-visible:outline-2 focus-visible:outline-ring"
            >
              <span className="flex items-center gap-2 text-[11px] text-muted-foreground">
                <BookOpenIcon className="size-3.5" />
                {docShortName(item.doc)}
              </span>
              <span className="text-sm font-semibold">
                {item.title ?? item.id}
              </span>
              {item.summary && (
                <span className="text-xs text-muted-foreground">
                  {item.summary}
                </span>
              )}
              <span className="line-clamp-2 text-xs italic text-muted-foreground/80">
                {item.question}
              </span>
              <span className="mt-1 flex items-center gap-1 text-xs font-medium text-citation">
                Open
                <ArrowRightIcon className="size-3.5" />
              </span>
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
