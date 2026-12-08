import type { Metadata } from "next";
import { List, PageHeader, Row } from "@/components/ui";
import { load, sortBy, time } from "@/features/data";

export const metadata: Metadata = { title: "Messages" };

export default async function Messages() {
  const [contacts, messages] = await Promise.all([load("contacts"), load("messages")]);
  return (
    <>
      <PageHeader title="Messages" subtitle="Faculty and your mentor" back={{ href: "/more", label: "More" }} />
      <List>
        {sortBy(contacts.filter((c) => c.role !== "alumni"), (c) => (c.role === "mentor" ? "" : c.name)).map((c) => {
          const last = sortBy(messages.filter((m) => m.contact_id === c.id), (m) => time(m.sent_at)).at(-1);
          return <Row key={c.id} href={`/more/messages/${c.id}`} title={c.name} meta={last ? `${last.from_student ? "You: " : ""}${last.body}` : c.about} />;
        })}
      </List>
    </>
  );
}
