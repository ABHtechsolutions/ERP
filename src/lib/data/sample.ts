// Sample-data store: a JSON file in .data/. Used when DATA_SOURCE is not "supabase".
import { randomBytes, randomUUID, scryptSync } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, renameSync, rmSync, statSync, writeFileSync } from "node:fs";
import path from "node:path";
import { schema, type Row, type TableName, type Tables } from "../schema.ts";
import { ARJUN, buildSeed, DEMO_PASSWORD, MEERA } from "../seed.ts";
import { simplePdf } from "../domain/pdf.ts";
import { ConflictError, type NewRow, type Reader, type Writer } from "./types.ts";

export type AuthFile = {
  secret: string;
  passwords: Record<string, string>;
  resets: { tokenHash: string; studentId: string; expires: number }[];
};

export const dataDir = () => process.env.DATA_DIR ?? path.join(/*turbopackIgnore: true*/ process.cwd(), ".data");
const dbPath = () => path.join(dataDir(), "db.json");
const authPath = () => path.join(dataDir(), "auth.json");

export function hashPassword(password: string, salt = randomBytes(16).toString("hex")) {
  return `${salt}:${scryptSync(password, salt, 32).toString("hex")}`;
}

function writeAtomic(file: string, content: string) {
  const temp = `${file}.${process.pid}.tmp`;
  writeFileSync(temp, content);
  renameSync(temp, file);
}

export function resetSample() {
  rmSync(dataDir(), { recursive: true, force: true });
  ensure();
}

function ensure() {
  if (existsSync(dbPath()) && existsSync(authPath())) return;
  mkdirSync(path.join(dataDir(), "uploads"), { recursive: true });
  const tables = buildSeed();
  for (const row of [...tables.submissions, ...tables.documents]) {
    const file = path.join(dataDir(), "uploads", row.file_path);
    mkdirSync(path.dirname(file), { recursive: true });
    writeFileSync(file, simplePdf(["Sample College", "Sample file for demonstration", row.file_name]));
  }
  const auth: AuthFile = {
    secret: randomBytes(32).toString("hex"),
    passwords: { [MEERA]: hashPassword(DEMO_PASSWORD), [ARJUN]: hashPassword(DEMO_PASSWORD) },
    resets: [],
  };
  writeAtomic(authPath(), JSON.stringify(auth));
  writeAtomic(dbPath(), JSON.stringify(tables));
}

let cache: { stamp: string; tables: Tables } | undefined;

function load(): Tables {
  ensure();
  const info = statSync(dbPath());
  const stamp = `${dbPath()}:${info.mtimeMs}:${info.size}:${info.ino}`;
  if (cache?.stamp !== stamp) cache = { stamp, tables: JSON.parse(readFileSync(dbPath(), "utf8")) as Tables };
  return cache.tables;
}

// All reads and writes are synchronous, so two requests cannot interleave a change.
function change(apply: (tables: Tables) => void) {
  const tables = structuredClone(load());
  apply(tables);
  writeAtomic(dbPath(), JSON.stringify(tables));
  cache = undefined;
}

export function readAuth(): AuthFile {
  ensure();
  return JSON.parse(readFileSync(authPath(), "utf8")) as AuthFile;
}
export function writeAuth(auth: AuthFile) {
  writeAtomic(authPath(), JSON.stringify(auth));
}

const matches = (row: object, where: object = {}) =>
  Object.entries(where).every(([key, value]) => (row as Record<string, unknown>)[key] === value);

function select<K extends TableName>(table: K, where?: Partial<Row<K>>): Row<K>[] {
  return structuredClone((load()[table] as Row<K>[]).filter((row) => matches(row, where)));
}

function checkUnique<K extends TableName>(tables: Tables, table: K, row: Row<K>) {
  for (const keys of [["id"], ...schema[table].unique]) {
    const record = row as unknown as Record<string, unknown>;
    const clash = (tables[table] as unknown as Record<string, unknown>[]).some((other) => other.id !== record.id && keys.every((k) => other[k] === record[k]));
    if (clash) throw new ConflictError(`${table} already has this ${keys.join(" + ")}`);
  }
}

export function sampleSystemDb(): Writer {
  return {
    async list(table, where) { return select(table, where); },
    async insert<K extends TableName>(table: K, row: NewRow<K>) {
      const full = { ...row, id: row.id ?? randomUUID() } as Row<K>;
      change((tables) => {
        if ((tables[table] as Row<K>[]).some((r) => r.id === full.id)) throw new ConflictError(`${table} id exists`);
        checkUnique(tables, table, full);
        (tables[table] as Row<K>[]).push(full);
      });
      return structuredClone(full);
    },
    async update<K extends TableName>(table: K, id: string, patch: Partial<Row<K>>) {
      change((tables) => {
        const row = (tables[table] as Row<K>[]).find((r) => r.id === id);
        if (!row) return;
        Object.assign(row, patch);
        checkUnique(tables, table, row);
      });
    },
    async remove(table, id) {
      change((tables) => {
        const rows = tables[table] as { id: string }[];
        const index = rows.findIndex((r) => r.id === id);
        if (index >= 0) rows.splice(index, 1);
      });
    },
  };
}

/** Mirrors the row-level security policies generated for Supabase. */
export function sampleStudentDb(studentId: string): Reader {
  return {
    async list(table, where) {
      const access = schema[table].access;
      const rows = select(table, where) as unknown as Record<string, unknown>[];
      const enrolled = new Set(load().enrolments.filter((e) => e.student_id === studentId).map((e) => e.course_id));
      const allowed = rows.filter((row) => {
        switch (access) {
          case "public": return true;
          case "self": return row.id === studentId;
          case "own": return row.student_id === studentId;
          case "enrolled": return enrolled.has((table === "courses" ? row.id : row.course_id) as string);
          case "enrolledOrAll": return row.course_id === null || enrolled.has(row.course_id as string);
          default: return false;
        }
      });
      return allowed as never;
    },
  };
}
