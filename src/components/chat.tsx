import { MessageCircle } from "lucide-react";
import Link from "next/link";
import { chatPreview } from "@/features/data";

/** The latest conversation with faculty or a mentor, from real messages. Lives in the sidebar. */
export async function ChatCard() {
  const { talking, bubbles } = await chatPreview();
  return (
    <section aria-label="Chat" className="rounded-lg bg-card p-3 text-ink">
      <h2 className="flex items-center gap-2 font-bold"><MessageCircle size={18} strokeWidth={1.75} aria-hidden /> Chat</h2>
      {talking ? (
        <>
          <p className="text-sm text-muted">{talking.name}</p>
          <ul className="mt-2 flex flex-col gap-2">
            {bubbles.slice(-2).map((m) => (
              <li key={m.id} className={`flex ${m.from_student ? "justify-end" : "justify-start"}`}>
                <p className={`max-w-[90%] rounded-lg px-3 py-1.5 text-sm ${m.from_student ? "bg-lime on-lime" : "bg-field"}`}><span className="line-clamp-2">{m.body}</span></p>
              </li>
            ))}
          </ul>
          <Link href={`/more/messages/${talking.id}`} className="mt-3 flex h-11 items-center rounded-full border border-line bg-card px-4 text-sm text-muted hover:border-edge">Reply to {talking.name.replace(/^(Prof|Dr)\.\s*/, "")}…</Link>
        </>
      ) : (
        <Link href="/more/messages" className="mt-2 flex h-11 items-center rounded-full border border-line bg-card px-4 text-sm text-muted hover:border-edge">No messages yet</Link>
      )}
    </section>
  );
}
