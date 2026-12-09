import {dataMode} from "@/lib/data/mode";
import {UnavailableScreen} from "@/features/portal/unavailable";
import { Download } from "lucide-react";
import type { Metadata } from "next";
import { ActionButton } from "@/components/client";
import { button, ListOr, PageHeader, Row, Section, Status } from "@/components/ui";
import { byId, load, sortBy, time } from "@/features/data";
import { fmtDate, fmtDateTime } from "@/lib/domain/dates";

export const metadata: Metadata = { title: "Community" };

export default async function Campus() {
  if(dataMode() === "fastapi")return <UnavailableScreen title="Events and clubs" reason="Events, clubs and memberships need matching shared-backend workflows."/>;
  const [events, registrations, clubs, memberships, certificates] = await Promise.all([
    load("events"), load("event_registrations"), load("clubs"), load("memberships"), load("certificates"),
  ]);
  const club = byId(clubs);
  const now = new Date().getTime();
  const upcoming = sortBy(events.filter((e) => time(e.starts_at) > now), (e) => time(e.starts_at));
  return (
    <>
      <PageHeader title="Community" subtitle="Events and clubs" back={{ href: "/more", label: "More" }} />
      <Section title="Upcoming events">
        <ListOr items={upcoming} empty="No upcoming events" render={(e) => {
          const mine = registrations.find((r) => r.event_id === e.id);
          return (
            <Row key={e.id} title={e.title} meta={`${fmtDateTime(e.starts_at)} · ${e.venue}${e.club_id ? ` · ${club.get(e.club_id)?.name}` : ""} · ${e.description}`}
              status={mine ? <Status tone="green">Registered</Status> : undefined}>
              {mine ? <ActionButton action="cancelEvent" id={mine.id} variant="text">Cancel registration</ActionButton> : <ActionButton action="registerEvent" id={e.id}>Register</ActionButton>}
            </Row>
          );
        }} />
      </Section>
      <Section title="Clubs">
        <ListOr items={sortBy(clubs, (c) => c.name)} empty="No clubs" render={(c) => {
          const mine = memberships.find((m) => m.club_id === c.id);
          return (
            <Row key={c.id} title={c.name} meta={c.description}
              status={mine ? <Status tone={mine.status === "approved" ? "green" : mine.status === "rejected" ? "red" : "amber"}>{mine.status === "approved" ? "Member" : mine.status === "rejected" ? "Not accepted" : "Request sent"}</Status> : undefined}>
              {!mine && <ActionButton action="joinClub" id={c.id}>Ask to join</ActionButton>}
            </Row>
          );
        }} />
      </Section>
      <Section title="Certificates">
        <ListOr items={certificates} empty="No certificates yet" render={(c) => (
          <Row key={c.id} title={c.title} meta={`${fmtDate(c.issued_on)} · ${c.serial}`}>
            <a href={`/api/files/award/${c.id}`} className={button.text}><Download size={20} strokeWidth={1.5} aria-hidden /> Download sample copy</a>
          </Row>
        )} />
      </Section>
    </>
  );
}
