import { dataMode } from "@/lib/data/mode";
import { SharedSettings } from "@/features/portal/screens";
import type { Metadata } from "next";
import { ActionForm, LogoutButton } from "@/components/client";
import { PageHeader, Section } from "@/components/ui";
import { load } from "@/features/data";

export const metadata: Metadata = { title: "Settings" };

export default async function Settings() {
  if(dataMode() === "fastapi")return <SharedSettings/>;
  const s = (await load("student_settings"))[0];
  return (
    <>
      <PageHeader title="Settings" back={{ href: "/more", label: "More" }} />
      <Section title="Notifications">
        <p className="mb-2 text-sm text-muted">Your choices are saved. This version does not send email, SMS or push messages.</p>
        <ActionForm form="settings" keepValues defaults={{ notify_assignments: s?.notify_assignments ?? true, notify_attendance: s?.notify_attendance ?? true, notify_notices: s?.notify_notices ?? true, notify_fees: s?.notify_fees ?? true }} />
      </Section>
      <Section title="Password"><ActionForm form="changePassword" secondary /></Section>
      <LogoutButton />
    </>
  );
}
