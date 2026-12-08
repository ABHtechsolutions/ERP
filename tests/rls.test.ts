// Loads the real migration into an embedded Postgres (PGlite) and checks row-level security.
// Supabase's auth schema and roles are stubbed here, so this does not test sign-in or storage.
import { readFileSync } from "node:fs";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { PGlite } from "@electric-sql/pglite";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { buildSql } from "../scripts/sql.ts";
import { resetSample, sampleStudentDb, sampleSystemDb } from "@/lib/data/sample";
import { insertOrder, schema, tableNames } from "@/lib/schema";
import { ARJUN, MEERA } from "@/lib/seed";

const folder = mkdtempSync(path.join(tmpdir(), "portal-rls-"));
let db: PGlite;

beforeAll(async () => {
  process.env.DATA_DIR = path.join(folder, "data");
  resetSample();
  db = new PGlite();
  await db.exec(`
    create role anon; create role authenticated; create role service_role bypassrls;
    create schema auth;
    create table auth.users (id uuid primary key);
    create function auth.uid() returns uuid language sql stable as $$ select nullif(current_setting('test.uid', true), '')::uuid $$;
    grant usage on schema auth to authenticated, anon;
    grant usage on schema public to authenticated, anon, service_role;
  `);
  await db.exec(readFileSync(new URL("../supabase/migrations/0001_schema.sql", import.meta.url), "utf8"));
  await db.query("insert into auth.users values ($1), ($2)", [MEERA, ARJUN]);
  const sample = sampleSystemDb();
  for (const table of insertOrder()) {
    for (const row of await sample.list(table)) {
      const keys = Object.keys(row);
      const values = Object.values(row).map((v) => (v !== null && typeof v === "object" ? JSON.stringify(v) : v));
      await db.query(`insert into public.${table} (${keys.join(",")}) values (${keys.map((_, i) => `$${i + 1}`).join(",")})`, values);
    }
  }
});
afterAll(async () => {
  await db.close();
  rmSync(folder, { recursive: true, force: true });
});

async function asRole<T>(role: "authenticated" | "anon", uid: string, work: () => Promise<T>) {
  await db.query("select set_config('test.uid', $1, false)", [uid]);
  await db.exec(`set role ${role}`);
  try { return await work(); } finally { await db.exec("reset role"); }
}
const ids = async (table: string) => (await db.query<{ id: string }>(`select id::text as id from public.${table}`)).rows.map((r) => r.id).sort();

describe("migration", () => {
  it("is up to date with the schema file", () => {
    expect(readFileSync(new URL("../supabase/migrations/0001_schema.sql", import.meta.url), "utf8")).toBe(buildSql());
  });
  it("turns on row-level security for every table", async () => {
    const { rows } = await db.query<{ relname: string }>("select relname from pg_class where relnamespace = 'public'::regnamespace and relkind = 'r' and not relrowsecurity");
    expect(rows).toEqual([]);
  });
});

describe("row-level security", () => {
  for (const [name, uid] of [["Meera", MEERA], ["Arjun", ARJUN]] as const) {
    it(`shows ${name} exactly the rows sample mode shows`, async () => {
      for (const table of tableNames) {
        const expected = (await sampleStudentDb(uid).list(table)).map((r) => r.id).sort();
        if (schema[table].access === "hidden") {
          await expect(asRole("authenticated", uid, () => ids(table))).rejects.toThrow("permission denied");
          expect(expected).toEqual([]);
        } else {
          expect(await asRole("authenticated", uid, () => ids(table)), table).toEqual(expected);
        }
      }
    });
  }
  it("never returns another student's own rows", async () => {
    for (const table of tableNames.filter((t) => schema[t].access === "own")) {
      const { rows } = await asRole("authenticated", ARJUN, () => db.query<{ n: number }>(`select count(*)::int as n from public.${table} where student_id = $1`, [MEERA]));
      expect(rows[0].n, table).toBe(0);
    }
  });
  it("shows nothing to a signed-in account that is not a student", async () => {
    const stranger = "00000000-0000-4000-8000-0000000000ff";
    for (const table of tableNames.filter((t) => schema[t].access !== "hidden")) expect(await asRole("authenticated", stranger, () => ids(table)), table).toEqual([]);
  });
  it("blocks direct writes by students", async () => {
    for (const sql of ["update public.grades set marks = 20", "delete from public.attendance", "update public.fee_items set status = 'paid'",
      "insert into public.submissions (student_id, assignment_id, version, file_name, file_path, file_size, receipt_no, submitted_at, is_late) values (auth.uid(), 'a-dbms3', 9, 'x', 'x', 1, 'x', now(), false)"]) {
      await expect(asRole("authenticated", MEERA, () => db.exec(sql)), sql).rejects.toThrow("permission denied");
    }
  });
  it("gives signed-out visitors nothing", async () => {
    for (const table of tableNames) await expect(asRole("anon", "", () => ids(table)), table).rejects.toThrow("permission denied");
  });
});
