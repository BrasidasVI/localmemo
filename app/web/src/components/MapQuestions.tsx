import * as React from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Questionnaire,
  QuestionnaireActions,
  QuestionnaireChoice,
  QuestionnaireChoices,
  QuestionnaireDescription,
  QuestionnaireError,
  QuestionnaireInput,
  QuestionnaireItem,
  QuestionnaireNext,
  QuestionnairePrevious,
  QuestionnaireProgress,
  QuestionnaireSkip,
  QuestionnaireSubmit,
  QuestionnaireTitle,
} from "@/components/ui/questionnaire";
import type { MapQuestion } from "@/lib/matters";

/** Questions Savant's map raised: facts the law depends on that the documents do not settle. One at a time. */
export function MapQuestions({
  questions,
  paused,
  disabled,
  onSubmit,
}: {
  questions: MapQuestion[];
  /** Savant stopped to ask before it wrote the map. */
  paused: boolean;
  disabled: boolean;
  onSubmit: (answers: Record<string, string>, skipped: string[]) => Promise<void>;
}) {
  const [saving, setSaving] = React.useState(false);
  const items = React.useMemo(
    () => questions.map((q) => ({ name: q.id, choices: q.options.map((value) => ({ value })) })),
    [questions]
  );

  const send = async (answers: Record<string, string>) => {
    if (saving || disabled) return;
    setSaving(true);
    try {
      await onSubmit(
        answers,
        questions.filter((q) => !answers[q.id]).map((q) => q.id)
      );
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not save your answers.");
    } finally {
      setSaving(false);
    }
  };

  const submit = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const data = new FormData(e.currentTarget);
    const answers: Record<string, string> = {};
    for (const q of questions) {
      const text = data.getAll(q.id).map(String).map((s) => s.trim()).filter(Boolean).join("\n");
      if (text) answers[q.id] = text;
    }
    void send(answers);
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle>
          Savant has {questions.length} question{questions.length === 1 ? "" : "s"}
        </CardTitle>
        <CardDescription>
          The law may depend on these facts, and your documents don&apos;t settle them.{" "}
          {paused
            ? "Savant has read the matter and stopped here, before writing the map. "
            : "The map is ready to use without them. "}
          The questions and your answers are added to this matter&apos;s answers file and redacted on this computer.
          After you review them, Savant goes on from where it stopped{paused ? "" : " and updates the map"}.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <Questionnaire items={items} onSubmit={submit}>
          <QuestionnaireProgress />
          {questions.map((q) => (
            <QuestionnaireItem key={q.id} name={q.id}>
              <QuestionnaireTitle>{q.question}</QuestionnaireTitle>
              {q.why && <QuestionnaireDescription>{q.why}</QuestionnaireDescription>}
              <QuestionnaireChoices>
                {q.options.map((o) => (
                  <QuestionnaireChoice key={o} value={o}>
                    {o}
                  </QuestionnaireChoice>
                ))}
                <QuestionnaireInput
                  aria-label={q.options.length > 0 ? "Another answer" : "Your answer"}
                  placeholder={q.options.length > 0 ? "Or answer in your own words…" : "Answer in your own words…"}
                  maxLength={6000}
                />
              </QuestionnaireChoices>
              <QuestionnaireError>Answer this question or skip it.</QuestionnaireError>
            </QuestionnaireItem>
          ))}
          <QuestionnaireActions>
            <QuestionnairePrevious />
            <QuestionnaireSkip />
            <QuestionnaireNext />
            <QuestionnaireSubmit disabled={saving || disabled}>Add answers</QuestionnaireSubmit>
          </QuestionnaireActions>
        </Questionnaire>
      </CardContent>
      <CardFooter>
        <Button type="button" variant="ghost" size="sm" disabled={saving || disabled} onClick={() => void send({})}>
          {paused ? "Skip all and let Savant continue" : "Skip all and keep the current map"}
        </Button>
      </CardFooter>
    </Card>
  );
}
