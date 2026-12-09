"use client";
import { ChevronRight, LogOut, Minus, PanelLeftClose, PanelLeftOpen, Plus } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState, useTransition } from "react";
import { Glyph, type IconName } from "@/components/icons";
import { current, items } from "@/components/nav";
import { symbols } from "@/components/tiles";
import { logout } from "@/features/actions";

const pill = "glass-soft flex h-11 items-center rounded-full text-sm font-semibold hover:bg-card motion-safe:transition-colors motion-safe:duration-200";
const round = `${pill} relative size-11 justify-center`;

/** The server's clock to start with, so the first render matches on both sides; then the browser's, every second. */
function useNow(start: number) {
  const [now, setNow] = useState(start);
  useEffect(() => {
    const tick = () => setNow(Date.now());
    const first = setTimeout(tick, 0);
    const every = setInterval(tick, 1000);
    return () => { clearTimeout(first); clearInterval(every); };
  }, []);
  return now;
}

const two = (n: number) => String(n).padStart(2, "0");

function Brand({ className = "", institution="Sample College" }: { className?: string;institution?:string }) {
  return (
    <Link href="/" className={`flex h-11 items-center gap-3 rounded-md pr-2 text-lg font-bold ${className}`}>
      <Glyph name="cap" size={30} />
      <span className="max-[440px]:sr-only">{institution}</span>
    </Link>
  );
}

/** What opens under a section while you are in it, like the indented list in a file tree. */
const kids: Record<string, { href: string; label: string }[]> = {
  "/academics": [
    { href: "/academics/courses", label: "Courses" }, { href: "/academics/attendance", label: "Attendance" }, { href: "/academics/results", label: "Results" },
    { href: "/academics/notices", label: "Announcements" }, { href: "/academics/calendar", label: "Calendar" }, { href: "/academics/quizzes", label: "Quizzes" },
    { href: "/academics/exams", label: "Exams" }, { href: "/academics/registration", label: "Registration" },
  ],
  "/more": [
    { href: "/more/profile", label: "Profile" }, { href: "/more/discussions", label: "Discussions" }, { href: "/more/library", label: "Library" },
    { href: "/more/placements", label: "Placements" }, { href: "/more/help", label: "Help" },
  ],
};

/** The label that appears beside a rail icon on hover or keyboard focus. */
const Tip = ({ children }: { children: React.ReactNode }) => (
  <span aria-hidden className="pointer-events-none absolute left-full z-30 ml-3 hidden rounded-full bg-night px-3 py-1.5 text-sm font-semibold whitespace-nowrap text-white group-hover:block group-focus-visible:block">{children}</span>
);

const under = (path: string, href: string) => path === href || path.startsWith(`${href}/`);

type Leaf = { href: string; label: string; icon: IconName };
type Group = { label: string; icon: IconName; children: Leaf[] };
type Entry = Leaf | Group;
const isGroup = (e: Entry): e is Group => "children" in e;
const leaf = (href: string, label: string, icon?: IconName): Leaf => ({ href, label, icon: icon ?? symbols[href.split("?")[0].split("/").at(-1) ?? ""] ?? "star" });
const group = (label: string, icon: IconName, slugs: [string, string][]): Group => ({ label, icon, children: slugs.map(([slug, text]) => leaf(`/more/${slug}`, text)) });

