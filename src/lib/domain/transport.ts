import type { Stop } from "../schema.ts";
import { clockMinutes } from "./dates.ts";

/** Simulated position from the timetable alone. There is no GPS data. */
export function simulatedPosition(stops: Stop[], minutes: number): string {
  if (!stops.length) return "No stops listed.";
  if (minutes < clockMinutes(stops[0].time)) return `Not started. Leaves ${stops[0].name} at ${stops[0].time}.`;
  for (let i = 1; i < stops.length; i++) {
    const arrives = clockMinutes(stops[i].time);
    if (minutes < arrives) return `Between ${stops[i - 1].name} and ${stops[i].name}. About ${arrives - minutes} min to ${stops[i].name}.`;
  }
  return `Trip finished at ${stops[stops.length - 1].name}.`;
}
