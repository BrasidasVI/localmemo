import {
  BookOpenIcon,
  CpuIcon,
  DollarSignIcon,
  KeyRoundIcon,
  LockIcon,
  ShieldCheckIcon,
} from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  Field,
  FieldDescription,
  FieldGroup,
  FieldLabel,
} from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import { OcrCard } from "@/components/OcrCard";
import { SetupCard } from "@/components/SetupCard";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useDictationStatus } from "@/hooks/useDictationStatus";
import { formatNumber } from "@/lib/api";
import type { Scope } from "@/lib/hash-route";
import type { LocalSettings } from "@/lib/settings";
import type { EnvironmentInfo } from "@/lib/types";

interface SettingsViewProps {
  env?: EnvironmentInfo;
  settings: LocalSettings;
  onUpdateSettings: (patch: Partial<LocalSettings>) => void;
  scope: Scope;
  onViewDemo: () => void;
  onExitDemo: () => void;
}

const SAMPLE_SPEND_LEDGER = [
  {
    date: "Dec 14",
    matter: "Federal Acquisition Regulation",
    operation: "Initial 4M-context map (public)",
    tokens: 1_639_769,
    costUsd: 2.46,
  },
  {
    date: "Dec 14",
    matter: "Corporations Act 2001 (Cth)",
    operation: "Initial 4M-context map (public)",
    tokens: 1_980_000,
    costUsd: 2.97,
  },
  {
    date: "Dec 13",
    matter: "Client matter (redacted)",
    operation: "Client matter map, after review",
    tokens: 42_310,
    costUsd: 0.06,
  },
];

/** Value of the Select option that follows the server's recommendation. */
const RECOMMENDED = "__recommended__";

function DictationRow() {
  const d = useDictationStatus();
  const text =
    d.state === "ready"
      ? `Ready (${d.model})`
      : d.state === "loading"
        ? "Loading the speech model…"
        : d.state === "off"
          ? "Turned off (LOCALMEMO_DICTATION=off)"
          : d.state === "unavailable"
            ? `Unavailable: ${d.reason}`
            : "Checking…";
  return (
    <div className="flex flex-col gap-1 text-xs">
      <div className="flex items-center justify-between gap-3">
        <span className="font-semibold">Dictation</span>
        <span className="text-muted-foreground">{text}</span>
      </div>
      <p className="text-muted-foreground">
        Speech is transcribed on this computer. Audio is not saved.
      </p>
    </div>
  );
}

