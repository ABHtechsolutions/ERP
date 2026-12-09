import { dataMode } from "@/lib/data/mode";
import { SharedQuizzes } from "@/features/portal/screens";
import type { Metadata } from "next";
import { ActionButton } from "@/components/client";
import { ListOr, PageHeader, Row, Section, Status } from "@/components/ui";
import { byId, load, sortBy, time } from "@/features/data";
import { fmtDateTime } from "@/lib/domain/dates";

export const metadata: Metadata = { title: "Quizzes" };

export default async function Quizzes() {
  if(dataMode() === "fastapi")return <SharedQuizzes/>;
  const [quizzes, attempts, courses] = await Promise.all([load("quizzes"), load("quiz_attempts"), load("courses")]);
  const course = byId(courses);
  const quiz = byId(quizzes);
  const now = new Date().getTime();

  return (
    <>
      <PageHeader title="Quizzes" back={{ href: "/academics", label: "Academics" }} />
      <Section title="Tests and practice">
        <ListOr items={sortBy(quizzes, (q) => time(q.opens_at))} empty="No quizzes yet" render={(q) => {
          const mine = attempts.filter((a) => a.quiz_id === q.id);
          const unfinished = mine.some((a) => !a.submitted_at);
          const upcoming = time(q.opens_at) > now, closed = time(q.closes_at) <= now;
          const canStart = !upcoming && !closed && (q.kind === "practice" || unfinished || mine.length === 0);
          return (
            <Row key={q.id} title={q.title}
              meta={`${course.get(q.course_id)?.name} · ${q.kind === "test" ? "Test, one attempt" : "Practice"} · ${q.minutes} min`}
              status={upcoming ? <Status tone="neutral">Opens {fmtDateTime(q.opens_at)}</Status> : closed ? <Status tone="neutral">Closed</Status>
                : canStart ? <Status tone="amber">Open until {fmtDateTime(q.closes_at)}</Status> : <Status tone="green">Taken</Status>}>
              {canStart && <ActionButton action="startQuiz" id={q.id}>{unfinished ? "Continue" : "Start"}</ActionButton>}
            </Row>
          );
        }} />
      </Section>
      <Section title="Scores">
        <ListOr items={sortBy(attempts.filter((a) => a.submitted_at), (a) => -time(a.submitted_at!))} empty="No scores yet" render={(a) => (
          <Row key={a.id} href={`/academics/quizzes/${a.id}`} title={quiz.get(a.quiz_id)?.title} meta={fmtDateTime(a.submitted_at!)}
            figure={`${a.score} / ${a.total}`} />
        )} />
      </Section>
    </>
  );
}
