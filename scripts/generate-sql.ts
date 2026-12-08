import { writeFileSync } from "node:fs";
import { buildSql } from "./sql.ts";

writeFileSync(new URL("../supabase/migrations/0001_schema.sql", import.meta.url), buildSql());
console.log("Wrote supabase/migrations/0001_schema.sql");
