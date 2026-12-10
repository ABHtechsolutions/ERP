import {dataMode} from "@/lib/data/mode";
import {SharedAssignment} from "@/features/portal/assignment";
import { Download } from "lucide-react";
import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { ActionForm } from "@/components/client";
import { button, Card, Details, List, Notice, PageHeader, Row, Section, Status } from "@/components/ui";
import { assignmentsWithState } from "@/features/data";
import { submitBlock } from "@/lib/domain/assignments";
import { dueStatus, fmtDateTime } from "@/lib/domain/dates";

export const metadata: Metadata = { title: "Assignment" };

const size = (bytes: number) => bytes == null ? "size not recorded" : (bytes < 1048576 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / 1048576).toFixed(1)} MB`);

export default async function Assignment({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if(dataMode()==="fastapi")return <SharedAssignment id={id}/>;
  const a = (await assignmentsWithState()).find((x) => x.id === id);
  if (!a) notFound();
  const block = "backend_can_submit" in a ? (a.backend_can_submit ? null : "Submissions are currently closed.") : submitBlock(a, a.submissions.length, Boolean(a.grade));
  const latest = a.latest;

  return (
    <>
      <PageHeader title={a.title} back={{ href: "/assignments", label: "Assignments" }}
        subtitle={`${a.course.name} · ${a.course.faculty} · ${a.max_marks} marks`} />
      <p className="mb-6 flex flex-wrap items-center gap-x-4 gap-y-1 rounded-xl border border-line bg-card px-5 py-3">
        {latest ? <Status tone="green">Submitted</Status> : <Status tone={dueStatus(a.due_at).tone}>{dueStatus(a.due_at).label}</Status>}
        <span className="text-sm text-muted">Deadline {fmtDateTime(a.due_at)}</span>
      </p>

      {a.grade && (
        <Notice tone="green" title={`Marks: ${a.grade.marks} of ${a.max_marks}`}>
          <p>{a.grade.feedback}</p>
        </Notice>
      )}

      <div className="grid items-start gap-x-12 lg:grid-cols-[minmax(0,1fr)_360px]">
        <div>
          <Section title="Instructions">
            <ol className="mb-4 list-decimal pl-6">{a.instructions.split("\n").map((line) => <li key={line}>{line}</li>)}</ol>
            {a.attachment_name && (
              <a href={`/api/files/attachment/${a.id}`} className={button.text}><Download size={20} strokeWidth={1.5} aria-hidden /> Download {a.attachment_name}</a>
            )}
          </Section>
        </div>

        <div>
          {latest && (
            <Card label="Submission receipt">
              <h2 className="mb-2 text-lg font-semibold">Submission receipt</h2>
              <Details items={[
                ["Receipt no.", latest.receipt_no], ["Submitted", fmtDateTime(latest.submitted_at)],
                ["File", `${latest.file_name}, ${size(latest.file_size)}`], ["Version", String(latest.version)],
                ["Status", latest.is_late ? "Late" : "On time"],
              ]} />
              {latest.file_path && <a href={`/api/files/submission/${latest.id}`} className={button.text}><Download size={20} strokeWidth={1.5} aria-hidden /> Download submitted file</a>}
            </Card>
          )}

          {block ? (
            <Notice tone="neutral" title="Submission closed">{block}</Notice>
          ) : (
            <Section title={latest ? "Resubmit" : "Your work"}>
              <p className="mb-4 text-muted">{a.allow_resubmit ? "You can replace the file until the deadline." : "You can submit once. Check your file first."}</p>
              <ActionForm form="submitAssignment" hidden={{ assignmentId: a.id }} submitLabel={latest ? "Submit new version" : "Submit assignment"} />
            </Section>
          )}

          {a.submissions.length > 1 && (
            <Section title="Earlier versions">
              <List>
                {a.submissions.slice(0, -1).reverse().map((s) => (
                  <Row key={s.id} title={`Version ${s.version}: ${s.file_name}`} meta={`${fmtDateTime(s.submitted_at)} · ${s.receipt_no}`} />
                ))}
              </List>
            </Section>
          )}
        </div>
      </div>
    </>
  );
}
