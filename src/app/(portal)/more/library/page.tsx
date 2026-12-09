import { ExternalLink } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { ActionButton } from "@/components/client";
import { button, ListOr, PageHeader, Row, Section, Status } from "@/components/ui";
import { byId, load, sortBy } from "@/features/data";
import { dataMode } from "@/lib/data/mode";
import { studentApi } from "@/lib/portal/student-api";
import { systemDb } from "@/lib/data";
import { dayKey, fmtDate } from "@/lib/domain/dates";
import { libraryFine, rupees } from "@/lib/domain/money";

export const metadata: Metadata = { title: "Library" };

export default async function Library({ searchParams }: { searchParams: Promise<{ q?: string }> }) {
  const q = ((await searchParams).q ?? "").trim().slice(0, 80).toLowerCase();
  const [books, loans, reservations, resources] = await Promise.all([load("books"), load("loans"), load("reservations"), load("e_resources")]);
  // Only counts of copies on loan are used, not who has them.
  const availability=dataMode() === "fastapi" ? new Map((await studentApi<{books:Array<{id:string;available:number}>}>("/me/library")).books.map(b=>[b.id,b.available])) : null;
  const out = (dataMode() === "fastapi" ? [] : await systemDb().list("loans", { returned_at: null })).reduce((map, l) => map.set(l.book_id, (map.get(l.book_id) ?? 0) + 1), new Map<string, number>());
  const book = byId(books);
  const today = dayKey();
  const issued = sortBy(loans.filter((l) => !l.returned_at), (l) => l.due_date);
  const held = new Set([...issued.map((l) => l.book_id), ...reservations.map((r) => r.book_id)]);
  const found = sortBy(books.filter((b) => !q || `${b.title} ${b.author} ${b.isbn}`.toLowerCase().includes(q)), (b) => b.title);

  return (
    <>
      <PageHeader title="Library" back={{ href: "/more", label: "More" }} />
      <Section title="Issued to you">
        <ListOr items={issued} empty="No books issued" render={(l) => {
          const fine = dataMode() === "fastapi" ? 0 : libraryFine(l.due_date, today);
          return (
            <Row key={l.id} title={book.get(l.book_id)?.title} meta={`Renewed ${l.renewals} of 2 times`}
              status={fine ? <Status tone="red">Overdue since {fmtDate(l.due_date)} · Fine so far {rupees(fine)}</Status> : <Status tone="amber">Due {fmtDate(l.due_date)}</Status>}>
              {!fine && l.renewals < 2 && <ActionButton action="renewLoan" id={l.id}>Renew</ActionButton>}
            </Row>
          );
        }} />
        <Link href="/fees" className={button.text}>Fines on your account are under Fees</Link>
      </Section>

      <Section title="Reservations">
        <ListOr items={reservations} empty="No reservations" render={(r) => (
          <Row key={r.id} title={book.get(r.book_id)?.title} meta={`Reserved ${fmtDate(r.created_at)}`}>
            <ActionButton action="cancelReservation" id={r.id} variant="text">Cancel reservation</ActionButton>
          </Row>
        )} />
      </Section>

      <Section title="Search books">
        <form role="search" action="/more/library" className="mb-4 flex max-w-md gap-2">
          <label htmlFor="q" className="sr-only">Title, author or ISBN</label>
          <input id="q" name="q" type="search" defaultValue={q} placeholder="Title, author or ISBN" className="h-12 min-w-0 flex-1 rounded-full border border-edge bg-field px-5" />
          <button type="submit" className={button.secondary}>Search</button>
        </form>
        <ListOr items={found} empty="No books match" render={(b) => {
          const free = availability?.get(b.id) ?? Math.max(0, b.copies - (out.get(b.id) ?? 0));
          return (
            <Row key={b.id} title={b.title} meta={`${b.author} · Shelf ${b.shelf}`}
              status={free ? <Status tone="green">{free} of {b.copies} available</Status> : <Status tone="red">All copies issued</Status>}>
              {!held.has(b.id) && <ActionButton action="reserveBook" id={b.id} variant="text">Reserve</ActionButton>}
            </Row>
          );
        }} />
      </Section>

      <Section title="E-resources">
        <ListOr items={resources} empty="No e-resources listed" render={(r) => (
          <Row key={r.id} title={r.title} meta={`${r.kind} · ${r.description}`}>
            <a href={r.url} target="_blank" rel="noreferrer" className={button.text}><ExternalLink size={20} strokeWidth={1.5} aria-hidden /> Open</a>
          </Row>
        )} />
      </Section>
    </>
  );
}
