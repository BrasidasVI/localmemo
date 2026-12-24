import * as React from "react";
import { CheckCircle2Icon, ClipboardListIcon, Loader2Icon } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import type { Matter } from "@/lib/matters";

/** The opening questions. Every one is answered or deliberately skipped before the matter can be mapped. */
export function IntakeForm({
  matter,
  disabled,
  onSave,
}: {
  matter: Matter;
  disabled: boolean;
  onSave: (answers: Record<string, string>, skipped: string[]) => Promise<void>;
}) {
  const intake = matter.intake;
  const [answers, setAnswers] = React.useState<Record<string, string>>(intake?.answers ?? {});
  const [skipped, setSkipped] = React.useState<string[]>(intake?.skipped ?? []);
  const [saving, setSaving] = React.useState(false);
  const savedOpen = intake?.open.length ?? 0;
  const [expanded, setExpanded] = React.useState(savedOpen > 0 && !matter.hasMap);

  if (!intake) return null;

  const answered = (id: string) => Boolean(answers[id]?.trim());
  const left = intake.questions.filter((q) => !answered(q.id) && !skipped.includes(q.id)).length;
  const dirty = intake.questions.some(
    (q) =>
      (answers[q.id] ?? "").trim() !== (intake.answers[q.id] ?? "").trim() ||
      (skipped.includes(q.id) && !answered(q.id)) !== intake.skipped.includes(q.id)
  );

  const save = async () => {
    setSaving(true);
    try {
      await onSave(
        answers,
        skipped.filter((id) => !answered(id))
      );
      toast.success(
        left === 0 ? "Answers saved on this computer." : `Saved. ${left} question${left === 1 ? "" : "s"} left.`
      );
      if (left === 0) setExpanded(false);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not save your answers.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <section id="matter-questions" className="flex flex-col gap-3 rounded-xl border border-border bg-card p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <ClipboardListIcon className="size-4 text-local" />
          <h3 className="text-sm font-medium text-foreground">About this matter</h3>
          {savedOpen === 0 ? (
            <span className="flex items-center gap-1 text-xs text-local">
              <CheckCircle2Icon className="size-3" /> Complete
            </span>
          ) : (
            <span className="text-xs text-egress">
              {savedOpen} of {intake.questions.length} left
            </span>
          )}
        </div>
        <Button
          type="button"
          variant="outline"
          size="xs"
          aria-expanded={expanded}
          onClick={() => setExpanded((v) => !v)}
        >
          {expanded ? "Hide questions" : savedOpen === 0 ? "Change answers" : "Answer questions"}
        </Button>
      </div>

      {expanded && (
        <>
          <p className="text-xs leading-relaxed text-muted-foreground">
            Answer in your own words, or skip a question you can&apos;t or don&apos;t want to answer. Your answers
            become a document in this matter. It is redacted on this computer, and you review it before anything is
            sent. Place names are usually hidden, so if a state or country decides which law applies, choose to keep
            that name as written when you review.
          </p>
          {matter.hasMap && (
            <p className="text-xs text-egress">
              Changing an answer means this matter must be mapped again before you can ask new questions.
            </p>
          )}
          <ol className="flex flex-col gap-4">
            {intake.questions.map((q, i) => {
              const skip = skipped.includes(q.id) && !answered(q.id);
              return (
                <li key={q.id} className="flex flex-col gap-1.5">
                  <label htmlFor={`intake-${q.id}`} className="text-sm font-medium text-foreground">
                    {i + 1}. {q.question}
                  </label>
                  <p id={`intake-${q.id}-hint`} className="text-xs text-muted-foreground">
                    {q.hint}
                  </p>
                  <Textarea
                    id={`intake-${q.id}`}
                    aria-describedby={`intake-${q.id}-hint`}
                    value={answers[q.id] ?? ""}
                    maxLength={6000}
                    disabled={disabled || saving || skip}
                    onChange={(e) => {
                      const text = e.target.value;
                      setAnswers((a) => ({ ...a, [q.id]: text }));
                    }}
                  />
                  {!answered(q.id) && (
                    <label className="flex w-fit cursor-pointer items-center gap-2 text-xs text-muted-foreground">
                      <input
                        type="checkbox"
                        checked={skip}
                        disabled={disabled || saving}
                        onChange={(e) => {
                          const on = e.target.checked;
                          setSkipped((s) => (on ? [...s.filter((x) => x !== q.id), q.id] : s.filter((x) => x !== q.id)));
                        }}
                      />
                      Skip this question
                    </label>
                  )}
                </li>
              );
            })}
          </ol>
          <div className="flex flex-wrap items-center gap-3">
            <Button type="button" size="sm" onClick={() => void save()} disabled={disabled || saving || !dirty}>
              {saving && <Loader2Icon data-icon="inline-start" className="animate-spin" />}
              Save answers
            </Button>
            <span className="text-xs text-muted-foreground">
              {left === 0
                ? dirty
                  ? "All questions are answered or skipped. Save to continue."
                  : "Saved."
                : `${left} still to answer or skip.`}
            </span>
          </div>
        </>
      )}
    </section>
  );
}
