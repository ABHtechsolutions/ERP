import "server-only";
import { sampleStudentDb, sampleSystemDb } from "./sample.ts";
import { adminClient, supabaseDb } from "./supabase.ts";
import type { Writer } from "./types.ts";

export const isSupabase = () => process.env.DATA_SOURCE === "supabase";

/** Server-only database handle that skips row-level security. Check ownership before using it to write. */
export const systemDb = (): Writer => (isSupabase() ? supabaseDb(adminClient()) : sampleSystemDb());
export { sampleStudentDb };
