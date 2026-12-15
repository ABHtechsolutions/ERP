import { afterEach, expect, it, vi } from "vitest";
import { assertLegacyDataAccess, dataMode } from "../src/lib/data/mode";
afterEach(()=>vi.unstubAllEnvs());
it("prevents hosted shared actions from silently using the sample database",()=>{
 vi.stubEnv("DATA_SOURCE","shared");
 expect(dataMode()).toBe("shared");
 expect(()=>assertLegacyDataAccess()).toThrow("FastAPI");
});
it("rejects unrecognized configuration and preserves explicit development sample mode",()=>{
 vi.stubEnv("DATA_SOURCE","supabse");expect(()=>dataMode()).toThrow("DATA_SOURCE");
 vi.stubEnv("DATA_SOURCE","sample");expect(()=>assertLegacyDataAccess()).not.toThrow();
 vi.stubEnv("DATA_SOURCE","supabase");expect(()=>assertLegacyDataAccess()).not.toThrow();
});

it("blocks legacy writes in native FastAPI mode",()=>{vi.stubEnv("DATA_SOURCE","fastapi");expect(dataMode()).toBe("fastapi");expect(()=>assertLegacyDataAccess()).toThrow("FastAPI");});

it("requires explicit opt-in for sample authentication when environment configuration is absent",()=>{
 vi.stubEnv("DATA_SOURCE",undefined);expect(dataMode()).toBe("fastapi");expect(()=>assertLegacyDataAccess()).toThrow("FastAPI");
});