export function SettingsView({
  env,
  settings,
  onUpdateSettings,
  scope,
  onViewDemo,
  onExitDemo,
}: SettingsViewProps) {
  const inDemo = scope === "demo";
  const localModels = env?.local_models ?? [];
  const ollamaOnline = env?.ollama === "running";
  const totalSpend = SAMPLE_SPEND_LEDGER.reduce((s, r) => s + r.costUsd, 0);
  const mappingSpend = SAMPLE_SPEND_LEDGER.filter((r) =>
    r.operation.includes("map")
  ).reduce((s, r) => s + r.costUsd, 0);
  const clientSpend = totalSpend - mappingSpend;
  const budgetPct =
    settings.monthlyBudgetUsd > 0
      ? Math.min(100, (totalSpend / settings.monthlyBudgetUsd) * 100)
      : 0;

  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto flex w-full max-w-[820px] flex-col gap-6 px-5 py-8">
        <div>
          <h2 className="font-serif text-2xl font-medium tracking-tight text-foreground">
            Settings
          </h2>
          <p className="text-xs text-muted-foreground">
            Set up the local model, and see what Savant mapping has cost.
          </p>
        </div>

        {/* Demo data: the permanent way in (and out) after the launch screen is gone */}
        {(inDemo || env?.demo_available) && (
          <Card className="border-border bg-card shadow-2xs">
            <CardHeader className="pb-3">
              <CardTitle className="flex items-center gap-2 text-sm font-semibold">
                <BookOpenIcon className="size-4 text-citation" />
                Demo data
              </CardTitle>
              <CardDescription className="text-xs">
                Three worked examples on public law, read-only: memos,
                evaluation reader rounds and sources. Nothing in your workspace
                is shown or changed.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <button
                type="button"
                onClick={inDemo ? onExitDemo : onViewDemo}
                className="h-8 cursor-pointer rounded-lg border border-border bg-secondary px-3 text-xs font-medium text-secondary-foreground transition-colors hover:bg-accent"
              >
                {inDemo ? "Exit demo" : "View demo data"}
              </button>
            </CardContent>
          </Card>
        )}

        {!inDemo && env && <SetupCard env={env} picked={settings.localModel} />}

        <OcrCard demo={inDemo} />

        {/* Section 1: Local Models */}
        <Card className="border-border bg-card shadow-2xs">
          <CardHeader className="pb-3">
            <div className="flex items-center justify-between gap-2">
              <CardTitle className="flex items-center gap-2 text-sm font-semibold">
                <CpuIcon className="size-4 text-local" />
                Local reading model (Ollama)
              </CardTitle>
              <Badge
                variant="outline"
                className={
                  ollamaOnline
                    ? "border-local-border bg-local-subtle font-mono text-[10px] text-local"
                    : "font-mono text-[10px] text-muted-foreground"
                }
              >
                {ollamaOnline
                  ? `${localModels.length} model${localModels.length === 1 ? "" : "s"} installed`
                  : "Ollama not running"}
              </Badge>
            </div>
            <CardDescription className="text-xs">
              Reads the document, writes the memo and answers your follow-ups,
              all on this computer.
            </CardDescription>
          </CardHeader>

          <CardContent>
            <FieldGroup>
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <Field>
                  <FieldLabel htmlFor="settings-local-model">
                    Default local model
                  </FieldLabel>
                  <Select
                    value={settings.localModel || RECOMMENDED}
                    onValueChange={(val) => {
                      if (!val) return;
                      if (val === RECOMMENDED) {
                        onUpdateSettings({ localModel: "", localModelExplicit: false });
                        toast.success("Using the recommended model");
                        return;
                      }
                      onUpdateSettings({ localModel: val, localModelExplicit: true });
                      toast.success(`Default local model set to ${val}`);
                    }}
                    disabled={!ollamaOnline}
                  >
                    <SelectTrigger
                      id="settings-local-model"
                      className="w-full font-mono text-xs"
                    >
                      <SelectValue placeholder="Select Ollama model" />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectGroup>
                        <SelectItem value={RECOMMENDED} className="font-mono text-xs">
                          Recommended (server default: {env?.default_model ?? "…"})
                        </SelectItem>
                        {localModels.map((m) => (
                          <SelectItem
                            key={m}
                            value={m}
                            className="font-mono text-xs"
                          >
                            {m}
                          </SelectItem>
                        ))}
                      </SelectGroup>
                    </SelectContent>
                  </Select>
                  <FieldDescription>
                    {env?.recommendation.model
                      ? `Recommended for this computer: ${env.recommendation.model} (${env.recommendation.reason}).`
                      : "Qwen3.5 4B (~5–10 min on an 8 GB GPU) or 9B (~30 min on 16 GB unified memory)."}
                  </FieldDescription>
                </Field>

                <Field>
                  <FieldLabel htmlFor="settings-ctx">
                    Local context window
                  </FieldLabel>
                  <Select
                    value={String(settings.contextWindow)}
                    onValueChange={(val) => {
                      if (!val) return;
                      onUpdateSettings({ contextWindow: Number(val) });
                      toast.success("Local context window updated");
                    }}
                  >
                    <SelectTrigger
                      id="settings-ctx"
                      className="w-full font-mono text-xs"
                    >
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectGroup>
                        <SelectItem value="32768" className="font-mono text-xs">
                          32,768 tokens (low VRAM)
                        </SelectItem>
                        <SelectItem value="65536" className="font-mono text-xs">
                          65,536 tokens (recommended)
                        </SelectItem>
                        <SelectItem value="131072" className="font-mono text-xs">
                          131,072 tokens (16 GB+ memory)
                        </SelectItem>
                      </SelectGroup>
                    </SelectContent>
                  </Select>
                  <FieldDescription>
                    Each statutory unit is read in a fresh context of ~3,000
                    tokens.
                  </FieldDescription>
                </Field>
              </div>

              <Separator />

              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <div className="flex items-center gap-2 text-foreground">
                  <LockIcon className="size-3.5 text-local" />
                  <span className="font-medium">
                    Pre-send redaction verification
                  </span>
                </div>
                <Badge
                  variant="outline"
                  className="border-local-border bg-local-subtle font-mono text-[10px] text-local"
                >
                  Always enforced
                </Badge>
              </div>
              <p className="text-[11.5px] leading-relaxed text-muted-foreground">
                Private client matters are redacted locally and verified before
                any mapping request leaves <span className="font-mono">127.0.0.1</span>.
              </p>
            </FieldGroup>
          </CardContent>
        </Card>

        {/* Section 2: Savant API Spending */}
        <Card className="border-border bg-card shadow-2xs">
          <CardHeader className="pb-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <CardTitle className="flex items-center gap-2 text-sm font-semibold">
                <DollarSignIcon className="size-4 text-egress" />
                Savant API spending (SubQ)
              </CardTitle>
              <div className="flex items-center gap-1.5">
                <Badge
                  variant="outline"
                  className={
                    env?.savant
                      ? "border-local-border bg-local-subtle font-mono text-[10px] text-local"
                      : "font-mono text-[10px] text-muted-foreground"
                  }
                >
                  <KeyRoundIcon className="mr-1 size-3" />
                  {env?.savant ? "Savant key saved" : "No Savant key"}
                </Badge>
                <Badge variant="secondary" className="font-mono text-[10px]">
                  Preview data
                </Badge>
              </div>
            </div>
            <CardDescription className="text-xs">
              Savant maps each document once. Research and follow-ups run on
              this computer and cost nothing.
            </CardDescription>
          </CardHeader>

          <CardContent className="flex flex-col gap-4">
            {/* Spend KPIs */}
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <div className="rounded-lg border border-border bg-background/60 p-3">
                <span className="text-[11px] text-muted-foreground">
                  Month-to-date
                </span>
                <div className="mt-1 font-mono text-xl font-semibold tabular-nums text-foreground">
                  ${totalSpend.toFixed(2)}
                </div>
                <span className="font-mono text-[10.5px] text-muted-foreground">
                  of ${settings.monthlyBudgetUsd.toFixed(2)} budget
                </span>
              </div>

              <div className="rounded-lg border border-border bg-background/60 p-3">
                <span className="text-[11px] text-muted-foreground">
                  One-time mapping
                </span>
                <div className="mt-1 font-mono text-xl font-semibold tabular-nums text-foreground">
                  ${mappingSpend.toFixed(2)}
                </div>
                <span className="text-[10.5px] text-muted-foreground">
                  2 corpora mapped once
                </span>
              </div>

              <div className="rounded-lg border border-border bg-background/60 p-3">
                <span className="text-[11px] text-muted-foreground">
                  Client matter maps
                </span>
                <div className="mt-1 font-mono text-xl font-semibold tabular-nums text-foreground">
                  ${clientSpend.toFixed(2)}
                </div>
                <span className="text-[10.5px] text-muted-foreground">
                  Research itself: $0, local
                </span>
              </div>
            </div>

            {/* Budget bar + cap editor */}
            <div className="flex flex-col gap-2 rounded-lg border border-border bg-background/40 p-3">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <span className="font-medium text-foreground">
                  Monthly spend alert cap (USD)
                </span>
                <div className="flex items-center gap-2">
                  <Input
                    type="number"
                    min={5}
                    max={5000}
                    step={5}
                    value={settings.monthlyBudgetUsd}
                    onChange={(e) =>
                      onUpdateSettings({
                        monthlyBudgetUsd: Math.max(
                          1,
                          Number(e.target.value) || 0
                        ),
                      })
                    }
                    aria-label="Monthly budget cap in USD"
                    className="h-7 w-24 font-mono text-xs"
                  />
                </div>
              </div>
              <div className="flex h-2 w-full overflow-hidden rounded-full bg-muted">
                <div
                  className="h-full bg-egress transition-all"
                  style={{ width: `${Math.max(2, budgetPct)}%` }}
                />
              </div>
              <div className="flex justify-between font-mono text-[10.5px] tabular-nums text-muted-foreground">
                <span>{budgetPct.toFixed(1)}% used</span>
                <span>
                  Remaining: $
                  {Math.max(0, settings.monthlyBudgetUsd - totalSpend).toFixed(
                    2
                  )}
                </span>
              </div>
            </div>

            {/* Recent Savant API Ledger */}
            <div className="overflow-hidden rounded-lg border border-border">
              <Table>
                <TableHeader>
                  <TableRow className="bg-muted/35 hover:bg-muted/35">
                    <TableHead className="h-8 pl-3 text-[11px]">Date</TableHead>
                    <TableHead className="h-8 text-[11px]">Matter</TableHead>
                    <TableHead className="h-8 text-[11px]">Operation</TableHead>
                    <TableHead className="h-8 text-right text-[11px]">
                      Tokens
                    </TableHead>
                    <TableHead className="h-8 pr-3 text-right text-[11px]">
                      Cost
                    </TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {SAMPLE_SPEND_LEDGER.map((row, idx) => (
                    <TableRow key={idx}>
                      <TableCell className="py-2 pl-3 font-mono text-[11px] text-muted-foreground">
                        {row.date}
                      </TableCell>
                      <TableCell className="py-2 text-xs font-medium text-foreground">
                        {row.matter}
                      </TableCell>
                      <TableCell className="py-2 text-xs text-muted-foreground">
                        {row.operation}
                      </TableCell>
                      <TableCell className="py-2 text-right font-mono text-[11px] tabular-nums text-muted-foreground">
                        {formatNumber(row.tokens)}
                      </TableCell>
                      <TableCell className="py-2 pr-3 text-right font-mono text-xs tabular-nums text-foreground">
                        ${row.costUsd.toFixed(2)}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>

            {inDemo ? (
              <p className="text-xs text-muted-foreground">
                Dictation is off in the demo. See the README to set it up for
                your workspace.
              </p>
            ) : (
              <DictationRow />
            )}

            <p className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
              <ShieldCheckIcon className="size-3.5 shrink-0 text-local" />
              Live billing telemetry &amp; per-call token accounting are tracked
              in <span className="font-mono">app/web/BACKEND_TODO.md</span>.
            </p>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
