// Presentational building blocks. Safe to use from server components.
import { AlertTriangle, ArrowLeft, CheckCircle2, ChevronRight, Clock, Inbox } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import type { Tone } from "@/lib/domain/dates";

export const button = {
  primary: "inline-flex min-h-12 items-center justify-center gap-2 rounded-full bg-blue text-on-blue px-6 font-semibold hover:bg-blue-deep disabled:bg-line disabled:text-muted",
  secondary: "inline-flex min-h-12 items-center justify-center gap-2 rounded-full border border-edge bg-card px-5 font-semibold text-ink hover:bg-surface disabled:text-muted",
  // Ink with a teal underline, so a link never looks like a red "overdue".
  text: "inline-flex min-h-11 items-center gap-2 rounded-md font-semibold text-ink underline decoration-teal decoration-2 underline-offset-4 hover:decoration-4 disabled:text-muted disabled:no-underline",
};

export function PageHeader({ title, subtitle, back, actions }: { title: string; subtitle?: ReactNode; back?: { href: string; label: string }; actions?: ReactNode }) {
  return (
    <header className="mb-8 px-1 pt-2 text-ink motion-safe:animate-rise print:mb-4 print:p-0">
      {back && (
        <Link href={back.href} className="no-print glass-soft mb-5 inline-flex min-h-11 items-center gap-2 rounded-full px-4 font-semibold hover:brightness-95">
          <ArrowLeft size={18} strokeWidth={1.75} aria-hidden /> {back.label}
        </Link>
      )}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="min-w-0">
          <h1 className="text-3xl font-bold tracking-tight sm:text-4xl">{title}</h1>
          <span aria-hidden className="no-print mt-3 block h-1 w-16 rounded-full bg-linear-to-r from-[#1d4ed8] to-[#93c5fd]" />
          {subtitle && <p className="mt-3 text-muted">{subtitle}</p>}
        </div>
        {actions && <div className="no-print flex gap-2">{actions}</div>}
      </div>
    </header>
  );
}

/** A row of big figures as tiles: lime, light grey and black, in that order. */
export function Stats({ items }: { items: { label: string; value: ReactNode; note?: ReactNode }[] }) {
  const looks = ["bg-lime on-lime", "bg-card text-ink", "bg-night text-white"];
  return (
    <dl className="stagger mb-8 grid gap-4 sm:grid-cols-3">
      {items.map((f, i) => (
        <div key={f.label} className={`soft rounded-xl p-6 ${looks[i % 3]}`}>
          <dt className="font-semibold">{f.label}</dt>
          <dd className="mt-2 text-4xl font-light tabular-nums">{f.value}</dd>
          {f.note && <dd className={`text-sm ${i % 3 === 2 ? "text-night-muted" : "text-muted"}`}>{f.note}</dd>}
        </div>
      ))}
    </dl>
  );
}

export function Section({ title, action, children, bare }: { title: string; action?: { href: string; label: string }; children: ReactNode; bare?: boolean }) {
  return (
    <section className="mb-8">
      <div className="mb-3 flex min-h-12 items-center justify-between gap-4 px-1">
        <h2 className="flex items-center gap-3 text-lg font-bold sm:text-xl"><span aria-hidden className="h-5 w-1.5 rounded-full bg-lime" />{title}</h2>
        {action && <Link href={action.href} className={button.text}>{action.label}</Link>}
      </div>
      {bare ? children : <div className="soft rounded-xl bg-card p-3 motion-safe:animate-rise sm:p-5 [&_li:last-child]:border-b-0">{children}</div>}
    </section>
  );
}

export const List = ({ children }: { children: ReactNode }) => <ul className="stagger flex flex-col">{children}</ul>;

