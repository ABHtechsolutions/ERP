import {dataMode} from "@/lib/data/mode";
import {studentApi,type PublishedResult} from "@/lib/portal/student-api";
import type { Metadata } from "next";
import { PrintButton } from "@/components/client";
import { Empty, PageHeader, Section } from "@/components/ui";
import { dashboardLoad as load } from "@/features/data";
import { requireStudent } from "@/lib/auth";
import { cgpa } from "@/lib/domain/academics";

export const metadata: Metadata = { title: "Résumé" };

export default async function Resume() {
  const [{ student,institution }, profiles, results] = await Promise.all([requireStudent(), load("career_profiles"), load("results")]);
  const p = profiles[0];
  const published=dataMode() === "fastapi"?await studentApi<PublishedResult[]>("/me/results"):null;
  const points=published?(published[0]?.cgpa??null):cgpa(results);
  return (
    <>
      <PageHeader title="Résumé" back={{ href: "/more/placements", label: "Placements" }} actions={p && <PrintButton />} />
      {!p ? <Empty title="No career profile yet" /> : (
        <article className="max-w-xl break-words">
          <h2 className="text-xl font-semibold">{student.name}</h2>
          <p>{p.headline}</p>
          <p className="mb-6 text-muted">{student.email} · {student.phone}</p>
          <Section title="Education"><p>{student.program}, {institution??"Sample College"}, {student.batch}. CGPA {points ?? "-"}.</p></Section>
          <Section title="Skills"><p>{p.skills}</p></Section>
          {p.projects && <Section title="Projects"><p className="whitespace-pre-line">{p.projects}</p></Section>}
          {p.links && <Section title="Links"><p>{p.links}</p></Section>}
        </article>
      )}
    </>
  );
}
