import "server-only";
import { dataMode, assertLegacyDataAccess } from "./mode.ts";
import { sampleStudentDb, sampleSystemDb } from "./sample.ts";
import { adminClient, supabaseDb } from "./supabase.ts";
import type { Writer } from "./types.ts";

export const isSupabase = () => dataMode() === "supabase";

/** Server-only database handle that skips row-level security. Check ownership before using it to write. */
export const systemDb = (): Writer => {
  assertLegacyDataAccess();
  return isSupabase() ? supabaseDb(adminClient()) : sampleSystemDb();
};
export { sampleStudentDb };
