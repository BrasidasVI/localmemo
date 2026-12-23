import { BookOpenIcon, FolderLockIcon, SettingsIcon } from "lucide-react";
import { LocalMemoLogo } from "@/components/LocalMemoLogo";
import { Button } from "@/components/ui/button";

interface LaunchScreenProps {
  onWorkspace: () => void;
  onDemo: () => void;
  /** Open the setup checklist (Ollama, the local model, the documents, the Savant key). */
  onSetup?: () => void;
}

/** Shown once per browser session, when demo data is available and the URL names no view. */
export function LaunchScreen({ onWorkspace, onDemo, onSetup }: LaunchScreenProps) {
  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Welcome to LocalMemo"
      className="fixed inset-0 z-50 flex items-center justify-center bg-background p-6"
    >
      <div className="flex w-full max-w-[640px] flex-col gap-8">
        <div className="flex flex-col items-center gap-3 text-center">
          <LocalMemoLogo className="size-9 text-foreground" />
          <h1 className="font-wordmark text-3xl font-medium tracking-[-0.01em]">
            LocalMemo
          </h1>
          <p className="max-w-[460px] text-sm text-muted-foreground">
            Legal research by a model that runs on this computer. Your
            question and your documents stay here.
          </p>
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <button
            type="button"
            onClick={onWorkspace}
            className="flex cursor-pointer flex-col gap-2 rounded-2xl border border-border bg-card p-5 text-left transition-colors hover:bg-accent focus-visible:outline-2 focus-visible:outline-ring"
          >
            <FolderLockIcon className="size-5 text-local" />
            <span className="text-sm font-semibold">Go to workspace</span>
            <span className="text-xs text-muted-foreground">
              Your own research and client matters, kept on this machine.
            </span>
          </button>

          <button
            type="button"
            onClick={onDemo}
            autoFocus
            className="flex cursor-pointer flex-col gap-2 rounded-2xl border border-border bg-card p-5 text-left transition-colors hover:bg-accent focus-visible:outline-2 focus-visible:outline-ring"
          >
            <BookOpenIcon className="size-5 text-citation" />
            <span className="text-sm font-semibold">View demo data</span>
            <span className="text-xs text-muted-foreground">
              Three worked examples on public law: memos, evaluation reader
              rounds and sources. Read-only, and needs no setup.
            </span>
          </button>
        </div>

        <div className="flex flex-col items-center gap-2">
          {onSetup && (
            <Button type="button" variant="outline" size="sm" onClick={onSetup}>
              <SettingsIcon data-icon="inline-start" />
              Set up live research
            </Button>
          )}
          <p className="text-center text-[11px] text-muted-foreground">
            You can open the demo again later from Settings.
          </p>
        </div>
      </div>
    </div>
  );
}

export function DemoBanner({ onExit }: { onExit: () => void }) {
  return (
    <div className="flex h-8 shrink-0 items-center justify-between gap-3 border-b border-border bg-citation-subtle px-4 text-xs text-citation">
      <span>Demo: public law, pre-run examples</span>
      <Button
        type="button"
        variant="ghost"
        size="xs"
        onClick={onExit}
        className="h-6 px-2 text-xs"
      >
        Exit demo
      </Button>
    </div>
  );
}
