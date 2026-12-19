import * as React from "react";
import {
  BookOpenIcon,
  FolderIcon,
  FolderPlusIcon,
  LockIcon,
  MoonIcon,
  PanelLeftCloseIcon,
  PlusIcon,
  SearchIcon,
  SettingsIcon,
  SunIcon,
  XIcon,
} from "lucide-react";
import { LocalMemoLogo } from "@/components/LocalMemoLogo";
import { Button } from "@/components/ui/button";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import type { Scope, SelectedItemRef } from "@/lib/hash-route";
import type { Matter } from "@/lib/matters";
import type {
  EnvironmentInfo,
  RunGroup,
  RunItemSummary,
} from "@/lib/types";
import { activeModel, hasModel } from "@/lib/setupRows";
import { cn } from "@/lib/utils";

interface ChatSidebarProps {
  runs: RunGroup[];
  isLoading: boolean;
  error: Error | null;
  activeView: "ask" | "replay" | "matter" | "settings" | "demo";
  /** In demo scope the Matters section is hidden and "New research" opens the demo examples. */
  scope: Scope;
  selectedItem: SelectedItemRef | null;
  activeMatterId: string | null;
  clientMatters: Matter[];
  publicAuthorities: Matter[];
  env?: EnvironmentInfo;
  /** The model picked in Settings ("" follows the server's default). */
  localModel?: string;
  theme: "light" | "dark";
  onToggleTheme: () => void;
  onOpenSettings: () => void;
  onNewResearch: () => void;
  onOpenNewMatter: () => void;
  onSelectMatter: (matter: Matter) => void;
  onSelectItem: (item: RunItemSummary) => void;
  onCollapse: () => void;
}

/** Shorten long legal questions into clean single-line chat titles */
function chatTitle(question: string): string {
  const cleaned = question
    .replace(/^I am (?:the )?[^.?!]+?[.?!]\s+/i, "")
    .replace(/\s+/g, " ")
    .trim();
  return cleaned || question.trim();
}