/** What the second panel lists for each section on the rail: real pages, with the longer lists folded into groups you open with a plus. */
const panels: Record<string, { title: string; entries: Entry[] }> = {
  "/": { title: "Dashboard", entries: [leaf("/", "Overview", "grid"), leaf("/notifications", "Notifications", "bell"), leaf("/search", "Search", "search")] },
  "/academics": { title: "Academics", entries: [
    leaf("/academics", "Overview", "grid"), leaf("/academics/courses", "Courses"), leaf("/academics/attendance", "Attendance"), leaf("/academics/results", "Results"),
    leaf("/academics/notices", "Announcements"), leaf("/academics/calendar", "Calendar"), leaf("/academics/quizzes", "Quizzes"), leaf("/academics/exams", "Exams"), leaf("/academics/registration", "Registration"),
  ] },
  "/assignments": { title: "Assignments", entries: [leaf("/assignments", "To submit", "box"), leaf("/assignments?tab=submitted", "Under review", "clock"), leaf("/assignments?tab=graded", "Graded", "medal")] },
  "/fees": { title: "Fees", entries: [leaf("/fees", "Dues", "coin"), leaf("/more/requests", "Requests"), leaf("/more/scholarships", "Scholarships")] },
  "/academics/timetable": { title: "Timetable", entries: [leaf("/academics/timetable", "Today", "clock"), leaf("/academics/timetable?view=week", "This week", "calendar"), leaf("/academics/exams", "Exam timetable"), leaf("/academics/calendar", "Academic calendar")] },
  "/more/campus": { title: "Community", entries: [leaf("/more/campus", "Events and clubs"), leaf("/more/discussions", "Discussions"), leaf("/more/meetings", "Meetings"), leaf("/more/feedback", "Feedback and surveys")] },
  "/more/messages": { title: "Messages", entries: [leaf("/more/messages", "Inbox"), leaf("/more/help", "Help and grievances")] },
  "/more": { title: "More", entries: [
    leaf("/more", "Overview", "grid"),
    group("Account", "person", [["profile", "Profile"], ["id-card", "Digital ID card"], ["settings", "Settings"]]),
    group("Services", "folder", [["scholarships", "Scholarships"], ["requests", "Requests"], ["documents", "Documents"], ["discussions", "Discussions"], ["meetings", "Meetings"], ["help", "Help"]]),
    group("Campus", "building", [["library", "Library"], ["hostel", "Hostel"], ["transport", "Transport"], ["campus", "Events and clubs"], ["feedback", "Feedback"]]),
    group("Career", "case", [["placements", "Placements"], ["alumni", "Alumni"]]),
  ] },
};

