/** Explicit modes prevent an unknown or hosted configuration from using sample data. */
export type DataMode = "sample" | "supabase" | "shared" | "fastapi";
export function dataMode(): DataMode {
  const value = process.env.DATA_SOURCE ?? "fastapi";
  if (value !== "sample" && value !== "supabase" && value !== "shared" && value !== "fastapi") {
    throw new Error("DATA_SOURCE must be sample, supabase, shared or fastapi.");
  }
  if (process.env.VERCEL_ENV === "production" && (value === "sample" || value === "supabase")) {
    throw new Error("Sample and Supabase modes are disabled on production deployments.");
  }
  return value;
}
export function assertLegacyDataAccess(): void {
  if (["shared", "fastapi"].includes(dataMode())) throw new Error("Shared portal operations must use the FastAPI backend.");
}
