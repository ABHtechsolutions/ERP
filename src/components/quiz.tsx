"use client";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState, useTransition } from "react";
import { submitQuiz } from "@/features/actions";
import { toast } from "./client";
import { button } from "./ui";

type Question = { id: string; prompt: string; options: string[] };

export function QuizForm({ attemptId, endsAt, questions }: { attemptId: string; endsAt: number; questions: Question[] }) {
  const router = useRouter();
  const answers = useRef<Record<string, number>>({});
  const sent = useRef(false);
  const [left, setLeft] = useState<number | null>(null);
  const [failure, setFailure] = useState("");
  const [pending, start] = useTransition();

  const send = useCallback(() => {
    if (sent.current) return;
    sent.current = true;
    start(async () => {
      try {
        const result = await submitQuiz(attemptId, answers.current);
        if (!result.ok) { sent.current = false; return setFailure(result.message); }
        toast(result.message);
        router.refresh();
      } catch {
        sent.current = false;
        setFailure("Could not submit. Check your connection and try again.");
      }
    });
  }, [attemptId, router]);

  // The server enforces the time limit too; this just shows it and submits when it runs out.
  useEffect(() => {
    const tick = () => {
      const seconds = Math.max(0, Math.round((endsAt - Date.now()) / 1000));
      setLeft(seconds);
      if (seconds === 0) { clearInterval(timer); send(); }
    };
    const timer = setInterval(tick, 1000);
    const first = setTimeout(tick, 0);
    return () => { clearInterval(timer); clearTimeout(first); };
  }, [endsAt, send]);

  return (
    <form method="post" onSubmit={(e) => { e.preventDefault(); send(); }} className="flex max-w-xl flex-col gap-6">
      <p role="timer" className={`text-lg font-semibold ${left !== null && left < 60 ? "text-red" : ""}`}>
        Time left: {left === null ? "…" : `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`}
      </p>
      {questions.map((q, i) => (
        <fieldset key={q.id} className="border-t border-line pt-4">
          <legend className="float-left mb-2 w-full font-semibold">{i + 1}. {q.prompt}</legend>
          {q.options.map((option, value) => (
            <label key={option} className="flex min-h-11 w-full items-center gap-3">
              <input type="radio" name={q.id} className="size-5 accent-accent" onChange={() => (answers.current[q.id] = value)} />
              {option}
            </label>
          ))}
        </fieldset>
      ))}
      {failure && <p role="alert" className="rounded-md border border-red-line bg-red-soft p-3 text-red">{failure}</p>}
      <button type="submit" disabled={pending} className={button.primary}>{pending ? "Submitting…" : "Submit answers"}</button>
    </form>
  );
}
