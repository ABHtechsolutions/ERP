import {dataMode} from "@/lib/data/mode";
import {SharedResults} from "@/features/portal/screens";
import type { Metadata } from "next";
import { PrintButton } from "@/components/client";
import { Details, List, PageHeader, Row, Section } from "@/components/ui";
import { load, sortBy } from "@/features/data";
import { requireStudent } from "@/lib/auth";
import { cgpa, sgpa } from "@/lib/domain/academics";

export const metadata: Metadata = { title: "Transcript" };

export default async function Transcript() {
  if(dataMode() === "fastapi")return <SharedResults/>;
  const [{ student }, results] = await Promise.all([requireStudent(), load("results")]);
  const semesters = [...new Set(results.map((r) => r.semester))].sort((a, b) => a - b);
  return (
    <>
      <PageHeader title="Unofficial transcript" subtitle="Sample document, not valid as proof" back={{ href: "/more/alumni", label: "Graduation" }} actions={<PrintButton />} />
      <div className="mb-6"><Details items={[["Name", student.name], ["College ID", student.college_id], ["Program", student.program], ["CGPA", String(cgpa(results) ?? "-")]]} /></div>
      {semesters.map((semester) => (
        <Section key={semester} title={`Semester ${semester} · SGPA ${sgpa(results, semester) ?? "-"}`}>
          <List>{sortBy(results.filter((r) => r.semester === semester), (r) => r.course_code).map((r) => (
            <Row key={r.id} title={`${r.course_code} ${r.course_name}`} meta={`${r.credits} credits`} figure={r.grade} />
          ))}</List>
        </Section>
      ))}
    </>
  );
}
