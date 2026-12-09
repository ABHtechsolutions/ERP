import {dataMode} from "@/lib/data/mode";
import {UnavailableScreen} from "@/features/portal/unavailable";
import type { Metadata } from "next";
import { ActionForm } from "@/components/client";
import { Empty, ListOr, PageHeader, Row, Section, Status } from "@/components/ui";
import { byId, load, sortBy, time } from "@/features/data";
import { systemDb } from "@/lib/data";
import { fmtDateTime } from "@/lib/domain/dates";

export const metadata: Metadata = { title: "Meetings" };

export default async function Meetings() {
  if(dataMode() === "fastapi")return <UnavailableScreen title="Meeting booking" reason="Mentor meeting slots and bookings need matching shared-backend workflows."/>;
  const [slots, contacts, bookings] = await Promise.all([load("meeting_slots"), load("contacts"), load("bookings")]);
  // Only the taken slot ids are used here, never who booked them.
  const taken = new Set((await systemDb().list("bookings")).map((b) => b.slot_id));
  const contact = byId(contacts);
  const slot = byId(slots);
  const now = new Date().getTime();
  const free = sortBy(slots.filter((s) => time(s.starts_at) > now && !taken.has(s.id)), (s) => time(s.starts_at));
  const label = (id: string) => { const s = slot.get(id)!; return `${contact.get(s.contact_id)?.name}, ${fmtDateTime(s.starts_at)}`; };
  return (
    <>
      <PageHeader title="Book a meeting" back={{ href: "/more", label: "More" }} />
      <Section title="Free times">
        {free.length ? <ActionForm form="booking" options={{ slotId: free.map((s) => ({ value: s.id, label: label(s.id) })) }} /> : <Empty title="No free times right now" />}
      </Section>
      <Section title="Your meetings">
        <ListOr items={bookings} empty="No meetings booked" render={(b) => (
          <Row key={b.id} title={label(b.slot_id)} meta={`${slot.get(b.slot_id)?.place} · ${b.topic}`} status={<Status tone="green">Booked</Status>} />
        )} />
      </Section>
    </>
  );
}
