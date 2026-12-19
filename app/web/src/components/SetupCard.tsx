import * as React from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2Icon,
  CircleDashedIcon,
  CircleIcon,
  DownloadIcon,
  KeyRoundIcon,
  Loader2Icon,
  WrenchIcon,
  XCircleIcon,
} from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { removeSavantKey, saveSavantKey, startPull } from "@/lib/api";
import { activeModel, hasModel, liveReady, setupRows } from "@/lib/setupRows";
import type { RowState } from "@/lib/setupRows";
import type { EnvironmentInfo, JobEvent } from "@/lib/types";
import { cn } from "@/lib/utils";

/** The models the server will download (app/server.py PULL_MODELS). */
const PULLABLE = ["qwen3.5:4b", "qwen3.5:9b"];

function StateIcon({ state }: { state: RowState }) {
  if (state === "ok") return <CheckCircle2Icon className="size-4 shrink-0 text-local" />;
  if (state === "working") return <Loader2Icon className="size-4 shrink-0 animate-spin text-citation" />;
  if (state === "optional") return <CircleDashedIcon className="size-4 shrink-0 text-muted-foreground" />;
  return <XCircleIcon className="size-4 shrink-0 text-destructive" />;
}

interface PullState {
  model: string;
  status: string;
  pct: number | null;
  error?: string;
}

/** Download a model through Ollama, following the job (and picking it up again after a reload). */
function usePull(activeJob: string | null) {
  const queryClient = useQueryClient();
  const [pull, setPull] = React.useState<PullState | null>(null);
  const esRef = React.useRef<EventSource | null>(null);

  const follow = React.useCallback(
    (job: string, model: string) => {
      esRef.current?.close();
      setPull({ model, status: "Starting", pct: null });
      const es = new EventSource(`/api/jobs/${encodeURIComponent(job)}/events`);
      esRef.current = es;
      es.onmessage = (evt) => {
        const data = JSON.parse(evt.data) as JobEvent;
        if (data.kind === "progress") {
          const pct =
            data.total && data.completed != null
              ? Math.round((data.completed / data.total) * 100)
              : null;
          setPull((p) => ({ model: p?.model ?? model, status: data.status || "Downloading", pct }));
        } else if (data.kind === "done") {
          es.close();
          esRef.current = null;
          setPull(null);
          toast.success(`${model || "The model"} is installed`);
          void queryClient.invalidateQueries({ queryKey: ["env"] });
        } else if (data.kind === "error") {
          es.close();
          esRef.current = null;
          setPull((p) => ({ model: p?.model ?? model, status: "Failed", pct: null, error: data.text }));
          void queryClient.invalidateQueries({ queryKey: ["env"] });
        }
      };
      es.onerror = () => {
        if (es.readyState === EventSource.CLOSED) esRef.current = null;
      };
    },
    [queryClient]
  );

  React.useEffect(() => {
    if (activeJob && !esRef.current) follow(activeJob, "");
  }, [activeJob, follow]);

  React.useEffect(() => () => esRef.current?.close(), []);

  const start = React.useCallback(
    async (model: string) => {
      try {
        const { job } = await startPull(model);
        follow(job, model);
      } catch (err) {
        toast.error(err instanceof Error ? err.message : "Could not start the download");
      }
    },
    [follow]
  );

  return { pull, start };
}

function SavantKeyEditor({ saved }: { saved: boolean }) {
  const queryClient = useQueryClient();
  const [editing, setEditing] = React.useState(false);
  const [value, setValue] = React.useState("");
  const [busy, setBusy] = React.useState(false);

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!value.trim()) return;
    setBusy(true);
    try {
      await saveSavantKey(value.trim());
      setValue("");
      setEditing(false);
      toast.success("Savant API key saved in .env on this computer");
      await queryClient.invalidateQueries({ queryKey: ["env"] });
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not save the key");
    } finally {
      setBusy(false);
    }
  };

  const remove = async () => {
    setBusy(true);
    try {
      await removeSavantKey();
      toast.success("Savant API key removed");
      await queryClient.invalidateQueries({ queryKey: ["env"] });
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not remove the key");
    } finally {
      setBusy(false);
    }
  };

  if (!editing) {
    return (
      <div className="flex gap-1.5">
        <Button type="button" variant="outline" size="xs" onClick={() => setEditing(true)} disabled={busy}>
          <KeyRoundIcon data-icon="inline-start" />
          {saved ? "Replace key" : "Add key"}
        </Button>
        {saved && (
          <Button type="button" variant="ghost" size="xs" onClick={remove} disabled={busy}>
            Remove
          </Button>
        )}
      </div>
    );
  }
  return (
    <form onSubmit={save} className="flex w-full items-center gap-1.5 sm:w-auto">
      <Input
        type="password"
        autoComplete="off"
        autoFocus
        value={value}
        onChange={(e) => setValue(e.target.value)}
        placeholder="SubQ API key"
        aria-label="SubQ Savant API key"
        className="h-7 w-full font-mono text-xs sm:w-56"
      />
      <Button type="submit" size="xs" disabled={busy || !value.trim()}>
        Save
      </Button>
      <Button
        type="button"
        variant="ghost"
        size="xs"
        onClick={() => {
          setEditing(false);
          setValue("");
        }}
      >
        Cancel
      </Button>
    </form>
  );
}

