// Creates the two sample students in Supabase Auth, then loads the sample rows and files.
import { insertOrder } from "../src/lib/schema.ts";
import { buildSeed } from "../src/lib/seed.ts";
import { adminClient, env } from "../src/lib/data/supabase.ts";
import { simplePdf } from "../src/lib/domain/pdf.ts";

const client = adminClient();
const password = env("SEED_PASSWORD");
const tables = buildSeed();

for (const student of tables.students) {
  const { error } = await client.auth.admin.createUser({ id: student.id, email: student.email, password, email_confirm: true });
  if (error && !/already|exists|registered/i.test(error.message)) throw error;
}
for (const name of insertOrder()) {
  if (!tables[name].length) continue;
  const { error } = await client.from(name).upsert(tables[name] as never);
  if (error) throw new Error(`${name}: ${error.message}`);
  console.log(`${name}: ${tables[name].length}`);
}
for (const row of [...tables.submissions, ...tables.documents]) {
  const { error } = await client.storage.from("student-files").upload(row.file_path, simplePdf(["Sample College", row.file_name]), { contentType: "application/pdf", upsert: true });
  if (error) throw error;
}
console.log("Done. Sign in with SC23CS041 and your SEED_PASSWORD.");