/** Your name, college and the ways out: profile, settings, help, sign out. Opens above the avatar and closes on Escape or a click elsewhere. */
function AccountMenu({ name, email, initials }: { name: string; email: string; initials: string }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const router = useRouter();
  const [pending, start] = useTransition();
  useEffect(() => {
    if (!open) return;
    const away = (e: PointerEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") { setOpen(false); trigger.current?.focus(); } };
    document.addEventListener("pointerdown", away);
    document.addEventListener("keydown", key);
    return () => { document.removeEventListener("pointerdown", away); document.removeEventListener("keydown", key); };
  }, [open]);
  const row = "flex min-h-11 items-center gap-3 rounded-lg px-3 text-sm hover:bg-surface";
  return (
    <div ref={box} className="relative">
      <button ref={trigger} type="button" aria-expanded={open} aria-controls="account-menu" aria-label={`Account menu, ${name}`} onClick={() => setOpen(!open)}
        className="relative flex size-12 items-center justify-center rounded-full bg-lime on-lime text-sm font-semibold ring-4 ring-card hover:bg-lime-deep">
        {initials}<span aria-hidden className="absolute right-0 bottom-0 size-3 rounded-full bg-green ring-2 ring-card" />
      </button>
      {open && (
        <div id="account-menu" className="soft absolute bottom-0 left-[calc(100%+0.75rem)] z-40 w-80 rounded-xl bg-card p-2 ring-1 ring-line motion-safe:animate-pop">
          <div className="flex items-center gap-3 border-b border-line p-3">
            <span aria-hidden className="flex size-10 shrink-0 items-center justify-center rounded-full bg-lime on-lime text-sm font-semibold">{initials}</span>
            <span className="min-w-0 leading-5"><span className="block truncate font-semibold">{name}</span><span className="block truncate text-sm text-muted">{email}</span></span>
          </div>
          <ul className="py-1">
            <li><Link href="/more/profile" onClick={() => setOpen(false)} className={row}><Glyph name="person" size={22} />View profile</Link></li>
            <li><Link href="/more/settings" onClick={() => setOpen(false)} className={row}><Glyph name="gear" size={22} />Account settings</Link></li>
            <li><Link href="/notifications" onClick={() => setOpen(false)} className={row}><Glyph name="bell" size={22} />Notifications</Link></li>
            <li><Link href="/more/help" onClick={() => setOpen(false)} className={row}><Glyph name="lifebuoy" size={22} />Help and grievances</Link></li>
          </ul>
          <div className="border-t border-line pt-1">
            <button type="button" disabled={pending} onClick={() => start(async () => { await logout(); router.replace("/login"); router.refresh(); })} className={`${row} w-full text-left`}>
              <LogOut size={18} strokeWidth={1.75} aria-hidden />{pending ? "Signing out…" : "Log out"}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

/**
 * Left navigation from laptops up, in two parts. The rail holds the sections as icons (the current one a solid square), with help, settings and your account at the foot.
 * Beside it a panel lists the pages of the current section; longer lists fold into groups opened with a plus. The panel can be tucked away,
 * leaving only the rail. The choice is kept in a cookie so the server draws it the same way next time.
 */
export function Sidebar({ counts, collapsed: start, name, email, initials, institution="Sample College" }: { counts: Record<string, number>; collapsed: boolean; name: string; email: string; initials: string;institution?:string }) {
  const path = usePathname();
  const query = useSearchParams();
  const [collapsed, setCollapsed] = useState(start);
  const [folded, setFolded] = useState<Record<string, boolean>>({});
  const toggle = () => {
    document.cookie = `sidebar=${collapsed ? "open" : "collapsed"}; path=/; max-age=31536000; samesite=lax`;
    setCollapsed(!collapsed);
  };
  const here = current(path, items) ?? "/";
  const panel = panels[here] ?? panels["/"];
  // A page is "here" when the address matches. A link with a query also needs the query; the plain link is here unless a sibling's query is showing.
  const all = panel.entries.flatMap((e) => (isGroup(e) ? e.children : [e]));
  const siblings = all.filter((l) => l.href.includes("?")).map((l) => l.href.split("?")[1].split("="));
  const active = (l: Leaf) => {
    const [to, q] = l.href.split("?");
    if (!(path === to || (to !== here && under(path, to)))) return false;
    if (q) { const [k, v] = q.split("="); return query.get(k) === v; }
    return !siblings.some(([k, v]) => query.get(k) === v);
  };
  const row = "group relative flex min-h-11 flex-1 items-center gap-3 rounded-lg px-3 text-[15px] motion-safe:transition-colors";
  const badge = (n: number) => n > 0 && <span className="ml-auto min-w-6 rounded-md bg-field px-1.5 text-center text-sm font-semibold ring-1 ring-edge/30">{n}<span className="sr-only"> waiting</span></span>;
  const Toggle = collapsed ? PanelLeftOpen : PanelLeftClose;
  const countFor = (href: string) => counts[href] ?? (href === "/notifications" ? counts["/notifications"] : 0);

  return (
    <aside aria-label="Sections" className="no-print soft sticky top-5 hidden h-[calc(100dvh-2.5rem)] shrink-0 rounded-2xl lg:flex">
      <div className="flex w-[4.75rem] shrink-0 flex-col items-center rounded-l-2xl bg-card py-4 ring-1 ring-line">
        <Link href="/" aria-label={`${institution} home`} className="flex size-12 items-center justify-center rounded-xl hover:bg-ink/5"><Glyph name="cap" size={32} /></Link>
        {collapsed && (
          <button type="button" onClick={toggle} aria-expanded={false} aria-label="Show the page list" className="mt-3 flex size-11 items-center justify-center rounded-xl text-muted hover:bg-ink/5 hover:text-ink">
            <Toggle size={20} strokeWidth={1.5} aria-hidden />
          </button>
        )}
        <nav aria-label="Main" className="mt-5 min-h-0 flex-1">
          <ul className="flex flex-col items-center gap-2 px-3 pb-2">
            {items.map(({ href, label, icon }) => {
              const on = here === href;
              const n = counts[href] ?? 0;
              return (
                <li key={href}>
                  <Link href={href} aria-current={on ? "page" : undefined} aria-label={n > 0 ? `${label}, ${n} waiting` : label}
                    className={`group relative flex size-12 items-center justify-center rounded-xl motion-safe:transition-colors ${on ? "bg-night text-white ring-2 ring-lime/70" : "hover:bg-ink/5"}`}>
                    <Glyph name={icon} size={28} />
                    <Tip>{label}</Tip>
                    {n > 0 && <span aria-hidden className="absolute top-2 right-2 size-2.5 rounded-full bg-red ring-2 ring-card" />}
                  </Link>
                </li>
              );
            })}
          </ul>
        </nav>
        <div className="mt-3 flex flex-col items-center gap-2">
          {([["/more/help", "Help and grievances", "lifebuoy"], ["/more/settings", "Settings", "gear"]] as const).map(([href, label, icon]) => (
            <Link key={href} href={href} aria-label={label} aria-current={under(path, href) ? "page" : undefined}
              className={`group relative flex size-12 items-center justify-center rounded-xl motion-safe:transition-colors ${under(path, href) ? "bg-night text-white ring-2 ring-lime/70" : "hover:bg-ink/5"}`}>
              <Glyph name={icon} size={28} /><Tip>{label}</Tip>
            </Link>
          ))}
          <AccountMenu name={name} email={email} initials={initials} />
        </div>
      </div>

      {!collapsed && (
        <div className="flex w-56 flex-col overflow-y-auto rounded-r-2xl bg-card p-4 xl:w-64 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
          <div className="flex min-h-11 items-center justify-between gap-2 pb-4 pl-2">
            <p className="truncate text-lg font-bold">{panel.title}</p>
            <button type="button" onClick={toggle} aria-expanded aria-label="Hide the page list" className="flex size-11 shrink-0 items-center justify-center rounded-lg text-muted hover:bg-ink/5 hover:text-ink"><Toggle size={20} strokeWidth={1.5} aria-hidden /></button>
          </div>
          <nav aria-label={`${panel.title} pages`}>
            <ul className="flex flex-col gap-1">
              {panel.entries.map((e) => {
                if (!isGroup(e)) {
                  const on = active(e);
                  return (
                    <li key={e.href}>
                      <Link href={e.href} aria-current={on ? "page" : undefined} className={`${row} ${on ? "bg-surface font-semibold" : "hover:bg-ink/5"}`}>
                        <Glyph name={e.icon} size={24} />{e.label}{badge(countFor(e.href))}
                      </Link>
                    </li>
                  );
                }
                const hasActive = e.children.some(active);
                const open = folded[e.label] ?? hasActive;
                return (
                  <li key={e.label}>
                    <button type="button" aria-expanded={open} onClick={() => setFolded({ ...folded, [e.label]: !open })}
                      className={`${row} w-full text-left ${open ? "bg-surface font-semibold" : "hover:bg-ink/5"}`}>
                      <Glyph name={e.icon} size={24} />{e.label}
                      {open ? <Minus size={16} aria-hidden className="ml-auto text-muted" /> : <Plus size={16} aria-hidden className="ml-auto text-muted" />}
                    </button>
                    {open && (
                      <ul className="mt-1 mb-2 ml-[1.35rem] flex flex-col border-l border-edge/40 pl-2">
                        {e.children.map((k) => {
                          const on = active(k);
                          return (
                            <li key={k.href}>
                              <Link href={k.href} aria-current={on ? "page" : undefined} className={`flex min-h-11 items-center gap-3 rounded-lg px-3 text-[15px] ${on ? "bg-surface font-semibold" : "text-muted hover:bg-ink/5 hover:text-ink"}`}>
                                <span aria-hidden className={`size-1.5 shrink-0 rounded-full ${on ? "bg-ink" : "bg-transparent"}`} />{k.label}
                              </Link>
                            </li>
                          );
                        })}
                      </ul>
                    )}
                  </li>
                );
              })}
            </ul>
          </nav>
        </div>
      )}
    </aside>
  );
}

export type TopBarProps = {
  institution?:string;
  theme: "light" | "dark";
  initials: string;
  unread: number;
  now: number;
  /** The next class that has not ended: when it starts and what it is. */
  next: { at: number; name: string } | null;
};

const names: Record<string, string> = {
  notifications: "Notifications", search: "Search", timetable: "Timetable", campus: "Community", messages: "Messages", settings: "Settings",
  academics: "Academics", assignments: "Assignments", fees: "Fees", more: "More",
};
const known = Object.values(kids).flat();

/** Where you are, as a trail: Home, the section, and the page, when it has a name worth showing. */
function trail(path: string): { href: string; label: string }[] {
  if (path === "/") return [{ href: "/", label: "Dashboard" }];
  const [first, second] = path.split("/").filter(Boolean);
  const out: { href: string; label: string }[] = [];
  if (first === "academics" && second === "timetable") return [{ href: "/academics", label: "Academics" }, { href: "/academics/timetable", label: "Timetable" }];
  if (first === "more" && ["campus", "messages", "settings"].includes(second ?? "")) return [{ href: `/more/${second}`, label: names[second] }];
  if (names[first]) out.push({ href: `/${first}`, label: names[first] });
  const page = second ? known.find((k) => k.href === `/${first}/${second}`) : undefined;
  if (page) out.push(page);
  return out;
}

/** Light or dark. The choice is a cookie, so the server draws the same theme on the next visit. */
function ThemeToggle({ start }: { start: "light" | "dark" }) {
  const [theme, setTheme] = useState(start);
  const next = theme === "dark" ? "light" : "dark";
  return (
    <button type="button" aria-label={`Switch to ${next} mode`} title={`Switch to ${next} mode`}
      onClick={() => {
        document.documentElement.dataset.theme = next;
        document.cookie = `theme=${next}; path=/; max-age=31536000; samesite=lax`;
        setTheme(next);
      }}
      className={`${round} motion-safe:transition-colors motion-safe:duration-200`}>
      <Glyph name={theme === "dark" ? "sun" : "moon"} size={24} />
    </button>
  );
}

/** The trail on the left, then the pills: search, quick actions, next class, messages, theme, bell, you. */
export function TopBar({ theme: start_theme, initials, unread, now: start, next,institution }: TopBarProps) {
  const path = usePathname();
  const crumbs = trail(path);
  const now = useNow(start);
  const left = next ? Math.max(0, next.at - now) : 0;
  // Far off: days and hours. Within a day: hours and minutes. Within the hour: minutes and ticking seconds.
  const days = Math.floor(left / 86_400_000);
  const hours = Math.floor((left % 86_400_000) / 3_600_000);
  const minutes = Math.floor((left % 3_600_000) / 60_000);
  const countdown = days ? `${days}d ${hours}h` : hours ? `${hours}h ${two(minutes)}m` : `${two(minutes)}:${two(Math.floor((left % 60_000) / 1000))}`;
  return (
    <header className="no-print flex flex-wrap items-center gap-x-4 gap-y-5 pb-6 lg:pb-8">
      <Brand className="lg:hidden" institution={institution}/>
      <nav aria-label="Breadcrumb" className="mr-auto hidden min-w-0 lg:block">
        <ol className="flex items-center gap-1 text-lg">
          <li><Link href="/" aria-label="Home" className="flex size-11 items-center justify-center rounded-full text-muted hover:bg-ink/5 hover:text-ink"><Glyph name="home" size={24} /></Link></li>
          <li aria-hidden className="text-muted"><ChevronRight size={16} /></li>
          <li className="text-muted"><Link href="/" className="inline-flex min-h-11 items-center rounded-md px-1 hover:text-ink">Overview</Link></li>
          {crumbs.map((c, i) => (
            <li key={c.href} className="flex items-center gap-1">
              <span aria-hidden className="text-muted"><ChevronRight size={16} /></span>
              {i === crumbs.length - 1
                ? <span aria-current="page" className="font-semibold">{c.label}</span>
                : <Link href={c.href} className="inline-flex min-h-11 items-center rounded-md px-1 text-muted hover:text-ink">{c.label}</Link>}
            </li>
          ))}
        </ol>
      </nav>
      <form role="search" action="/search" className="relative hidden xl:block">
        <input name="q" type="search" aria-label="Search the portal" placeholder="Search the portal" className="glass-soft h-12 w-56 rounded-full pr-12 pl-5 xl:w-64" />
        <button type="submit" aria-label="Search" className="absolute top-1/2 right-0.5 flex size-11 -translate-y-1/2 items-center justify-center rounded-full text-muted hover:text-ink"><Glyph name="search" size={22} /></button>
      </form>
      <div className="ml-auto flex items-center gap-3 lg:ml-0">
        {/* Two things students do most, one tap from anywhere. */}
        <Link href="/more/discussions" className={`${pill} hidden gap-2 px-4 2xl:flex`}><Glyph name="chat" size={22} />Ask a doubt</Link>
        <Link href="/more/requests" className={`${pill} hidden gap-2 px-4 2xl:flex`}><Glyph name="request" size={22} />New request</Link>
        {next && (
          <Link href="/academics/timetable" className={`${pill} hidden gap-3 py-0 pr-4 pl-1.5 min-[1900px]:flex`}>
            <Glyph name="clock" size={24} />
            <span className="flex flex-col leading-4">
              <span className="max-w-40 truncate">{next.name}</span>
              <span className="font-normal text-muted">{left === 0 ? "Starting now" : "Starts in"}</span>
            </span>
            <span suppressHydrationWarning className="tabular-nums">{countdown}</span>
          </Link>
        )}
        <Link href="/more/messages" className={`${round} max-sm:hidden`} aria-label="Messages" title="Messages"><Glyph name="mail" size={24} /></Link>
        <ThemeToggle start={start_theme} />
        <Link href="/search" className={`${round} xl:hidden`} aria-label="Search"><Glyph name="search" size={22} /></Link>
        <Link href="/notifications" className={round} aria-label={`Notifications, ${unread} unread`}>
          <Glyph name="bell" size={24} />
          {unread > 0 && <span aria-hidden className="absolute -top-1 -right-1 flex h-5 min-w-5 items-center justify-center rounded-full bg-lime on-lime px-1 text-sm font-semibold motion-safe:animate-pop">{unread}</span>}
        </Link>
        <Link href="/more/profile" className="flex size-11 items-center justify-center rounded-full bg-lime on-lime text-sm font-semibold hover:bg-lime-deep lg:hidden" aria-label="Your profile">{initials}</Link>
      </div>
    </header>
  );
}
