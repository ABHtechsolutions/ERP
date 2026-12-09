import { dataMode } from "@/lib/data/mode";
import { SharedDocuments } from "@/features/portal/screens";
import { Download } from "lucide-react";
import type { Metadata } from "next";
import { ActionForm } from "@/components/client";
import { button, ListOr, PageHeader, Row, Section, Status } from "@/components/ui";
import { load, sortBy, time } from "@/features/data";
import { fmtDate } from "@/lib/domain/dates";

export const metadata: Metadata = { title: "Documents" };
const states = { verified: ["green", "Verified"], pending: ["amber", "Waiting for verification"], rejected: ["red", "Rejected"] } as const;

export default async function Documents() {
  if(dataMode() === "fastapi")return <SharedDocuments/>;
  const documents = sortBy(await load("documents"), (d) => -time(d.uploaded_at));
  return (
    <>
      <PageHeader title="Documents" back={{ href: "/more", label: "More" }} />
      <Section title="Upload"><ActionForm form="document" /></Section>
      <Section title="Your documents">
        <ListOr items={documents} empty="No documents uploaded" render={(d) => (
          <Row key={d.id} title={d.kind} meta={`${d.file_name} · ${fmtDate(d.uploaded_at)}${d.note ? ` · ${d.note}` : ""}`}
            status={<Status tone={states[d.status][0]}>{states[d.status][1]}</Status>}>
            <a href={`/api/files/document/${d.id}`} className={button.text}><Download size={20} strokeWidth={1.5} aria-hidden /> Download</a>
          </Row>
        )} />
      </Section>
    </>
  );
}
