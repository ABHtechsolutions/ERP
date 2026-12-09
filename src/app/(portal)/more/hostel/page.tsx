import { dataMode } from "@/lib/data/mode";
import { SharedLogistics } from "@/features/portal/screens";
import type { Metadata } from "next";
import { ActionForm } from "@/components/client";
import { Details, Disclosure, Empty, ListOr, PageHeader, Row, Section, Status } from "@/components/ui";
import { load, sortBy, time } from "@/features/data";
import { dayKey, fmtDate, fmtDateTime, weekdayOf } from "@/lib/domain/dates";

export const metadata: Metadata = { title: "Hostel" };
const days = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];

export default async function Hostel() {
  if(dataMode() === "fastapi")return <SharedLogistics kind="hostel"/>;
  const [allocations, menu, outpasses, complaints] = await Promise.all([load("hostel_allocations"), load("mess_menu"), load("outpasses"), load("complaints")]);
  const room = allocations[0];
  if (!room) {
    return (
      <>
        <PageHeader title="Hostel" back={{ href: "/more", label: "More" }} />
        <Empty title="No hostel room allotted">Contact the hostel office if this is wrong.</Empty>
      </>
    );
  }
  const today = weekdayOf(dayKey());
  const meals = (w: number) => {
    const m = menu.find((x) => x.weekday === w);
    return m ? <Details items={[["Breakfast", m.breakfast], ["Lunch", m.lunch], ["Snacks", m.snacks], ["Dinner", m.dinner]]} /> : <p className="text-muted">Not published</p>;
  };
  return (
    <>
      <PageHeader title="Hostel" back={{ href: "/more", label: "More" }} />
      <Section title="Your room">
        <Details items={[["Block", room.block], ["Room", `${room.room}, bed ${room.bed}`], ["Warden", room.warden],
          ["Phone", <a key="p" href={`tel:${room.warden_phone}`} className="text-ink underline">{room.warden_phone}</a>]]} />
      </Section>
      <Section title={`Mess menu, ${days[today]}`}>
        {meals(today)}
        <Disclosure label="Whole week">
          {[1, 2, 3, 4, 5, 6, 0].map((w) => <div key={w} className="mb-4"><h3 className="font-semibold">{days[w]}</h3>{meals(w)}</div>)}
        </Disclosure>
      </Section>
      <Section title="Outpass">
        <ListOr items={sortBy(outpasses, (o) => -time(o.created_at))} empty="No outpass requests" render={(o) => (
          <Row key={o.id} title={o.destination} meta={`${fmtDateTime(o.leave_at)} to ${fmtDateTime(o.return_at)} · ${o.reason}`}
            status={<Status tone={o.status === "approved" ? "green" : o.status === "rejected" ? "red" : "amber"}>{o.status === "pending" ? "Waiting for warden" : o.status === "approved" ? "Approved" : "Rejected"}</Status>} />
        )} />
        <Disclosure label="Request an outpass"><ActionForm form="outpass" /></Disclosure>
      </Section>
      <Section title="Maintenance">
        <ListOr items={sortBy(complaints, (c) => -time(c.created_at))} empty="No problems reported" render={(c) => (
          <Row key={c.id} title={c.description} meta={`${c.category} · ${fmtDate(c.created_at)}`}
            status={<Status tone={c.status === "resolved" ? "green" : "amber"}>{c.status === "resolved" ? "Resolved" : c.status === "in_progress" ? "In progress" : "Reported"}</Status>} />
        )} />
        <Disclosure label="Report a problem"><ActionForm form="complaint" secondary /></Disclosure>
      </Section>
    </>
  );
}
