import Link from "next/link";
import { randomUUID } from "node:crypto";
import { button, Section } from "@/components/ui";
import { sessionPath } from "./backend";
import {
  applyOpening, libraryAction, requestAlumni, respondCareerOffer, saveCareerProfile, sendStudentMessage,
} from "./actions";

type LibraryData = {
  books: { id: string; title: string; author: string; isbn: string; shelf: string; copies: number; available: number }[];
  loans: { id: string; book_id: string; title: string; due_on: string; renewals: number; overdue: boolean }[];
  reservations: { id: string; book_id: string; title: string }[];
  resources: { id: string; title: string; url: string; description: string }[];
};

type CareerData = {
  openings: { id: string; title: string; company: string; kind: string; location: string; pay: string; description: string;
    closes_at: string; min_cgpa: number | string; eligible: boolean; application_status: string | null }[];
  interviews: { id: string; title: string; company: string; starts_at: string; mode: string; place: string }[];
  offers: { id: string; title: string; company: string; pay: string; respond_by: string; status: string; can_respond: boolean }[];
  profile: { headline: string; skills: string; projects: string; links: string } | null;
};

type AlumniData = {
  clearances: { id: string; department: string; status: string; note: string | null }[];
  mentors: { id: string; name: string; department: string; about: string; request_status: string | null }[];
};

type Contact = { id: string; name: string; roles: string[] };
type Thread = { contact: Contact; messages: { id: string; from_student: boolean; body: string; sent_at: string }[] };
const chatUrl = sessionPath + "?view=chat";
const dateTime = (value: string) => new Intl.DateTimeFormat("en-IN", {
  dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kolkata",
}).format(new Date(value));
const status = (value: string) => value.replaceAll("_", " ");
const itemClass = "mb-3 rounded-lg border border-line p-3";
const fieldClass = "block w-full rounded border border-line p-2";

export function LibraryView({ data, query }: { data: LibraryData; query: string }) {
  return <>
    <Section title="Issued to you">
      {!data.loans.length && <p>No active loans.</p>}
      {data.loans.map(row => <article className={itemClass} key={row.id}><strong>{row.title}</strong>
        <p>{row.overdue ? "Overdue since" : "Due"} {row.due_on} · {row.renewals} of 2 renewals used</p>
        {!row.overdue && row.renewals < 2 && <form action={libraryAction.bind(null, "renew", row.id)}>
          <button className={button.secondary}>Renew loan</button></form>}
      </article>)}
    </Section>
    <Section title="Reservations">
      {!data.reservations.length && <p>No reservations.</p>}
      {data.reservations.map(row => <article className={itemClass} key={row.id}><strong>{row.title}</strong>
        <form action={libraryAction.bind(null, "cancel", row.id)}>
          <button className={button.secondary}>Cancel reservation</button></form>
      </article>)}
    </Section>
    <Section title="Search books">
      <form action={sessionPath} role="search" className="mb-4 flex flex-wrap gap-2">
        <input type="hidden" name="view" value="library" />
        <label>Title, author or ISBN <input className={fieldClass} type="search" name="q" maxLength={80} defaultValue={query} /></label>
        <button className={button.secondary}>Search</button>
      </form>
      {!data.books.length && <p>No books match.</p>}
      {data.books.map(row => <article className={itemClass} key={row.id}><strong>{row.title}</strong>
        <p>{row.author} · ISBN {row.isbn} · Shelf {row.shelf}</p><p>{row.available} of {row.copies} available</p>
        {!data.reservations.some(item => item.book_id === row.id) && !data.loans.some(item => item.book_id === row.id) && <form action={libraryAction.bind(null, "reserve", row.id)}>
          <button className={button.secondary}>Reserve book</button></form>}
      </article>)}
    </Section>
    <Section title="E-resources">
      {!data.resources.length && <p>No electronic resources listed.</p>}
      {data.resources.map(row => <article className={itemClass} key={row.id}>
        <a className={button.text} href={row.url} target="_blank" rel="noreferrer">{row.title}</a><p>{row.description}</p>
      </article>)}
    </Section>
  </>;
}

