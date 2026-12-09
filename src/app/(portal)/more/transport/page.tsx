import { dataMode } from "@/lib/data/mode";
import { SharedLogistics } from "@/features/portal/screens";
import type { Metadata } from "next";
import { ActionForm, AutoRefresh } from "@/components/client";
import { Disclosure, ListOr, Notice, PageHeader, Row, Section, Status } from "@/components/ui";
import { byId, load, sortBy } from "@/features/data";
import { dayKey, fmtClock, fmtDate, nowMinutes } from "@/lib/domain/dates";
import { simulatedPosition } from "@/lib/domain/transport";

export const metadata: Metadata = { title: "Transport" };

export default async function Transport() {
  if(dataMode() === "fastapi")return <SharedLogistics kind="transport"/>;
  const [routes, passes] = await Promise.all([load("routes"), load("transport_passes")]);
  const route = byId(routes);
  const list = sortBy(routes, (r) => r.number);
  const minutes = nowMinutes();
  const active = passes.some((p) => p.status === "pending" || (p.status === "approved" && p.valid_until >= dayKey()));
  return (
    <>
      <PageHeader title="Transport" back={{ href: "/more", label: "More" }} />
      <Section title="Your pass">
        <ListOr items={passes} empty="No transport pass" render={(p) => (
          <Row key={p.id} title={`${route.get(p.route_id)?.number} ${route.get(p.route_id)?.name}`} meta={`Boarding at ${p.stop} · Valid until ${fmtDate(p.valid_until)}`}
            status={<Status tone={p.status === "approved" ? "green" : p.status === "rejected" ? "red" : "amber"}>{p.status === "pending" ? "Waiting for approval" : p.status === "approved" ? "Approved" : "Rejected"}</Status>} />
        )} />
        {!active && (
          <Disclosure label="Apply for a pass">
            <ActionForm form="transportPass" options={{ routeStop: list.flatMap((r) => r.stops.map((s) => ({ value: `${r.id}|${s.name}`, label: `${r.number}: ${s.name}` }))) }} />
          </Disclosure>
        )}
      </Section>

      <Section title="Live position">
        <Notice tone="neutral" title="Simulated"><p>Worked out from the timetable, not from GPS. A real bus may be early or late.</p></Notice>
        <AutoRefresh seconds={30} />
        <ListOr items={list} empty="No routes" render={(r) => <Row key={r.id} title={`${r.number} ${r.name}`} meta={simulatedPosition(r.stops, minutes)} />} />
      </Section>

      <Section title="Routes and timings">
        {list.map((r) => (
          <Disclosure key={r.id} label={`${r.number} ${r.name}`}>
            <ListOr items={r.stops} empty="No stops" render={(s) => <Row key={s.name} title={s.name} figure={fmtClock(s.time)} />} />
          </Disclosure>
        ))}
      </Section>
    </>
  );
}
