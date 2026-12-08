// The same interface on Supabase. With a student's session, row-level security applies.
import { createClient, type SupabaseClient } from "@supabase/supabase-js";
import type { Row, TableName } from "../schema.ts";
import { ConflictError, type NewRow, type Writer } from "./types.ts";

export function env(name: string): string {
  const value = process.env[name];
  if (!value) throw new Error(`Missing ${name}. Add it to .env.local (see .env.example).`);
  return value;
}

export const adminClient = () =>
  createClient(env("SUPABASE_URL"), env("SUPABASE_SECRET_KEY"), { auth: { persistSession: false, autoRefreshToken: false } });

function check(error: { code?: string; message: string } | null) {
  if (!error) return;
  if (error.code === "23505") throw new ConflictError(error.message);
  throw new Error(`Database error: ${error.message}`);
}

export function supabaseDb(client: SupabaseClient): Writer {
  const PAGE = 1000;
  return {
    async list<K extends TableName>(table: K, where: Partial<Row<K>> = {}) {
      const rows: Row<K>[] = [];
      for (let from = 0; ; from += PAGE) {
        let query = client.from(table).select("*").order("id").range(from, from + PAGE - 1);
        for (const [key, value] of Object.entries(where)) query = value === null ? query.is(key, null) : query.eq(key, value as string);
        const { data, error } = await query;
        check(error);
        rows.push(...((data ?? []) as Row<K>[]));
        if ((data?.length ?? 0) < PAGE) return rows;
      }
    },
    async insert<K extends TableName>(table: K, row: NewRow<K>) {
      const { data, error } = await client.from(table).insert(row as never).select().single();
      check(error);
      return data as Row<K>;
    },
    async update(table, id, patch) {
      const { error } = await client.from(table).update(patch as never).eq("id", id);
      check(error);
    },
    async remove(table, id) {
      const { error } = await client.from(table).delete().eq("id", id);
      check(error);
    },
  };
}