export function PlacementsView({ data }: { data: CareerData }) {
  return <>
    <Section title="Offers">
      {!data.offers.length && <p>No offers.</p>}
      {data.offers.map(row => <article className={itemClass} key={row.id}><strong>{row.title} · {row.company}</strong>
        <p>{row.pay} · Reply by {row.respond_by} · {status(row.status)}</p>
        {row.can_respond && <form action={respondCareerOffer.bind(null, row.id)} className="flex flex-wrap gap-2">
          <label>Offer decision <select name="outcome" required defaultValue=""><option value="" disabled>Choose a decision</option>
            <option value="accepted">Accept</option><option value="declined">Decline</option></select></label>
          <button className={button.secondary}>Save offer decision</button></form>}
      </article>)}
    </Section>
    <Section title="Interviews">
      {!data.interviews.length && <p>No interviews scheduled.</p>}
      {data.interviews.map(row => <article className={itemClass} key={row.id}><strong>{row.title} · {row.company}</strong>
        <p>{dateTime(row.starts_at)} · {row.mode} · {row.place}</p></article>)}
    </Section>
    <Section title="Openings">
      {!data.openings.length && <p>No openings.</p>}
      {data.openings.map(row => <article className={itemClass} key={row.id}><strong>{row.title} · {row.company}</strong>
        <p>{row.kind} · {row.location} · {row.pay} · Minimum CGPA {row.min_cgpa}</p>
        <p>{row.description}</p><p>Closes {dateTime(row.closes_at)}</p>
        {row.application_status ? <p>Application: {status(row.application_status)}</p> : row.eligible
          ? <form action={applyOpening.bind(null, row.id)}><button className={button.secondary}>Apply for opening</button></form>
          : <p>Applications closed or eligibility requirements unmet.</p>}
      </article>)}
    </Section>
    <Section title="Career profile">
      <form action={saveCareerProfile} className="grid gap-3">
        <label>Headline <input className={fieldClass} name="headline" defaultValue={data.profile?.headline} maxLength={200} /></label>
        {(["skills","projects","links"] as const).map(key => <label key={key}>{key.charAt(0).toUpperCase() + key.slice(1)}
          <textarea className={fieldClass} name={key} defaultValue={data.profile?.[key]} maxLength={2000} /></label>)}
        <button className={button.primary}>Save career profile</button>
      </form>
    </Section>
  </>;
}

export function AlumniView({ data }: { data: AlumniData }) {
  return <>
    <Section title="Graduation clearance">
      {!data.clearances.length && <p>Clearance has not started.</p>}
      {data.clearances.map(row => <article className={itemClass} key={row.id}><strong>{row.department} · {status(row.status)}</strong>
        {row.note && <p>{row.note}</p>}</article>)}
      <Link className={button.text} href={sessionPath + "?view=documents"}>Request student documents</Link>
    </Section>
    <Section title="Transcript">
      <a className={button.text} href={sessionPath + "/file?file=transcript"}>Download published transcript</a>
    </Section>
    <Section title="Alumni mentor network">
      {!data.mentors.length && <p>No alumni mentors listed.</p>}
      {data.mentors.map(row => <article className={itemClass} key={row.id}><strong>{row.name} · {row.department}</strong><p>{row.about}</p>
        {row.request_status ? <p>Request: {status(row.request_status)}</p> :
          <form action={requestAlumni.bind(null, row.id)} className="grid gap-2">
            <label>Message to mentor <textarea className={fieldClass} name="message" maxLength={2000} required /></label>
            <button className={button.secondary}>Request alumni mentor</button>
          </form>}
      </article>)}
    </Section>
  </>;
}

export function ChatView({ data }: { data: { contacts: Contact[] } | Thread }) {
  if ("contacts" in data) return <Section title="Faculty and mentors">
    {!data.contacts.length && <p>No assigned chat contacts.</p>}
    <ul>{data.contacts.map(contact => <li key={contact.id} className={itemClass}>
      <Link className={button.text} href={chatUrl + "&id=" + encodeURIComponent(contact.id)}>{contact.name}</Link>
      <p>{contact.roles.map(status).join(", ")}</p>
    </li>)}</ul>
  </Section>;
  return <Section title={data.contact.name}>
    <Link className={button.text} href={chatUrl}>All conversations</Link>
    {!data.messages.length && <p>No messages yet.</p>}
    <ul>{data.messages.map(message => <li className={itemClass} key={message.id}>
      <strong>{message.from_student ? "You" : data.contact.name}</strong> · {dateTime(message.sent_at)}
      <p className="whitespace-pre-wrap">{message.body}</p>
    </li>)}</ul>
    <form action={sendStudentMessage.bind(null, data.contact.id, randomUUID())} className="grid gap-2">
      <label>Chat message <textarea className={fieldClass} name="body" maxLength={2000} required /></label>
      <button className={button.primary}>Send message</button>
    </form>
  </Section>;
}
