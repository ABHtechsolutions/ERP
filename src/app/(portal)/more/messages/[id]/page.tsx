import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { ActionForm } from "@/components/client";
import { Empty, PageHeader } from "@/components/ui";
import { load, sortBy, time } from "@/features/data";
import { fmtDateTime } from "@/lib/domain/dates";

export const metadata: Metadata = { title: "Conversation" };

export default async function Conversation({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const [contacts, messages] = await Promise.all([load("contacts"), load("messages")]);
  const contact = contacts.find((c) => c.id === id && c.role !== "alumni");
  if (!contact) notFound();
  const thread = sortBy(messages.filter((m) => m.contact_id === id), (m) => time(m.sent_at));
  return (
    <>
      <PageHeader title={contact.name} subtitle={contact.about} back={{ href: "/more/messages", label: "Messages" }} />
      {thread.length === 0 && <div className="mb-6"><Empty title="No messages yet" /></div>}
      <ol className="mb-6 flex max-w-xl flex-col gap-4">
        {thread.map((m) => (
          <li key={m.id} className={`rounded-md border p-3 ${m.from_student ? "ml-8 border-line bg-surface" : "mr-8 border-line"}`}>
            <p className="text-sm text-muted">{m.from_student ? "You" : contact.name} · {fmtDateTime(m.sent_at)}</p>
            <p className="break-words">{m.body}</p>
          </li>
        ))}
      </ol>
      <ActionForm form="message" hidden={{ contactId: contact.id }} />
    </>
  );
}
