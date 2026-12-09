import {dataMode} from "@/lib/data/mode";
import {UnavailableScreen} from "@/features/portal/unavailable";
import type { Metadata } from "next";
import { ActionForm } from "@/components/client";
import { Disclosure, List, PageHeader, Row, Status } from "@/components/ui";
import { byId, load, sortBy, time } from "@/features/data";
import { fmtDate } from "@/lib/domain/dates";

export const metadata: Metadata = { title: "Feedback" };

export default async function Feedback() {
  if(dataMode() === "fastapi")return <UnavailableScreen title="Feedback and surveys" reason="The existing Staff survey APIs still need an adapter for this Student survey screen."/>;
  const [surveys, completions, courses] = await Promise.all([load("surveys"), load("survey_completions"), load("courses")]);
  const course = byId(courses);
  const done = new Set(completions.map((c) => c.survey_id));
  const now = new Date().getTime();
  return (
    <>
      <PageHeader title="Feedback and surveys" subtitle="Answers are saved without your name or ID" back={{ href: "/more", label: "More" }} />
      <List>
        {sortBy(surveys, (s) => time(s.closes_at)).map((s) => {
          const open = time(s.closes_at) > now;
          return (
            <Row key={s.id} title={s.title} meta={`${s.course_id ? course.get(s.course_id)?.name : "College-wide"} · Closes ${fmtDate(s.closes_at)}`}
              status={done.has(s.id) ? <Status tone="green">Answered</Status> : open ? <Status tone="amber">Not answered</Status> : <Status tone="neutral">Closed</Status>}>
              {!done.has(s.id) && open && (
                <Disclosure label="Answer">
                  <ActionForm form="survey" hidden={{ surveyId: s.id }}
                    fields={s.questions.map((q) => ({ name: q.id, label: q.label, type: q.type === "rating" ? "rating" : "textarea" }))} />
                </Disclosure>
              )}
            </Row>
          );
        })}
      </List>
    </>
  );
}
