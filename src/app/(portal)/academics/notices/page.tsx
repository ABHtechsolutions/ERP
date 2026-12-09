import type { Metadata } from "next";
import { ListOr, PageHeader, Row } from "@/components/ui";
import { load, sortBy, time } from "@/features/data";
import { fmtDate } from "@/lib/domain/dates";

export const metadata: Metadata = { title: "Announcements" };

export default async function Notices() {
  const notices = sortBy(await load("notices"), (n) => -time(n.published_at));
  return (
    <>
      <PageHeader title="Announcements" back={{ href: "/academics", label: "Academics" }} />
      <ListOr items={notices} empty="No announcements" render={(n) => (
        <Row key={n.id} title={<span className="font-semibold">{n.title}</span>} meta={<><span className="block text-base text-ink">{n.body}</span>{n.source} · {fmtDate(n.published_at)}</>}>{"has_attachment" in n && Boolean(n.has_attachment) && <a className="font-semibold underline" href={`/api/portal/announcements/${n.id}/attachment`}>Download attachment</a>}</Row>
      )} />
    </>
  );
}
