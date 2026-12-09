import { dataMode } from "@/lib/data/mode";
import { SharedResults } from "@/features/portal/screens";
import type { Metadata } from "next";
import Link from "next/link";
import { Metric, SegMeter } from "@/components/charts";
import { ActionForm, PrintButton } from "@/components/client";
import { Buddy, type Tip } from "@/components/pixel";
import { Disclosure, Empty, List, ListOr, PageHeader, Row, Section, Stats, Status } from "@/components/ui";
import { byId, currentCourses, load } from "@/features/data";
import { cgpa, sgpa } from "@/lib/domain/academics";
import { REVALUATION_FEE, rupees } from "@/lib/domain/money";

export const metadata: Metadata = { title: "Results" };

export default async function Results({ searchParams }: { searchParams: Promise<{ view?: string }> }) {
  if(dataMode() === "fastapi")return <SharedResults/>;
  const view = (await searchParams).view === "semesters" ? "semesters" : "subjects";
  const [results, marks, revaluations, courses] = await Promise.all([load("results"), load("internal_marks"), load("revaluations"), currentCourses()]);
  const semesters = [...new Set(results.map((r) => r.semester))].sort((a, b) => b - a);
  const requested = new Set(revaluations.map((r) => r.result_id));
  const revaluable = results.filter((r) => r.semester === semesters[0] && !requested.has(r.id));
  const result = byId(results);
  const passed = new Map(results.filter((r) => r.grade_points > 0).map((r) => [r.course_code, r.credits]));
  const figures = [
    { label: "CGPA", value: cgpa(results) ?? "None", note: "10-point, weighted by credits" },
    { label: semesters.length ? `Semester ${semesters[0]} SGPA` : "SGPA", value: (semesters.length ? sgpa(results, semesters[0]) : null) ?? "None", note: "Latest published" },
    { label: "Credits passed", value: [...passed.values()].reduce((sum, c) => sum + c, 0), note: `${passed.size} ${passed.size === 1 ? "course" : "courses"}` },
  ];

  const latest = semesters.length ? sgpa(results, semesters[0]) : null;
  const before = semesters.length > 1 ? sgpa(results, semesters[1]) : null;
  const tips: Tip[] = [
    { text: `SGPA is your score for one semester. CGPA is the average of all semesters so far, weighted by credits. Both are out of 10.${cgpa(results) !== null ? ` Your CGPA is ${cgpa(results)}.` : ""}` },
    ...(latest !== null ? [{ text: before !== null
      ? `Semester ${semesters[0]} SGPA is ${latest}, ${Number(latest) < Number(before) ? "down" : "up"} ${Math.abs(Number(latest) - Number(before)).toFixed(2)} from semester ${semesters[1]} (${before}).`
      : `Semester ${semesters[0]} SGPA is ${latest}.` }] : []),
    ...(revaluable.length ? [{ text: `If a semester ${semesters[0]} mark looks wrong you can ask for revaluation, which costs ${rupees(REVALUATION_FEE)}. The form is further down this page.` }] : []),
  ];

  const latestSem = semesters[0];
  const cards = view === "subjects"
    ? results.filter((r) => r.semester === latestSem && r.exam_type === "regular").sort((a, b) => a.course_code.localeCompare(b.course_code))
      .map((r) => ({ key: r.id, title: r.course_name, aside: <span className="rounded-full bg-lime px-3 py-1 text-sm font-semibold on-lime">{r.grade}</span>, value: r.grade_points, caption: `${r.course_code} · ${r.credits} credits` }))
    : [...semesters].reverse().map((sem) => ({ key: String(sem), title: `Semester ${sem}`, aside: undefined, value: Number(sgpa(results, sem) ?? 0), caption: `${results.filter((r) => r.semester === sem).length} courses` }));

  return (
    <>
      <PageHeader title="Results" back={{ href: "/academics", label: "Academics" }} actions={<PrintButton />} />
      <div className="mb-8"><Buddy persona="sage" tips={tips} /></div>
      <Stats items={figures} />

      {results.length > 0 && (
        <section aria-label="Grades graph" className="mb-8 rounded-xl bg-card p-6 motion-safe:animate-rise sm:p-8">
          <div className="flex flex-wrap items-start justify-between gap-4 border-b border-line pb-5">
            <div>
              <p className="text-sm font-semibold tracking-widest text-muted uppercase">Grades</p>
              <p className="mt-1 text-4xl font-light tabular-nums">{cgpa(results) ?? "None"}<span className="ml-2 text-2xl">CGPA</span></p>
            </div>
            <nav aria-label="Graph view" className="flex gap-1">
              {([["subjects", "Subjects"], ["semesters", "Semesters"]] as const).map(([key, label]) => (
                <Link key={key} href={key === "subjects" ? "/academics/results" : "/academics/results?view=semesters"} scroll={false} aria-current={view === key ? "page" : undefined}
                  className={`flex min-h-11 items-center rounded-full px-4 text-sm font-semibold tracking-wider uppercase ${view === key ? "bg-night text-white" : "text-muted hover:bg-ink/5"}`}>{label}</Link>
              ))}
            </nav>
          </div>
          <div className="grid items-stretch gap-4 pt-6 md:grid-cols-2 xl:grid-cols-3">
            {cards.map((c, i) => (
              <div key={c.key} className="rounded-lg bg-field p-5 motion-safe:animate-rise" style={{ animationDelay: `${i * 70}ms` }}>
                <Metric title={c.title} aside={c.aside} meter={<SegMeter value={c.value} max={10} delay={i * 100} label={`${c.title}: ${c.value} out of 10`} />} figure={c.value} unit="/ 10" caption={c.caption} />
              </div>
            ))}
          </div>
          <p className="mt-4 text-sm text-muted">{view === "subjects" ? `Grade points for each Semester ${semesters[0]} course, out of 10.` : "SGPA for each semester, out of 10. Earlier semesters first."}</p>
        </section>
      )}

      <Section title="Internal marks, this semester">
        <ListOr items={courses.filter((c) => marks.some((m) => m.course_id === c.id))} empty="No internal marks published" render={(c) => (
          <Row key={c.id} title={c.name} meta={marks.filter((m) => m.course_id === c.id).map((m) => `${m.component}: ${m.marks} of ${m.max_marks}`).join(" · ")} />
        )} />
      </Section>

      {semesters.length === 0 && <Empty title="No semester results yet" />}
      {semesters.map((semester) => (
        <Section key={semester} title={`Semester ${semester} · SGPA ${sgpa(results, semester) ?? "-"}`}>
          <List>
            {results.filter((r) => r.semester === semester).map((r) => (
              <Row key={r.id} title={r.course_name} meta={`${r.course_code} · ${r.credits} credits${r.exam_type === "supplementary" ? " · Supplementary" : ""}`}
                status={r.grade_points === 0 ? <Status tone="red">Not passed</Status> : undefined} figure={r.grade} />
            ))}
          </List>
        </Section>
      ))}

      <Section title="Revaluation">
        {revaluations.length > 0 && (
          <List>{revaluations.map((r) => <Row key={r.id} title={result.get(r.result_id)?.course_name} meta={r.reason}
            status={<Status tone={r.status === "approved" ? "green" : r.status === "rejected" ? "red" : "amber"}>{r.status === "pending" ? "Under review" : r.status}</Status>} />)}</List>
        )}
        {revaluable.length > 0 && (
          <Disclosure label={`Request revaluation (fee ${rupees(REVALUATION_FEE)})`}>
            <ActionForm form="revaluation" options={{ resultId: revaluable.map((r) => ({ value: r.id, label: `${r.course_name} (${r.grade})` })) }} />
          </Disclosure>
        )}
      </Section>
    </>
  );
}
