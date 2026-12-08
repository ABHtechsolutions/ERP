import type { Row } from "../schema.ts";

export type AssignmentState = "pending" | "submitted" | "graded" | "missed";

export function assignmentState(assignment: Row<"assignments">, submissions: Row<"submissions">[], grade: Row<"grades"> | undefined, now = new Date()): AssignmentState {
  if (grade) return "graded";
  if (submissions.some((s) => s.assignment_id === assignment.id)) return "submitted";
  return Date.parse(assignment.due_at) < now.getTime() && !assignment.allow_late ? "missed" : "pending";
}

/** The reason a student cannot submit right now, or null if they can. Checked again on the server. */
export function submitBlock(assignment: Row<"assignments">, submissionCount: number, graded: boolean, now = new Date()): string | null {
  if (graded) return "This assignment has been graded, so it can no longer be changed.";
  if (submissionCount > 0 && !assignment.allow_resubmit) return "This assignment allows one submission only.";
  if (Date.parse(assignment.due_at) < now.getTime() && !assignment.allow_late) return "The deadline has passed.";
  return null;
}
