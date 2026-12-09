import { dataMode } from "@/lib/data/mode";
import { SharedLeave } from "@/features/portal/screens";
import { Download } from "lucide-react";
import type { Metadata } from "next";
import { ActionForm } from "@/components/client";
import { button, ListOr, PageHeader, Row, Section, Status } from "@/components/ui";
import { load, sortBy, time } from "@/features/data";
import { fmtDate } from "@/lib/domain/dates";

export const metadata: Metadata = { title: "Requests" };

export default async function Requests() {
  if(dataMode() === "fastapi")return <SharedLeave/>;
  const requests = sortBy(await load("requests"), (r) => -time(r.created_at));
  return (
    <>
      <PageHeader title="Requests" subtitle="Certificates, leave and no-dues" back={{ href: "/more", label: "More" }} />
      <Section title="New request"><ActionForm form="serviceRequest" /></Section>
      <Section title="Your requests">
        <ListOr items={requests} empty="No requests yet" render={(r) => (
          <Row key={r.id} title={r.kind}
            meta={<>{r.details}{r.from_date && ` (${fmtDate(r.from_date)} to ${fmtDate(r.to_date!)})`}<span className="block">Sent {fmtDate(r.created_at)}{r.note && ` · ${r.note}`}</span></>}
            status={<Status tone={r.status === "approved" ? "green" : r.status === "rejected" ? "red" : "amber"}>{r.status === "pending" ? "In progress" : r.status === "approved" ? "Approved" : "Rejected"}</Status>}>
            {r.status === "approved" && r.kind !== "Leave" && r.kind !== "Fee instalment plan" && (
              <a href={`/api/files/certificate/${r.id}`} className={button.text}><Download size={20} strokeWidth={1.5} aria-hidden /> Download sample copy</a>
            )}
          </Row>
        )} />
      </Section>
    </>
  );
}
