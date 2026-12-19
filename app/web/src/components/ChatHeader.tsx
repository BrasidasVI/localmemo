import {
  BookOpenIcon,
  FolderIcon,
  LinkIcon,
  PanelLeftOpenIcon,
  PanelRightCloseIcon,
  PanelRightOpenIcon,
  ShieldCheckIcon,
} from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { isMatterDoc, itemDocName } from "@/lib/api";
import type { Matter } from "@/lib/matters";
import type { ItemDetail } from "@/lib/types";

interface ChatHeaderProps {
  activeView: "ask" | "replay" | "matter" | "settings" | "demo";
  item?: ItemDetail;
  activeMatter?: Matter | null;
  sidebarOpen: boolean;
  onOpenSidebar: () => void;
  inspectorOpen: boolean;
  onToggleInspector: () => void;
  memoPct: string | null;
  /** Characters that left this computer for this item (0 for your own chats). */
  sentTotal: number;
  onOpenEgress: () => void;
}

export function ChatHeader({
  activeView,
  item,
  activeMatter,
  sidebarOpen,
  onOpenSidebar,
  inspectorOpen,
  onToggleInspector,
  memoPct,
  sentTotal,
  onOpenEgress,
}: ChatHeaderProps) {
  const handleCopyLink = async () => {
    try {
      await navigator.clipboard.writeText(window.location.href);
      toast.success("Link copied");
    } catch {
      toast.error("Could not copy link");
    }
  };

  return (
    <header className="flex h-12 shrink-0 items-center justify-between gap-3 border-b border-border px-3">
      {/* Left: sidebar toggle + clean Matter / Authority title (no Sonnet/Savant slider) */}
      <div className="flex min-w-0 items-center gap-2">
        {!sidebarOpen && (
          <Tooltip>
            <TooltipTrigger
              render={
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-sm"
                  onClick={onOpenSidebar}
                  aria-label="Show sidebar"
                  className="text-muted-foreground hover:text-foreground"
                />
              }
            >
              <PanelLeftOpenIcon />
            </TooltipTrigger>
            <TooltipContent side="bottom">Show sidebar</TooltipContent>
          </Tooltip>
        )}

        {activeView === "ask" ? (
          <span className="px-1 text-sm font-medium text-foreground">
            New research
          </span>
        ) : activeView === "demo" ? (
          <span className="px-1 text-sm font-medium text-foreground">
            Demo examples
          </span>
        ) : activeView === "settings" ? (
          <span className="px-1 text-sm font-medium text-foreground">
            Settings
          </span>
        ) : activeView === "matter" && activeMatter ? (
          <div className="flex min-w-0 items-center gap-2 px-1">
            {activeMatter.kind === "client_matter" ? (
              <FolderIcon className="size-4 shrink-0 text-local" />
            ) : (
              <BookOpenIcon className="size-4 shrink-0 text-muted-foreground" />
            )}
            <span className="truncate text-sm font-medium text-foreground">
              {activeMatter.name}
            </span>
            {activeMatter.matterNumber && (
              <span className="hidden font-mono text-xs text-muted-foreground sm:inline">
                #{activeMatter.matterNumber}
              </span>
            )}
          </div>
        ) : item ? (
          <div className="flex min-w-0 items-center gap-2 px-1">
            {isMatterDoc(item.doc) ? (
              <FolderIcon className="size-3.5 shrink-0 text-local" />
            ) : (
              <BookOpenIcon className="size-3.5 shrink-0 text-muted-foreground" />
            )}
            <span className="truncate text-sm font-medium text-foreground">
              {itemDocName(item)}
            </span>
          </div>
        ) : (
          <span className="px-1 text-sm font-medium text-muted-foreground">
            Research
          </span>
        )}
      </div>

      {/* Right: Privacy quick pill + copy link + inspector toggle */}
      <div className="flex items-center gap-1.5">
        {activeView === "replay" && item && (
          <>
            <Tooltip>
              <TooltipTrigger
                render={
                  <button
                    type="button"
                    onClick={onOpenEgress}
                    className="hidden cursor-pointer items-center gap-1.5 rounded-full border border-local-border bg-local-subtle px-2.5 py-1 text-[11px] font-medium text-local transition-colors hover:brightness-95 md:inline-flex"
                  />
                }
              >
                <ShieldCheckIcon className="size-3.5" />
                <span className="font-mono tabular-nums">
                  {sentTotal === 0
                    ? "0 characters sent"
                    : memoPct
                      ? `Memo sent to readers (${memoPct}% of the document)`
                      : "Memo sent to readers"}
                </span>
              </TooltipTrigger>
              <TooltipContent side="bottom">
                {sentTotal === 0
                  ? "Nothing left this computer. Inspect what stayed local"
                  : "Inspect what stayed local vs. what was sent"}
              </TooltipContent>
            </Tooltip>

            <Tooltip>
              <TooltipTrigger
                render={
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-sm"
                    onClick={handleCopyLink}
                    aria-label="Copy link"
                    className="text-muted-foreground hover:text-foreground"
                  />
                }
              >
                <LinkIcon />
              </TooltipTrigger>
              <TooltipContent side="bottom">Copy link</TooltipContent>
            </Tooltip>

            <Tooltip>
              <TooltipTrigger
                render={
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-sm"
                    onClick={onToggleInspector}
                    aria-label={
                      inspectorOpen ? "Hide inspector" : "Show inspector"
                    }
                    className="text-muted-foreground hover:text-foreground"
                  />
                }
              >
                {inspectorOpen ? (
                  <PanelRightCloseIcon />
                ) : (
                  <PanelRightOpenIcon />
                )}
              </TooltipTrigger>
              <TooltipContent side="bottom">
                {inspectorOpen ? "Hide inspector" : "Show inspector"}
              </TooltipContent>
            </Tooltip>
          </>
        )}
      </div>
    </header>
  );
}
