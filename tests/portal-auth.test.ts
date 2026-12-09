import { afterEach, expect, it, vi } from "vitest";
import { authenticatePortal } from "../src/lib/portal/auth";
afterEach(()=>{vi.unstubAllEnvs();vi.unstubAllGlobals();});
it("sends Student and Staff credentials to their own FastAPI endpoints", async()=>{
  vi.stubEnv("PORTAL_BACKEND_URL","https://backend.example.test");
  const tokens={access_token:"synthetic-access",refresh_token:"synthetic-refresh",expires_in:600,token_type:"bearer"};
  const transport=vi.fn().mockImplementation(()=>Promise.resolve(Response.json(tokens)));
  vi.stubGlobal("fetch",transport);
  for(const kind of ["student","staff"] as const) {
    const result=await authenticatePortal(" synthetic-college "," Tester01 ","synthetic-password",kind);
    expect(result.ok).toBe(true);
    const call=transport.mock.calls.at(-1)!;
    expect(String(call[0])).toContain(kind==="staff"?"/api/v1/staff/auth/login":"/api/v1/auth/login");
    expect(JSON.parse(call[1].body)).toEqual({institution:"synthetic-college",identifier:"Tester01",password:"synthetic-password"});
  }
});
it("does not report a database outage as an incorrect password",async()=>{
  vi.stubEnv("PORTAL_BACKEND_URL","https://backend.example.test");
  vi.stubGlobal("fetch",vi.fn().mockRejectedValue(new Error("private connection details")));
  expect(await authenticatePortal("test","user","synthetic-password")).toMatchObject({ok:false,status:503});
});
it("rejects incorrect credentials and malformed sessions without sample login",async()=>{
  vi.stubEnv("PORTAL_BACKEND_URL","https://backend.example.test");
  vi.stubGlobal("fetch",vi.fn().mockResolvedValue(new Response("private error",{status:401})));
  expect(await authenticatePortal("test","user","wrong")).toEqual({ok:false,status:401,message:"Invalid ID or password."});
  vi.stubGlobal("fetch",vi.fn().mockResolvedValue(Response.json({access_token:"incomplete"})));
  expect(await authenticatePortal("test","user","synthetic-password")).toMatchObject({ok:false,status:502});
});
