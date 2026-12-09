export const TIME_ZONE = "Asia/Kolkata";

const format = (options: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat("en-GB", { timeZone: TIME_ZONE, ...options });
const isoDay = new Intl.DateTimeFormat("en-CA", { timeZone: TIME_ZONE, year: "numeric", month: "2-digit", day: "2-digit" });
const shortDate = format({ weekday: "short", day: "numeric", month: "short" });
const longDate = format({ weekday: "long", day: "numeric", month: "long" });
const fullDate = format({ day: "numeric", month: "short", year: "numeric" });
const clock = format({ hour: "numeric", minute: "2-digit", hour12: true });

const asDate = (value: string | Date) => (typeof value === "string" && value.length === 10 ? new Date(`${value}T12:00:00+05:30`) : new Date(value));

/** YYYY-MM-DD in the college's time zone. */
export const dayKey = (value: string | Date = new Date()) => isoDay.format(asDate(value));
export const addDays = (key: string, days: number) => new Date(Date.parse(`${key}T00:00:00Z`) + days * 86_400_000).toISOString().slice(0, 10);
export const weekdayOf = (key: string) => new Date(`${key}T00:00:00Z`).getUTCDay();
export const daysBetween = (from: string, to: string) => Math.round((Date.parse(`${to}T00:00:00Z`) - Date.parse(`${from}T00:00:00Z`)) / 86_400_000);
export const clockMinutes = (time: string) => Number(time.slice(0, 2)) * 60 + Number(time.slice(3, 5));
export const nowMinutes = (now = new Date()) =>
  clockMinutes(new Intl.DateTimeFormat("en-GB", { timeZone: TIME_ZONE, hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(now));

export const fmtDate = (v: string | Date) => v ? shortDate.format(asDate(v)) : "Date not recorded";
export const fmtLongDate = (v: string | Date) => longDate.format(asDate(v));
export const fmtFullDate = (v: string | Date) => v ? fullDate.format(asDate(v)) : "Not recorded";
export const fmtTime = (v: string | Date) => clock.format(new Date(v)).toUpperCase();
export const fmtClock = (hhmm: string) => fmtTime(`2000-01-01T${hhmm}:00+05:30`);
export const fmtDateTime = (v: string | Date) => `${fmtDate(v)}, ${fmtTime(v)}`;

export type Tone = "red" | "amber" | "green" | "neutral";

export function dueStatus(dueAt: string, now = new Date()): { tone: Tone; label: string } {
  if (Date.parse(dueAt) < now.getTime()) return { tone: "red", label: `Overdue · was due ${fmtDate(dueAt)}` };
  const days = daysBetween(dayKey(now), dayKey(dueAt));
  if (days === 0) return { tone: "red", label: `Due today, ${fmtTime(dueAt)}` };
  if (days === 1) return { tone: "amber", label: `Due tomorrow, ${fmtTime(dueAt)}` };
  if (days <= 3) return { tone: "amber", label: `Due in ${days} days · ${fmtDateTime(dueAt)}` };
  return { tone: "neutral", label: `Due ${fmtDateTime(dueAt)}` };
}
