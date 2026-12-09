import { dataMode } from "@/lib/data/mode";
import { studentApi } from "@/lib/portal/student-api";
import type { SharedQuizAttempt } from "@/features/portal/screens";
import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { QuizForm } from "@/components/quiz";
import { List, Notice, PageHeader, Row, Status } from "@/components/ui";
import { load, sortBy } from "@/features/data";
import { systemDb } from "@/lib/data";

export const metadata: Metadata = { title: "Quiz" };

// The route id is the attempt, which load() only returns to its owner.
export default async function Attempt({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if(dataMode() === "fastapi"){
    const attempt=await studentApi<SharedQuizAttempt>(`/me/quiz-attempts/${encodeURIComponent(id)}`);
    return <><PageHeader title={attempt.title} back={{href:"/academics/quizzes",label:"Quizzes"}}/>{attempt.submitted_at?<Notice tone="green" title={attempt.score===null?"Submitted · marks not published":`Score: ${attempt.score} of ${attempt.maximum_marks??"Not published"}`}/>:<QuizForm attemptId={attempt.id} endsAt={Date.parse(attempt.expires_at)} questions={attempt.questions.map(q=>({id:String(q.position),prompt:q.prompt,options:q.choices}))}/>}</>;
  }
  const attempt = (await load("quiz_attempts")).find((a) => a.id === id);
  const quiz = attempt && (await load("quizzes")).find((q) => q.id === attempt.quiz_id);
  if (!attempt || !quiz) notFound();
  const questions = sortBy(await systemDb().list("quiz_questions", { quiz_id: quiz.id }), (q) => q.position);
  const header = <PageHeader title={quiz.title} back={{ href: "/academics/quizzes", label: "Quizzes" }} />;

  if (!attempt.submitted_at) {
    return (
      <>
        {header}
        {/* Only the prompt and options go to the browser, never the answers. */}
        <QuizForm attemptId={attempt.id} endsAt={Date.parse(attempt.started_at) + quiz.minutes * 60_000}
          questions={questions.map((q) => ({ id: q.id, prompt: q.prompt, options: q.options }))} />
      </>
    );
  }
  const reveal = quiz.kind === "practice" || Date.parse(quiz.closes_at) < new Date().getTime();
  return (
    <>
      {header}
      <Notice tone="green" title={`Score: ${attempt.score} of ${attempt.total}`}>
        {!reveal && <p>Correct answers appear after the test closes.</p>}
      </Notice>
      {reveal && (
        <List>
          {questions.map((q) => {
            const chosen = attempt.answers?.[q.id];
            return (
              <Row key={q.id} title={q.prompt}
                status={chosen === q.answer ? <Status tone="green">Correct</Status> : <Status tone="red">{chosen === undefined ? "Not answered" : "Incorrect"}</Status>}
                meta={<>{chosen !== undefined && <span className="block">Your answer: {q.options[chosen]}</span>}<span className="block">Correct answer: {q.options[q.answer]}</span>{q.explanation}</>} />
            );
          })}
        </List>
      )}
    </>
  );
}
