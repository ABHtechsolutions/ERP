import { ArrowUpRight } from "lucide-react";
import Link from "next/link";
import { Glyph, type IconName } from "@/components/icons";

/** A picture for each place, by the last part of its address. */
export const symbols: Record<string, IconName> = {
  timetable: "calendar", courses: "book", attendance: "check", results: "medal", notices: "megaphone", calendar: "calendar",
  quizzes: "quiz", exams: "exam", registration: "form",
  profile: "person", "id-card": "idcard", settings: "gear", scholarships: "gift", requests: "request", documents: "folder",
  messages: "mail", discussions: "chat", meetings: "camera", help: "lifebuoy", library: "books", hostel: "hotel",
  transport: "bus", campus: "ticket", feedback: "star", placements: "case", alumni: "cap",
};

const TileIcon = ({ icon, alert }: { icon: IconName; alert?: boolean }) => <Glyph name={icon} size={28} chip={alert ? "dark" : true} className="mb-4" />;

export type Tile = { href: string; title: string; meta?: string; chip?: string; alert?: boolean };

/** A contents page: places to go, with anything real that is waiting there as a small tag. */
export function Tiles({ items }: { items: Tile[] }) {
  // Most urgent first: places with something to act on, then places with news, then the rest in their given order.
  const rank = (t: Tile) => (t.alert ? 0 : t.chip ? 1 : 2);
  const sorted = items.map((t, i) => ({ t, i })).sort((a, b) => rank(a.t) - rank(b.t) || a.i - b.i).map(({ t }) => t);
  return (
    <ul className="stagger grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
      {sorted.map(({ href, title, meta, chip, alert }) => (
        <li key={href}>
          <Link href={href} className={`soft hover-rise group flex h-full min-h-40 flex-col rounded-xl p-5 ${alert ? "bg-night text-white ring-1 ring-lime/60 **:focus-visible:outline-white" : "bg-card hover:bg-surface"}`}>
            <TileIcon icon={symbols[href.split("/").at(-1) ?? ""] ?? "star"} alert={alert} />
            <span className="block text-lg font-bold">{title}</span>
            {meta && <span className={`block text-sm ${alert ? "text-night-muted" : "text-muted group-hover:text-ink"}`}>{meta}</span>}
            <span className="mt-auto flex items-center justify-between gap-3 pt-5">
              {chip ? <span className={`rounded-full px-3 py-1 text-sm font-semibold ${alert ? "bg-lime on-lime" : "bg-field"}`}>{chip}</span> : <span />}
              <span aria-hidden className={`flex size-11 items-center justify-center rounded-full ${alert ? "bg-night-soft" : "bg-field"} motion-safe:transition-transform motion-safe:group-hover:translate-x-1`}>
                <ArrowUpRight size={20} strokeWidth={1.75} />
              </span>
            </span>
          </Link>
        </li>
      ))}
    </ul>
  );
}
