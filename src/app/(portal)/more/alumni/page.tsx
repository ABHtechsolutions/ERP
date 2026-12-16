import {dataMode} from "@/lib/data/mode";
import {SharedAlumniCommunity} from "@/features/portal/screens";
import type { Metadata } from "next";
import Link from "next/link";
import { ActionForm } from "@/components/client";
import { button, Disclosure, ListOr, PageHeader, Row, Section, Status } from "@/components/ui";
import { load, sortBy } from "@/features/data";

export const metadata: Metadata = { title: "Graduation and alumni" };
const states = { cleared: ["green", "Cleared"], pending: ["amber", "Pending"], blocked: ["red", "Action needed"] } as const;

export default async function Alumni() {
  const [clearances, contacts, mentorRequests] = await Promise.all([load("clearances"), load("contacts"), load("mentor_requests")]);
  const mentors = contacts.filter((c) => c.role === "alumni");
  const free = mentors.filter((m) => !mentorRequests.some((r) => r.contact_id === m.id));
  return (
    <>
      <PageHeader title="Graduation and alumni" back={{ href: "/more", label: "More" }} />
      <Section title="Graduation clearance">
        <ListOr items={sortBy(clearances, (c) => c.department)} empty="Clearance has not started" render={(c) => (
          <Row key={c.id} title={c.department} meta={c.note ?? undefined} status={<Status tone={states[c.status][0]}>{states[c.status][1]}</Status>} />
        )} />
        <Link href="/more/requests" className={button.text}>Request a no-dues certificate</Link>
      </Section>
      <Section title="Transcripts">
        <p><Link href="/more/alumni/transcript" className={button.text}>View unofficial transcript</Link></p>
        <p><Link href="/more/requests" className={button.text}>Request an official transcript</Link></p>
      </Section>
      <Section title="Mentor network">
        <ListOr items={mentors} empty="No mentors listed" render={(m) => {
          const request = mentorRequests.find((r) => r.contact_id === m.id);
          return <Row key={m.id} title={m.name} meta={`${m.department} · ${m.about}`}
            status={request ? <Status tone={request.status === "approved" ? "green" : request.status === "rejected" ? "red" : "amber"}>{request.status === "pending" ? "Request sent" : request.status === "approved" ? "Connected" : "Not available"}</Status> : undefined} />;
        }} />
        {free.length > 0 && (
          <Disclosure label="Contact a mentor">
            <ActionForm form="mentorRequest" options={{ contactId: free.map((m) => ({ value: m.id, label: m.name })) }} />
          </Disclosure>
        )}
      </Section>
      {dataMode()==="fastapi"&&<SharedAlumniCommunity/>}
    </>
  );
}
