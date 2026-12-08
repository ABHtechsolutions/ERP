import { describe, expect, it } from "vitest";
import { attendanceSummary, cgpa, classesOn, sgpa } from "@/lib/domain/academics";
import { submitBlock } from "@/lib/domain/assignments";
import { dayKey, dueStatus } from "@/lib/domain/dates";
import { libraryFine, sign, signatureMatches } from "@/lib/domain/money";
import { simulatedPosition } from "@/lib/domain/transport";
import { checkUpload, MAX_UPLOAD_BYTES } from "@/lib/domain/uploads";
import { buildSeed } from "@/lib/seed";

const marks = (present: number, absent: number) => [...Array(present).fill({ status: "present" }), ...Array(absent).fill({ status: "absent" })];

describe("attendance", () => {
  it("warns below 75% and says how many classes to attend", () => {
    expect(attendanceSummary(marks(18, 7))).toMatchObject({ percent: 72, low: true, needed: 3 });
  });
  it("does not warn at exactly 75%", () => {
    expect(attendanceSummary(marks(15, 5))).toMatchObject({ percent: 75, low: false, needed: 0, canMiss: 0 });
  });
  it("counts how many classes can be missed", () => expect(attendanceSummary(marks(26, 2)).canMiss).toBe(6));
});

describe("grade points", () => {
  const row = (semester: number, course_code: string, grade_points: number, exam_type: "regular" | "supplementary" = "regular") => ({ semester, course_code, credits: 4, grade_points, exam_type });
  it("weights by credits", () => expect(sgpa([row(1, "A", 10), row(1, "B", 7)], 1)).toBe(8.5));
  it("uses the best attempt in CGPA", () => expect(cgpa([row(1, "A", 8), row(1, "B", 0), row(1, "B", 6, "supplementary")])).toBe(7));
  it("returns null with no results", () => expect(cgpa([])).toBeNull());
});

describe("dates and deadlines", () => {
  const now = new Date("2026-12-08T09:00:00+05:30");
  it("uses the college's time zone", () => expect(dayKey("2026-12-07T20:00:00Z")).toBe("2026-12-08"));
  it("labels urgency", () => {
    expect(dueStatus("2026-12-08T23:59:00+05:30", now).tone).toBe("red");
    expect(dueStatus("2026-12-10T17:00:00+05:30", now).tone).toBe("amber");
    expect(dueStatus("2026-12-20T17:00:00+05:30", now).tone).toBe("neutral");
    expect(dueStatus("2026-12-07T17:00:00+05:30", now).label).toContain("Overdue");
  });
  it("blocks submission after the deadline, after grading, or when resubmission is off", () => {
    const a = buildSeed(now).assignments.find((x) => x.id === "a-dbms3")!;
    expect(submitBlock(a, 0, false, now)).toBeNull();
    expect(submitBlock(a, 0, true, now)).toContain("graded");
    expect(submitBlock({ ...a, allow_resubmit: false }, 1, false, now)).toContain("one submission");
    expect(submitBlock(a, 0, false, new Date("2026-12-10T00:00:00Z"))).toContain("deadline");
  });
});

describe("timetable changes", () => {
  it("applies a cancellation and a room change only on their date", () => {
    const seed = buildSeed(new Date("2026-12-08T09:00:00+05:30"));
    const [cancelled, moved] = seed.class_changes;
    expect(classesOn(cancelled.date, seed.class_slots, seed.class_changes).find((c) => c.id === cancelled.slot_id)!.cancelled).toBe(true);
    expect(classesOn(moved.date, seed.class_slots, seed.class_changes).find((c) => c.id === moved.slot_id)!.where).toBe("C-101");
  });
});

describe("uploads", () => {
  const pdf = new TextEncoder().encode("%PDF-1.4 test");
  it("accepts a real PDF and cleans the name", () => expect(checkUpload("../../my work?.pdf", pdf, ["pdf"])).toMatchObject({ ok: true, name: "my work_.pdf" }));
  it("rejects a renamed file", () => expect(checkUpload("virus.pdf", new TextEncoder().encode("MZ......"), ["pdf"]).ok).toBe(false));
  it("rejects other types, empty files and large files", () => {
    expect(checkUpload("a.exe", pdf, ["pdf"]).ok).toBe(false);
    expect(checkUpload("a.pdf", new Uint8Array(), ["pdf"]).ok).toBe(false);
    expect(checkUpload("a.pdf", new Uint8Array(MAX_UPLOAD_BYTES + 1), ["pdf"]).ok).toBe(false);
  });
});

describe("money and transport", () => {
  it("verifies signatures", () => {
    expect(signatureMatches("k", "order|pay", sign("k", "order|pay"))).toBe(true);
    expect(signatureMatches("k", "order|pay2", sign("k", "order|pay"))).toBe(false);
    expect(signatureMatches("k", "order|pay", "short")).toBe(false);
  });
  it("charges fines only after the due date", () => {
    expect(libraryFine("2026-12-10", "2026-12-08")).toBe(0);
    expect(libraryFine("2026-12-04", "2026-12-08")).toBe(8);
  });
  it("simulates a bus from the timetable", () => {
    const stops = [{ name: "A", time: "08:00" }, { name: "B", time: "08:20" }];
    expect(simulatedPosition(stops, 470)).toContain("Not started");
    expect(simulatedPosition(stops, 490)).toContain("Between A and B");
    expect(simulatedPosition(stops, 600)).toContain("finished");
  });
});
