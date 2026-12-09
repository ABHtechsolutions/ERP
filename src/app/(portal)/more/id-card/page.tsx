import type { Metadata } from "next";
import { PrintButton } from "@/components/client";
import { Details, PageHeader } from "@/components/ui";
import { load } from "@/features/data";
import { requireStudent } from "@/lib/auth";
import { fmtFullDate } from "@/lib/domain/dates";

export const metadata: Metadata = { title: "ID card" };

export default async function IdCard() {
  const [{ student,institution }, contacts] = await Promise.all([requireStudent(), load("emergency_contacts")]);
  const initials = student.name.split(" ").map((p) => p[0]).slice(0, 2).join("");
  return (
    <>
      <PageHeader title="Digital ID card" back={{ href: "/more", label: "More" }} actions={<PrintButton />} />
      <section aria-label="Student ID card" className="max-w-sm rounded-md border border-edge p-6">
        <p className="mb-4 text-lg font-semibold text-ink">{institution??"Sample College"}</p>
        <div className="mb-4 flex items-center gap-4">
          <span aria-hidden className="flex size-16 items-center justify-center rounded-md bg-surface text-xl font-semibold">{initials}</span>
          <div>
            <p className="text-lg font-semibold">{student.name}</p>
            <p className="text-muted">{student.college_id}</p>
          </div>
        </div>
        <Details items={[["Program", student.program], ["Batch", student.batch], ["Blood group", student.blood_group], ["Valid until", fmtFullDate(student.valid_until)],
          ["Emergency", contacts[0] ? `${contacts[0].name}, ${contacts[0].phone}` : "Not added"]]} />
      </section>
      <p className="mt-4 max-w-sm text-sm text-muted">Sample card. It has no scannable code or photo, and is not proof of identity.</p>
    </>
  );
}
