/** Explicit modes prevent an unknown or hosted configuration from using sample data. */
export type DataMode = "sample" | "supabase" | "shared";
export function dataMode(): DataMode {
  const value = process.env.DATA_SOURCE ?? "sample";
  if (value !== "sample" && value !== "supabase" && value !== "shared") {
    throw new Error("DATA_SOURCE must be sample, supabase or shared.");
  }
  return value;
}
export function assertLegacyDataAccess(): void {
  if (dataMode() === "shared") throw new Error("Shared portal operations must use the FastAPI backend.");
}
