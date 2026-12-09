import { dataMode } from "@/lib/data/mode";
import type { Metadata } from "next";
import { ActionForm } from "@/components/client";
import { Details, PageHeader, Section } from "@/components/ui";
import { load } from "@/features/data";
import { requireStudent } from "@/lib/auth";
import { fmtFullDate } from "@/lib/domain/dates";

export const metadata: Metadata = { title: "Profile" };

export default async function Profile() {
  const [{ student }, contacts] = await Promise.all([requireStudent(), load("emergency_contacts")]);
  const contact = contacts[0];
  return (
    <>
      <PageHeader title="Profile" back={{ href: "/more", label: "More" }} />
      <Section title="College record">
        <Details items={[["Name", student.name], ["College ID", student.college_id], ["Program", student.program], ["Department", student.department],
          ["Semester", `${student.semester}, section ${student.section}`], ["Batch", student.batch], ["Date of birth", fmtFullDate(student.date_of_birth)], ["Blood group", student.blood_group], ["Email", student.email]]} />
        <p className="mt-2 text-sm text-muted">To correct the college record, raise a help ticket.</p>
      </Section>
      <Section title="Contact details">
        <ActionForm form="profile" keepValues defaults={{ phone: student.phone, address: student.address }} />
      </Section>
      <Section title="Emergency contact">
        {dataMode() === "fastapi" ? <ActionForm form="portalEmergency" keepValues secondary defaults={{phone:contact?.phone??""}}/> : <ActionForm form="emergencyContact" keepValues secondary defaults={{ name: contact?.name ?? "", relation: contact?.relation ?? "", phone: contact?.phone ?? "" }} />}
      </Section>
    </>
  );
}
