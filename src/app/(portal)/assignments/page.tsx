import type { Metadata } from "next";
import Link from "next/link";
import { Buddy, type Tip } from "@/components/pixel";
import { button, Card, ListOr, PageHeader, Row, Status, Tabs } from "@/components/ui";
import { assignmentsWithState, time } from "@/features/data";
import { dueStatus, fmtDate } from "@/lib/domain/dates";

export const metadata: Metadata = { title: "Assignments" };

export default async function Assignments({ searchParams }: { searchParams: Promise<{ tab?: string }> }) {
  const { tab: requested } = await searchParams;
  const tab = requested === "submitted" || requested === "graded" ? requested : "pending";
  const all = await assignmentsWithState();
  const groups = {
    pending: all.filter((a) => a.state === "pending" || a.state === "missed").sort((a, b) => Number(a.state === "missed") - Number(b.state === "missed")),
    submitted: all.filter((a) => a.state === "submitted"),
    graded: all.filter((a) => a.state === "graded").sort((a, b) => time(b.grade!.graded_at) - time(a.grade!.graded_at)),
  };
  const urgent = tab === "pending" && groups.pending[0]?.state === "pending" ? groups.pending[0] : null;
  const list = urgent ? groups.pending.slice(1) : groups[tab];

  const tips: Tip[] = [
    { text: `You have ${groups.pending.length} to submit, ${groups.submitted.length} waiting for marks and ${groups.graded.length} graded.` },
    ...(urgent ? [{ text: `Start with ${urgent.title} for ${urgent.course.name}. ${dueStatus(urgent.due_at).label}. It is worth ${urgent.max_marks} marks.`, href: `/assignments/${urgent.id}`, action: "Open it" }] : []),
  ];

  return (
    <>
      <PageHeader title="Assignments" />
      <div className="mb-8"><Buddy persona="pip" tips={tips} /></div>
      <Tabs label="Show assignments" current={tab} items={(["pending", "submitted", "graded"] as const).map((key) => ({
        key, href: `/assignments?tab=${key}`, label: `${key[0].toUpperCase()}${key.slice(1)} ${groups[key].length}`,
      }))} />
      {urgent && (
        <Card label="Most urgent assignment">
          <Status tone={dueStatus(urgent.due_at).tone}>{dueStatus(urgent.due_at).label}</Status>
          <h2 className="text-lg font-semibold">{urgent.title}</h2>
          <p className="mb-4 text-sm text-muted">{urgent.course.name} · {urgent.max_marks} marks · Not submitted</p>
          <Link href={`/assignments/${urgent.id}`} className={`${button.primary} w-full md:w-auto`}>Submit assignment</Link>
        </Card>
      )}
      {(!urgent || list.length > 0) && (
        <ListOr items={list} empty={tab === "pending" ? "Nothing pending" : tab === "submitted" ? "Nothing awaiting marks" : "No marks yet"} render={(a) => (
          <Row key={a.id} href={`/assignments/${a.id}`} title={a.title}
            meta={tab === "graded" ? `${a.course.name} · ${fmtDate(a.grade!.graded_at)}` : tab === "submitted" ? `${a.course.name} · Sent ${fmtDate(a.latest!.submitted_at)}` : `${a.course.name} · ${a.max_marks} marks`}
            status={a.state === "submitted" ? <Status tone="green">Submitted · Awaiting marks</Status>
              : a.state === "graded" ? <Status tone="green">Graded</Status>
              : <Status tone={dueStatus(a.due_at).tone}>{dueStatus(a.due_at).label}</Status>}
            figure={a.grade ? `${a.grade.marks} / ${a.max_marks}` : undefined} />
        )} />
      )}
    </>
  );
}
