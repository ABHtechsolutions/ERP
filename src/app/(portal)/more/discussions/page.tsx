import {dataMode} from "@/lib/data/mode";
import {UnavailableScreen} from "@/features/portal/unavailable";
import type { Metadata } from "next";
import { ActionForm } from "@/components/client";
import { Disclosure, ListOr, PageHeader, Row } from "@/components/ui";
import { byId, currentCourses, load, sortBy, time } from "@/features/data";
import { fmtDate } from "@/lib/domain/dates";

export const metadata: Metadata = { title: "Discussions" };

export default async function Discussions() {
  if(dataMode() === "fastapi")return <UnavailableScreen title="Discussions" reason="The original discussion-board screens need a shared Student discussion API. Assigned Student\u2013Staff chat is connected under Messages."/>;
  const [posts, courses] = await Promise.all([load("discussion_posts"), currentCourses()]);
  const course = byId(courses);
  const questions = sortBy(posts.filter((p) => !p.parent_id), (p) => -time(p.created_at));
  return (
    <>
      <PageHeader title="Discussions" subtitle="Questions in your courses" back={{ href: "/more", label: "More" }} />
      <ListOr items={questions} empty="No questions yet" render={(p) => {
        const replies = posts.filter((r) => r.parent_id === p.id).length;
        return <Row key={p.id} href={`/more/discussions/${p.id}`} title={p.title} meta={`${course.get(p.course_id)?.name} · ${p.author_name} · ${fmtDate(p.created_at)} · ${replies} ${replies === 1 ? "reply" : "replies"}`} />;
      }} />
      <Disclosure label="Ask a question">
        <ActionForm form="discussion" options={{ courseId: courses.map((c) => ({ value: c.id, label: c.name })) }} />
      </Disclosure>
    </>
  );
}
