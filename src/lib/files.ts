import "server-only";
import { randomUUID } from "node:crypto";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import { dataDir } from "./data/sample.ts";
import { isSupabase } from "./data/index.ts";
import { adminClient } from "./data/supabase.ts";

const BUCKET = "student-files";

/** Stores a checked upload under the student's own folder. The original name is never used as a path. */
export async function saveFile(studentId: string, bytes: Uint8Array, extension: string, mime: string) {
  const key = `${studentId}/${randomUUID()}.${extension}`;
  if (isSupabase()) {
    const { error } = await adminClient().storage.from(BUCKET).upload(key, bytes, { contentType: mime });
    if (error) throw new Error(`Upload failed: ${error.message}`);
  } else {
    const target = path.join(/*turbopackIgnore: true*/ dataDir(), "uploads", key);
    await mkdir(path.dirname(target), { recursive: true });
    await writeFile(target, bytes);
  }
  return key;
}

/** Call only after checking that the signed-in student owns the record holding this path. */
export async function readStoredFile(key: string): Promise<Uint8Array> {
  if (isSupabase()) {
    const { data, error } = await adminClient().storage.from(BUCKET).download(key);
    if (error) throw new Error(`Download failed: ${error.message}`);
    return new Uint8Array(await data.arrayBuffer());
  }
  const root = path.join(/*turbopackIgnore: true*/ dataDir(), "uploads");
  const target = path.resolve(root, key);
  if (!target.startsWith(root + path.sep)) throw new Error("Invalid file path");
  return new Uint8Array(await readFile(target));
}
