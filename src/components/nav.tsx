"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Glyph, type IconName } from "@/components/icons";

/** The eight sections. The sidebar shows all of them; the phone's bottom bar shows the five marked as tabs. */
export const items: { href: string; label: string; icon: IconName; tab: boolean }[] = [
  { href: "/", label: "Home", icon: "home", tab: true },
  { href: "/academics", label: "Academics", icon: "book", tab: true },
  { href: "/assignments", label: "Assignments", icon: "box", tab: true },
  { href: "/fees", label: "Fees", icon: "coin", tab: true },
  { href: "/academics/timetable", label: "Timetable", icon: "calendar", tab: false },
  { href: "/more/campus", label: "Community", icon: "building", tab: false },
  { href: "/more/messages", label: "Messages", icon: "mail", tab: false },
  { href: "/more", label: "More", icon: "grid", tab: true },
];

/** The longest address that matches wins, so Timetable is not also Academics. */
export const current = (path: string, list: typeof items) => {
  if (path === "/" || path === "/search" || path === "/notifications") return "/";
  return list.filter((i) => i.href !== "/" && (path === i.href || path.startsWith(`${i.href}/`))).sort((a, b) => b.href.length - a.href.length)[0]?.href;
};

/** The bar at the foot of phones and small tablets. */
export function BottomBar() {
  const tabs = items.filter((i) => i.tab);
  const tab = current(usePathname(), tabs);
  return (
    <nav aria-label="Main" style={{ backgroundColor: "var(--glass-bar)" }} className="no-print fixed inset-x-2 bottom-2 z-20 rounded-xl glass-soft lg:hidden">
      <ul className="grid h-[4.5rem] grid-cols-5">
        {tabs.map(({ href, label, icon }) => {
          const on = tab === href;
          return (
            <li key={href} className="flex">
              <Link href={href} aria-current={on ? "page" : undefined}
                className={`flex flex-1 flex-col items-center justify-center gap-1 rounded-lg text-[12px] tracking-tight ${on ? "font-semibold text-ink" : "text-muted"}`}>
                <span className={`flex size-9 items-center justify-center rounded-xl ${on ? "bg-night text-white ring-2 ring-lime/70 motion-safe:animate-pop" : ""}`}>
                  <Glyph name={icon} size={on ? 26 : 24} />
                </span>
                {label}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
