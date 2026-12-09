import type { Row } from "../schema.ts";
import { addDays, clockMinutes, dayKey, nowMinutes, weekdayOf } from "./dates.ts";

export const MIN_ATTENDANCE = 75;

export function attendanceSummary(rows: Pick<Row<"attendance">, "status">[], minimum = MIN_ATTENDANCE) {
  const held = rows.length;
  const attended = rows.filter((r) => r.status === "present").length;
  const percent = held ? Math.floor((attended / held) * 100) : 100;
  const low = held > 0 && attended * 100 < minimum * held;
  const needed = low ? Math.ceil((minimum * held - 100 * attended) / (100 - minimum)) : 0;
  const canMiss = low || !held ? 0 : Math.floor((100 * attended - minimum * held) / minimum);
  return { held, attended, percent, low, needed, canMiss };
}

type Result = Pick<Row<"results">, "semester" | "course_code" | "credits" | "grade_points" | "exam_type">;

const average = (rows: Result[]) => {
  const credits = rows.reduce((sum, r) => sum + r.credits, 0);
  return credits ? Math.round((rows.reduce((sum, r) => sum + r.credits * r.grade_points, 0) / credits) * 100) / 100 : null;
};

/** SGPA for one semester, from that semester's first attempts (10-point scale). */
export const sgpa = (rows: Result[], semester: number) => average(rows.filter((r) => r.semester === semester && r.exam_type === "regular"));

/** CGPA counts the best attempt for each course, so a cleared supplementary replaces a fail. */
export function cgpa(rows: Result[]) {
  const best = new Map<string, Result>();
  for (const row of rows) if (!best.has(row.course_code) || row.grade_points > best.get(row.course_code)!.grade_points) best.set(row.course_code, row);
  return average([...best.values()]);
}

export type ClassOnDay = Row<"class_slots"> & {
  date: string; cancelled: boolean; changed: boolean; note: string | null; start: string; end: string; where: string;
};

export function classesOn(date: string, slots: Row<"class_slots">[], changes: Row<"class_changes">[]): ClassOnDay[] {
  return slots
    .filter((slot) => (slot as Row<"class_slots"> & {session_date?:string}).session_date ? (slot as Row<"class_slots"> & {session_date:string}).session_date === date : slot.weekday === weekdayOf(date))
    .map((slot) => {
      const change = changes.find((c) => c.slot_id === slot.id && c.date === date);
      const moved = change?.kind === "moved";
      return {
        ...slot, date, cancelled: change?.kind === "cancelled", changed: Boolean(change), note: change?.note ?? null,
        start: (moved && change.new_start) || slot.start_time, end: (moved && change.new_end) || slot.end_time,
        where: (moved && change.new_room) || slot.room,
      };
    })
    .sort((a, b) => clockMinutes(a.start) - clockMinutes(b.start));
}

/** The next class that has not ended and is not cancelled, looking up to two weeks ahead. */
export function nextClass(slots: Row<"class_slots">[], changes: Row<"class_changes">[], now = new Date()): ClassOnDay | undefined {
  const today = dayKey(now);
  for (let offset = 0; offset < 14; offset++) {
    const found = classesOn(addDays(today, offset), slots, changes)
      .find((c) => !c.cancelled && (offset > 0 || clockMinutes(c.end) > nowMinutes(now)));
    if (found) return found;
  }
}

export type DotColumn = { label: string; value: number };
export type DotBlock = { label: string; latest?: boolean; groups: DotColumn[][] };

/**
 * The grade graph's data, in blocks: earlier semesters together and the latest on its own.
 * "subjects": a column for every course's first attempt, one dot per grade point, a gap between semesters.
 * "semesters": a column for every semester's SGPA, each in a block of its own.
 */
export function dotBlocks(rows: (Result & { course_name: string })[], view: "subjects" | "semesters"): DotBlock[] {
  const semesters = [...new Set(rows.map((r) => r.semester))].sort((a, b) => a - b);
  if (!semesters.length) return [];
  const value = (sem: number) => sgpa(rows, sem) ?? 0;
  if (view === "semesters") return semesters.map((sem, i) => ({ label: `Sem ${sem} · ${value(sem)}`, latest: i === semesters.length - 1, groups: [[{ label: `Semester ${sem}`, value: value(sem) }]] }));
  const group = (sem: number) => rows.filter((r) => r.semester === sem && r.exam_type === "regular").sort((a, b) => a.course_code.localeCompare(b.course_code))
    .map((r) => ({ label: `Semester ${sem}, ${r.course_name}`, value: r.grade_points }));
  const last = semesters.at(-1)!;
  const before = semesters.slice(0, -1);
  const mean = before.reduce((sum, sem) => sum + value(sem), 0) / (before.length || 1);
  return [
    ...(before.length ? [{ label: `Sem ${before[0]}${before.length > 1 ? `–${before.at(-1)}` : ""} · avg ${Math.round(mean * 100) / 100}`, groups: before.map(group) }] : []),
    { label: `Sem ${last} · ${value(last)}`, latest: true, groups: [group(last)] },
  ];
}
