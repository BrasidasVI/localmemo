import * as React from "react";
import {
  ArchiveIcon,
  ArchiveRestoreIcon,
  DownloadIcon,
  FolderIcon,
  MessageSquarePlusIcon,
  MoreHorizontalIcon,
  PencilIcon,
  PinIcon,
  PinOffIcon,
  ScaleIcon,
  Trash2Icon,
} from "lucide-react";
import {
  ContextMenu,
  ContextMenuContent,
  ContextMenuGroup,
  ContextMenuItem,
  ContextMenuSeparator,
  ContextMenuTrigger,
} from "@/components/ui/context-menu";
import { exportAnswersUrl, type Matter } from "@/lib/matters";
import { cn } from "@/lib/utils";

/** What can be done to a matter from the sidebar. */
export interface MatterActions {
  onResearch: (matter: Matter) => void;
  onRename: (matter: Matter) => void;
  onPin: (matter: Matter, pinned: boolean) => void;
  onArchive: (matter: Matter, archived: boolean) => void;
  onOverrides: (matter: Matter) => void;
  onDelete: (matter: Matter) => void;
}

function StatusDot({ matter }: { matter: Matter }) {
  const s = matter.mapStatus;
  const asks = matter.questions?.length ?? 0;
  const [title, look] =
    s === "needs_remap" && matter.paused && asks > 0
      ? ["Savant is waiting for your answers", "size-2 border-2 border-egress bg-egress-subtle"]
      : s === "needs_remap"
      ? ["Changed — ready to re-map with Savant", "size-1.5 bg-egress"]
      : s === "mapping"
        ? ["Redacting on this machine…", "size-1.5 animate-pulse bg-egress"]
        : s === "awaiting_review"
          ? ["Waiting for your approval", "size-2 border-2 border-egress bg-egress-subtle"]
          : s === "sending"
            ? ["Mapping with Savant…", "size-1.5 animate-pulse bg-egress"]
            : s === "failed"
              ? ["Mapping failed — open the matter to retry", "size-1.5 bg-destructive"]
              : asks > 0
                ? [`Savant has ${asks} question${asks === 1 ? "" : "s"} for you`, "size-1.5 bg-local"]
                : ["", ""];
  return title ? <span title={title} className={cn("shrink-0 rounded-full", look)} /> : null;
}

/** A client matter in the sidebar. Right-click, the menu key or the "…" button opens its menu. */
export function MatterRow({
  matter,
  active,
  onSelect,
  actions,
}: {
  matter: Matter;
  active: boolean;
  onSelect: (matter: Matter) => void;
  actions: MatterActions;
}) {
  const busy = matter.mapStatus === "mapping" || matter.mapStatus === "sending";
  const openMenu = (e: React.MouseEvent<HTMLButtonElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    e.currentTarget.dispatchEvent(
      new MouseEvent("contextmenu", { bubbles: true, cancelable: true, clientX: box.left, clientY: box.bottom })
    );
  };
  return (
    <ContextMenu>
      <ContextMenuTrigger
        className={cn(
          "group flex h-8 w-full items-center rounded-lg pr-1 text-[13px] transition-colors",
          active
            ? "bg-sidebar-accent font-medium text-sidebar-accent-foreground"
            : "text-sidebar-foreground/85 hover:bg-sidebar-accent/55 hover:text-sidebar-accent-foreground"
        )}
      >
        <button
          type="button"
          onClick={() => onSelect(matter)}
          className="flex h-full min-w-0 flex-1 cursor-pointer items-center gap-2 rounded-lg pl-2.5 text-left"
        >
          <FolderIcon className="size-3.5 shrink-0 text-local" />
          <span className="min-w-0 flex-1 truncate">{matter.name}</span>
          {matter.pinned && <PinIcon aria-label="Pinned" className="size-3 shrink-0 text-sidebar-foreground/55" />}
          <StatusDot matter={matter} />
        </button>
        <button
          type="button"
          onClick={openMenu}
          aria-label={`Options for ${matter.name}`}
          aria-haspopup="menu"
          className="ml-0.5 cursor-pointer rounded p-1 text-sidebar-foreground/65 opacity-0 group-hover:opacity-100 hover:text-sidebar-accent-foreground focus-visible:opacity-100"
        >
          <MoreHorizontalIcon className="size-3.5" />
        </button>
      </ContextMenuTrigger>
      <ContextMenuContent className="w-52">
        <ContextMenuGroup>
          <ContextMenuItem disabled={!matter.askable} onClick={() => actions.onResearch(matter)}>
            <MessageSquarePlusIcon />
            New research
          </ContextMenuItem>
          <ContextMenuItem disabled={!matter.hasMap} onClick={() => actions.onOverrides(matter)}>
            <ScaleIcon />
            Review overrides
          </ContextMenuItem>
          <ContextMenuItem
            disabled={!matter.intake?.canExport}
            onClick={() => window.location.assign(exportAnswersUrl(matter.id))}
          >
            <DownloadIcon />
            Export answers
          </ContextMenuItem>
        </ContextMenuGroup>
        <ContextMenuSeparator />
        <ContextMenuGroup>
          <ContextMenuItem disabled={busy} onClick={() => actions.onRename(matter)}>
            <PencilIcon />
            Rename…
          </ContextMenuItem>
          {!matter.archived && (
            <ContextMenuItem disabled={busy} onClick={() => actions.onPin(matter, !matter.pinned)}>
              {matter.pinned ? <PinOffIcon /> : <PinIcon />}
              {matter.pinned ? "Unpin" : "Pin to top"}
            </ContextMenuItem>
          )}
          <ContextMenuItem disabled={busy} onClick={() => actions.onArchive(matter, !matter.archived)}>
            {matter.archived ? <ArchiveRestoreIcon /> : <ArchiveIcon />}
            {matter.archived ? "Restore" : "Archive"}
          </ContextMenuItem>
        </ContextMenuGroup>
        <ContextMenuSeparator />
        <ContextMenuGroup>
          <ContextMenuItem variant="destructive" disabled={busy} onClick={() => actions.onDelete(matter)}>
            <Trash2Icon />
            Delete…
          </ContextMenuItem>
        </ContextMenuGroup>
      </ContextMenuContent>
    </ContextMenu>
  );
}
