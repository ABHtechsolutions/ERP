import type { Metadata } from "next";
import { LogoutButton } from "@/components/client";
import { Tiles } from "@/components/tiles";
import { PageHeader, Section } from "@/components/ui";
import { load } from "@/features/data";
import { requireStudent } from "@/lib/auth";
import { dayKey } from "@/lib/domain/dates";

export const metadata: Metadata = { title: "More" };

const groups: [string, [string, string][]][] = [
  ["Account", [["profile", "Profile and emergency contact"], ["id-card", "Digital ID card"], ["settings", "Settings and password"]]],
  ["Services", [["scholarships", "Scholarships"], ["requests", "Certificates, leave and no-dues"], ["documents", "Documents"], ["messages", "Messages"], ["discussions", "Discussions"], ["meetings", "Meeting booking"], ["help", "Help and grievances"]]],
  ["Campus", [["library", "Library"], ["hostel", "Hostel"], ["transport", "Transport"], ["campus", "Events and clubs"], ["feedback", "Feedback and surveys"]]],
  ["Career", [["placements", "Placements and internships"], ["alumni", "Graduation and alumni"]]],
];

export default async function More() {
  const [{ student }, loans, requests] = await Promise.all([requireStudent(), load("loans"), load("requests")]);
  const overdue = loans.filter((l) => !l.returned_at && l.due_date < dayKey()).length;
  const waiting = requests.filter((r) => r.status === "pending").length;
  const chips: Record<string, { chip: string; alert?: boolean } | undefined> = {
    library: overdue ? { chip: `${overdue} overdue`, alert: true } : undefined,
    requests: waiting ? { chip: `${waiting} in progress` } : undefined,
  };
  return (
    <>
      <PageHeader title="More" subtitle={`${student.name} · ${student.college_id}`} />
      {groups.map(([group, links]) => (
        <Section key={group} title={group} bare>
          <Tiles items={links.map(([slug, title]) => ({ href: `/more/${slug}`, title, ...chips[slug] }))} />
        </Section>
      ))}
      <LogoutButton />
    </>
  );
}
