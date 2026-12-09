import { dataMode } from "@/lib/data/mode";
import { SharedCareer } from "@/features/portal/screens";
import type { Metadata } from "next";
import Link from "next/link";
import { ActionButton, ActionForm } from "@/components/client";
import { button, Disclosure, ListOr, PageHeader, Row, Section, Status } from "@/components/ui";
import { byId, load, sortBy, time } from "@/features/data";
import { cgpa } from "@/lib/domain/academics";
import { dayKey, fmtDate, fmtDateTime } from "@/lib/domain/dates";

export const metadata: Metadata = { title: "Placements" };
const states = { applied: ["neutral", "Applied"], shortlisted: ["amber", "Shortlisted"], rejected: ["red", "Not selected"], offered: ["green", "Offer received"], accepted: ["green", "Accepted"], declined: ["neutral", "Declined"] } as const;

export default async function Placements() {
  if(dataMode() === "fastapi")return <SharedCareer/>;
  const [openings, applications, interviews, offers, profiles, documents, results] = await Promise.all([
    load("openings"), load("applications"), load("interviews"), load("offers"), load("career_profiles"), load("documents"), load("results"),
  ]);
  const opening = byId(openings);
  const application = byId(applications);
  const profile = profiles[0];
  const score = cgpa(results);
  const now = new Date().getTime();
  const name = (applicationId: string) => { const o = opening.get(application.get(applicationId)!.opening_id)!; return `${o.role}, ${o.company}`; };

  return (
    <>
      <PageHeader title="Placements" subtitle={`Internships and placements · your CGPA ${score ?? "not yet"}`} back={{ href: "/more", label: "More" }} />

      {offers.length > 0 && (
        <Section title="Offers">
          <ListOr items={offers} empty="" render={(o) => (
            <Row key={o.id} title={name(o.application_id)} meta={`${o.pay} · Reply by ${fmtDate(o.respond_by)}`}
              status={<Status tone={o.status === "open" ? "amber" : o.status === "accepted" ? "green" : "neutral"}>{o.status === "open" ? "Waiting for your reply" : o.status === "accepted" ? "Accepted" : "Declined"}</Status>}>
              {o.status === "open" && o.respond_by >= dayKey() && (
                <div className="flex flex-wrap gap-2">
                  <ActionButton action="acceptOffer" id={o.id} variant="primary" confirm="Accept this offer? You cannot change this later.">Accept</ActionButton>
                  <ActionButton action="declineOffer" id={o.id} confirm="Decline this offer? You cannot change this later.">Decline</ActionButton>
                </div>
              )}
            </Row>
          )} />
        </Section>
      )}

      <Section title="Interviews">
        <ListOr items={sortBy(interviews, (i) => time(i.starts_at))} empty="No interviews scheduled" render={(i) => (
          <Row key={i.id} title={name(i.application_id)} meta={`${fmtDateTime(i.starts_at)} · ${i.mode} · ${i.place}`} />
        )} />
      </Section>

      <Section title="Openings">
        <ListOr items={sortBy(openings, (o) => time(o.closes_at))} empty="No openings" render={(o) => {
          const applied = applications.find((a) => a.opening_id === o.id);
          const eligible = score !== null && score >= o.min_cgpa;
          const open = time(o.closes_at) > now;
          return (
            <Row key={o.id} title={`${o.role}, ${o.company}`} meta={`${o.kind === "internship" ? "Internship" : "Placement"} · ${o.location} · ${o.pay} · CGPA ${o.min_cgpa}+ · Closes ${fmtDate(o.closes_at)}`}
              status={applied ? <Status tone={states[applied.status][0]}>{states[applied.status][1]}</Status> : !open ? <Status tone="neutral">Closed</Status>
                : eligible ? <Status tone="green">You are eligible</Status> : <Status tone="neutral">Not eligible</Status>}>
              {!applied && open && eligible && <ActionButton action="applyOpening" id={o.id}>Apply</ActionButton>}
            </Row>
          );
        }} />
      </Section>

      <Section title="Career profile and résumé">
        {profile && <Link href="/more/placements/resume" className={button.text}>View résumé</Link>}
        <Disclosure label={profile ? "Edit profile" : "Create profile"} open={!profile}>
          <ActionForm form="careerProfile" keepValues secondary
            defaults={{ headline: profile?.headline ?? "", skills: profile?.skills ?? "", projects: profile?.projects ?? "", links: profile?.links ?? "", resumeDocumentId: profile?.resume_document_id ?? "" }}
            options={{ resumeDocumentId: documents.filter((d) => d.kind === "Résumé").map((d) => ({ value: d.id, label: d.file_name })) }} />
        </Disclosure>
      </Section>
    </>
  );
}
