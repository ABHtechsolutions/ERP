import { dataMode } from "@/lib/data/mode";
import { SharedSupport } from "@/features/portal/screens";
import { Phone } from "lucide-react";
import type { Metadata } from "next";
import { ActionForm } from "@/components/client";
import { button, Disclosure, List, ListOr, Notice, PageHeader, Row, Section, Status } from "@/components/ui";
import { load, sortBy, time } from "@/features/data";
import { fmtDate } from "@/lib/domain/dates";

export const metadata: Metadata = { title: "Help" };

export default async function Help() {
  if(dataMode() === "fastapi")return <SharedSupport/>;
  const [tickets, faqs, numbers] = await Promise.all([load("tickets"), load("faqs"), load("emergency_numbers")]);
  return (
    <>
      <PageHeader title="Help" back={{ href: "/more", label: "More" }} />

      <Section title="Emergency contacts">
        <List>
          {sortBy(numbers, (n) => (n.number ? 0 : 1)).map((n) => (
            <Row key={n.id} title={n.label} meta={n.note}
              aside={n.number ? <a href={`tel:${n.number}`} className={button.secondary}><Phone size={20} strokeWidth={1.5} aria-hidden /> Call {n.number}</a> : <Status tone="neutral">Not yet listed</Status>} />
          ))}
        </List>
      </Section>

      {/* Placeholders until the college confirms its procedure. They deliberately collect nothing. */}
      <Section title="Anti-ragging">
        <Notice tone="amber" title="Reporting is not available in this portal yet">
          <p>The college has not confirmed its procedure, so nothing can be filed here. If you or someone else is in danger, call 112 now. Otherwise tell a faculty member, warden or someone you trust.</p>
        </Notice>
      </Section>
      <Section title="Grievances">
        <Notice tone="amber" title="Grievance filing is not available in this portal yet">
          <p>The college has not confirmed its procedure. Do not use a help ticket for a sensitive complaint: its handling and privacy are not yet defined.</p>
        </Notice>
      </Section>

      <Section title="Help tickets">
        <ListOr items={sortBy(tickets, (t) => -time(t.created_at))} empty="No tickets" render={(t) => (
          <Row key={t.id} title={t.subject} meta={<>{t.category} · {fmtDate(t.created_at)}<span className="block">{t.body}</span>{t.reply && <span className="block text-ink">Reply: {t.reply}</span>}</>}
            status={<Status tone={t.status === "open" ? "amber" : "green"}>{t.status === "open" ? "Open" : t.status === "answered" ? "Answered" : "Closed"}</Status>} />
        )} />
        <Disclosure label="Raise a ticket"><ActionForm form="ticket" /></Disclosure>
      </Section>

      <Section title="Common questions">
        <div className="divide-y divide-line border-y border-line">
          {faqs.map((f) => (
            <details key={f.id} className="py-1">
              <summary className="flex min-h-11 items-center">{f.question}</summary>
              <p className="pb-2 text-muted">{f.answer}</p>
            </details>
          ))}
        </div>
      </Section>
    </>
  );
}