/** The setup checklist: Ollama, the local model, the documents and the optional Savant key. */
export function SetupCard({ env, picked }: { env: EnvironmentInfo; picked: string }) {
  const rows = setupRows(env, picked);
  const ready = liveReady(env, picked);
  const model = activeModel(env, picked);
  const { pull, start } = usePull(env.active_pull_job);
  const running = env.ollama === "running";
  const other = PULLABLE.find((m) => m !== model && !hasModel(env.local_models, m));

  return (
    <Card className="border-border bg-card shadow-2xs">
      <CardHeader className="pb-3">
        <div className="flex items-center justify-between gap-2">
          <CardTitle className="flex items-center gap-2 text-sm font-semibold">
            <WrenchIcon className="size-4 text-local" />
            Setup
          </CardTitle>
          <Badge
            variant="outline"
            className={cn(
              "font-mono text-[10px]",
              ready ? "border-local-border bg-local-subtle text-local" : "text-muted-foreground"
            )}
          >
            {ready ? "Ready for live research" : "Needs setup"}
          </Badge>
        </div>
        <CardDescription className="text-xs">
          Live research runs on this computer. You can also run{" "}
          <span className="font-mono">python3 install.py</span> in a terminal to check and fix these.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <ul className="flex flex-col divide-y divide-border">
          {rows.map((row) => {
            const pulling = row.id === "model" && (pull || row.state === "working");
            return (
              <li key={row.id} className="flex flex-col gap-2 py-2.5 first:pt-0 last:pb-0">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="flex min-w-0 flex-1 items-start gap-2">
                    {pulling && !pull?.error ? (
                      <StateIcon state="working" />
                    ) : pull?.error && row.id === "model" ? (
                      <StateIcon state="missing" />
                    ) : (
                      <StateIcon state={row.state} />
                    )}
                    <div className="min-w-0">
                      <div className="text-xs font-medium text-foreground">{row.title}</div>
                      <p className="text-[11.5px] leading-relaxed text-muted-foreground">{row.detail}</p>
                    </div>
                  </div>
                  {row.id === "model" && row.state === "missing" && !pull && running && PULLABLE.includes(model) && (
                    <Button type="button" size="xs" onClick={() => void start(model)}>
                      <DownloadIcon data-icon="inline-start" />
                      Download {model}
                      {env.model_sizes_gb[model] ? ` (${env.model_sizes_gb[model]} GB)` : ""}
                    </Button>
                  )}
                  {row.id === "savant" && <SavantKeyEditor saved={env.savant} />}
                </div>
                {row.id === "model" && pull && (
                  <div className="ml-6 flex flex-col gap-1">
                    {pull.error ? (
                      <p className="text-[11.5px] text-destructive">{pull.error}</p>
                    ) : (
                      <>
                        <div className="flex h-1.5 w-full overflow-hidden rounded-full bg-muted">
                          <div
                            className="h-full bg-local transition-all"
                            style={{ width: `${pull.pct ?? 2}%` }}
                          />
                        </div>
                        <span className="font-mono text-[10.5px] text-muted-foreground">
                          {pull.status}
                          {pull.pct != null ? ` · ${pull.pct}%` : ""}
                        </span>
                      </>
                    )}
                  </div>
                )}
                {row.id === "model" && row.state === "ok" && other && running && !pull && (
                  <button
                    type="button"
                    onClick={() => void start(other)}
                    className="ml-6 flex w-fit cursor-pointer items-center gap-1 text-[11px] text-muted-foreground hover:text-foreground hover:underline"
                  >
                    <CircleIcon className="size-2.5" />
                    Also download {other}
                    {env.model_sizes_gb[other] ? ` (${env.model_sizes_gb[other]} GB)` : ""}
                  </button>
                )}
              </li>
            );
          })}
        </ul>
      </CardContent>
    </Card>
  );
}
