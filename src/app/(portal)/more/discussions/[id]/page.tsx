import {dataMode} from "@/lib/data/mode";
import {UnavailableScreen} from "@/features/portal/unavailable";
import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { ActionForm } from "@/components/client";
import { ListOr, PageHeader, Row, Section } from "@/components/ui";
import { load, sortBy, time } from "@/features/data";
import { fmtDateTime } from "@/lib/domain/dates";

export const metadata: Metadata = { title: "Discussion" };

export default async function Discussion({ params }: { params: Promise<{ id: string }> }) {
  if(dataMode() === "fastapi")return <UnavailableScreen title="Discussion" reason="This discussion-board detail screen needs a shared Student discussion API."/>;
  const { id } = await params;
  const posts = await load("discussion_posts");
  const question = posts.find((p) => p.id === id && !p.parent_id);
  if (!question) notFound();
  return (
    <>
      <PageHeader title={question.title ?? "Question"} subtitle={`${question.author_name} · ${fmtDateTime(question.created_at)}`} back={{ href: "/more/discussions", label: "Discussions" }} />
      <p className="mb-6 max-w-xl break-words">{question.body}</p>
      <Section title="Replies">
        <ListOr items={sortBy(posts.filter((p) => p.parent_id === id), (p) => time(p.created_at))} empty="No replies yet" render={(p) => (
          <Row key={p.id} title={p.body} meta={`${p.author_name} · ${fmtDateTime(p.created_at)}`} />
        )} />
      </Section>
      <ActionForm form="reply" hidden={{ postId: question.id }} />
    </>
  );
}
