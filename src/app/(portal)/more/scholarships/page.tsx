import {dataMode} from "@/lib/data/mode";
import {UnavailableScreen} from "@/features/portal/unavailable";
import type { Metadata } from "next";
import { ActionForm } from "@/components/client";
import { Disclosure, List, Notice, PageHeader, Row, Status } from "@/components/ui";
import { load, time } from "@/features/data";
import { attendanceSummary, cgpa } from "@/lib/domain/academics";
import { fmtDate } from "@/lib/domain/dates";
import { rupees } from "@/lib/domain/money";

export const metadata: Metadata = { title: "Scholarships" };

export default async function Scholarships() {
  if(dataMode() === "fastapi")return <UnavailableScreen title="Scholarships" reason="Scholarship applications need matching shared-backend workflows."/>;
  const [scholarships, applications, documents, results, attendance] = await Promise.all([
    load("scholarships"), load("scholarship_applications"), load("documents"), load("results"), load("attendance"),
  ]);
  const score = cgpa(results);
  const percent = attendanceSummary(attendance).percent;
  const now = new Date().getTime();
  return (
    <>
      <PageHeader title="Scholarships" subtitle={`Your CGPA ${score ?? "not yet"} · overall attendance ${percent}%`} back={{ href: "/more", label: "More" }} />
      <List>
        {scholarships.map((s) => {
          const applied = applications.find((a) => a.scholarship_id === s.id);
          const eligible = score !== null && score >= s.min_cgpa && percent >= s.min_attendance;
          const open = time(s.closes_at) > now;
          return (
            <Row key={s.id} title={s.name} figure={rupees(s.amount)}
              meta={<>{s.description} Needs CGPA {s.min_cgpa}+, attendance {s.min_attendance}%+ and: {s.documents_needed}. Closes {fmtDate(s.closes_at)}.</>}
              status={applied ? <Status tone={applied.status === "approved" ? "green" : applied.status === "rejected" ? "red" : "amber"}>{applied.status === "pending" ? "Applied · under review" : applied.status === "approved" ? "Approved" : "Rejected"}</Status>
                : !open ? <Status tone="neutral">Closed</Status> : eligible ? <Status tone="green">You are eligible</Status> : <Status tone="neutral">Not eligible</Status>}>
              {!applied && open && eligible && (
                <Disclosure label="Apply">
                  {documents.length ? (
                    <ActionForm form="scholarship" hidden={{ scholarshipId: s.id }} options={{ documentId: documents.map((d) => ({ value: d.id, label: `${d.kind}: ${d.file_name}` })) }} />
                  ) : <Notice tone="amber" title="Upload a document first" />}
                </Disclosure>
              )}
            </Row>
          );
        })}
      </List>
    </>
  );
}
