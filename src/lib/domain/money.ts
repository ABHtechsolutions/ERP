import { createHmac, timingSafeEqual } from "node:crypto";
import { daysBetween } from "./dates.ts";

export const rupees = (amount: number) => `₹${amount.toLocaleString("en-IN")}`;
export const FINE_PER_DAY = 2;
export const REVALUATION_FEE = 500;

export const libraryFine = (dueDate: string, today: string) => Math.max(0, daysBetween(dueDate, today)) * FINE_PER_DAY;

export const sign = (secret: string, message: string) => createHmac("sha256", secret).update(message).digest("hex");

/** Constant-time comparison, used for payment signatures and session tokens. */
export function signatureMatches(secret: string, message: string, signature: string): boolean {
  const expected = Buffer.from(sign(secret, message));
  const given = Buffer.from(signature);
  return expected.length === given.length && timingSafeEqual(expected, given);
}