export function ChatSidebar({
  runs,
  isLoading,
  error,
  activeView,
  scope,
  selectedItem,
  activeMatterId,
  clientMatters,
  publicAuthorities,
  env,
  localModel = "",
  theme,
  onToggleTheme,
  onOpenSettings,
  onNewResearch,
  onOpenNewMatter,
  onSelectMatter,
  onSelectItem,
  onCollapse,
}: ChatSidebarProps) {
  const [query, setQuery] = React.useState("");

  const recentItems = React.useMemo(() => {
    const q = query.trim().toLowerCase();
    const list: RunItemSummary[] = [];
    for (const run of runs) {
      for (const it of run.items) {
        if (q && !it.question.toLowerCase().includes(q)) continue;
        list.push(it);
      }
    }
    return list;
  }, [runs, query]);

  const model = env ? activeModel(env, localModel) : "";
  const localReady = Boolean(
    env && env.ollama === "running" && hasModel(env.local_models, model)
  );

  return (
    <aside className="flex h-full w-64 shrink-0 flex-col border-r border-sidebar-border bg-sidebar select-none">
      {/* Brand + collapse */}
      <div className="flex h-12 shrink-0 items-center justify-between px-3">
        <button
          type="button"
          onClick={onNewResearch}
          className="flex cursor-pointer items-center gap-2 rounded-md px-1 py-1 text-left transition-colors hover:bg-sidebar-accent"
        >
          <LocalMemoLogo className="size-5 shrink-0 text-sidebar-foreground" />
          <span
            style={{
              fontFamily: '"Libre Baskerville", Georgia, serif',
              fontSize: "0.836rem",
            }}
            className="font-medium tracking-tight text-sidebar-foreground"
          >
            LocalMemo
          </span>
        </button>

        <Tooltip>
          <TooltipTrigger
            render={
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                onClick={onCollapse}
                aria-label="Hide sidebar"
                className="text-sidebar-foreground/65 hover:bg-sidebar-accent hover:text-sidebar-accent-foreground"
              />
            }
          >
            <PanelLeftCloseIcon />
          </TooltipTrigger>
          <TooltipContent side="right">Hide sidebar</TooltipContent>
        </Tooltip>
      </div>

      {/* Primary actions: New research + Search */}
      <div className="flex flex-col gap-1 px-2.5 pb-2">
        <button
          type="button"
          onClick={onNewResearch}
          className={cn(
            "flex h-8 w-full cursor-pointer items-center gap-2 rounded-lg px-2.5 text-[13px] font-medium transition-colors",
            activeView === "ask" || activeView === "demo"
              ? "bg-sidebar-accent text-sidebar-accent-foreground"
              : "text-sidebar-foreground hover:bg-sidebar-accent/70"
          )}
        >
          <PlusIcon className="size-4 text-sidebar-foreground/70" />
          <span>{scope === "demo" ? "Demo examples" : "New research"}</span>
        </button>

        <div className="relative flex items-center">
          <SearchIcon className="pointer-events-none absolute left-2.5 size-3.5 text-sidebar-foreground/60" />
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search"
            aria-label="Search research history"
            className="h-8 w-full rounded-lg bg-transparent pr-7 pl-8 text-[13px] text-sidebar-foreground placeholder:text-sidebar-foreground/55 focus:bg-sidebar-accent/50 focus:outline-none"
          />
          {query && (
            <button
              type="button"
              onClick={() => setQuery("")}
              aria-label="Clear search"
              className="absolute right-2 rounded p-0.5 text-sidebar-foreground/65 hover:text-sidebar-foreground"
            >
              <XIcon className="size-3" />
            </button>
          )}
        </div>
      </div>

      {/* Scrollable Matters + Recents */}
      <ScrollArea className="min-h-0 flex-1">
        <div className="flex flex-col gap-4 px-2 py-1">
          {/* Matters & Public Authorities (Claude Projects / Gemini Notebooks style).
              Hidden in demo scope, so there is no way to create or open a client matter. */}
          {scope === "workspace" && (
          <div className="flex flex-col gap-0.5">
            <div className="flex items-center justify-between px-2.5 py-1">
              <span className="text-[11px] font-medium text-sidebar-foreground/60">
                Matters
              </span>
              <Tooltip>
                <TooltipTrigger
                  render={
                    <button
                      type="button"
                      onClick={onOpenNewMatter}
                      aria-label="New client matter"
                      className="cursor-pointer rounded p-0.5 text-sidebar-foreground/65 transition-colors hover:bg-sidebar-accent hover:text-sidebar-accent-foreground"
                    />
                  }
                >
                  <FolderPlusIcon className="size-3.5" />
                </TooltipTrigger>
                <TooltipContent side="right">
                  New client matter (mapped once)
                </TooltipContent>
              </Tooltip>
            </div>

            {clientMatters.map((matter) => {
              const isActive =
                activeView === "matter" && activeMatterId === matter.id;
              return (
                <button
                  key={matter.id}
                  type="button"
                  onClick={() => onSelectMatter(matter)}
                  className={cn(
                    "group flex h-8 w-full cursor-pointer items-center gap-2 rounded-lg px-2.5 text-left text-[13px] transition-colors",
                    isActive
                      ? "bg-sidebar-accent font-medium text-sidebar-accent-foreground"
                      : "text-sidebar-foreground/85 hover:bg-sidebar-accent/55 hover:text-sidebar-accent-foreground"
                  )}
                >
                  <FolderIcon className="size-3.5 shrink-0 text-local" />
                  <span className="min-w-0 flex-1 truncate">{matter.name}</span>
                  {matter.mapStatus === "needs_remap" && (
                    <span
                      title="Changed — ready to re-map with Savant"
                      className="size-1.5 shrink-0 rounded-full bg-egress"
                    />
                  )}
                  {matter.mapStatus === "mapping" && (
                    <span
                      title="Redacting on this machine…"
                      className="size-1.5 shrink-0 animate-pulse rounded-full bg-egress"
                    />
                  )}
                  {matter.mapStatus === "awaiting_review" && (
                    <span
                      title="Waiting for your approval"
                      className="size-2 shrink-0 rounded-full border-2 border-egress bg-egress-subtle"
                    />
                  )}
                  {matter.mapStatus === "sending" && (
                    <span
                      title="Mapping with Savant…"
                      className="size-1.5 shrink-0 animate-pulse rounded-full bg-egress"
                    />
                  )}
                  {matter.mapStatus === "failed" && (
                    <span
                      title="Mapping failed — open the matter to retry"
                      className="size-1.5 shrink-0 rounded-full bg-destructive"
                    />
                  )}
                </button>
              );
            })}

            {publicAuthorities.map((auth) => {
              const isActive =
                activeView === "matter" && activeMatterId === auth.id;
              return (
                <button
                  key={auth.id}
                  type="button"
                  onClick={() => onSelectMatter(auth)}
                  className={cn(
                    "group flex h-8 w-full cursor-pointer items-center gap-2 rounded-lg px-2.5 text-left text-[13px] transition-colors",
                    isActive
                      ? "bg-sidebar-accent font-medium text-sidebar-accent-foreground"
                      : "text-sidebar-foreground/85 hover:bg-sidebar-accent/55 hover:text-sidebar-accent-foreground"
                  )}
                >
                  <BookOpenIcon className="size-3.5 shrink-0 text-sidebar-foreground/65" />
                  <span className="min-w-0 flex-1 truncate">{auth.name}</span>
                </button>
              );
            })}
          </div>
          )}

          {/* Recents (single clean chronological history, no eval-set clutter) */}
          <div className="flex flex-col gap-0.5">
            <div className="px-2.5 py-1 text-[11px] font-medium text-sidebar-foreground/60">
              {scope === "demo" ? "Examples" : "Recents"}
            </div>

            {isLoading ? (
              <div className="flex flex-col gap-1.5 px-1">
                {Array.from({ length: 7 }).map((_, i) => (
                  <Skeleton key={i} className="h-7 w-full rounded-md" />
                ))}
              </div>
            ) : error ? (
              <p className="px-2.5 py-3 text-xs text-destructive">
                {error.message}
              </p>
            ) : recentItems.length === 0 ? (
              <p className="px-2.5 py-4 text-xs text-muted-foreground">
                No matching research
              </p>
            ) : (
              recentItems.map((it) => {
                const isActive =
                  activeView === "replay" &&
                  selectedItem?.run === it.run &&
                  selectedItem?.model === it.model &&
                  selectedItem?.id === it.id;

                return (
                  <button
                    key={`${it.run}/${it.model}/${it.id}`}
                    type="button"
                    onClick={() => onSelectItem(it)}
                    aria-current={isActive ? "true" : undefined}
                    title={it.question}
                    className={cn(
                      "flex h-8 w-full cursor-pointer items-center rounded-lg px-2.5 text-left text-[13px] transition-colors",
                      isActive
                        ? "bg-sidebar-accent font-medium text-sidebar-accent-foreground"
                        : "text-sidebar-foreground/85 hover:bg-sidebar-accent/55 hover:text-sidebar-accent-foreground"
                    )}
                  >
                    <span className="min-w-0 flex-1 truncate">
                      {scope === "demo" && it.title ? it.title : chatTitle(it.question)}
                    </span>
                  </button>
                );
              })
            )}
          </div>
        </div>
      </ScrollArea>

      {/* Bottom local status + theme footer */}
      <div className="flex shrink-0 items-center justify-between gap-2 border-t border-sidebar-border px-3 py-2.5">
        <Tooltip>
          <TooltipTrigger
            render={
              <div className="flex min-w-0 items-center gap-2 text-xs text-sidebar-foreground/70" />
            }
          >
            <span
              className={cn(
                "inline-block size-2 shrink-0 rounded-full",
                localReady ? "bg-local" : "bg-muted-foreground/40"
              )}
            />
            <span className="flex items-center gap-1 truncate font-mono text-[11px]">
              <LockIcon className="size-3 shrink-0 text-local" />
              127.0.0.1 · Local
            </span>
          </TooltipTrigger>
          <TooltipContent side="top" align="start">
            <div className="flex flex-col gap-0.5 text-xs">
              <span>Local server only — full documents stay on this machine.</span>
              <span>
                Local model{model ? ` ${model}` : ""}: {localReady ? "ready" : "not ready (see Settings)"}
              </span>
            </div>
          </TooltipContent>
        </Tooltip>

        <div className="flex items-center gap-0.5">
          <Tooltip>
            <TooltipTrigger
              render={
                <Button
                  type="button"
                  variant={activeView === "settings" ? "secondary" : "ghost"}
                  size="icon-xs"
                  onClick={onOpenSettings}
                  aria-label="Settings"
                  className="text-sidebar-foreground/65 hover:bg-sidebar-accent hover:text-sidebar-accent-foreground"
                />
              }
            >
              <SettingsIcon />
            </TooltipTrigger>
            <TooltipContent side="top">
              Settings &amp; Savant spend
            </TooltipContent>
          </Tooltip>

          <Tooltip>
            <TooltipTrigger
              render={
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-xs"
                  onClick={onToggleTheme}
                  aria-label={
                    theme === "dark" ? "Switch to light mode" : "Switch to dark mode"
                  }
                  className="text-sidebar-foreground/65 hover:bg-sidebar-accent hover:text-sidebar-accent-foreground"
                />
              }
            >
              {theme === "dark" ? <SunIcon /> : <MoonIcon />}
            </TooltipTrigger>
            <TooltipContent side="top">
              {theme === "dark" ? "Light mode" : "Dark mode"}
            </TooltipContent>
          </Tooltip>
        </div>
      </div>
    </aside>
  );
}