/** One ruled line. `figure` (an amount, a mark, a percentage) sits at its right end. */
export function Row({ title, meta, status, figure, aside, href, children }: { title: ReactNode; meta?: ReactNode; status?: ReactNode; figure?: ReactNode; aside?: ReactNode; href?: string; children?: ReactNode }) {
  const body = (
    <>
      <span className="block min-w-0 flex-1">
        {status && <span className="block">{status}</span>}
        <span className="block break-words">{title}</span>
        {meta && <span className="block text-sm text-muted">{meta}</span>}
      </span>
      {figure !== undefined && <span className="shrink-0 text-right font-semibold tabular-nums">{figure}</span>}
      {aside && <span className="shrink-0 text-right">{aside}</span>}
    </>
  );
  return (
    <li className={`relative border-b border-line ${href ? "lift" : ""}`}>
      {href ? (
        <Link href={href} className="flex min-h-11 items-center gap-4 rounded-md px-2 py-3 hover:bg-ink/5">
          {body}
          <ChevronRight size={20} strokeWidth={1.5} className="shrink-0 text-muted" aria-hidden />
        </Link>
      ) : (
        <div className="flex min-h-11 items-center gap-4 px-2 py-3">{body}</div>
      )}
      {children && <div className="px-2 pb-3">{children}</div>}
    </li>
  );
}

const tones: Record<Tone, { text: string; box: string; Icon: typeof Clock | null }> = {
  red: { text: "text-red", box: "border-red-line bg-red-soft", Icon: AlertTriangle },
  amber: { text: "text-amber", box: "border-amber-line bg-amber-soft", Icon: Clock },
  green: { text: "text-green", box: "border-green-line bg-green-soft", Icon: CheckCircle2 },
  neutral: { text: "text-muted", box: "border-line bg-surface", Icon: null },
};

/** Status is always shown in words, with colour and an icon as extra cues. */
export function Status({ tone, children }: { tone: Tone; children: ReactNode }) {
  const { text, Icon } = tones[tone];
  return (
    <span className={`inline-flex items-center gap-2 text-sm font-semibold ${text}`}>
      {Icon && <Icon size={16} strokeWidth={2} aria-hidden />}
      {children}
    </span>
  );
}

export function Notice({ tone, title, children }: { tone: Tone; title: string; children?: ReactNode }) {
  return (
    <div className={`mb-6 rounded-xl border p-5 ${tones[tone].box}`}>
      <p className={`font-semibold ${tone === "neutral" ? "text-ink" : tones[tone].text}`}>{title}</p>
      {children && <div>{children}</div>}
    </div>
  );
}

export const Card = ({ children, label }: { children: ReactNode; label?: string }) => (
  <section aria-label={label} className="soft mb-8 rounded-xl bg-card p-6 motion-safe:animate-rise md:p-8">{children}</section>
);

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="flex items-start gap-3 border-b border-line px-2 py-4">
      <Inbox size={20} strokeWidth={1.5} className="mt-0.5 shrink-0 text-muted" aria-hidden />
      <div>
        <p className="font-semibold">{title}</p>
        {children && <div className="text-muted">{children}</div>}
      </div>
    </div>
  );
}

/** A list, or an empty state when there is nothing to show. */
export function ListOr<T>({ items, empty, render }: { items: T[]; empty: string; render: (item: T) => ReactNode }) {
  return items.length ? <List>{items.map(render)}</List> : <Empty title={empty} />;
}

export function Details({ items }: { items: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[minmax(96px,160px)_1fr]">
      {items.map(([term, value]) => (
        <div key={term} className="contents">
          <dt className="border-b border-line py-2 pr-4 text-muted">{term}</dt>
          <dd className="border-b border-line py-2 break-words">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** A form tucked behind a button-like summary, so each screen keeps one primary action. */
export function Disclosure({ label, children, open }: { label: string; children: ReactNode; open?: boolean }) {
  return (
    <details className="group py-2" open={open}>
      <summary className={`${button.text} list-none`}>{label}</summary>
      <div className="pt-4">{children}</div>
    </details>
  );
}

export function Tabs({ items, current, label }: { items: { href: string; label: string; key: string }[]; current: string; label: string }) {
  return (
    <nav aria-label={label} className="mb-6 flex w-fit max-w-full gap-1 overflow-x-auto rounded-full border border-line bg-card p-1">
      {items.map((item) => (
        <Link key={item.key} href={item.href} aria-current={item.key === current ? "page" : undefined}
          className={`flex min-h-11 shrink-0 items-center rounded-full px-4 ${item.key === current ? "bg-night font-semibold text-white" : "text-muted hover:bg-field"}`}>
          {item.label}
        </Link>
      ))}
    </nav>
  );
}
