import * as React from "react";
import { Button } from "@/components/ui/button";
import { docShortName } from "@/lib/api";
import type { DemoQuestion } from "@/lib/types";
import { cn } from "@/lib/utils";

const GRADE_STYLE: Record<string, string> = {
  pass: "border-local-border bg-local-subtle text-local",
  partial: "border-egress/40 bg-egress/10 text-egress",
  fail: "border-destructive/40 bg-destructive/10 text-destructive",
};

interface DemoAnswerViewProps {
  question?: DemoQuestion;
  isLoading: boolean;
  onBack: () => void;
}

/**
 * Demo thread for one question: what each reader finally said (Sonnet, Savant, Gemini), with its grade and the
 * grader's note, or the answer key's answer. Nothing here is live: no memo, no requests, no source links.
 */
export function DemoAnswerView({ question, isLoading, onBack }: DemoAnswerViewProps) {
  const [pick, setPick] = React.useState<string>("sonnet");
  React.useEffect(() => setPick("sonnet"), [question?.id]);

  if (!question) {
    return (
      <p className="p-8 text-sm text-muted-foreground">
        {isLoading ? "Loading…" : "That demo question was not found."}
      </p>
    );
  }
  const keys = Object.keys(question.readers);
  const reader = question.readers[pick];
  const text = reader ? reader.answer : question.answer_key;
  const rubricLine = reader?.grade ? question.rubric[reader.grade] : undefined;

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto flex w-full max-w-[760px] flex-col gap-5 px-5 pt-7 pb-12">
          <div className="flex flex-col items-end gap-1.5">
            <div className="w-full max-w-[88%] whitespace-pre-wrap rounded-2xl bg-bubble px-4 py-3 text-[14.5px] leading-relaxed">
              {question.question}
            </div>
            <span className="px-1 text-[11px] text-muted-foreground">
              {docShortName(question.doc)}
            </span>
          </div>

          <div
            role="group"
            aria-label="Whose answer to show"
            className="inline-flex w-fit flex-wrap rounded-lg border border-border bg-card p-0.5 text-xs"
          >
            {[...keys, "key"].map((k) => {
              const r = question.readers[k];
              return (
                <button
                  key={k}
                  type="button"
                  aria-pressed={pick === k}
                  onClick={() => setPick(k)}
                  className={cn(
                    "inline-flex cursor-pointer items-center gap-1.5 rounded-md px-3 py-1 font-medium transition-colors",
                    pick === k
                      ? "bg-foreground text-background"
                      : "text-muted-foreground hover:text-foreground"
                  )}
                >
                  {r ? r.label : "Answer key"}
                  {r?.grade && (
                    <span className="text-[10px] uppercase opacity-80">{r.grade}</span>
                  )}
                </button>
              );
            })}
          </div>

          {reader && (
            <div
              className={cn(
                "flex flex-col gap-1.5 rounded-xl border px-4 py-3 text-xs",
                GRADE_STYLE[reader.grade ?? ""] ?? "border-border bg-card text-muted-foreground"
              )}
            >
              <span className="font-semibold uppercase tracking-wide">
                Grader: {reader.grade ?? "not graded"}
              </span>
              {reader.grader_note ? (
                <span className="text-[13px] leading-relaxed text-foreground">
                  {reader.grader_note}
                </span>
              ) : (
                <span className="text-[13px] leading-relaxed text-foreground">
                  No written note for this answer.
                  {rubricLine ? ` The key's rule for ${reader.grade}: ${rubricLine}` : ""}
                </span>
              )}
            </div>
          )}

          <article className="whitespace-pre-wrap text-[14.5px] leading-relaxed">
            {text || "No answer on file."}
          </article>
        </div>
      </div>
      <div className="shrink-0 px-4 pb-3 pt-1">
        <div className="mx-auto flex w-full max-w-[760px] justify-end">
          <Button type="button" variant="secondary" size="xs" onClick={onBack} className="h-7 rounded-xl px-3 text-xs">
            Demo examples
          </Button>
        </div>
      </div>
    </div>
  );
}
